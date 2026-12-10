"""termaid - Render Mermaid diagram syntax as beautiful Unicode art in the terminal."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING, NamedTuple

from .utils import CONTROL_CHARS, DIRECTIVE

if TYPE_CHECKING:
    from .graph.model import Graph
    from .output.styled import StyledDocument
    from .renderer.canvas import Canvas


__version__ = "0.16.0"

_FRONTMATTER_RE = re.compile(r"^---\s*\n.*?\n---\s*\n", re.DOTALL)
_LEADING_DIRECTIVES_RE = re.compile(rf"(?:{DIRECTIVE}|%%[^\n]*|\s+)*")


_CONTROL_CHARS_RE = CONTROL_CHARS
_CARRIAGE_RETURN_RE = re.compile(r"\r\n?")


def _strip_frontmatter(text: str) -> str:
    """Strip YAML frontmatter (---...---) from the beginning of mermaid source."""
    return _FRONTMATTER_RE.sub("", text)


def _frontmatter(source: str) -> str:
    """The source's YAML frontmatter block, or ""."""
    cleaned = _CONTROL_CHARS_RE.sub("", _CARRIAGE_RETURN_RE.sub("\n", source)).strip()
    match = _FRONTMATTER_RE.match(cleaned)
    return match.group(0) if match else ""


def _frontmatter_title(source: str) -> str:
    """The ``title:`` of the source's YAML frontmatter, or ""."""
    title = re.search(r"^title:[ \t]*(.*?)[ \t]*$", _frontmatter(source), re.MULTILINE)
    return title.group(1).strip("\"'") if title else ""


_MAX_DIGITS = 400
_LONG_DIGITS_RE = re.compile(r"\d{%d,}" % (_MAX_DIGITS + 1))


def _prepare_source(source: str) -> str:
    """Normalize line endings, drop control characters, a byte order mark and frontmatter."""
    text = _CONTROL_CHARS_RE.sub("", _CARRIAGE_RETURN_RE.sub("\n", source))
    # Python refuses to read a number of more than 4,300 digits, and no
    # diagram holds one: a longer run of digits is cut, so no parser raises.
    text = _LONG_DIGITS_RE.sub(lambda m: m.group(0)[:_MAX_DIGITS], text)
    return _strip_frontmatter(text.strip())


def _skip_directives(text: str) -> str:
    """Drop the %%{...}%% directives and %% comments before the diagram keyword."""
    return text[_LEADING_DIRECTIVES_RE.match(text).end():]


# The keywords a diagram can start with, apart from graph and flowchart.
_DRAWN_TYPES = (
    "stateDiagram", "sequenceDiagram", "classDiagram", "erDiagram", "block", "gitGraph",
    "gantt", "pie", "treemap", "mindmap", "packet", "xychart", "journey", "timeline",
    "kanban", "quadrantChart", "architecture", "treeView",
)
# Mermaid types termaid has no renderer for: keyword prefix, lower case, and its name.
_NOT_DRAWN_TYPES = (
    ("sankey", "sankey"), ("c4", "C4"), ("radar", "radar"), ("zenuml", "zenuml"),
    ("requirement", "requirement"),
)
_EDGE_RE = re.compile(r"-->|---|==>|===|-\.-|--[ox]|~~~")
_HEADERLESS = "flowchart TD\n"


def _names_drawn_type(word: str) -> bool:
    """Whether *word*, the first word of a source, is a diagram keyword.

    The whole word counts, up to a ``-`` suffix or a closing colon
    (``stateDiagram-v2``, ``flowchart-elk``, ``gitGraph:``), so an id that
    only starts like a keyword (``graphql``, ``pieces``) is not one.
    """
    keyword = word.rstrip(":;").split("-", 1)[0]
    return keyword.lower() in ("graph", "flowchart") or keyword in _DRAWN_TYPES


