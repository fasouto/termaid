"""Node placement and sizing for the layout engine.

Handles placing nodes on the grid, computing column widths and row
heights based on label content.
"""
from __future__ import annotations

from ..graph.model import Direction, Edge, EdgeStyle, Graph, Subgraph
from ..graph.shapes import NodeShape
from ..utils import display_width, wrap_display_text
from .grid import (
    STRIDE,
    MAX_LABEL_WIDTH,
    GridCoord,
    GridLayout,
    NodePlacement,
)


def self_loops(graph: Graph) -> dict[str, list[Edge]]:
    """The drawn loops of each node (``A --> A``), in the order written."""
    loops: dict[str, list[Edge]] = {}
    for edge in graph.edges:
        if edge.is_self_reference and not edge.source_is_subgraph and edge.style is not EdgeStyle.INVISIBLE:
            loops.setdefault(edge.source, []).append(edge)
    return loops


def loop_reach(edge: Edge) -> int:
    """How far a self-loop runs out from its box before it turns back: one
    line cell, or room for its label written into the run with a line cell
    on each side."""
    if not edge.label:
        return 2
    return max(display_width(line) for line in edge.label.split("\n")) + 3



def _aligned_slots(graph: Graph, layer_order: list[list[str]]) -> dict[str, int]:
    """Pick a cross-axis slot for every node so edges run as straight as possible.

    ``layer_order`` fixes the order of the nodes in each layer; this only
    decides how far along the cross axis each one sits. A node wants the
    mean slot of its parents in the previous layer, and a parent wants the
    mean slot of its children, so the slots are settled by sweeping down
    and up a few times. Within a layer slots stay strictly increasing, so
    the order never changes and nothing overlaps.

    Without this every layer is packed from slot 0, so a node whose only
    parent is in row 2 lands in row 0 next to some unrelated node, and the
    diagram reads as if they were connected (issue #14).

    Graphs with subgraphs keep packed slots: subgraph boxes are drawn
    around their members, and spreading members apart to line them up
    with outside nodes makes those boxes collide.
    """
    slots = {nid: i for nodes in layer_order for i, nid in enumerate(nodes)}
    if graph.subgraphs and not graph.grid_positions:
        _keep_outsiders_out(graph, layer_order, slots)
    if graph.subgraphs or graph.grid_positions or len(layer_order) < 2:
        return slots
    layer_of = {nid: li for li, nodes in enumerate(layer_order) for nid in nodes}
    parents: dict[str, list[str]] = {nid: [] for nid in slots}
    children: dict[str, list[str]] = {nid: [] for nid in slots}
    for edge in graph.edges:
        if layer_of.get(edge.target, -1) == layer_of.get(edge.source, -2) + 1:
            parents[edge.target].append(edge.source)
            children[edge.source].append(edge.target)

    def _sweep(order: list[list[str]], neighbours: dict[str, list[str]]) -> None:
        for nodes in order:
            if not nodes:
                # A longer link (A ---> B) leaves its middle ranks empty.
                continue
            wants: list[float] = []
            for nid in nodes:
                anchors = [slots[n] for n in neighbours[nid]]
                wants.append(sum(anchors) / len(anchors) if anchors else (wants[-1] + 1 if wants else 0))
            # Place left to right, then slide each run of nodes that pushed on
            # each other back so the run is centred on what it wanted. Without
            # the centring a group that wants one slot lands to its right, the
            # other layer follows it, and every sweep drifts a slot further.
            placed: list[int] = []
            run_start = 0
            for i, want in enumerate(wants):
                # Floor, not round: a parent over two children wants a half
                # slot, and rounding it up would creep right on every sweep.
                slot = max(int(want), placed[-1] + 1 if placed else 0)
                if placed and slot > placed[-1] + 1:
                    _centre(placed, wants, run_start, i)
                    run_start = i
                placed.append(slot)
            _centre(placed, wants, run_start, len(placed))
            for nid, slot in zip(nodes, placed):
                slots[nid] = slot

    def _centre(placed: list[int], wants: list[float], start: int, end: int) -> None:
        overshoot = sum(placed[i] - wants[i] for i in range(start, end)) / (end - start)
        floor = placed[start - 1] + 1 if start else 0
        shift = min(int(overshoot), placed[start] - floor)
        for i in range(start, end):
            placed[i] -= shift

    for _ in range(3):
        _sweep(layer_order[1:], parents)
        _sweep(layer_order[-2::-1], children)
    lowest = min(slots.values())
    return {nid: slot - lowest for nid, slot in slots.items()}


