"""Draw orchestrator: combines layout, routing, and rendering into final output.

Drawing order (back to front):
1. Subgraphs (background), with their titles
2. Nodes (boxes)
3. Edge lines
4. Edge corners
5. Arrow heads
6. T-junctions (where edges leave nodes)
7. Edge labels
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass

from ..graph.model import ArrowType, EdgeStyle, Graph, GraphNote, Node
from ..graph.shapes import NodeShape
from ..layout.grid import GridLayout, NodePlacement, SubgraphBounds, compute_layout
from ..layout.notes import NOTE_GAP, note_on_right, note_size
from ..routing.router import AttachDir, RoutedEdge, layout_and_route, without_repeats
from ..layout.architecture import meet_at_junctions
from .canvas import _DIRECTION_TO_CHAR, DOWN, LEFT, RIGHT, UP, Canvas
from ..utils import display_width, truncate_to_width
from .charset import CharSet, default_charset
from .shapes import SHAPE_RENDERERS, draw_rectangle


def render_graph(
    graph: Graph,
    use_ascii: bool = False,
    padding_x: int = 4,
    padding_y: int = 0,
    rounded_edges: bool = True,
    gap: int = 4,
    inline_edge_labels: bool = True,
    max_label_width: int | None = None,
) -> str:
    """Render a graph to a string.

    Args:
        graph: The parsed graph model
        use_ascii: Use ASCII characters instead of Unicode
        padding_x: Horizontal padding inside node boxes
        padding_y: Vertical padding inside node boxes (default: 0)
        rounded_edges: Use rounded corners on edge turns (╭╮╰╯ vs ┌┐└┘)
        gap: Space between nodes (default: 4)
        inline_edge_labels: Write labels into a gap of their own lines (default)
        max_label_width: Wrap node labels wider than this (default: 20)

    Returns:
        The rendered diagram as a string
    """
    canvas = render_graph_canvas(
        graph, use_ascii=use_ascii, padding_x=padding_x, padding_y=padding_y,
        rounded_edges=rounded_edges, gap=gap,
        inline_edge_labels=inline_edge_labels, max_label_width=max_label_width,
    )
    if canvas is None:
        return ""
    return canvas.to_string()


def render_graph_canvas(
    graph: Graph,
    use_ascii: bool = False,
    padding_x: int = 4,
    padding_y: int = 0,
    rounded_edges: bool = True,
    gap: int = 4,
    inline_edge_labels: bool = True,
    max_label_width: int | None = None,
    cs: CharSet | None = None,
) -> Canvas | None:
    """Render a graph and return the Canvas (with style info).

    Returns None for empty graphs.
    """
    if not graph.node_order:
        return None

    cs = cs or default_charset(use_ascii)

    layout, routed = layout_and_route(graph, padding_x, padding_y, gap, max_label_width, inline_edge_labels)
    junctions = meet_at_junctions(graph, layout, routed) if graph.grid_positions else {}
    notes = _place_notes(graph, layout, routed)
    if graph.direction.is_reversed:
        _mirror(layout, routed, notes, vertical=graph.direction.is_vertical)

    # A label with no room by its own line asks for the few columns it
    # needs there, and the drawing is made again with them.
    room: list[tuple[int, int]] = []
    canvas = _draw(graph, layout, routed, notes, junctions, cs, rounded_edges, inline_edge_labels, room)
    # Junction points are fixed cells, so a drawing that has them is not widened.
    if room and not junctions:
        _widen(layout, routed, notes, room)
        canvas = _draw(graph, layout, routed, notes, junctions, cs, rounded_edges, inline_edge_labels, None)
    return canvas


def _draw(
    graph: Graph, layout: GridLayout, routed: list[RoutedEdge], notes: list[_NoteBox],
    junctions: dict[tuple[int, int], set[tuple[int, int]]], cs: CharSet,
    rounded_edges: bool, inline_edge_labels: bool, room: list[tuple[int, int]] | None,
) -> Canvas:
    # Create canvas (add some margin)
    # Account for edge paths and notes that may extend beyond node
    # boundaries (e.g. back edges routed to the right/below of all nodes)
    width = layout.canvas_width + 4
    height = layout.canvas_height + 4
    for re in routed:
        for x, y in re.draw_path:
            width = max(width, x + 2)
            height = max(height, y + 2)
    for b in notes:
        width = max(width, b.x + b.width + 2)
        height = max(height, b.y + b.height + 2)
    canvas = Canvas(width, height)

    # 1. Draw subgraphs (background layer)
    titles = _place_titles(layout, routed, cs)
    _draw_subgraph_borders(canvas, layout, cs)
    for row, col, title in titles:
        canvas.put_text(row, col, title, style="subgraph_label")
    _protect_subgraphs(canvas, layout, titles)

    # 2. Draw nodes
    _draw_nodes(canvas, graph, layout, cs)

    # 3. Draw edges
    _draw_edges(
        canvas, graph, layout, routed, cs,
        rounded_edges=rounded_edges,
        inline_edge_labels=inline_edge_labels,
        room=room,
    )
    for (x, y), arms in junctions.items():
        canvas.put(y, x, _junction_char(arms, cs), merge=False, style="edge")

    # 4. Draw notes (on top of everything else)
    _draw_notes(canvas, notes, cs)

    return canvas


def _widen(
    layout: GridLayout, routed: list[RoutedEdge], notes: list[_NoteBox], room: list[tuple[int, int]],
) -> None:
    """Insert blank columns: for each (column, count), everything from that
    column rightward moves right by count. Lines across it grow longer, and
    so does a subgraph box across it."""
    cuts: dict[int, int] = {}
    for x, k in room:
        cuts[x] = max(cuts.get(x, 0), k)
    # Right to left, so each column is still where it was asked for.
    for x, k in sorted(cuts.items(), reverse=True):
        for p in layout.placements.values():
            if p.draw_x >= x:
                p.draw_x += k
        for sb in layout.subgraph_bounds:
            if sb.x >= x:
                sb.x += k
            elif sb.x + sb.width > x:
                sb.width += k
                sb.content_width += k
            sb.dividers = [(upright, at + k if upright and at >= x else at) for upright, at in sb.dividers]
        for note in notes:
            if note.x >= x:
                note.x += k
        for re in routed:
            re.draw_path[:] = [(px + k if px >= x else px, py) for px, py in re.draw_path]
        layout.canvas_width += k


def layout_width(
    graph: Graph, padding_x: int, padding_y: int, gap: int, max_label_width: int | None,
    inline_edge_labels: bool = True,
) -> int:
    """Columns a drawing of *graph* takes at least, from its layout alone.

    Boxes and subgraph borders are drawn out to their right edges, and
    routing and labels only add columns. RL turns the drawing around, so
    there the box nearest the left edge ends up against the right one.
    """
    layout = compute_layout(
        without_repeats(graph)[0], padding_x, padding_y, gap, max_label_width, inline_labels=inline_edge_labels,
    )
    lefts = [p.draw_x for p in layout.placements.values()] + [b.x for b in layout.subgraph_bounds]
    if not lefts:
        return 0
    if graph.direction.is_reversed and not graph.direction.is_vertical:
        return layout.canvas_width - min(lefts)
    return layout.canvas_width


def _mirror(
    layout: GridLayout, routed: list[RoutedEdge], notes: list[_NoteBox], vertical: bool,
) -> None:
    """Turn a TB layout upside down for BT, or an LR one around for RL.

    Boxes, subgraph bounds, notes and edge paths move to their mirrored
    places, so drawing them the usual way gives the mirrored picture with
    text, arrowheads and shapes the right way round. Grid coordinates are
    left as they are: nothing reads them after routing.
    """
    boxes: list[SubgraphBounds | _NoteBox] = [*layout.subgraph_bounds, *notes]
    placements = layout.placements.values()
    if vertical:
        far = max([
            *(p.draw_y + p.draw_height for p in placements),
            *(b.y + b.height for b in boxes),
            *(y + 1 for re in routed for _, y in re.draw_path),
        ])
        for p in placements:
            p.draw_y = far - p.draw_y - p.draw_height
        for b in boxes:
            b.y = far - b.y - b.height
        for sb in layout.subgraph_bounds:
            sb.title_below = not sb.title_below
            sb.dividers = [(upright, at if upright else far - 1 - at) for upright, at in sb.dividers]
        for re in routed:
            re.draw_path = [(x, far - 1 - y) for x, y in re.draw_path]
        layout.canvas_height = far
    else:
        far = max([
            *(p.draw_x + p.draw_width for p in placements),
            *(b.x + b.width for b in boxes),
            *(x + 1 for re in routed for x, _ in re.draw_path),
        ])
        for p in placements:
            p.draw_x = far - p.draw_x - p.draw_width
        for b in boxes:
            b.x = far - b.x - b.width
        for sb in layout.subgraph_bounds:
            sb.dividers = [(upright, far - 1 - at if upright else at) for upright, at in sb.dividers]
        for re in routed:
            re.draw_path = [(far - 1 - x, y) for x, y in re.draw_path]
        layout.canvas_width = far


_ARM_BITS = {(0, -1): UP, (0, 1): DOWN, (-1, 0): LEFT, (1, 0): RIGHT}


def _junction_char(arms: set[tuple[int, int]], cs: CharSet) -> str:
    """The character of the point where a junction's lines meet."""
    across = any(dx for dx, _ in arms)
    along = any(dy for _, dy in arms)
    if across and along:
        if cs.horizontal != "─":
            return cs.cross
        bits = sum(_ARM_BITS[arm] for arm in arms)
        return _DIRECTION_TO_CHAR[bits]
    return cs.line_horizontal if across else cs.line_vertical