def _type_problem(text: str) -> str | None:
    """Why the first line of *text* names no diagram termaid draws, or None.

    A first line that is already an edge (``A --> B``) is a flowchart with
    no header, which is drawn.
    """
    first = text.split("\n", 1)[0].strip()
    if not first:
        return None
    word = first.split()[0]
    lower = word.lower()
    if _names_drawn_type(word):
        return None
    for prefix, name in _NOT_DRAWN_TYPES:
        if lower.startswith(prefix):
            return f"termaid does not draw {name} diagrams."
    if _EDGE_RE.search(first):
        return None
    return (
        f"Unknown diagram type {word!r}. Start the diagram with its type, "
        "such as flowchart TD, sequenceDiagram or classDiagram."
    )


def type_problem(source: str) -> str | None:
    """Why *source* cannot be drawn because of its first line, or None.

    :func:`render` draws nothing for such a source; this says why.
    """
    return _type_problem(_skip_directives(_prepare_source(source)))


def _typed(text: str, *, arriving: bool = False) -> str | None:
    """*text* ready for its parser, or None when its type is unknown.

    Drawn as a flowchart, an unknown type came out as boxes of raw syntax
    that looked like a diagram, so it is not drawn at all. *arriving* is
    for a first line still being streamed, whose keyword may be half there.
    """
    if _type_problem(text) is not None:
        return text if arriving else None
    first = text.split("\n", 1)[0]
    if first.strip() and not _names_drawn_type(first.split()[0]):
        return _HEADERLESS + text
    return text


def _keyword_arriving(source: str, partial: bool) -> bool:
    return partial and "\n" not in source.strip()


def parse(source: str, *, partial: bool = False) -> Graph:
    """Parse mermaid syntax and return a Graph model.

    Auto-detects diagram type (flowchart or state diagram).

    Args:
        source: Mermaid diagram source text
        partial: The source is the start of a diagram that is still arriving
            (see :func:`render`)

    Returns:
        Parsed Graph model
    """
    arriving = _keyword_arriving(source, partial)
    if partial:
        from .partial import complete_partial

        source = complete_partial(source)
    text = _typed(_skip_directives(_prepare_source(source)), arriving=arriving)
    if text is None:
        from .graph.model import Graph
        return Graph()
    if text.startswith("stateDiagram"):
        from .parser.statediagram import parse_state_diagram
        return parse_state_diagram(text)
    from .parser.flowchart import parse_flowchart
    return parse_flowchart(text)


def _source_text(source: str, partial: bool) -> tuple[str, str | None]:
    """The prepared source, and the text its parser reads or None for an unknown type."""
    arriving = _keyword_arriving(source, partial)
    if partial:
        from .partial import complete_partial

        source = complete_partial(source)
    prepared = _prepare_source(source)
    return prepared, _typed(_skip_directives(prepared), arriving=arriving)


# The diagram types drawn from a Graph, through layout and edge routing.
_GRAPH_TYPES = ("stateDiagram", "architecture")


def _parse_graph(text: str) -> Graph:
    if text.startswith("architecture"):
        from .parser.architecture import parse_architecture
        return parse_architecture(text)
    if text.startswith("stateDiagram"):
        from .parser.statediagram import parse_state_diagram
        return parse_state_diagram(text)
    from .parser.flowchart import parse_flowchart
    return parse_flowchart(text)


def _layout_width(
    source: str,
    *,
    padding_x: int = 4,
    padding_y: int = 0,
    gap: int = 4,
    max_label_width: int | None = None,
    inline_edge_labels: bool = True,
    partial: bool = False,
    **_drawing_options,
) -> int:
    """Columns the drawing of *source* takes at least, without routing its edges.

    This is ``fit_to_width``'s *measure*: routing is most of the cost of a
    drawing. Diagram types not drawn through a layout give 0.
    """
    _, text = _source_text(source, partial)
    if text is None or (text.startswith(_DRAWN_TYPES) and not text.startswith(_GRAPH_TYPES)):
        return 0
    from .renderer.draw import layout_width

    # Architecture diagrams always put labels beside their lines.
    inline_edge_labels = inline_edge_labels and not text.startswith("architecture")
    return layout_width(_parse_graph(text), padding_x, padding_y, gap, max_label_width, inline_edge_labels)