def _keep_outsiders_out(graph: Graph, layer_order: list[list[str]], slots: dict[str, int]) -> None:
    """Move each node off the slots a subgraph box spans in its layer, so
    the box is not drawn around a node that is not in it.

    A box spans its members' layers and slots, so a node of another layer
    between them can sit under it. Such a node moves past the box, with
    the nodes after it in its layer. When members of the box come after it
    in its layer (layers keep each box's members together, so the rest
    come after them), the box moves past the node instead: in each of its
    layers its members and the nodes after them.
    """
    member_sets: list[set[str]] = []

    def collect(subs: list[Subgraph]) -> set[str]:
        found: set[str] = set()
        for sg in subs:
            members = set(sg.node_ids) | collect(sg.children)
            member_sets.append(members)
            found |= members
        return found

    collect(graph.subgraphs)
    layer_of = {nid: li for li, nodes in enumerate(layer_order) for nid in nodes}
    for _ in range(len(slots) + len(member_sets)):
        moved = False
        for members in member_sets:
            present = [n for n in members if n in slots]
            if not present:
                continue
            first = min(layer_of[n] for n in present)
            last = max(layer_of[n] for n in present)
            low = min(slots[n] for n in present)
            high = max(slots[n] for n in present)
            for nodes in layer_order[first:last + 1]:
                for i, nid in enumerate(nodes):
                    if nid in members or not low <= slots[nid] <= high:
                        continue
                    if any(n in members for n in nodes[i + 1:]):
                        shift = slots[nid] + 1 - low
                        for box_layer in layer_order[first:last + 1]:
                            starts = [j for j, n in enumerate(box_layer) if n in members]
                            start = starts[0] if starts else next(
                                (j for j, n in enumerate(box_layer) if slots[n] >= low), len(box_layer),
                            )
                            for n in box_layer[start:]:
                                slots[n] += shift
                    else:
                        shift = high + 1 - slots[nid]
                        for n in nodes[i:]:
                            slots[n] += shift
                    moved = True
                    break
                if moved:
                    break
        if not moved:
            return


def place_nodes(
    graph: Graph,
    layout: GridLayout,
    layer_order: list[list[str]],
    direction: Direction,
    gap_expansions: dict[int, int] | None = None,
) -> None:
    """Place nodes on the grid based on layer assignments.

    gap_expansions maps gap index to the number of extra grid cells to
    insert between that gap's adjacent layers, giving the pathfinder more
    room to route crossing edges without overlap.
    """
    expansions = gap_expansions or {}
    slots = _aligned_slots(graph, layer_order)
    cumulative_extra = 0
    for layer_idx, nodes in enumerate(layer_order):
        if layer_idx > 0:
            cumulative_extra += expansions.get(layer_idx - 1, 0)
        layout.layer_coords.append(layer_idx * STRIDE + 1 + cumulative_extra)
        for nid in nodes:
            pos_idx = slots[nid]
            if direction.is_horizontal:
                col = layout.layer_coords[-1]
                row = pos_idx * STRIDE + 1
            else:
                col = pos_idx * STRIDE + 1
                row = layout.layer_coords[-1]

            gc = GridCoord(col=col, row=row)

            # Collision check: shift perpendicular if occupied
            while not _can_place(layout, gc):
                if direction.is_horizontal:
                    gc = GridCoord(col=gc.col, row=gc.row + STRIDE)
                else:
                    gc = GridCoord(col=gc.col + STRIDE, row=gc.row)

            placement = NodePlacement(node_id=nid, grid=gc)
            layout.placements[nid] = placement

            # Reserve 3x3 block
            for dc in range(-1, 2):
                for dr in range(-1, 2):
                    layout.grid_occupied[(gc.col + dc, gc.row + dr)] = nid


def _can_place(layout: GridLayout, gc: GridCoord) -> bool:
    """Check if a 3x3 block centered at gc is free."""
    for dc in range(-1, 2):
        for dr in range(-1, 2):
            if not layout.is_free(gc.col + dc, gc.row + dr):
                return False
    return True


