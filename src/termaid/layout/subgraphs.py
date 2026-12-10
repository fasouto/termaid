"""Subgraph layout handling for the layout engine.

Manages gap expansion for subgraph borders and labels,
and computes subgraph bounding boxes after node placement.
"""
from __future__ import annotations

from ..graph.model import Direction, Graph, Subgraph
from ..utils import display_width
from .sides import loop_depth, loop_reach, self_loops, subgraph_loops
from .grid import (
    SG_BORDER_PAD,
    SG_GAP_PER_LEVEL,
    SG_LABEL_HEIGHT,
    STRIDE,
    AttachDir,
    Divider,
    GridCoord,
    GridLayout,
    SubgraphBounds,
)
from .layers import region_members


def part_regions(graph: Graph, layout: GridLayout, apart: bool) -> None:
    """Find where a divider runs between each two concurrent regions of a
    composite state, into ``layout.dividers``.

    Regions on layers of their own are parted along the gap between their
    layers. Regions on shared layers lie side by side, in order, and are
    parted along the gap lane past the first one's nodes, and nodes of
    the next regions that reach into it move past it. When *apart*, the
    divider takes a lane of its own, a node's width further on, so the
    gap lanes each side stay free for the regions' lines.
    """
    vertical = graph.direction.is_vertical

    def depth(sg_id: str) -> int:
        sg, count = graph.find_subgraph_by_id(sg_id), 0
        while sg is not None:
            sg, count = sg.parent, count + 1
        return count

    # Nested composites are parted first: their moves place the nodes a
    # divider around them has to pass.
    for sg_id, region_of in sorted(region_members(graph).items(), key=lambda item: -depth(item[0])):
        count = max(region_of.values()) + 1
        for k in range(count - 1):
            before = {n for n, r in region_of.items() if r <= k and n in layout.placements}
            after = {n for n, r in region_of.items() if r > k and n in layout.placements}
            here = [layout.placements[n].grid for n in before if region_of[n] == k]
            then = [layout.placements[n].grid for n in after if region_of[n] == k + 1]
            if not here or not then:
                continue
            flows = [g.row if vertical else g.col for g in here]
            next_flows = [g.row if vertical else g.col for g in then]
            if max(flows) < min(next_flows) or max(next_flows) < min(flows):
                upper = max(flows) if max(flows) < min(next_flows) else max(next_flows)
                layout.dividers.append(Divider(sg_id, not vertical, upper + 2, before, after))
                continue
            last = max(g.col if vertical else g.row for g in here)
            if apart:
                _move_past(graph, layout, sg_id, after, last + 2 * STRIDE)
                layout.dividers.append(Divider(sg_id, vertical, last + STRIDE, before, after, own_slot=True))
            else:
                _move_past(graph, layout, sg_id, after, last + STRIDE)
                layout.dividers.append(Divider(sg_id, vertical, last + 2, before, after))


def crossed_dividers(layout: GridLayout, lines: list[tuple[str, str, set[tuple[int, int]]]]) -> bool:
    """Whether a line, given by its ends and grid cells, runs on a divider
    it has no reason to cross."""
    for before, after, cells in divider_walls(layout):
        for source, target, occupied in lines:
            ends = {source, target}
            if not (ends & before and ends & after) and occupied & cells:
                return True
    return False


def drawn_on_dividers(layout: GridLayout, lines: list[tuple[str, str, list[tuple[int, int]]]]) -> bool:
    """Whether a line, given by its ends and drawn path, crosses or runs on
    a divider as drawn, between two regions it does not join."""
    boxes = {sb.subgraph.id: sb for sb in layout.subgraph_bounds}
    seen: dict[str, int] = {}
    for d in layout.dividers:
        sb = boxes.get(d.subgraph_id)
        k = seen[d.subgraph_id] = seen.get(d.subgraph_id, -1) + 1
        if sb is None or k >= len(sb.dividers):
            continue
        upright, at = sb.dividers[k]
        for source, target, path in lines:
            ends = {source, target}
            if ends & d.before and ends & d.after:
                continue
            for (x0, y0), (x1, y1) in zip(path, path[1:]):
                if upright and min(x0, x1) <= at <= max(x0, x1) and sb.y < max(y0, y1) and min(y0, y1) < sb.y + sb.height - 1:
                    return True
                if not upright and min(y0, y1) <= at <= max(y0, y1) and sb.x < max(x0, x1) and min(x0, x1) < sb.x + sb.width - 1:
                    return True
    return False