# Diagram keyword, parser module and function, for the types not drawn from a Graph.
_PARSERS = (
    ("sequenceDiagram", "sequence", "parse_sequence_diagram"),
    ("classDiagram", "classdiagram", "parse_class_diagram"),
    ("erDiagram", "erdiagram", "parse_er_diagram"),
    ("block", "blockdiagram", "parse_block_diagram"),
    ("gantt", "gantt", "parse_gantt"),
    ("pie", "piechart", "parse_pie_chart"),
    ("treemap", "treemap", "parse_treemap"),
    ("mindmap", "mindmap", "parse_mindmap"),
    ("packet", "packet", "parse_packet"),
    ("xychart", "xychart", "parse_xychart"),
    ("journey", "journey", "parse_journey"),
    ("treeView", "treeview", "parse_treeview"),
    ("timeline", "timeline", "parse_timeline"),
    ("kanban", "kanban", "parse_kanban"),
    ("quadrantChart", "quadrant", "parse_quadrant"),
)


def _warnings(source: str) -> list[str]:
    """What the parser of *source* left out or changed, for the CLI to report."""
    prepared, text = _source_text(source, False)
    if text is None:
        return []
    if text.startswith("gitGraph"):
        from .parser.gitgraph import parse_git_graph
        return parse_git_graph(prepared, _frontmatter(source)).warnings
    import importlib
    for keyword, module, function in _PARSERS:
        if text.startswith(keyword):
            parse_fn = getattr(importlib.import_module(f".parser.{module}", __name__), function)
            return parse_fn(text).warnings
    # The flowchart, state and architecture parsers record no warnings, so
    # they are not run a second time for none.
    return []


class _Rendered(NamedTuple):
    canvas: Canvas | None
    # Set for graph-based diagrams, whose classDef/style/linkStyle colours
    # live on the Graph rather than on the canvas.
    graph: Graph | None = None


def _render_canvas(source: str, **options) -> _Rendered:
    """Draw *source*; a diagram nested too deep to walk draws nothing."""
    try:
        return _draw_canvas(source, **options)
    except RecursionError:
        return _Rendered(None)