def compute_sizes(
    graph: Graph,
    layout: GridLayout,
    padding_x: int,
    padding_y: int,
    gap: int = 4,
    max_label_width: int | None = None,
    inline_labels: bool = True,
    min_boxes: dict[str, tuple[int, int]] | None = None,
) -> None:
    """Compute column widths and row heights based on node content.

    Node label lines wider than ``max_label_width`` (default
    ``MAX_LABEL_WIDTH``) are wrapped at word boundaries. Edge labels wrap
    only when a width is given, into newline-joined lines.
    """
    if max_label_width is None:
        max_label_width = MAX_LABEL_WIDTH
    else:
        for edge in graph.edges:
            # Measured per line: a <br> in the label has already split it.
            if any(display_width(line) > max_label_width for line in edge.label.split("\n")):
                edge.label = "\n".join(
                    wrap_display_text(edge.label, max_label_width, hard_break=False)
                )
    busy = _boxes_with_busy_sides(graph, layout)
    loops = self_loops(graph)
    vertical = graph.direction.normalized().is_vertical
    for nid, placement in layout.placements.items():
        node = graph.nodes[nid]

        # Minimal-size nodes (junctions) -- just 1x1
        if node.shape == NodeShape.JUNCTION:
            col = placement.grid.col
            row = placement.grid.row
            layout.col_widths[col] = max(layout.col_widths.get(col, 1), 1)
            layout.row_heights[row] = max(layout.row_heights.get(row, 1), 1)
            layout.label_sizes[nid] = (1, 1)
            continue

        label = node.label
        lines = label.split("\\n") if "\\n" in label else [label]

        wrapped_lines: list[str] = []
        for line in lines:
            if display_width(line) <= max_label_width:
                wrapped_lines.append(line)
            else:
                wrapped_lines.extend(wrap_display_text(line, max_label_width, hard_break=False))

        # Update the node's label with wrapped text
        if len(wrapped_lines) > 1 and wrapped_lines != lines:
            node.label = "\\n".join(wrapped_lines)

        text_width = max(display_width(l) for l in wrapped_lines) if wrapped_lines else 0
        text_height = len(wrapped_lines)

        content_width = text_width + padding_x  # padding on each side
        content_height = text_height + padding_y  # padding top/bottom
        if node.shape == NodeShape.CYLINDER:
            # The lid's rim takes the first row inside the box.
            content_height = max(content_height, text_height + 1)
        elif node.shape == NodeShape.DOUBLE_CIRCLE:
            # The inner ring takes the first and last rows inside the box.
            content_height = max(content_height, text_height + 2)
        if node.shape in (NodeShape.SUBROUTINE, NodeShape.DOUBLE_CIRCLE):
            # The inner border takes a column on each side of the label.
            content_width = max(content_width, text_width + 2)

        node_loops = loops.get(nid, ())
        if node_loops and vertical:
            # Each loop leaves and comes back on the right side, a row apart.
            content_height = max(content_height, 2 * len(node_loops))
        elif node_loops:
            # The loops sit side by side under the box.
            content_width = max(content_width, sum(loop_reach(e) + 1 for e in node_loops))

        if min_boxes and nid in min_boxes:
            content_width = max(content_width, min_boxes[nid][0])
            content_height = max(content_height, min_boxes[nid][1])

        # Ensure minimum sizes
        content_width = max(content_width, 3)
        content_height = max(content_height, 1, _SIDE_ROWS * (nid in busy))

        layout.label_sizes[nid] = (content_width, content_height)
        col = placement.grid.col
        row = placement.grid.row

        # Center column gets the content width
        cur = layout.col_widths.get(col, 1)
        layout.col_widths[col] = max(cur, content_width)

        # Center row gets the content height
        cur = layout.row_heights.get(row, 1)
        layout.row_heights[row] = max(cur, content_height)

    # Border cells (around nodes) get width 1
    all_cols: set[int] = set()
    all_rows: set[int] = set()
    for placement in layout.placements.values():
        c, r = placement.grid.col, placement.grid.row
        for dc in range(-1, 2):
            all_cols.add(c + dc)
        for dr in range(-1, 2):
            all_rows.add(r + dr)

    for c in all_cols:
        if c not in layout.col_widths:
            layout.col_widths[c] = 1
    for r in all_rows:
        if r not in layout.row_heights:
            layout.row_heights[r] = 1

    # Gap cells between nodes
    max_col = max(all_cols) if all_cols else 0
    max_row = max(all_rows) if all_rows else 0
    for c in range(max_col + 2):
        if c not in layout.col_widths:
            layout.col_widths[c] = gap  # gap columns
    for r in range(max_row + 2):
        if r not in layout.row_heights:
            layout.row_heights[r] = max(gap - 1, 1)  # gap rows

    # Room beside each box for its loops: the run out and back to the
    # right in TD, two rows below in LR.
    for nid, node_loops in loops.items():
        p = layout.placements.get(nid)
        if p is None:
            continue
        if vertical:
            gap_col = p.grid.col + 2
            reach = max(loop_reach(e) for e in node_loops) + 1
            layout.col_widths[gap_col] = max(layout.col_widths.get(gap_col, 1), reach)
        else:
            gap_row = p.grid.row + 2
            layout.row_heights[gap_row] = max(layout.row_heights.get(gap_row, 1), 3)

    _expand_gaps_for_turns(graph, layout)

    # Expand gaps to fit edge labels
    _expand_gaps_for_edge_labels(graph, layout, inline_labels)