def _move_past(graph: Graph, layout: GridLayout, sg_id: str, after: set[str], least: int) -> None:
    """Move the nodes of *after* across the flow so none sits before
    *least*, as far in each layer, and the nodes past the subgraph and
    each box around it as far as that box grows, so they stay clear of
    it. A box spans the layers from its first member's to its last's."""
    vertical = graph.direction.is_vertical
    layers: dict[int, list[str]] = {}
    for nid, p in layout.placements.items():
        layers.setdefault(p.grid.row if vertical else p.grid.col, []).append(nid)

    def across(nid: str) -> int:
        g = layout.placements[nid].grid
        return g.col if vertical else g.row

    moves: dict[str, int] = {}
    for nids in layers.values():
        firsts = [across(n) for n in nids if n in after]
        if firsts and least > min(firsts):
            moves.update((n, least - min(firsts)) for n in nids if n in after)
    if not moves:
        return
    # A box nested in the regions that move keeps its shape, and so its
    # own dividers: its nodes move as far as the farthest of them.
    sg = graph.find_subgraph_by_id(sg_id)
    todo = list(sg.children)
    while todo:
        inner = todo.pop()
        todo.extend(inner.children)
        nested: set[str] = set()
        _gather_all_nodes(inner, nested)
        if nested and nested <= after:
            shift = max(moves.get(n, 0) for n in nested)
            moves.update((n, shift) for n in nested if n in layout.placements)
    while sg is not None:
        members: set[str] = set()
        _gather_all_nodes(sg, members)
        present = [n for n in members if n in layout.placements]
        side = max(across(n) for n in present)
        grown = max(across(n) + moves.get(n, 0) for n in present) - side
        flows = [g.row if vertical else g.col for g in (layout.placements[n].grid for n in present)]
        for flow, nids in layers.items():
            inside = [across(n) for n in nids if n in members]
            past = max(inside) if inside else side if min(flows) <= flow <= max(flows) else None
            if past is not None and grown > 0:
                moves.update((n, grown) for n in nids if n not in members and across(n) > past)
        sg = sg.parent
    for nid, shift in moves.items():
        g = layout.placements[nid].grid
        layout.placements[nid].grid = GridCoord(g.col + shift, g.row) if vertical else GridCoord(g.col, g.row + shift)
    layout.grid_occupied = {
        (p.grid.col + dc, p.grid.row + dr): nid
        for nid, p in layout.placements.items() for dc in (-1, 0, 1) for dr in (-1, 0, 1)
    }


def divider_walls(layout: GridLayout) -> list[tuple[set[str], set[str], set[tuple[int, int]]]]:
    """The grid cells each divider covers, border to border, with the
    nodes on each side of it: only a transition between the two sides
    crosses it."""
    boxes = {sb.subgraph.id: sb for sb in layout.subgraph_bounds}
    walls = []
    for d in layout.dividers:
        sb = boxes[d.subgraph_id]
        lo, hi = (sb.y, sb.y + sb.height - 1) if d.upright else (sb.x, sb.x + sb.width - 1)
        sizes = layout.row_heights if d.upright else layout.col_widths
        cells, start, lane = set(), layout.offset_y if d.upright else layout.offset_x, 0
        while start <= hi:
            end = start + sizes.get(lane, 1) - 1
            if end >= lo:
                cells.add((d.lane, lane) if d.upright else (lane, d.lane))
            start, lane = end + 1, lane + 1
        walls.append((d.before, d.after, cells))
    return walls