def _draw_subgraph_borders(canvas: Canvas, layout: GridLayout, cs: CharSet) -> None:
    """Draw subgraph border boxes (background layer)."""
    for sb in layout.subgraph_bounds:
        x, y = sb.x, sb.y
        w, h = sb.width, sb.height

        if w <= 0 or h <= 0:
            continue

        # Ensure bounds are valid
        x = max(0, x)
        y = max(0, y)

        # Top border
        canvas.put(y, x, cs.sg_top_left, style="subgraph")
        for c in range(x + 1, x + w - 1):
            canvas.put(y, c, cs.sg_horizontal, style="subgraph")
        canvas.put(y, x + w - 1, cs.sg_top_right, style="subgraph")

        # Bottom border
        canvas.put(y + h - 1, x, cs.sg_bottom_left, style="subgraph")
        for c in range(x + 1, x + w - 1):
            canvas.put(y + h - 1, c, cs.sg_horizontal, style="subgraph")
        canvas.put(y + h - 1, x + w - 1, cs.sg_bottom_right, style="subgraph")

        # Side borders
        for r in range(y + 1, y + h - 1):
            canvas.put(r, x, cs.sg_vertical, style="subgraph")
            canvas.put(r, x + w - 1, cs.sg_vertical, style="subgraph")

        # Dashed lines between concurrent regions, joined to the border
        for upright, at in sb.dividers:
            if upright:
                canvas.put(y, at, cs.tee_down, style="subgraph")
                for r in range(y + 1, y + h - 1):
                    canvas.put(r, at, cs.line_dotted_v, style="subgraph")
                canvas.put(y + h - 1, at, cs.tee_up, style="subgraph")
            else:
                canvas.put(at, x, cs.tee_right, style="subgraph")
                for c in range(x + 1, x + w - 1):
                    canvas.put(at, c, cs.line_dotted_h, style="subgraph")
                canvas.put(at, x + w - 1, cs.tee_left, style="subgraph")


_Title = tuple[int, int, str]  # row, first column, text as drawn


def _place_titles(layout: GridLayout, routed: list[RoutedEdge], cs: CharSet) -> list[_Title]:
    """Where each subgraph's title is drawn, on the row under its top border.

    The title starts two columns in from the left border. When an edge
    crosses the row where the title would be, the title goes on the first
    stretch of the row, between borders and lines, that holds it whole, at
    a blank column from each line if it can, or else on the widest stretch,
    clipped. Every line stays visible on the title row.
    """
    ellipsis = "." if cs.horizontal == "-" else "…"
    rows = {sb.title_row for sb in layout.subgraph_bounds}
    crossed: dict[int, set[int]] = {}
    for re in routed:
        for (x0, y0), (x1, y1) in zip(re.draw_path, re.draw_path[1:]):
            if x0 == x1:
                for row in rows:
                    if min(y0, y1) <= row <= max(y0, y1):
                        crossed.setdefault(row, set()).add(x0)
            elif y0 in rows:
                crossed.setdefault(y0, set()).update(range(min(x0, x1), max(x0, x1) + 1))

    titles: list[_Title] = []
    for sb in layout.subgraph_bounds:
        if sb.width <= 0 or sb.height <= 0 or not sb.subgraph.label:
            continue
        x, row = max(0, sb.x), sb.title_row
        right = x + sb.width - 1
        label = sb.subgraph.label
        parts = {at for upright, at in sb.dividers if upright}
        cuts = sorted(c for c in crossed.get(row, set()) | parts if x < c < right)
        if not cuts:
            titles.append((row, x + 2, truncate_to_width(label, max(sb.width - 4, 1), ellipsis)))
            continue
        stops = list(zip([x, *cuts], [*cuts, right]))
        need = display_width(label)
        spaced, touching = _stretches(stops, x, right, 1), _stretches(stops, x, right, 0)
        whole = next((s for s in [*spaced, *touching] if s[1] >= need), None)
        if whole is not None:
            titles.append((row, whole[0], label))
            continue
        col, width = max(spaced, key=lambda s: s[1])
        if width >= 3:
            titles.append((row, col, truncate_to_width(label, width, ellipsis)))
    return titles