def _draw_canvas(
    source: str,
    *,
    use_ascii: bool,
    padding_x: int,
    padding_y: int,
    rounded_edges: bool,
    gap: int,
    inline_edge_labels: bool,
    max_label_width: int | None,
    arrow_style: str = "pointer",
    partial: bool = False,
) -> _Rendered:
    """Parse source, pick the renderer for its diagram type, and draw it."""
    padding_x, padding_y, gap = max(padding_x, 0), max(padding_y, 0), max(gap, 0)
    # Pass padding_x and gap only when they differ from the flowchart
    # defaults, so each renderer keeps its own defaults otherwise.
    extra: dict[str, int] = {}
    if padding_x != 4:
        extra["padding_x"] = padding_x
    if gap != 4:
        extra["gap"] = gap

    from .renderer.charset import build_charset

    # Every renderer draws with this one character set.
    cs = build_charset(use_ascii, arrow_style)

    prepared, text = _source_text(source, partial)
    if text is None:
        return _Rendered(None)
    if text.startswith("sequenceDiagram"):
        from .parser.sequence import parse_sequence_diagram
        from .renderer.sequence import render_sequence
        return _Rendered(render_sequence(
            parse_sequence_diagram(text), use_ascii=use_ascii, cs=cs,
            max_label_width=max_label_width, **extra,
        ))

    if text.startswith("classDiagram"):
        from .parser.classdiagram import parse_class_diagram
        from .renderer.classdiagram import render_class_diagram
        return _Rendered(render_class_diagram(parse_class_diagram(text), use_ascii=use_ascii, cs=cs, **extra))

    if text.startswith("erDiagram"):
        from .parser.erdiagram import parse_er_diagram
        from .renderer.erdiagram import render_er_diagram
        return _Rendered(render_er_diagram(parse_er_diagram(text), use_ascii=use_ascii, cs=cs, **extra))

    if text.startswith("block"):
        from .parser.blockdiagram import parse_block_diagram
        from .renderer.blockdiagram import render_block_diagram
        return _Rendered(render_block_diagram(parse_block_diagram(text), use_ascii=use_ascii, cs=cs, **extra))

    if text.startswith("gitGraph"):
        from .parser.gitgraph import parse_git_graph
        from .renderer.gitgraph import render_git_graph
        # gitGraph reads mainBranchName from its frontmatter or %%{init}%% directive.
        return _Rendered(render_git_graph(parse_git_graph(prepared, _frontmatter(source)), use_ascii=use_ascii, cs=cs))

    if text.startswith("gantt"):
        from .parser.gantt import parse_gantt
        from .renderer.gantt import render_gantt
        return _Rendered(render_gantt(
            parse_gantt(text), use_ascii=use_ascii, padding_x=padding_x, max_label_width=max_label_width,
        ))

    if text.startswith("pie"):
        from .parser.piechart import parse_pie_chart
        from .renderer.piechart import render_pie_chart
        return _Rendered(render_pie_chart(parse_pie_chart(text), use_ascii=use_ascii, max_label_width=max_label_width))

    if text.startswith("treemap"):
        from .parser.treemap import parse_treemap
        from .renderer.treemap import render_treemap
        return _Rendered(render_treemap(parse_treemap(text), use_ascii=use_ascii, cs=cs))

    if text.startswith("mindmap"):
        from .parser.mindmap import parse_mindmap
        from .renderer.mindmap import render_mindmap
        return _Rendered(render_mindmap(
            parse_mindmap(text), use_ascii=use_ascii, rounded=rounded_edges, max_label_width=max_label_width,
        ))

    if text.startswith("packet"):
        from .parser.packet import parse_packet
        from .renderer.packet import render_packet
        packet_extra = {"padding_y": padding_y} if padding_y != 0 else {}
        packet = parse_packet(text)
        packet.title = packet.title or _frontmatter_title(source)
        return _Rendered(render_packet(
            packet, use_ascii=use_ascii, rounded=rounded_edges, max_label_width=max_label_width, **packet_extra,
        ))

    if text.startswith("xychart"):
        from .parser.xychart import parse_xychart
        from .renderer.xychart import render_xychart
        return _Rendered(render_xychart(
            parse_xychart(text), use_ascii=use_ascii, rounded=rounded_edges, max_label_width=max_label_width,
        ))

    if text.startswith("journey"):
        from .parser.journey import parse_journey
        from .renderer.journey import render_journey
        return _Rendered(render_journey(parse_journey(text), use_ascii=use_ascii, cs=cs, rounded=rounded_edges, **extra))

    if text.startswith("treeView"):
        from .parser.treeview import parse_treeview
        from .renderer.treeview import render_treeview
        return _Rendered(render_treeview(parse_treeview(text), use_ascii=use_ascii, max_label_width=max_label_width))

    if text.startswith("timeline"):
        from .parser.timeline import parse_timeline
        from .renderer.timeline import render_timeline
        return _Rendered(render_timeline(parse_timeline(text), use_ascii=use_ascii, cs=cs))

    if text.startswith("kanban"):
        from .parser.kanban import parse_kanban
        from .renderer.kanban import render_kanban
        return _Rendered(render_kanban(
            parse_kanban(text), use_ascii=use_ascii, cs=cs, max_label_width=max_label_width, **extra,
        ))

    if text.startswith("quadrantChart"):
        from .parser.quadrant import parse_quadrant
        from .renderer.quadrant import render_quadrant
        return _Rendered(render_quadrant(parse_quadrant(text), use_ascii=use_ascii, max_label_width=max_label_width))

    from .renderer import draw
    graph = _parse_graph(text)
    if text.startswith("architecture"):
        inline_edge_labels = False
        if use_ascii:
            from .parser.architecture import drop_icons
            drop_icons(graph)
    canvas = draw.render_graph_canvas(
        graph,
        cs=cs,
        use_ascii=use_ascii,
        padding_x=padding_x,
        padding_y=padding_y,
        rounded_edges=rounded_edges,
        gap=gap,
        inline_edge_labels=inline_edge_labels,
        max_label_width=max_label_width,
    )
    return _Rendered(canvas, graph)