def expand_gaps_for_subgraphs(
    graph: Graph, layout: GridLayout, direction: Direction,
) -> None:
    """Expand gap cells to accommodate subgraph borders, labels, and nesting."""
    if not graph.subgraphs:
        return

    # Ancestor subgraph chain for each node
    def _get_chain(nid: str) -> frozenset[str]:
        chain: set[str] = set()
        sg = graph.find_subgraph_for_node(nid)
        while sg:
            chain.add(sg.id)
            sg = sg.parent
        return frozenset(chain)

    node_chains = {nid: _get_chain(nid) for nid in graph.node_order}
    loops = self_loops(graph)
    box_loops = subgraph_loops(graph)

    is_vertical = direction in (Direction.TB, Direction.TD)

    # Group nodes by flow-axis (layer) and cross-axis grid positions
    flow_groups: dict[int, list[str]] = {}
    cross_groups: dict[int, list[str]] = {}
    for nid, p in layout.placements.items():
        flow_pos = p.grid.row if is_vertical else p.grid.col
        cross_pos = p.grid.col if is_vertical else p.grid.row
        flow_groups.setdefault(flow_pos, []).append(nid)
        cross_groups.setdefault(cross_pos, []).append(nid)

    sorted_flow = sorted(flow_groups.keys())
    sorted_cross = sorted(cross_groups.keys())

    # --- Expand flow-direction gaps (between layers) ---
    for i in range(len(sorted_flow) - 1):
        pos1 = sorted_flow[i]
        pos2 = sorted_flow[i + 1]

        # Count subgraph borders that live in this gap: a subgraph
        # containing nodes on one side but not the other has a border
        # (bottom or top) between the two layers. The symmetric difference
        # of the ancestor sets counts exactly those borders, covering
        # nesting transitions and sibling subgraphs alike.
        sgs1: set[str] = set()
        for nid in flow_groups[pos1]:
            sgs1 |= node_chains[nid]
        sgs2: set[str] = set()
        for nid in flow_groups[pos2]:
            sgs2 |= node_chains[nid]
        depth_change = len(sgs1 ^ sgs2)

        if depth_change > 0:
            extra = depth_change * SG_GAP_PER_LEVEL
            # Gap cells between the two node rows/columns
            gap_start = pos1 + 2
            gap_end = pos2 - 2
            # The borders sit at the ends of the gap, so with several cells
            # the first one keeps room below the upper border and the last
            # one room above the lower border and its title. In BT, which
            # is laid out top down and then turned upside down, the lines
            # leaving a box need that room past its lower border instead.
            first, last = extra // 2 + 1, extra
            if graph.direction is Direction.BT:
                first, last = last, first
            sizes = {gap_start: first}
            sizes[gap_end] = max(sizes.get(gap_end, 0), last)
            for gap, size in sizes.items():
                if is_vertical:
                    cur = layout.row_heights.get(gap, 1)
                    layout.row_heights[gap] = max(cur, size)
                else:
                    cur = layout.col_widths.get(gap, 2)
                    layout.col_widths[gap] = max(cur, size)

    # --- Expand cross-direction gaps (sibling subgraphs) ---
    for i in range(len(sorted_cross) - 1):
        pos1 = sorted_cross[i]
        pos2 = sorted_cross[i + 1]

        # The borders in this gap: of subgraphs only the nodes before it
        # are in (closing), and only the nodes after it (opening). Two
        # siblings meet with one of each. In LR a nested box ends or
        # starts with one alone, which needs only its own side's room; in
        # TD the room past a closing border also holds a wide title.
        chains1 = frozenset().union(*(node_chains[nid] for nid in cross_groups[pos1]))
        chains2 = frozenset().union(*(node_chains[nid] for nid in cross_groups[pos2]))
        closing, opening = len(chains1 - chains2), len(chains2 - chains1)
        if closing or opening:
            # Past the loops of the boxes that close here.
            box_reach = max(
                (loop_reach(e) if is_vertical else 3 for sg_id in chains1 - chains2 for e in box_loops.get(sg_id, ())),
                default=0,
            )
            if is_vertical:
                extra = 8
            else:
                # Each closing border: its padding and line; each opening
                # one its title rows too; and a blank row between.
                extra = 3 * closing + 5 * opening + 1 - bool(closing and opening)
            # Past any loops beside the nodes before it.
            extra += max([
                box_reach,
                *(loop_reach(e) if is_vertical else 3 for nid in cross_groups[pos1] for e in loops.get(nid, ())),
            ])
            gap_start = pos1 + 2
            gap_end = pos2 - 2
            for gap in range(gap_start, gap_end + 1):
                if is_vertical:
                    cur = layout.col_widths.get(gap, 2)
                    layout.col_widths[gap] = max(cur, extra)
                else:
                    cur = layout.row_heights.get(gap, 1)
                    layout.row_heights[gap] = max(cur, extra)