# Rows inside a box whose side takes more than one edge end: the old
# default, a row above and below the one its edges meet in the middle.
_SIDE_ROWS = 3


def _boxes_with_busy_sides(graph: Graph, layout: GridLayout) -> set[str]:
    """Nodes whose box needs rows beside its label for edges on one side.

    Counted from the grid alone, before routing. In TD, back edges and
    edges within a layer meet boxes on their sides, and two edge ends on
    one side need a row each so each keeps its own arrowhead. In LR, where three or more lines leave one node or merge
    into one trunk, the line straight through their junction steps a row
    aside at its other end, so that the junction does not read as a
    crossing. LR arrivals on the left need nothing: they merge before
    their arrowhead anyway.
    """
    from collections import Counter

    from .layers import bus_edges

    busy: set[str] = set()
    placed = [
        (i, edge, layout.placements[edge.source], layout.placements[edge.target])
        for i, edge in enumerate(graph.edges)
        if edge.source in layout.placements and edge.target in layout.placements
        and not edge.is_self_reference
    ]
    if graph.direction.normalized().is_horizontal:
        fan_ins = [idxs for key, idxs in bus_edges(graph).items() if key.fan_in and len(idxs) >= 3]
        in_fan_in = {i for idxs in fan_ins for i in idxs}
        forward_out = Counter(edge.source for _, edge, src, tgt in placed if tgt.grid.col > src.grid.col)
        for i, edge, src, tgt in placed:
            if src.grid.row == tgt.grid.row and tgt.grid.col > src.grid.col:
                if i in in_fan_in:
                    busy.add(edge.source)
                if forward_out[edge.source] >= 3:
                    busy.add(edge.target)
        return busy
    side_ends: Counter[tuple[str, bool]] = Counter()
    for _, edge, src, tgt in placed:
        if tgt.grid.row < src.grid.row:
            side_ends[(edge.target, True)] += 1
            side_ends[(edge.source, True)] += 1
        elif tgt.grid.row == src.grid.row:
            side_ends[(edge.target, src.grid.col > tgt.grid.col)] += 1
            side_ends[(edge.source, tgt.grid.col > src.grid.col)] += 1
    busy.update(nid for (nid, _), count in side_ends.items() if count > 1)
    return busy


_MIN_TURN_GAP = 3


def _expand_gaps_for_turns(graph: Graph, layout: GridLayout) -> None:
    vertical = graph.direction.normalized().is_vertical
    for edge in graph.edges:
        src = layout.placements.get(edge.source)
        tgt = layout.placements.get(edge.target)
        if not src or not tgt or edge.is_self_reference:
            continue
        if vertical and tgt.grid.row > src.grid.row and tgt.grid.col != src.grid.col:
            last_gap_row = tgt.grid.row - 2
            layout.row_heights[last_gap_row] = max(layout.row_heights.get(last_gap_row, 1), _MIN_TURN_GAP)
        elif not vertical and tgt.grid.col > src.grid.col and tgt.grid.row != src.grid.row:
            last_gap_col = tgt.grid.col - 2
            layout.col_widths[last_gap_col] = max(layout.col_widths.get(last_gap_col, 1), _MIN_TURN_GAP)