def render(
    source: str,
    *,
    use_ascii: bool = False,
    padding_x: int = 4,
    padding_y: int = 0,
    rounded_edges: bool = True,
    gap: int = 4,
    inline_edge_labels: bool = True,
    max_label_width: int | None = None,
    arrow_style: str = "pointer",
    partial: bool = False,
) -> str:
    """Render mermaid syntax as Unicode (or ASCII) art.

    Args:
        source: Mermaid diagram source text
        use_ascii: Use ASCII characters instead of Unicode box-drawing
        padding_x: Horizontal padding inside node boxes
        padding_y: Vertical padding inside node boxes (default: 0, so a
            one-line box is three rows tall)
        gap: Space between nodes (default: 4)
        inline_edge_labels: Write each flowchart edge label into a gap of its
            own line (default), or beside it where the line has no room.
            False puts every label beside its line.
        max_label_width: Wrap labels wider than this many columns at word
            boundaries. Applies to flowcharts (default 20) and sequence
            diagrams (unwrapped by default), and mindmaps. Pie, quadrant, XY
            and packet charts narrow to about this many columns. Other
            diagram types ignore it.
        arrow_style: Arrowheads for Unicode output: ``"pointer"`` (default,
            ``► ◄ ▼ ▲``), ``"triangle"`` (``▶ ◀ ▼ ▲``) or ``"outline"``
            (``▷ ◁ ▽ △``). Class diagrams keep solid dependency arrows with
            ``"outline"``, since open triangles mean inheritance there. ASCII
            output ignores it. Raises ``ValueError`` for an unknown style.
        partial: The source is the start of a diagram that is still arriving,
            such as a streamed reply. Its last line, unless it ends with a
            newline, may be unfinished: open brackets and quotes are closed so
            a label shows the text so far, and an edge or message whose target
            hasn't arrived is left out until it has.

    Returns:
        Rendered diagram as a string

    Example:
        >>> from termaid import render
        >>> print(render("graph LR\\n  A --> B --> C"))
    """
    canvas = _render_canvas(
        source,
        use_ascii=use_ascii,
        padding_x=padding_x,
        padding_y=padding_y,
        rounded_edges=rounded_edges,
        gap=gap,
        inline_edge_labels=inline_edge_labels,
        max_label_width=max_label_width,
        arrow_style=arrow_style,
        partial=partial,
    ).canvas
    return canvas.to_string() if canvas is not None else ""