def compute_subgraph_bounds(
    graph: Graph,
    layout: GridLayout,
    title_caps: dict[str, int] | None = None,
) -> None:
    """Compute bounding boxes for subgraphs.

    *title_caps* maps a subgraph id to the widest its title may make its box.
    """
    title_caps = title_caps or {}
    loops = self_loops(graph)
    box_loops = subgraph_loops(graph)
    vertical = graph.direction.is_vertical
    crossings = layout.title_cuts

    def _compute(sg: Subgraph) -> SubgraphBounds | None:
        # Recursively compute children first
        child_bounds: list[SubgraphBounds] = []
        for child in sg.children:
            cb = _compute(child)
            if cb:
                child_bounds.append(cb)
                layout.subgraph_bounds.append(cb)

        # Gather all node placements in this subgraph
        all_node_ids = set(sg.node_ids)
        for child in sg.children:
            all_node_ids.update(child.node_ids)
            _gather_all_nodes(child, all_node_ids)

        if not all_node_ids and not child_bounds:
            return None

        min_x = float("inf")
        min_y = float("inf")
        max_x = 0
        max_y = 0

        for nid in all_node_ids:
            if nid in layout.placements:
                p = layout.placements[nid]
                min_x = min(min_x, p.draw_x)
                min_y = min(min_y, p.draw_y)
                max_x = max(max_x, p.draw_x + p.draw_width)
                max_y = max(max_y, p.draw_y + p.draw_height)

        for cb in child_bounds:
            min_x = min(min_x, cb.x)
            min_y = min(min_y, cb.y)
            max_x = max(max_x, cb.x + cb.width)
            max_y = max(max_y, cb.y + cb.height)
            # A nested box's loops run out beside it, inside this one.
            for e in box_loops.get(cb.subgraph.id, ()):
                if vertical:
                    max_x = max(max_x, cb.x + cb.width + loop_reach(e))
                else:
                    max_y = max(max_y, cb.y + cb.height + 2)

        if min_x == float("inf"):
            return None

        # A node's loops run out beside its box, inside the subgraph.
        for nid, side in layout.loop_sides.items():
            p = layout.placements[nid]
            if nid not in all_node_ids:
                continue
            depth = max(loop_depth(e, side) for e in loops[nid])
            if side is AttachDir.RIGHT:
                max_x = max(max_x, p.draw_x + p.draw_width + depth)
            elif side is AttachDir.LEFT:
                min_x = min(min_x, p.draw_x - depth)
            elif side is AttachDir.BOTTOM:
                max_y = max(max_y, p.draw_y + p.draw_height + depth)
            else:
                min_y = min(min_y, p.draw_y - depth)

        # A straight vertical edge inside the box gets its label on the
        # left of its line, so the box holds that label as content.
        for edge in graph.edges:
            src = layout.placements.get(edge.source)
            tgt = layout.placements.get(edge.target)
            if (
                edge.label and src and tgt
                and edge.source in all_node_ids and edge.target in all_node_ids
                and src.grid.col == tgt.grid.col and src.grid.row != tgt.grid.row
            ):
                line_x, _ = layout.grid_to_draw_center(src.grid.col, 0)
                text_width = max(display_width(line) for line in edge.label.split("\n"))
                min_x = min(min_x, line_x - text_width)

        content_width = int(max_x - min_x) + SG_BORDER_PAD * 2
        label_width = display_width(sg.label) + 4
        dividers = [_divider_at(d, layout, child_bounds) for d in layout.dividers if d.subgraph_id == sg.id]
        cuts = crossings.get(sg.id, []) + [at for upright, at in dividers if upright]
        if sg.label and cuts:
            label_width = _width_for_crossed_title(
                int(min_x) - SG_BORDER_PAD, max(content_width, label_width), display_width(sg.label), cuts,
            )
        final_width = max(content_width, min(label_width, title_caps.get(sg.id, label_width)))

        title_below = graph.direction is Direction.BT
        bounds = SubgraphBounds(
            subgraph=sg,
            x=int(min_x) - SG_BORDER_PAD,
            y=int(min_y) - SG_BORDER_PAD - (0 if title_below else SG_LABEL_HEIGHT),
            width=final_width,
            height=int(max_y - min_y) + SG_BORDER_PAD * 2 + SG_LABEL_HEIGHT * (not title_below),
            content_width=content_width,
            title_below=title_below,
            dividers=dividers,
        )
        return bounds

    for sg in graph.subgraphs:
        bounds = _compute(sg)
        if bounds:
            layout.subgraph_bounds.append(bounds)


