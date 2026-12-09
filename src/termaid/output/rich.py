"""Rich renderable output adapter (optional dependency)."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING, Iterator

from ..graph.model import Graph
from .css_colors import CSS_COLORS
from .styled import mark_subgraph_styles
from ..renderer.canvas import Canvas
from ..renderer.themes import get_theme

if TYPE_CHECKING:
    from rich.text import Text


_HEX = re.compile(r"#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})")


def _rich_color(value: str) -> str | None:
    """A CSS colour as a Rich colour: hex, a CSS name or rgb(); None for anything else."""
    from rich.color import Color, ColorParseError

    value = value.replace("!important", "").strip().lower()
    m = _HEX.fullmatch(value)
    if m:
        digits = m.group(1)
        return "#" + ("".join(c * 2 for c in digits[:3]) if len(digits) <= 4 else digits[:6])
    if value in CSS_COLORS:
        return "#" + CSS_COLORS[value]
    try:
        Color.parse(value)
    except ColorParseError:
        return None
    return value


def _stroke_style(props: dict[str, str]) -> str | None:
    """Rich style for lines: the stroke colour, bold when thick, dim when dashed."""
    parts: list[str] = []
    stroke = props.get("stroke") or props.get("color")
    color = _rich_color(stroke) if stroke else None
    if color:
        parts.append(color)
    sw = props.get("stroke-width")
    if sw and sw.replace("px", "").strip() not in ("0", "1", ""):
        parts.append("bold")
    if props.get("stroke-dasharray"):
        parts.append("dim")
    return " ".join(parts) if parts else None


def _fill_style(props: dict[str, str]) -> str | None:
    """Rich background for the ``fill`` of a node or subgraph."""
    fill = props.get("fill") or props.get("background-color") or props.get("background")
    color = _rich_color(fill) if fill else None
    return f"on {color}" if color else None


def _text_style(props: dict[str, str]) -> str | None:
    """Rich style for a node's label text: Mermaid's `color` property."""
    color = props.get("color")
    return _rich_color(color) if color else None


def _node_props(graph: Graph, key: str) -> dict[str, str]:
    """The style properties behind a node style key; a node's own style
    line adds to its classes rather than replacing them."""
    kind, _, name = key.partition(":")
    if kind == "class":
        return graph.class_defs.get(name, {})
    if kind == "subgraphstyle":
        return graph.node_styles.get(name, {})
    node = graph.nodes.get(name)
    props = dict(graph.class_defs.get("default", {}))
    if node is not None and node.style_class:
        for class_name in node.style_class.replace(",", " ").split():
            props.update(graph.class_defs.get(class_name, {}))
    props.update(graph.node_styles.get(name, {}))
    return props


def _cell_spans(row: list[tuple[str, str]], line_length: int) -> Iterator[tuple[int, int, str, str, int]]:
    """Yield ``(start, end, cell, style_key, column)`` for a canvas row.

    A cell holds a letter with its marks (several code points) or a wide
    character's shadow (none), so the string offsets follow the cell text,
    not the column. Stops at *line_length*, the row's length after rstrip.
    """
    start = 0
    for column, (cell, style_key) in enumerate(row):
        if start >= line_length:
            return
        end = start + len(cell)
        if cell:
            yield start, end, cell, style_key, column
        start = end


def render_graph_rich(
    canvas: Canvas | None,
    graph: Graph,
    theme: str = "default",
) -> Text:
    """Colour a rendered graph canvas, applying the graph's own classDef,
    style and linkStyle colours on top of the theme.

    Requires the 'rich' package to be installed.
    """
    try:
        from rich.text import Text
    except ImportError:
        raise ImportError(
            "The 'rich' package is required for colored output. "
            "Install it with: pip install termaid[rich]"
        )

    if canvas is None:
        return Text("")

    th = get_theme(theme)

    # Map style keys to Rich style strings
    style_map = {
        "node": th.node,
        "edge": th.edge,
        "arrow": th.arrow,
        "subgraph": th.subgraph,
        "label": th.label,
        "edge_label": th.edge_label,
        "subgraph_label": th.subgraph_label,
        "default": th.default,
        "bold_label": f"bold {th.label}",
        "italic_label": f"italic {th.label}",
    }

    # Node and subgraph keys: the border takes the stroke, the label the
    # `color` (or the theme's label), and every cell of the shape the fill.
    fills: dict[str, str] = {}
    keys = [f"class:{name}" for name in graph.class_defs]
    keys += [f"nodestyle:{nid}" for nid in graph.node_styles if nid in graph.nodes]
    boxes = mark_subgraph_styles(canvas, graph)
    keys += [box[0] for box in boxes]
    for key in keys:
        props = _node_props(graph, key)
        style_map[key] = _stroke_style(props) or (th.subgraph if key.startswith("subgraph") else th.node)
        text_default = th.subgraph_label if key.startswith("subgraph") else th.label
        style_map[f"{key}:text"] = _text_style(props) or text_default
        fill = _fill_style(props)
        if fill:
            fills[key] = fills[f"{key}:text"] = fill

    # A subgraph's fill also lies under the edges and text drawn inside it.
    region_fill: dict[tuple[int, int], str] = {}
    for key, top, left, bottom, right in reversed(boxes):  # the largest first
        if key in fills:
            for row in range(top, bottom + 1):
                for col in range(left, right + 1):
                    region_fill[(row, col)] = fills[key]

    # Add per-edge link styles
    default_link_props = graph.link_styles.get(-1)
    for idx, props in graph.link_styles.items():
        if idx >= 0:
            rich_style = _stroke_style(props)
            if rich_style:
                style_map[f"linkstyle:{idx}"] = rich_style
    # For edges not explicitly styled but with a default linkStyle
    if default_link_props:
        default_link_style = _stroke_style(default_link_props)
        if default_link_style:
            # Map all edge indices that aren't explicitly styled
            for i in range(len(graph.edges)):
                key = f"linkstyle:{i}"
                if key not in style_map:
                    style_map[key] = default_link_style

    styled_pairs = canvas.to_styled_pairs()

    # Build Rich Text from styled pairs
    lines: list[str] = []
    for row in styled_pairs:
        lines.append("".join(ch for ch, _ in row).rstrip())

    # Remove trailing empty lines
    while lines and not lines[-1]:
        lines.pop()

    plain = "\n".join(lines)
    text = Text(plain)

    # For solid themes, apply background to all cells (including spaces)
    is_solid = th.is_solid

    # Apply styles character by character
    pos = 0
    for row_idx, row in enumerate(styled_pairs):
        if row_idx >= len(lines):
            break
        line = lines[row_idx]
        for start, end, ch, style_key, column in _cell_spans(row, len(line)):
            fg = style_map.get(style_key, "") if ch != " " else ""
            fill = fills.get(style_key) or region_fill.get((row_idx, column), "")
            if is_solid:
                # Solid themes: apply bg to every cell, fg to non-space cells.
                # sectionfg: styles are foreground-only (no bg fill).
                if style_key.startswith("sectionfg:"):
                    bg = ""
                elif fill:
                    bg = fill
                elif style_key in ("node", "label", "bold_label", "italic_label") or style_key.startswith(("nodestyle:", "class:")):
                    bg = th.bg_node
                elif style_key in ("subgraph", "subgraph_label") or style_key.startswith("subgraphstyle:"):
                    bg = th.bg_subgraph
                else:
                    bg = th.bg_default
            else:
                # Text themes: colour non-space characters, and fill what has a fill.
                bg = fill
                if style_key.startswith("section:"):
                    fg = style_map.get(style_key, "")
            style_str = f"{fg} {bg}".strip()
            if style_str:
                text.stylize(style_str, pos + start, pos + end)
        pos += len(line) + 1  # +1 for newline

    return text


def render_sequence_rich(
    canvas: Canvas,
    theme: str = "default",
) -> Text:
    """Render a pre-built Canvas (e.g. from a sequence diagram) as Rich Text with colors."""
    try:
        from rich.text import Text
    except ImportError:
        raise ImportError(
            "The 'rich' package is required for colored output. "
            "Install it with: pip install termaid[rich]"
        )

    th = get_theme(theme)

    # Section background colors from the theme's palette
    _section_colors = th.section_colors

    style_map = {
        "node": th.node,
        "edge": th.edge,
        "arrow": th.arrow,
        "label": th.label,
        "edge_label": th.edge_label,
        "default": th.default,
    }

    # Add section styles: white text on colored backgrounds.
    # "section:N" is the base (column bg), "section:N:deep" is lighter (card bg).
    for i in range(len(_section_colors)):
        base_hex = _section_colors[i % len(_section_colors)]
        style_map[f"section:{i}"] = f"bold white on {base_hex}"
        # Lighten by adding 30 to each RGB component for cards
        r, g, b = int(base_hex[1:3], 16), int(base_hex[3:5], 16), int(base_hex[5:7], 16)
        lr, lg, lb = min(255, r + 30), min(255, g + 30), min(255, b + 30)
        light_hex = f"#{lr:02X}{lg:02X}{lb:02X}"
        style_map[f"section:{i}:deep"] = f"bold white on {light_hex}"
        # Foreground-only variant (for timeline): bright version of the base color
        fr, fg_, fb = min(255, r * 3), min(255, g * 3), min(255, b * 3)
        style_map[f"sectionfg:{i}"] = f"bold #{fr:02X}{fg_:02X}{fb:02X}"

    styled_pairs = canvas.to_styled_pairs()

    # Build lines, preserving trailing spaces on rows that have section
    # backgrounds (so the colored bg fills the full width).
    lines: list[str] = []
    for row in styled_pairs:
        has_section = any(s.startswith("section:") for _, s in row if s != "default")
        raw = "".join(ch for ch, _ in row)
        lines.append(raw if has_section else raw.rstrip())

    while lines and not lines[-1]:
        lines.pop()

    plain = "\n".join(lines)
    text = Text(plain)

    is_solid = th.is_solid

    pos = 0
    for row_idx, row in enumerate(styled_pairs):
        if row_idx >= len(lines):
            break
        line = lines[row_idx]
        for start, end, ch, style_key, _ in _cell_spans(row, len(line)):
            if is_solid:
                if style_key.startswith("sectionfg:"):
                    # Foreground-only section (timeline)
                    fg = style_map.get(style_key, "") if ch != " " else ""
                    style_str = fg
                elif style_key.startswith("section:"):
                    # Background-filled section (kanban, quadrant)
                    style_str = style_map.get(style_key, style_map.get(style_key.split(":deep")[0], th.bg_default))
                elif style_key in ("node", "label"):
                    bg = th.bg_node
                    fg = style_map.get(style_key, "") if ch != " " else ""
                    style_str = f"{fg} {bg}".strip() if fg else bg
                else:
                    # Only apply bg to non-space chars; leave spaces transparent
                    fg = style_map.get(style_key, "") if ch != " " else ""
                    style_str = fg
                if style_str:
                    text.stylize(style_str, pos + start, pos + end)
            else:
                if style_key in style_map and style_map[style_key]:
                    if ch != " " or style_key.startswith("section:"):
                        text.stylize(style_map[style_key], pos + start, pos + end)
        pos += len(line) + 1

    return text