def _stretches(stops: list[tuple[int, int]], left: int, right: int, gap: int) -> list[tuple[int, int]]:
    """The first column and width of the text each stretch of a title row
    holds: one blank column inside a border, *gap* blank columns beside a line."""
    spans = []
    for a, b in stops:
        first = a + 2 if a == left else a + 1 + gap
        last = b - 2 if b == right else b - 1 - gap
        spans.append((first, last - first + 1))
    return spans


def _protect_subgraphs(canvas: Canvas, layout: GridLayout, titles: list[_Title]) -> None:
    """Protect each subgraph's border and title, so edges only join them
    and edge labels keep off them."""
    for sb in layout.subgraph_bounds:
        if sb.width <= 0 or sb.height <= 0:
            continue
        x, y = max(0, sb.x), max(0, sb.y)
        right, bottom = x + sb.width - 1, y + sb.height - 1
        for c in range(x, right + 1):
            canvas.protect(y, c)
            canvas.protect(bottom, c)
        for r in range(y + 1, bottom):
            canvas.protect(r, x)
            canvas.protect(r, right)
        for upright, at in sb.dividers:
            for r, c in ((r, at) for r in range(y, bottom + 1)) if upright else ((at, c) for c in range(x, right + 1)):
                canvas.protect(r, c)
    for row, col, title in titles:
        for c in range(col, col + display_width(title)):
            canvas.protect(row, c)


def _draw_nodes(canvas: Canvas, graph: Graph, layout: GridLayout, cs: CharSet) -> None:
    """Draw all node boxes."""
    for nid in graph.node_order:
        if nid not in layout.placements:
            continue
        node = graph.nodes[nid]
        p = layout.placements[nid]

        # Resolve style key: inline style > :::className > classDef default > "node"
        if nid in graph.node_styles:
            style = f"nodestyle:{nid}"
        elif node.style_class and node.style_class in graph.class_defs:
            style = f"class:{node.style_class}"
        elif "default" in graph.class_defs:
            style = "class:default"
        else:
            style = "node"

        renderer = SHAPE_RENDERERS.get(node.shape, SHAPE_RENDERERS[NodeShape.RECTANGLE])
        renderer(canvas, p.draw_x, p.draw_y, p.draw_width, p.draw_height, node.label, cs, style=style)
        if node.label_segments:
            _style_markdown_label(canvas, node, p)

        # Protect node cells so edge lines don't overwrite borders
        for r in range(p.draw_y, p.draw_y + p.draw_height):
            for c in range(p.draw_x, p.draw_x + p.draw_width):
                canvas.protect(r, c)