def _divider_at(d: Divider, layout: GridLayout, child_bounds: list[SubgraphBounds]) -> tuple[bool, int]:
    """Where a divider is drawn: down the middle of its lane, or where
    that is not clear of the boxes on each side, nested composites
    included, half way between them."""
    at = layout.grid_to_draw_center(d.lane, 0)[0] if d.upright else layout.grid_to_draw_center(0, d.lane)[1]
    spans: dict[bool, list[tuple[int, int]]] = {True: [], False: []}
    for nid in d.before | d.after:
        p = layout.placements.get(nid)
        if p is not None:
            lo, size = (p.draw_x, p.draw_width) if d.upright else (p.draw_y, p.draw_height)
            spans[nid in d.before].append((lo, lo + size - 1))
    for cb in child_bounds:
        members: set[str] = set()
        _gather_all_nodes(cb.subgraph, members)
        for before in (True, False):
            if members & (d.before if before else d.after):
                lo, size = (cb.x, cb.width) if d.upright else (cb.y, cb.height)
                spans[before].append((lo, lo + size - 1))
    if not spans[True] or not spans[False]:
        return d.upright, at
    # The regions lie in order across the divider, either way round.
    first, second = (True, False) if min(spans[True])[0] < min(spans[False])[0] else (False, True)
    end, start = max(hi for _, hi in spans[first]), min(lo for lo, _ in spans[second])
    if end < at < start:
        return d.upright, at
    return d.upright, (end + start) // 2


def title_crossings(graph: Graph, layout: GridLayout) -> dict[str, list[int]]:
    """The columns where lines will cross each subgraph's title row.

    An edge between a member and a node outside the box that meets the
    member on the side facing the title, its top or in BT its bottom,
    crosses the border and the title row in the middle of the member's
    grid column.
    """
    crossed: dict[str, list[int]] = {}
    if not graph.subgraphs:
        return crossed
    facing = AttachDir.BOTTOM if graph.direction is Direction.BT else AttachDir.TOP
    members: dict[str, set[str]] = {}
    for (nid, side), here in layout.side_ends.items():
        if side is not facing:
            continue
        sg = graph.find_subgraph_for_node(nid)
        if sg is None:
            continue
        col, _ = layout.grid_to_draw_center(layout.placements[nid].grid.col, 0)
        while sg:
            if sg.id not in members:
                members[sg.id] = set()
                _gather_all_nodes(sg, members[sg.id])
            for i, arriving in here:
                edge = graph.edges[i]
                if (edge.source if arriving else edge.target) not in members[sg.id]:
                    crossed.setdefault(sg.id, []).append(col)
            sg = sg.parent
    return crossed


def lanes_past_boxes(graph: Graph, layout: GridLayout) -> dict[int, int]:
    """The gap lanes to widen, with the size each needs, where a box drawn
    over the lane beside its nodes covers a node or box past that lane.

    A box takes in a line of its own that runs down the middle of that
    lane, and so reaches past the lane's middle by a border's padding for
    each box it is in. Widening the lane moves what is past it twice as far
    as the middle, so the lane grows by twice the cells it lacks, for its
    neighbour to sit a blank cell clear of the box.
    """
    vertical = graph.direction.is_vertical
    sizes = layout.col_widths if vertical else layout.row_heights

    def across(nids: set[str]) -> list[int]:
        return [
            layout.placements[n].grid.col if vertical else layout.placements[n].grid.row
            for n in nids if n in layout.placements
        ]

    def rect(x: int, y: int, w: int, h: int) -> tuple[int, int, int, int]:
        # Cross axis first.
        return (x, x + w - 1, y, y + h - 1) if vertical else (y, y + h - 1, x, x + w - 1)

    boxes = []
    for sb in layout.subgraph_bounds:
        members: set[str] = set()
        _gather_all_nodes(sb.subgraph, members)
        boxes.append((sb.subgraph, members, across(members), rect(sb.x, sb.y, sb.width, sb.height)))
    wanted: dict[int, int] = {}
    for sg, members, cols, (b0, b1, f0, f1) in boxes:
        if not cols:
            continue
        others = [
            ([p.grid.col if vertical else p.grid.row], rect(p.draw_x, p.draw_y, p.draw_width, p.draw_height))
            for nid, p in layout.placements.items() if nid not in members
        ] + [
            (other_cols, other_rect) for other, _, other_cols, other_rect in boxes
            if other_cols and not _nested(sg, other)
        ]
        for other_cols, (o0, o1, g0, g1) in others:
            if not (o0 <= b1 and b0 <= o1 and g0 <= f1 and f0 <= g1):
                continue
            if min(other_cols) > max(cols):
                lane, short = max(cols) + 2, b1 + 2 - o0
            elif max(other_cols) < min(cols):
                lane, short = min(cols) - 2, o1 + 2 - b0
            else:
                continue
            wanted[lane] = max(wanted.get(lane, 0), sizes.get(lane, 1) + 2 * short)
    return wanted