def render_rich(
    source: str,
    *,
    use_ascii: bool = False,
    padding_x: int = 4,
    padding_y: int = 0,
    rounded_edges: bool = True,
    theme: str = "default",
    gap: int = 4,
    inline_edge_labels: bool = True,
    max_label_width: int | None = None,
    arrow_style: str = "pointer",
    partial: bool = False,
):
    """Render mermaid syntax as a Rich Text object with colors.

    Requires: pip install termaid[rich]

    Args:
        source: Mermaid diagram source text
        use_ascii: Use ASCII characters instead of Unicode
        padding_x: Horizontal padding inside node boxes
        padding_y: Vertical padding inside node boxes (default: 0, so a
            one-line box is three rows tall)
        theme: Color theme name (default, terra, neon, mono, amber, phosphor)
        gap: Space between nodes (default: 4)
        inline_edge_labels: Write each flowchart edge label into a gap of its
            own line (default), or beside it where the line has no room.
            False puts every label beside its line.
        max_label_width: Wrap labels wider than this many columns at word
            boundaries. Applies to flowcharts (default 20) and sequence
            diagrams (unwrapped by default), and mindmaps. Pie, quadrant, XY
            and packet charts narrow to about this many columns. Other
            diagram types ignore it.
        arrow_style: Arrowheads for Unicode output: ``"pointer"`` (default,
            ``► ◄ ▼ ▲``), ``"triangle"`` (``▶ ◀ ▼ ▲``) or ``"outline"``
            (``▷ ◁ ▽ △``). Class diagrams keep solid dependency arrows with
            ``"outline"``, since open triangles mean inheritance there. ASCII
            output ignores it. Raises ``ValueError`` for an unknown style.
        partial: The source is the start of a diagram that is still arriving,
            such as a streamed reply. Its last line, unless it ends with a
            newline, may be unfinished: open brackets and quotes are closed so
            a label shows the text so far, and an edge or message whose target
            hasn't arrived is left out until it has.

    Returns:
        rich.text.Text object
    """
    from .output.rich import render_graph_rich, render_sequence_rich

    rendered = _render_canvas(
        source,
        use_ascii=use_ascii,
        padding_x=padding_x,
        padding_y=padding_y,
        rounded_edges=rounded_edges,
        gap=gap,
        inline_edge_labels=inline_edge_labels,
        max_label_width=max_label_width,
        arrow_style=arrow_style,
        partial=partial,
    )
    if rendered.canvas is None:
        # Nothing was drawn (an unknown diagram type): empty, as render() is.
        from rich.text import Text

        return Text("")
    if rendered.graph is not None:
        return render_graph_rich(rendered.canvas, rendered.graph, theme=theme)
    return render_sequence_rich(rendered.canvas, theme=theme)


def render_styled(
    source: str,
    *,
    use_ascii: bool = False,
    padding_x: int = 4,
    padding_y: int = 0,
    rounded_edges: bool = True,
    gap: int = 4,
    inline_edge_labels: bool = True,
    max_label_width: int | None = None,
    arrow_style: str = "pointer",
    partial: bool = False,
) -> StyledDocument:
    """Render mermaid syntax as theme-independent styled chunks.

    Each line of the result is a list of ``{"text", "style"}`` chunks whose
    joined text equals the matching line of :func:`render`. The style keys
    are listed in :mod:`termaid.output.styled`.

    ``arrow_style`` works as in :func:`render`.
    ``partial`` works as in :func:`render`.

    Returns:
        ``{"version": 1, "lines": [[{"text": ..., "style": ...}, ...], ...]}``
    """
    from .output.styled import mark_subgraph_styles, serialize_canvas

    rendered = _render_canvas(
        source,
        use_ascii=use_ascii,
        padding_x=padding_x,
        padding_y=padding_y,
        rounded_edges=rounded_edges,
        gap=gap,
        inline_edge_labels=inline_edge_labels,
        max_label_width=max_label_width,
        arrow_style=arrow_style,
        partial=partial,
    )
    if rendered.canvas is not None and rendered.graph is not None:
        mark_subgraph_styles(rendered.canvas, rendered.graph)
    return serialize_canvas(rendered.canvas)


# Imported on first use, so that the Claude hook starts fast when a reply has no diagram.
def __getattr__(name: str):
    if name == "MermaidWidget":
        from .output.widget import _get_widget_class
        return _get_widget_class()
    if name == "Graph":
        from .graph.model import Graph
        return Graph
    if name == "parse_flowchart":
        from .parser.flowchart import parse_flowchart
        return parse_flowchart
    if name == "parse_state_diagram":
        from .parser.statediagram import parse_state_diagram
        return parse_state_diagram
    raise AttributeError(f"module 'termaid' has no attribute {name!r}")