def _style_markdown_label(canvas: Canvas, node: Node, p: NodePlacement) -> None:
    """Draw a Markdown label again over the plain one, with its bold and
    italic runs styled.

    The label may be broken into lines and wrapped, so each drawn line
    takes the style of the label characters it shows, in order. The lines
    go where the shape drew the plain label.
    """
    chars: list[tuple[str, str]] = []
    for seg in node.label_segments:
        style = "bold_label" if seg.bold else "italic_label" if seg.italic else "label"
        chars += [(ch, style) for ch in seg.text.replace("\\n", "")]
    lines = node.label.split("\\n")
    y, height = p.draw_y, p.draw_height
    if node.shape == NodeShape.CYLINDER:
        y, height = y + 1, height - 1  # the lid's rim, as the shape draws it
    top = y + (height - len(lines)) // 2
    pos = 0
    for i, line in enumerate(lines):
        runs: list[tuple[str, str]] = []
        for ch in line:
            k = next((k for k in range(pos, len(chars)) if chars[k][0] == ch), None)
            style = "label"
            if k is not None:
                style, pos = chars[k][1], k + 1
            if runs and runs[-1][1] == style:
                runs[-1] = (runs[-1][0] + ch, style)
            else:
                runs.append((ch, style))
        canvas.put_styled_text(top + i, p.draw_x + (p.draw_width - display_width(line)) // 2, runs)


def _draw_edges(
    canvas: Canvas, graph: Graph, layout: GridLayout, routed: list[RoutedEdge], cs: CharSet,
    rounded_edges: bool = True,
    inline_edge_labels: bool = True,
    room: list[tuple[int, int]] | None = None,
) -> None:
    """Draw all edge lines, corners, arrows, and labels.

    Labels are drawn in a second pass so they aren't overwritten by
    later edges' line segments. Into *room* goes, for each label with no
    place by its own line, where to insert how many columns to make one.
    """
    # Pass 1a: lines and corners
    for re in routed:
        if len(re.draw_path) < 2:
            continue

        edge = re.edge

        # Resolve per-edge style key
        if re.index in graph.link_styles:
            edge_style_key = f"linkstyle:{re.index}"
        elif -1 in graph.link_styles:
            edge_style_key = f"linkstyle:{re.index}"
        else:
            edge_style_key = "edge"

        # Select line characters based on edge style
        h_char, v_char = _edge_line_chars(edge.style, cs)
        n_segs = len(re.draw_path) - 1

        # Draw line segments, clipping endpoints at node borders and turn
        # points so that corners/junctions own their cells and get correct
        # direction bits when the directional canvas merges overlapping edges.
        for i in range(n_segs):
            x1, y1 = re.draw_path[i]
            x2, y2 = re.draw_path[i + 1]

            dx = 0 if x2 == x1 else (1 if x2 > x1 else -1)
            dy = 0 if y2 == y1 else (1 if y2 > y1 else -1)

            # Clip start: 1 cell away from node border or turn point
            x1, y1 = x1 + dx, y1 + dy
            # Extra clip for start arrow on first segment
            if i == 0 and edge.has_arrow_start:
                x1, y1 = x1 + dx, y1 + dy

            # Clip end: 1 cell away from target border or turn point
            x2, y2 = x2 - dx, y2 - dy

            # Use original direction (dx/dy) for classification, not clipped
            # coordinates, since clipping can reduce a segment to a single
            # point where both y1==y2 and x1==x2 are true.
            if dy == 0:
                # Horizontal: skip if clipping reversed the segment
                if (dx > 0 and x1 > x2) or (dx < 0 and x1 < x2):
                    continue
                canvas.draw_horizontal(y1, x1, x2, h_char, style=edge_style_key)
            elif dx == 0:
                # Vertical: skip if clipping reversed the segment
                if (dy > 0 and y1 > y2) or (dy < 0 and y1 < y2):
                    continue
                canvas.draw_vertical(x1, y1, y2, v_char, style=edge_style_key)
            else:
                # Diagonal (shouldn't happen with A*, but handle gracefully)
                _draw_diagonal(canvas, x1, y1, x2, y2, h_char)

        # Draw corners at path turns
        for i in range(1, len(re.draw_path) - 1):
            x_prev, y_prev = re.draw_path[i - 1]
            x_curr, y_curr = re.draw_path[i]
            x_next, y_next = re.draw_path[i + 1]

            corner = _get_corner_char(x_prev, y_prev, x_curr, y_curr, x_next, y_next, cs, rounded=rounded_edges)
            if corner:
                canvas.put(y_curr, x_curr, corner, style=edge_style_key)

    # Pass 1b: arrows and T-junctions (drawn after all lines so they
    # aren't overwritten by later edges' line segments)
    for re in routed:
        if len(re.draw_path) < 2:
            continue

        edge = re.edge

        if re.index in graph.link_styles:
            edge_style_key = f"linkstyle:{re.index}"
        elif -1 in graph.link_styles:
            edge_style_key = f"linkstyle:{re.index}"
        else:
            edge_style_key = "edge"

        arrow_style_key = edge_style_key if edge_style_key != "edge" else "arrow"

        # Draw arrow heads
        if edge.has_arrow_end and len(re.draw_path) >= 2:
            _draw_arrow_head(canvas, re.draw_path[-2], re.draw_path[-1], cs, style=arrow_style_key, arrow_type=edge.arrow_type_end)
        if edge.has_arrow_start and len(re.draw_path) >= 2:
            _draw_arrow_head(canvas, re.draw_path[1], re.draw_path[0], cs, style=arrow_style_key, arrow_type=edge.arrow_type_start)

        # Draw T-junctions where edges leave node borders
        if len(re.draw_path) >= 2:
            if not edge.has_arrow_start:
                _draw_box_start(canvas, re.draw_path[0], re.draw_path[1], re, layout, cs)
            if not edge.has_arrow_end:
                _draw_box_start(canvas, re.draw_path[-1], re.draw_path[-2], re, layout, cs)

    # Pass 2: edge labels (on top of all edge lines)
    placed_labels: list[tuple[int, int, int]] = []  # (row, col_start, col_end)
    # Cells more than one edge draws on: no label may take them.
    shared: set[tuple[int, int]] = set()
    seen: set[tuple[int, int]] = set()
    for re in routed:
        cells = _path_cells(re.draw_path)
        shared |= cells & seen
        seen |= cells
    boxes = [(p.draw_x, p.draw_x + p.draw_width - 1) for p in layout.placements.values()]
    for re in routed:
        if re.label and len(re.draw_path) >= 2:
            _draw_edge_label(
                canvas, re, placed_labels, inline=inline_edge_labels, shared=shared, room=room, boxes=boxes,
            )


def _edge_line_chars(style: EdgeStyle, cs: CharSet) -> tuple[str, str]:
    """Get horizontal and vertical line characters for an edge style."""
    if style == EdgeStyle.DOTTED:
        return cs.line_dotted_h, cs.line_dotted_v
    elif style == EdgeStyle.THICK:
        return cs.line_thick_h, cs.line_thick_v
    elif style == EdgeStyle.INVISIBLE:
        return " ", " "
    return cs.line_horizontal, cs.line_vertical


def _draw_diagonal(
    canvas: Canvas, x1: int, y1: int, x2: int, y2: int, ch: str,
) -> None:
    """Draw a rough diagonal line (fallback)."""
    steps = max(abs(x2 - x1), abs(y2 - y1))
    if steps == 0:
        return
    for step in range(steps + 1):
        x = x1 + (x2 - x1) * step // steps
        y = y1 + (y2 - y1) * step // steps
        canvas.put(y, x, ch)


def _get_corner_char(
    x_prev: int, y_prev: int,
    x_curr: int, y_curr: int,
    x_next: int, y_next: int,
    cs: CharSet,
    rounded: bool = True,
) -> str | None:
    """Determine the corner character at a path turn."""
    # Direction coming in
    dx_in = x_curr - x_prev
    dy_in = y_curr - y_prev

    # Direction going out
    dx_out = x_next - x_curr
    dy_out = y_next - y_curr

    # Normalize to -1/0/1
    dx_in = 0 if dx_in == 0 else (1 if dx_in > 0 else -1)
    dy_in = 0 if dy_in == 0 else (1 if dy_in > 0 else -1)
    dx_out = 0 if dx_out == 0 else (1 if dx_out > 0 else -1)
    dy_out = 0 if dy_out == 0 else (1 if dy_out > 0 else -1)

    if rounded:
        corner_map = {
            (1, 0, 0, 1): cs.round_top_right,       # right then down → ╮
            (1, 0, 0, -1): cs.round_bottom_right,    # right then up → ╯
            (-1, 0, 0, 1): cs.round_top_left,        # left then down → ╭
            (-1, 0, 0, -1): cs.round_bottom_left,    # left then up → ╰
            (0, 1, 1, 0): cs.round_bottom_left,      # down then right → ╰
            (0, 1, -1, 0): cs.round_bottom_right,    # down then left → ╯
            (0, -1, 1, 0): cs.round_top_left,        # up then right → ╭
            (0, -1, -1, 0): cs.round_top_right,      # up then left → ╮
        }
    else:
        corner_map = {
            (1, 0, 0, 1): cs.corner_top_right,      # right then down → ┐
            (1, 0, 0, -1): cs.corner_bottom_right,   # right then up → ┘
            (-1, 0, 0, 1): cs.corner_top_left,       # left then down → ┌
            (-1, 0, 0, -1): cs.corner_bottom_left,   # left then up → └
            (0, 1, 1, 0): cs.corner_bottom_left,     # down then right → └
            (0, 1, -1, 0): cs.corner_bottom_right,   # down then left → ┘
            (0, -1, 1, 0): cs.corner_top_left,       # up then right → ┌
            (0, -1, -1, 0): cs.corner_top_right,     # up then left → ┐
        }

    return corner_map.get((dx_in, dy_in, dx_out, dy_out))


def _draw_arrow_head(
    canvas: Canvas,
    from_point: tuple[int, int],
    to_point: tuple[int, int],
    cs: CharSet,
    style: str = "",
    arrow_type: ArrowType = ArrowType.ARROW,
) -> None:
    """Draw an arrow head one cell before to_point (in the gap, not on the border).

    This prevents the arrow from overwriting shape markers (◆, ◯) on node borders.
    """
    fx, fy = from_point
    tx, ty = to_point

    dx = tx - fx
    dy = ty - fy

    # Normalize direction to -1/0/1
    ndx = 0 if dx == 0 else (1 if dx > 0 else -1)
    ndy = 0 if dy == 0 else (1 if dy > 0 else -1)

    # Place arrow one cell back from the border
    ax = tx - ndx
    ay = ty - ndy

    if arrow_type == ArrowType.CIRCLE:
        canvas.put(ay, ax, cs.circle_endpoint, style=style)
    elif arrow_type == ArrowType.CROSS:
        canvas.put(ay, ax, cs.cross_endpoint, style=style)
    elif ndx > 0:
        canvas.put(ay, ax, cs.arrow_right, style=style)
    elif ndx < 0:
        canvas.put(ay, ax, cs.arrow_left, style=style)
    elif ndy > 0:
        canvas.put(ay, ax, cs.arrow_down, style=style)
    elif ndy < 0:
        canvas.put(ay, ax, cs.arrow_up, style=style)


def _draw_box_start(
    canvas: Canvas,
    edge_point: tuple[int, int],
    next_point: tuple[int, int],
    re: RoutedEdge,
    layout: GridLayout,
    cs: CharSet,
) -> None:
    """Draw a T-junction where an edge leaves a node border."""
    ex, ey = edge_point
    nx, ny = next_point

    dx = nx - ex
    dy = ny - ey

    if dx > 0:
        tee = cs.tee_right if cs.horizontal == "─" else "+"
    elif dx < 0:
        tee = cs.tee_left if cs.horizontal == "─" else "+"
    elif dy > 0:
        tee = cs.tee_down if cs.horizontal == "─" else "+"
    elif dy < 0:
        tee = cs.tee_up if cs.horizontal == "─" else "+"
    else:
        return

    canvas.put(ey, ex, tee)


_LABEL_GAP = 3


@dataclass(frozen=True)
class _LabelRules:
    """Where an edge label may go.

    may_cover: the (x, y) cells a single line may write over besides blank
    ones: cells of its own edge's line that no other edge draws on.
    share_rows: a label may sit on a row that already holds another label,
    if at least _LABEL_GAP columns apart so the two never read as one.
    """

    may_cover: frozenset[tuple[int, int]] | set[tuple[int, int]] = frozenset()
    share_rows: bool = False


def _label_overlaps(
    row: int, col_start: int, col_end: int,
    placed: list[tuple[int, int, int]],
    share_rows: bool = False,
) -> bool:
    """Check if a label placement conflicts with any already-placed label."""
    for pr, ps, pe in placed:
        if pr != row:
            continue
        if not share_rows or (col_start < pe + _LABEL_GAP and col_end + _LABEL_GAP > ps):
            return True
    return False


def _place_label(
    canvas: Canvas,
    row: int, col: int, lines: list[str],
    placed: list[tuple[int, int, int]],
    may_cover: frozenset[tuple[int, int]] | set[tuple[int, int]] = frozenset(),
) -> bool:
    """Place a label block with its top-left at (row, col) when every
    character of every line can be written.

    A single line may write over the cells *may_cover* allows; a block of
    lines (from <br>) only on blank cells."""
    col_end = col + _block_width(lines)
    if col < 0 or row < 0:
        return False
    for target_row in range(row, row + len(lines)):
        for target_col in range(col, col_end):
            if canvas.is_protected(target_row, target_col):
                return False
            if canvas.get(target_row, target_col) == " ":
                continue
            if len(lines) > 1 or (target_col, target_row) not in may_cover:
                return False
    # Ensure canvas is large enough for the label
    needed_w = col_end + 1
    needed_h = row + len(lines)
    if needed_w > canvas.width or needed_h > canvas.height:
        canvas.resize(max(canvas.width, needed_w), max(canvas.height, needed_h))
    for i, line in enumerate(lines):
        canvas.put_text(row + i, col, line, style="edge_label", overwrite_spaces=True)
        placed.append((row + i, col, col_end))
    return True


def _try_place_label(
    canvas: Canvas,
    row: int, col: int, lines: list[str],
    placed: list[tuple[int, int, int]],
    rules: _LabelRules,
) -> bool:
    """Try to place a non-overlapping label block at (row, col)."""
    col_end = col + _block_width(lines)
    if any(
        _label_overlaps(r, col, col_end, placed, rules.share_rows)
        for r in range(row, row + len(lines))
    ):
        return False
    return _place_label(canvas, row, col, lines, placed, rules.may_cover)


def _block_width(lines: list[str]) -> int:
    return max(display_width(line) for line in lines)


def _path_cells(path: list[tuple[int, int]]) -> set[tuple[int, int]]:
    cells: set[tuple[int, int]] = set()
    for (x1, y1), (x2, y2) in zip(path, path[1:]):
        for x in range(min(x1, x2), max(x1, x2) + 1):
            for y in range(min(y1, y2), max(y1, y2) + 1):
                cells.add((x, y))
    return cells


def _find_last_turn(path: list[tuple[int, int]]) -> int:
    """Find the index of the last turn in a path. Returns -1 if no turns."""
    for i in range(len(path) - 2, 0, -1):
        x_prev, y_prev = path[i - 1]
        x_curr, y_curr = path[i]
        x_next, y_next = path[i + 1]
        # Direction changes at this point
        dx_in = x_curr - x_prev
        dy_in = y_curr - y_prev
        dx_out = x_next - x_curr
        dy_out = y_next - y_curr
        if (dx_in, dy_in) != (0, 0) and (dx_out, dy_out) != (0, 0):
            # Normalize
            dx_in = 0 if dx_in == 0 else (1 if dx_in > 0 else -1)
            dy_in = 0 if dy_in == 0 else (1 if dy_in > 0 else -1)
            dx_out = 0 if dx_out == 0 else (1 if dx_out > 0 else -1)
            dy_out = 0 if dy_out == 0 else (1 if dy_out > 0 else -1)
            if (dx_in, dy_in) != (dx_out, dy_out):
                return i
    return -1


def _try_place_on_segment(
    canvas: Canvas, x1: int, y1: int, x2: int, y2: int,
    lines: list[str], placed_labels: list[tuple[int, int, int]],
    prev_point: tuple[int, int] | None = None,
    prefer_left: bool = False,
    bias_target: bool = False,
    rules: _LabelRules = _LabelRules(),
) -> bool:
    """Try to place a label on a specific segment. Returns True if placed.

    prev_point: the path point before (x1, y1), used to determine which side
    of a vertical segment to prefer after a horizontal turn.
    prefer_left: explicitly prefer the left side for vertical segments.
    bias_target: place closer to the target end (2/3) instead of midpoint.
    """
    label_len = _block_width(lines)
    label_rows = len(lines)

    if x1 == x2 and abs(y2 - y1) >= 2:
        # Vertical segment — place beside the line.
        # If preceded by a horizontal turn, prefer the inner side
        # (left if turn came from the right, right if from the left).
        lo, hi = min(y1, y2), max(y1, y2)
        if bias_target:
            # Place 2/3 toward the target end (y2)
            if y2 > y1:
                mid_y = y1 + (y2 - y1) * 2 // 3
            else:
                mid_y = y1 + (y2 - y1) * 2 // 3
        else:
            mid_y = (lo + hi) // 2

        if not prefer_left and prev_point is not None:
            px, py = prev_point
            if py == y1 and px != x1:
                # Horizontal predecessor — turn came from left (px < x1) or right (px > x1)
                # Place label on the side the turn came from (inner side of the branch)
                prefer_left = px > x1  # came from right → prefer left

        # A block is centred on mid_y without starting on the segment's end
        # row; a single line sits on mid_y.
        top = max(lo + 1, mid_y - label_rows // 2)
        if prefer_left:
            sides = [
                (top, x1 - label_len),       # left
                (top, x1 + 1),                # right
            ]
        else:
            sides = [
                (top, x1 + 1),                # right
                (top, x1 - label_len),        # left
            ]

        for row, col in sides:
            if _try_place_label(canvas, row, col, lines, placed_labels, rules):
                return True
        for offset in range(1, 4):
            for row, col in sides:
                if _try_place_label(canvas, row - offset, col, lines, placed_labels, rules):
                    return True
                if _try_place_label(canvas, row + offset, col, lines, placed_labels, rules):
                    return True
        return False

    if y1 == y2:
        # Horizontal segment: place the label above or below it.
        seg_len = abs(x2 - x1)
        if seg_len >= label_len + 2:
            mid = (min(x1, x2) + max(x1, x2)) // 2
            start = mid - label_len // 2
            if _try_place_label(canvas, y1 - label_rows, start, lines, placed_labels, rules):
                return True
            if _try_place_label(canvas, y1 + 1, start, lines, placed_labels, rules):
                return True
            return False

    return False


def _place_past_turn(
    canvas: Canvas, path: list[tuple[int, int]], order: list[int],
    lines: list[str], placed_labels: list[tuple[int, int, int]],
) -> bool:
    """Place a label too long for any run of its edge over or under a
    horizontal run, from the run's end on past its turn, on blank cells."""
    width = _block_width(lines)
    rules = _LabelRules(share_rows=True)
    for i in order:
        (x1, y1), (x2, y2) = path[i], path[i + 1]
        if y1 != y2 or x1 == x2:
            continue
        col = x2 + 1 if x2 < x1 else x2 - width
        for row in (y1 - len(lines), y1 + 1):
            if _try_place_label(canvas, row, col, lines, placed_labels, rules):
                return True
    return False


def _place_across_own_line(
    canvas: Canvas, path: list[tuple[int, int]], order: list[int],
    lines: list[str], placed_labels: list[tuple[int, int, int]],
    may_cover: set[tuple[int, int]],
) -> bool:
    """Place a label with no room beside its edge across one of the edge's
    own runs, as Mermaid does, so it breaks its own line and no other.
    ``may_cover`` leaves out the arrowheads, which must stay visible."""
    width = _block_width(lines)
    rules = _LabelRules(may_cover=may_cover, share_rows=True)
    for i in order:
        (x1, y1), (x2, y2) = path[i], path[i + 1]
        if x1 == x2:
            lo, hi = min(y1, y2) + 1, max(y1, y2) - 1
            mid = (lo + hi) // 2
            spots = [(row, x1 - width // 2) for row in sorted(range(lo, hi + 1), key=lambda r: abs(r - mid))]
        else:
            lo, hi = min(x1, x2) + 1, max(x1, x2) - width
            mid = (lo + hi) // 2
            spots = [(y1, col) for col in sorted(range(lo, hi + 1), key=lambda c: abs(c - mid))]
        for row, col in spots:
            if _try_place_label(canvas, row, col, lines, placed_labels, rules):
                return True
    return False


def _place_in_own_line(
    canvas: Canvas, re: RoutedEdge, order: list[int], lines: list[str],
    placed_labels: list[tuple[int, int, int]], shared: set[tuple[int, int]],
) -> bool:
    """Write the label into a gap of its own line, so the line breaks for
    it and runs on at both ends: ``──yes──►`` across, the label centred on
    the line down. It keeps off the line's corners and arrowheads and off
    cells other edges also use, keeps a line cell on each side, and down
    a line a blank cell either side. A label of several lines goes only
    into an up-and-down line.
    """
    path = re.draw_path
    width = _block_width(lines)
    keep = shared | _arrow_cells(re) | set(path)
    rules = _LabelRules(may_cover=_path_cells(path) - keep, share_rows=True)
    block = [
        " " * ((width - display_width(line)) // 2) + line
        + " " * (width - display_width(line) - (width - display_width(line)) // 2)
        for line in lines
    ]
    for i in order:
        (x1, y1), (x2, y2) = path[i], path[i + 1]
        if x1 == x2:
            lo, hi = min(y1, y2), max(y1, y2)
            # A line cell must show on each side; an arrowhead counts.
            first, last = lo + 2, hi - 1 - len(lines)
            mid = (lo + hi - len(lines) + 1) // 2
            spots = [(row, x1 - width // 2) for row in sorted(range(first, last + 1), key=lambda r: abs(r - mid))]
        elif len(lines) == 1:
            lo, hi = min(x1, x2), max(x1, x2)
            first, last = lo + 2, hi - 1 - width
            mid = (lo + hi - width + 1) // 2
            spots = [(y1, col) for col in sorted(range(first, last + 1), key=lambda c: abs(c - mid))]
        else:
            continue
        for row, col in spots:
            if x1 == x2:
                step = (0, 1 if y2 > y1 else -1)
                start, end = (x1, row), (x1, row + len(lines) - 1)
                # Blank on both sides, so it reads as no neighbour's text.
                clear = all(
                    canvas.get(r, c) == " "
                    for r in range(row, row + len(lines)) for c in (col - 1, col + width)
                )
            else:
                step = (1 if x2 > x1 else -1, 0)
                start, end = (col, row), (col + width - 1, row)
                clear = True
            if step[0] + step[1] < 0:
                start, end = end, start
            ahead = (end[0] + step[0], end[1] + step[1])
            behind = (start[0] - step[0], start[1] - step[1])
            beyond = (behind[0] - step[0], behind[1] - step[1])
            # Toward the target its own line or arrowhead follows. Toward
            # the source a line it shares will do, as below a junction,
            # but not one that only crosses it there.
            ends_clear = ahead not in shared and (behind not in shared or beyond in shared)
            if clear and ends_clear and _try_place_label(canvas, row, col, block, placed_labels, rules):
                return True
    return False


def _draw_edge_label(
    canvas: Canvas, re: RoutedEdge,
    placed_labels: list[tuple[int, int, int]],
    *,
    inline: bool = False,
    shared: set[tuple[int, int]] = frozenset(),
    room: list[tuple[int, int]] | None = None,
    boxes: list[tuple[int, int]] = (),
) -> None:
    """Draw an edge label on the best segment of the path.

    Prefers segments after the last turn (the unique part of the edge path)
    so labels appear on the branch, not on a shared trunk.
    Uses collision detection to avoid overlapping previously placed labels.
    *inline* puts the label in a gap of its own line first; *shared* are
    the cells other edges also draw on, which it must leave alone. A label
    with no place by its line adds to *room* the columns that would make
    one, clear of *boxes* (each a box's first and last column).
    """
    if not re.label:
        return
    lines = re.label.split("\n")
    path = re.draw_path

    # Build segment list ordered by preference: post-turn segments first,
    # then remaining segments in reverse order (end segments are more unique)
    n_segs = len(path) - 1
    if n_segs <= 0:
        return

    last_turn = _find_last_turn(path)
    preferred: list[int] = []
    remaining: list[int] = []

    if re.edge.is_self_reference:
        # A loop's label goes in its run out, clear of its arrowhead.
        remaining = list(range(n_segs))
    elif last_turn >= 0:
        # Segments after the last turn (unique to this edge)
        for i in range(last_turn, n_segs):
            preferred.append(i)
        # Then remaining segments in reverse
        for i in range(last_turn - 1, -1, -1):
            remaining.append(i)
    else:
        # No turns — straight path, use all segments
        for i in range(n_segs):
            remaining.append(i)

    # For straight paths (no turns), prefer left side and bias toward target
    # so the label doesn't land on the same row as sibling edges' turns
    is_straight = last_turn < 0

    if inline and _place_in_own_line(canvas, re, preferred + remaining, lines, placed_labels, shared):
        return

    # Beside its own line on blank cells, or over cells only its own line
    # takes, short of its arrowheads; then past a turn, then across its own
    # line. A label never covers another edge, so the last resort is the
    # nearest blank room.
    own = _path_cells(path) - shared - _arrow_cells(re)
    for rules in (_LabelRules(may_cover=own), _LabelRules(may_cover=own, share_rows=True)):
        for i in preferred + remaining:
            x1, y1 = path[i]
            x2, y2 = path[i + 1]
            prev = path[i - 1] if i > 0 else None
            if _try_place_on_segment(
                canvas, x1, y1, x2, y2, lines, placed_labels,
                prev_point=prev,
                prefer_left=is_straight,
                bias_target=is_straight,
                rules=rules,
            ):
                return
    if _place_past_turn(canvas, path, preferred + remaining, lines, placed_labels) or _place_across_own_line(
        canvas, path, preferred + remaining, lines, placed_labels, own,
    ):
        return
    for block in _wrappings(lines):
        if _place_against_own_line(canvas, path, preferred + remaining, block, placed_labels):
            return
    if room is not None:
        cut = _room_beside_line(canvas, path, preferred + remaining, lines, boxes)
        if cut is not None:
            room.append(cut)
    _place_on_blank_cells(canvas, path, lines, placed_labels)


def _room_beside_line(
    canvas: Canvas, path: list[tuple[int, int]], order: list[int], lines: list[str],
    boxes: list[tuple[int, int]],
) -> tuple[int, int] | None:
    """Where to insert how many blank columns, fewest first, so that the
    label, broken at words if need be, fits against one of its edge's runs
    as ``_place_against_own_line`` puts it: (column, count).

    The columns go in between the run and what stops the label on that
    side, at a column no box straddles.
    """
    best: tuple[int, int] | None = None

    def blank(rows: range, col: int) -> bool:
        return all(canvas.get(r, col) == " " for r in rows)

    def consider(need: int, have: int, lo: int, hi: int) -> None:
        # The columns go in at the first of lo..hi that no box straddles.
        nonlocal best
        k = need - have
        if k <= 0 or (best is not None and k >= best[1]):
            return
        x = next((x for x in range(lo, hi + 1) if not any(b0 < x <= b1 for b0, b1 in boxes)), None)
        if x is not None:
            best = (x, k)

    for block in _wrappings(lines):
        width, height = _block_width(block), len(block)
        for i in order:
            (x1, y1), (x2, y2) = path[i], path[i + 1]
            if y1 == y2:
                lo, hi = min(x1, x2) + 1, max(x1, x2) - 1
                for rows in (range(y1 - height, y1), range(y1 + 1, y1 + 1 + height)):
                    if rows.start < 0:
                        continue
                    col = lo
                    while col <= hi:
                        if not blank(rows, col):
                            col += 1
                            continue
                        start, end = col, col
                        while start > 0 and blank(rows, start - 1):
                            start -= 1
                        while end + 1 < canvas.width and blank(rows, end + 1):
                            end += 1
                        # A blank cell on each side; past the left edge counts as one.
                        consider(width + (start > 0) + 1, end - start + 1, start, end + 1)
                        col = end + 2
            else:
                lo, hi = min(y1, y2) + 1, max(y1, y2) - 1
                for top in range(max(lo - height + 1, 0), hi + 1):
                    rows = range(top, top + height)
                    left = x1 - 1
                    while left >= 0 and blank(rows, left):
                        left -= 1
                    consider(width + (left >= 0), x1 - 1 - left, left + 1, x1)
                    right = x1 + 1
                    while right < canvas.width and blank(rows, right):
                        right += 1
                    if right < canvas.width:
                        consider(width + 1, right - x1 - 1, x1 + 1, right)
    return best


def _wrappings(lines: list[str]) -> list[list[str]]:
    """The label as it is, then broken at word breaks into two and three
    rows, each as narrow as its words allow."""
    blocks = [lines]
    if len(lines) != 1:
        return blocks
    words = lines[0].split()
    for rows in (2, 3):
        if len(words) < rows:
            break
        cuts = itertools.combinations(range(1, len(words)), rows - 1)
        best = min(
            ([" ".join(words[a:b]) for a, b in zip((0, *cut), (*cut, len(words)))] for cut in cuts),
            key=_block_width,
        )
        blocks.append(best)
    return blocks


def _place_against_own_line(
    canvas: Canvas, path: list[tuple[int, int]], order: list[int],
    lines: list[str], placed_labels: list[tuple[int, int, int]],
) -> bool:
    """Place a label on blank cells that touch one of its edge's runs:
    above or below a run across, centred, or left or right of a run down,
    each row against the line; nearest the run's middle first. Each row
    ends on a blank cell or its own line, so it does not read as part of a
    box or another line."""
    width, height = _block_width(lines), len(lines)
    rules = _LabelRules(share_rows=True)
    own = _path_cells(path)

    def padded(line: str, left: int) -> str:
        return " " * left + line + " " * (width - display_width(line) - left)

    centred = [padded(line, (width - display_width(line)) // 2) for line in lines]
    flush_right = [padded(line, width - display_width(line)) for line in lines]

    def apart(row: int, col: int) -> bool:
        return all(
            canvas.get(r, c) == " " or (c, r) in own
            for r in range(row, row + height) for c in (col - 1, col + width)
        )

    for i in order:
        (x1, y1), (x2, y2) = path[i], path[i + 1]
        if y1 == y2:
            lo, hi = min(x1, x2) + 1, max(x1, x2) - 1
            mid = (lo + hi - width + 1) // 2
            cols = sorted(range(lo - width + 1, hi + 1), key=lambda c: abs(c - mid))
            spots = [(row, col, centred) for col in cols for row in (y1 - height, y1 + 1)]
        else:
            lo, hi = min(y1, y2) + 1, max(y1, y2) - 1
            mid = (lo + hi - height + 1) // 2
            rows = sorted(range(lo - height + 1, hi + 1), key=lambda r: abs(r - mid))
            spots = [spot for row in rows for spot in ((row, x1 + 1, lines), (row, x1 - width, flush_right))]
        for row, col, block in spots:
            if apart(row, col) and _try_place_label(canvas, row, col, block, placed_labels, rules):
                return True
    return False


def _place_on_blank_cells(
    canvas: Canvas, path: list[tuple[int, int]], lines: list[str],
    placed_labels: list[tuple[int, int, int]],
) -> None:
    """Place a label on the blank cells nearest the middle of its edge's
    middle segment, or past the right edge of the drawing on that row."""
    (x1, y1), (x2, y2) = path[len(path) // 2 - 1], path[len(path) // 2]
    mx, my = (x1 + x2) // 2, (y1 + y2) // 2
    width = _block_width(lines)
    rules = _LabelRules(share_rows=True)
    for reach in range(1, 9):
        for dy in sorted(range(-reach, reach + 1), key=abs):
            for col in (mx + 1, mx - width // 2, mx - width, mx + reach, mx - width - reach):
                if _try_place_label(canvas, my + dy - len(lines) // 2, col, lines, placed_labels, rules):
                    return
    _try_place_label(canvas, max(0, my - len(lines) // 2), canvas.width + 1, lines, placed_labels, rules)


def _arrow_cells(re: RoutedEdge) -> set[tuple[int, int]]:
    """The cells an edge's arrowheads are drawn in, next to its ends."""
    def beside(end: tuple[int, int], toward: tuple[int, int]) -> tuple[int, int]:
        (x, y), (tx, ty) = end, toward
        return x + (tx > x) - (tx < x), y + (ty > y) - (ty < y)

    path = re.draw_path
    cells = set()
    if re.edge.has_arrow_end:
        cells.add(beside(path[-1], path[-2]))
    if re.edge.has_arrow_start:
        cells.add(beside(path[0], path[1]))
    return cells


@dataclass
class _NoteBox:
    note: GraphNote
    x: int
    y: int
    width: int
    height: int


def _place_notes(graph: Graph, layout: GridLayout, routed: list[RoutedEdge]) -> list[_NoteBox]:
    """Place each note beside its box, in the room the layout kept for it.

    A note never covers a box, another note or a subgraph border. It moves
    up or down to keep off edges where it can, and when the room beside its
    box is taken it goes past everything on its rows.
    """
    if not graph.notes:
        return []
    boxes = [(p.draw_x, p.draw_y, p.draw_width, p.draw_height) for p in layout.placements.values()]
    edge_cells = {cell for re in routed for cell in _path_cells(re.draw_path)}
    placed: list[_NoteBox] = []

    def clear(x: int, y: int, w: int, h: int, avoid_edges: bool) -> bool:
        if x < 0 or y < 0:
            return False
        if any(_overlaps(x, y, w, h, *box) for box in boxes):
            return False
        if any(_overlaps(x - 1, y, w + 2, h, b.x, b.y, b.width, b.height) for b in placed):
            return False
        for sb in layout.subgraph_bounds:
            inside = sb.x < x and x + w < sb.x + sb.width - 1 and sb.y < y and y + h < sb.y + sb.height - 1
            if not inside and _overlaps(x, y, w, h, sb.x, sb.y, sb.width, sb.height):
                return False
        return not avoid_edges or not any(
            (c, r) in edge_cells for r in range(y, y + h) for c in range(x, x + w)
        )

    for note in graph.notes:
        p = layout.placements.get(note.target)
        if p is None:
            continue
        w, h = note_size(note)
        right = note_on_right(graph, note)
        x = p.draw_x + p.draw_width + NOTE_GAP if right else p.draw_x - w - NOTE_GAP
        y = p.draw_y + (p.draw_height - h) // 2
        # Shifts that keep the note level with part of its box
        shifts = [0] + [s for d in range(1, (p.draw_height + h + 1) // 2) for s in (-d, d)]
        spot = next(((x, y + s) for s in shifts if clear(x, y + s, w, h, True)), None)
        if spot is None:
            # Past the lines beside it on its rows, before covering one.
            step = 1 if right else -1
            far = x + step * (layout.canvas_width + w)
            spot = next(((c, y) for c in range(x, far, step) if clear(c, y, w, h, True)), None)
        if spot is None:
            spot = next(((x, y + s) for s in shifts if clear(x, y + s, w, h, False)), None)
        if spot is None:
            # Past every box, note and subgraph on the note's rows
            rects = [
                *boxes, *((b.x, b.y, b.width, b.height) for b in placed),
                *((sb.x, sb.y, sb.width, sb.height) for sb in layout.subgraph_bounds),
            ]
            spans = [(bx, bx + bw) for bx, by, bw, bh in rects if by < y + h and y < by + bh]
            if right:
                x = max(end for _, end in spans) + NOTE_GAP
            else:
                x = min(start for start, _ in spans) - w - NOTE_GAP
            spot = (max(x, 0), max(y, 0))
        placed.append(_NoteBox(note, spot[0], spot[1], w, h))
    return placed


def _overlaps(x: int, y: int, w: int, h: int, bx: int, by: int, bw: int, bh: int) -> bool:
    return x < bx + bw and bx < x + w and y < by + bh and by < y + h


def _draw_notes(canvas: Canvas, notes: list[_NoteBox], cs: CharSet) -> None:
    """Draw note boxes."""
    for b in notes:
        draw_rectangle(canvas, b.x, b.y, b.width, b.height, b.note.text, cs, style="node")