def drawn_title_cuts(
    layout: GridLayout, paths: list[list[tuple[int, int]]],
) -> dict[str, list[int]] | None:
    """The columns where *paths* cross each box's title row, before the
    shift out of negative space, when they make some box's title need
    another width than the layout gave it; else None.

    The crossings are foreseen from where lines meet the nodes, but a line
    can meet its node from another side, a column off its middle beside
    other lines, or cross a box it has no end in.
    """
    rows: dict[int, list[SubgraphBounds]] = {}
    for sb in layout.subgraph_bounds:
        if sb.subgraph.label:
            rows.setdefault(sb.title_row, []).append(sb)
    crossed: dict[int, set[int]] = {}
    for path in paths:
        for (x0, y0), (x1, y1) in zip(path, path[1:]):
            if x0 == x1:
                for row in rows:
                    if min(y0, y1) <= row <= max(y0, y1):
                        crossed.setdefault(row, set()).add(x0)
            elif y0 in rows:
                crossed.setdefault(y0, set()).update(range(min(x0, x1), max(x0, x1) + 1))
    shift = layout.offset_x
    drawn: dict[str, list[int]] = {}
    differs = False
    for row, boxes in rows.items():
        for sb in boxes:
            x = sb.x - shift
            cuts = sorted(c - shift for c in crossed.get(row, ()) if sb.x < c)
            if cuts:
                drawn[sb.subgraph.id] = cuts
            base = max(sb.content_width, display_width(sb.subgraph.label) + 4)
            need = display_width(sb.subgraph.label)
            parts = [at - shift for upright, at in sb.dividers if upright]
            wanted = _width_for_crossed_title(x, base, need, cuts + parts)
            foreseen = _width_for_crossed_title(x, base, need, layout.title_cuts.get(sb.subgraph.id, []) + parts)
            # A box narrower than its title asked for stops short of a
            # neighbour, and stays so for any width past that.
            capped = sb.width < foreseen and sb.width <= wanted
            if wanted != foreseen and not capped:
                differs = True
    return drawn if differs else None


def _width_for_crossed_title(x: int, width: int, need: int, cuts: list[int]) -> int:
    """The width a box at *x*, at least *width* wide, takes for its title,
    *need* columns, to sit whole on a row that lines cross at *cuts*.

    The title fits where it fits on the drawn row: between the lines, a
    blank column inside each border and, where it can, beside each line.
    Where it fits nowhere, the box grows on the right until it fits past
    the last line, and again if that takes in another line.
    """
    while True:
        right = x + width - 1
        inside = sorted({c for c in cuts if x < c < right})
        if not inside:
            return width
        for a, b in zip([x, *inside], [*inside, right]):
            first = a + 2 if a == x else a + 1
            last = b - 2 if b == right else b - 1
            if last - first + 1 >= need:
                return width
        width = inside[-1] + need + 4 - x


def grew_for_crossing(sb: SubgraphBounds, crossed: dict[str, list[int]]) -> bool:
    """Whether the box is wider than its nodes and title alone make it, for
    its title to sit beside the lines that cross its row."""
    label = display_width(sb.subgraph.label) + 4
    return sb.subgraph.id in crossed and sb.width > max(sb.content_width, label)


_TITLE_CLEARANCE = 3  # cells between a box's side and a neighbour, room for `─►`