def _expand_gaps_for_edge_labels(graph: Graph, layout: GridLayout, inline: bool) -> None:
    """Expand gap cells between nodes to fit edge labels.

    For an edge that runs horizontally: expand gap columns so labels fit
    on horizontal segments.  For one that runs vertically: expand gap rows
    so labels fit beside vertical segments.  A wrapped label counts as a
    block: its widest line and its line count.
    """
    direction = graph.direction.normalized()
    is_horizontal = direction.is_horizontal

    for edge in graph.edges:
        if not edge.label:
            continue
        lines = edge.label.split("\n")
        label_len = max(display_width(line) for line in lines)

        src_p = layout.placements.get(edge.source)
        tgt_p = layout.placements.get(edge.target)
        if not src_p or not tgt_p:
            continue

        # An edge inside a subgraph laid out across the flow joins two
        # nodes of one layer, so it runs across the flow too.
        if is_horizontal:
            runs_horizontally = src_p.grid.col != tgt_p.grid.col
        else:
            runs_horizontally = src_p.grid.row == tgt_p.grid.row
        if runs_horizontally:
            # Edges run horizontally -- label needs gap column width
            c1 = min(src_p.grid.col, tgt_p.grid.col)
            c2 = max(src_p.grid.col, tgt_p.grid.col)
            # Gap cells are between the two node 3x3 blocks
            gap_start = c1 + 2
            gap_end = c2 - 2
            if gap_start > gap_end:
                continue
            # Need: gap_width + 1 >= label_len + 2  ->  gap_width >= label_len + 1.
            # Written into its line it needs a line cell before it too.
            needed = label_len + 1 + (inline and len(lines) == 1)
            # Distribute across first gap cell (simplest approach)
            cur = layout.col_widths.get(gap_start, 4)
            layout.col_widths[gap_start] = max(cur, needed)
            if len(lines) == 1:
                continue
            if src_p.grid.row != tgt_p.grid.row:
                # A block beside the vertical run through the middle of the
                # gap column needs its width on one side and its line count
                # in the gap row between the lanes.
                layout.col_widths[gap_start] = max(layout.col_widths[gap_start], 2 * label_len + 2)
                gap_row = min(src_p.grid.row, tgt_p.grid.row) + 2
                layout.row_heights[gap_row] = max(layout.row_heights.get(gap_row, 1), len(lines))
            # A block above the segment needs its line count in rows: the
            # lane's upper half and border row, then the gap row above, or
            # the canvas top for the first lane.
            for r in {src_p.grid.row, tgt_p.grid.row}:
                above = layout.row_heights.get(r, 1) // 2 + 1
                gap_row = r - 2
                if gap_row < 0:
                    layout.offset_y = max(layout.offset_y, len(lines) - above)
                else:
                    layout.row_heights[gap_row] = max(layout.row_heights.get(gap_row, 1), len(lines) - above)
        else:
            # Edges run vertically -- label placed beside the line (x+1)
            # Expand gap row for vertical space, but also ensure the gap
            # column is wide enough for the label text beside the line
            r1 = min(src_p.grid.row, tgt_p.grid.row)
            r2 = max(src_p.grid.row, tgt_p.grid.row)
            gap_start = r1 + 2
            gap_end = r2 - 2
            if gap_start > gap_end:
                continue
            # Need enough vertical space: at least 2 rows for the label
            cur = layout.row_heights.get(gap_start, 3)
            layout.row_heights[gap_start] = max(cur, 3, len(lines))

            # Also ensure the gap column beside the edge is wide enough
            # for the label text. The edge typically runs in a border col;
            # the label is placed at x+1, which falls in the gap col after.
            # Determine gap column from both source AND target positions.
            src_col = src_p.grid.col
            tgt_col = tgt_p.grid.col
            # The edge runs vertically in a gap column between src and tgt.
            # Expand all gap columns that might hold the label.
            gap_cols: set[int] = set()
            if tgt_col >= src_col:
                gap_cols.add(src_col + 2)  # gap to the right of source
            if tgt_col <= src_col:
                gap_cols.add(src_col - 2)  # gap to the left of source
            # For edges crossing multiple columns, also expand intermediate gaps
            c_min = min(src_col, tgt_col)
            c_max = max(src_col, tgt_col)
            for c in range(c_min + 2, c_max, STRIDE):
                gap_cols.add(c)
            if inline:
                # Centred on its line, half the label is on each side.
                gap_cols |= {src_col - 2, src_col + 2}
            for gap_col in gap_cols:
                if gap_col >= 0 and gap_col in layout.col_widths:
                    cur = layout.col_widths[gap_col]
                    layout.col_widths[gap_col] = max(cur, label_len // 2 + 2 if inline else label_len + 1)

    # For vertical flow: when multiple labeled edges leave the same source,
    # ensure the gap row is tall enough for all labels with spacing.
    if not is_horizontal:
        from collections import Counter
        labeled_per_src: Counter[str] = Counter()
        rows_per_src: Counter[str] = Counter()
        for edge in graph.edges:
            if edge.label:
                labeled_per_src[edge.source] += 1
                rows_per_src[edge.source] += edge.label.count("\n") + 2
        for src_id, count in labeled_per_src.items():
            if count < 2:
                continue
            src_p = layout.placements.get(src_id)
            if not src_p:
                continue
            gap_row = src_p.grid.row + 2
            needed = rows_per_src[src_id] + 1  # each label's rows + spacing
            cur = layout.row_heights.get(gap_row, 3)
            layout.row_heights[gap_row] = max(cur, needed)
        _space_back_edge_lanes(graph, layout)
        _clear_back_edge_lane_of_labels(graph, layout)


def _clear_back_edge_lane_of_labels(graph: Graph, layout: GridLayout) -> None:
    """Widen a back edge's lane so it runs past the label of a straight
    edge beside it, when that label is too wide to sit across its own line.

    The label goes right of its line, and the lane runs down the middle of
    the next column but one, so a wide label would be written over it.
    """
    lane = max(p.grid.col for p in layout.placements.values()) + 2
    if not any(
        (src := layout.placements.get(e.source)) and (tgt := layout.placements.get(e.target))
        and tgt.grid.row < src.grid.row and max(src.grid.col, tgt.grid.col) + 2 == lane
        for e in graph.edges
    ):
        return
    for edge in graph.edges:
        src = layout.placements.get(edge.source)
        tgt = layout.placements.get(edge.target)
        if not edge.label or not src or not tgt or src.grid.col != tgt.grid.col or src.grid.col + 2 != lane:
            continue
        if tgt.grid.row <= src.grid.row:
            continue
        text_width = max(display_width(line) for line in edge.label.split("\n"))
        node_width = layout.col_widths.get(src.grid.col, 1)
        line_x = sum(layout.col_widths.get(c, 1) for c in range(src.grid.col)) + node_width // 2
        if text_width // 2 <= line_x:
            continue
        needed = 2 * (text_width + 1 - (node_width - node_width // 2)) + 1
        layout.col_widths[lane] = max(layout.col_widths.get(lane, 1), needed)


def _space_back_edge_lanes(graph: Graph, layout: GridLayout) -> None:
    """Keep the next back edge's lane clear of the first one's label.

    A back edge leaves its source on the right, runs up the middle of the
    column right of its nodes and turns left into its target. Its label
    goes over that last arrow when the arrow is long enough, and beside
    the line otherwise. The next back edge runs one column further out.
    Right of the last node column that column holds nothing else, so
    widening it costs nothing until a second lane is drawn there. Back
    edges are routed in edge order, so the first one takes the inner lane.
    """
    lane = max(p.grid.col for p in layout.placements.values()) + 2
    width = layout.col_widths.get(lane, 1)
    for edge in graph.edges:
        src = layout.placements.get(edge.source)
        tgt = layout.placements.get(edge.target)
        if not src or not tgt or tgt.grid.row >= src.grid.row:
            continue
        if max(src.grid.col, tgt.grid.col) + 2 != lane:
            continue
        text_width = max(display_width(line) for line in edge.label.split("\n"))
        arrow = sum(layout.col_widths.get(c, 1) for c in range(tgt.grid.col + 1, lane)) + width // 2
        short = text_width + 1 - (width - width // 2 - 1)
        if edge.label and arrow < text_width + 2 and short > 0:
            layout.col_widths[lane + 1] = max(layout.col_widths.get(lane + 1, 1), 2 * short)
        return