def fit_titles(graph: Graph, layout: GridLayout) -> None:
    """Narrow a subgraph box that its title stretched onto a neighbour.

    A box grows rightwards to fit a title wider than its nodes. Where that
    would cover a node or box outside the subgraph, the box stops short of
    that neighbour, never narrower than its nodes need, and the title is
    clipped when drawn. A nested box that narrows lets its parent narrow
    too, so this repeats, at most once per subgraph.
    """
    crossed = layout.title_cuts
    caps: dict[str, int] = {}
    for _ in range(len(layout.subgraph_bounds)):
        changed = False
        for sb in layout.subgraph_bounds:
            if sb.width <= sb.content_width:
                continue
            members: set[str] = set()
            _gather_all_nodes(sb.subgraph, members)
            content_side = sb.x + sb.content_width - 1
            reach = sb.x + sb.width + 1  # a neighbour may sit one cell off the side
            lefts = [
                p.draw_x for nid, p in layout.placements.items()
                if nid not in members
                and p.draw_y < sb.y + sb.height and sb.y < p.draw_y + p.draw_height
                and content_side < p.draw_x < reach
            ]
            lefts += [
                other.x for other in layout.subgraph_bounds
                if not _nested(sb.subgraph, other.subgraph)
                and other.y < sb.y + sb.height and sb.y < other.y + other.height
                and content_side < other.x < reach
            ]
            width = sb.width
            if grew_for_crossing(sb, crossed):
                lefts += _across_lane(graph, sb, layout)
                width -= _pushed_onto(sb, layout)
            if lefts:
                width = min(width, min(lefts) - _TITLE_CLEARANCE - sb.x)
            if width < sb.width:
                caps[sb.subgraph.id] = max(sb.content_width, width)
                changed = True
        if not changed:
            return
        layout.subgraph_bounds.clear()
        compute_subgraph_bounds(graph, layout, caps)


def _pushed_onto(sb: SubgraphBounds, layout: GridLayout) -> int:
    """How many columns a nested box that grew for its title pushes a box
    around it onto a node or box beside that one."""
    grown = sb.width - max(sb.content_width, display_width(sb.subgraph.label) + 4)
    by_id = {b.subgraph.id: b for b in layout.subgraph_bounds}
    overshoot = 0
    right = sb.x + sb.width - 1
    sg = sb.subgraph.parent
    # Each box around it whose side its side places, a border's padding out.
    while sg and sg.id in by_id and by_id[sg.id].x + by_id[sg.id].width - 1 == right + SG_BORDER_PAD:
        outer = by_id[sg.id]
        members: set[str] = set()
        _gather_all_nodes(sg, members)
        right = outer.x + outer.width - 1
        lefts = [
            p.draw_x for nid, p in layout.placements.items()
            if nid not in members
            and p.draw_y < outer.y + outer.height and outer.y < p.draw_y + p.draw_height
            and right - grown < p.draw_x <= right + _TITLE_CLEARANCE + 1
        ] + [
            other.x for other in layout.subgraph_bounds
            if not _nested(sg, other.subgraph)
            and other.y < outer.y + outer.height and outer.y < other.y + other.height
            and right - grown < other.x <= right + _TITLE_CLEARANCE + 1
        ]
        if lefts:
            overshoot = max(overshoot, right - (min(lefts) - _TITLE_CLEARANCE - 1))
        sg = sg.parent
    return min(overshoot, grown)


def _across_lane(graph: Graph, sb: SubgraphBounds, layout: GridLayout) -> list[int]:
    """In TD and BT, where a box level with this one has its nodes just past
    the lane beside this box's nodes, the column to keep clear of as if that
    box started there: one past the lane's middle. A line in the lane runs
    down its middle, and the box across it can grow to two columns from it."""
    if not graph.direction.is_vertical:
        return []
    lane = max(_grid_cols(sb.subgraph, layout), default=0) + 2
    for other in layout.subgraph_bounds:
        if (
            not _nested(sb.subgraph, other.subgraph)
            and other.y < sb.y + sb.height and sb.y < other.y + other.height
            and min(_grid_cols(other.subgraph, layout), default=0) - 2 == lane
        ):
            middle, _ = layout.grid_to_draw_center(lane, 0)
            return [middle + 1]
    return []


def _grid_cols(sg: Subgraph, layout: GridLayout) -> list[int]:
    """The grid columns of the subgraph's nodes, nested ones included."""
    members: set[str] = set()
    _gather_all_nodes(sg, members)
    return [layout.placements[nid].grid.col for nid in members if nid in layout.placements]


def _nested(a: Subgraph, b: Subgraph) -> bool:
    """Whether one of the two subgraphs holds the other, or they are one."""
    for inner, outer in ((a, b), (b, a)):
        sg: Subgraph | None = inner
        while sg:
            if sg is outer:
                return True
            sg = sg.parent
    return False


def _gather_all_nodes(sg: Subgraph, result: set[str]) -> None:
    """Recursively gather all node IDs from a subgraph and its children."""
    result.update(sg.node_ids)
    for child in sg.children:
        _gather_all_nodes(child, result)
