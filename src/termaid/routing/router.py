"""Edge routing orchestrator.

Determines start/end attachment points on nodes, runs A* pathfinding,
and handles direction selection (preferred vs alternative paths).
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from bisect import bisect_left, bisect_right
from collections import Counter
from itertools import chain
from typing import Callable

from ..graph.model import Direction, Edge, EdgeStyle, Graph, Subgraph
from ..layout.grid import (
    SG_BORDER_PAD, AttachDir, GridLayout, NodePlacement, SubgraphBounds, compute_layout,
)
from ..layout.layers import BusKey, bus_edges, joins_own_member
from ..layout.subgraphs import (
    crossed_dividers, divider_walls, drawn_on_dividers, drawn_title_cuts, grew_for_crossing, lanes_past_boxes,
)
from ..layout.sides import (
    attach_sides, edge_flows, loop_lane, loop_reach, loop_shares_lane, parallel_edges, parallel_offsets,
    self_loops, subgraph_loops,
)
from .pathfinder import find_path, simplify_path


@dataclass
class RoutedEdge:
    """An edge with its computed path in grid coordinates."""
    edge: Edge
    # Path as grid coordinates (simplified to corners)
    grid_path: list[tuple[int, int]] = field(default_factory=list)
    # Path as drawing coordinates
    draw_path: list[tuple[int, int]] = field(default_factory=list)
    start_dir: AttachDir = AttachDir.RIGHT
    end_dir: AttachDir = AttachDir.LEFT
    label: str = ""
    index: int = 0
    # Grid cells occupied by this edge's path
    occupied_cells: set[tuple[int, int]] = field(default_factory=set)
    # Cells where the preferred route would share an unrelated edge's line
    # if lines were only soft obstacles
    crowded: set[tuple[int, int]] = field(default_factory=set)


_MAX_GAP_ROUNDS = 3
# Layouts tried at most for boxes that reach a neighbour.
_MAX_BOX_ROUNDS = 2
# Above this many edges a routing pass takes a noticeable share of a
# second and another pass rarely clears a crowded route, so crowded gaps
# are left as they are.
_MAX_GAP_EDGES = 24
_CROWDING_COST = 10.0
_OFF_BUS_COST = 0.5


@dataclass
class _BusCells:
    branches: set[tuple[int, int]] = field(default_factory=set)
    preferred: set[tuple[int, int]] = field(default_factory=set)


def layout_and_route(
    graph: Graph,
    padding_x: int,
    padding_y: int,
    gap: int,
    max_label_width: int | None,
    inline_labels: bool = True,
) -> tuple[GridLayout, list[RoutedEdge]]:
    """Lay out the graph and route its edges.

    In a graph of up to ``_MAX_GAP_EDGES`` edges, a layer gap holding a
    crowded cell gets one more grid cell, as long as that leaves fewer
    crowded routes.
    """
    graph, kept = without_repeats(graph)
    layout, routed = _layout_and_route(graph, padding_x, padding_y, gap, max_label_width, inline_labels)
    for re in routed:
        re.index = kept[re.index]
    return layout, routed


def without_repeats(graph: Graph) -> tuple[Graph, list[int]]:
    """The graph with each repeat of a plain edge left out, and the index
    each kept edge has in the full graph.

    Unlabelled edges between the same two nodes that look alike draw as
    one line, however many are written. A labelled edge keeps its own
    line for its label, and a self-loop each its own loop.
    """
    seen: set[tuple] = set()
    kept: list[int] = []
    for i, e in enumerate(graph.edges):
        key = (
            e.source, e.target, e.style, e.has_arrow_start, e.has_arrow_end,
            e.arrow_type_start, e.arrow_type_end, e.source_is_subgraph, e.target_is_subgraph,
        )
        if not e.label and not e.is_self_reference:
            if key in seen:
                continue
            seen.add(key)
        kept.append(i)
    if len(kept) == len(graph.edges):
        return graph, kept
    return replace(graph, edges=[graph.edges[i] for i in kept]), kept


def _layout_and_route(
    graph: Graph,
    padding_x: int,
    padding_y: int,
    gap: int,
    max_label_width: int | None,
    inline_labels: bool,
) -> tuple[GridLayout, list[RoutedEdge]]:
    extra: dict[int, int] = {}
    layout = compute_layout(graph, padding_x, padding_y, gap, max_label_width, inline_labels=inline_labels)
    grow_gaps = len(graph.edges) <= _MAX_GAP_EDGES
    routed = route_edges(graph, layout, grow_gaps)
    for _ in range(_MAX_GAP_ROUNDS if grow_gaps else 0):
        crowded = _crowded_gaps(routed, layout, graph.direction.normalized())
        if not crowded:
            break
        grown = {g: extra.get(g, 0) + (g in crowded) for g in extra.keys() | crowded}
        next_layout = compute_layout(graph, padding_x, padding_y, gap, max_label_width, grown, inline_labels=inline_labels)
        next_routed = route_edges(graph, next_layout)
        if sum(bool(r.crowded) for r in next_routed) >= sum(bool(r.crowded) for r in routed):
            break
        extra, layout, routed = grown, next_layout, next_routed
    # A two-way line straight across a gap of one cell has room for one
    # of its arrowheads; the gap gets a cell more.
    narrow = _narrow_two_way_gaps(routed, layout, graph.direction.normalized())
    if narrow:
        extra = {g: extra.get(g, 0) + (g in narrow) for g in extra.keys() | narrow}
        layout = compute_layout(graph, padding_x, padding_y, gap, max_label_width, extra, inline_labels=inline_labels)
        routed = route_edges(graph, layout)
    lanes = _cramped_arrow_lanes(routed, layout, graph.direction.normalized().is_vertical)
    if lanes:
        layout = compute_layout(
            graph, padding_x, padding_y, gap, max_label_width, extra, lanes, inline_labels=inline_labels,
        )
        routed = route_edges(graph, layout)
    # A box that took in a line beside its nodes can reach a neighbour;
    # wider lanes keep the neighbour clear, and the routes are found again.
    for _ in range(_MAX_BOX_ROUNDS):
        wider = lanes_past_boxes(graph, layout)
        if not wider:
            break
        lanes = {lane: max(lanes.get(lane, 0), wider.get(lane, 0)) for lane in lanes.keys() | wider.keys()}
        layout = compute_layout(
            graph, padding_x, padding_y, gap, max_label_width, extra, lanes, inline_labels=inline_labels,
        )
        routed = route_edges(graph, layout)
    # A line with no reason to cross a divider between concurrent regions
    # ran on it, for want of a lane: the divider gets a lane of its own.
    apart = crossed_dividers(layout, [(re.edge.source, re.edge.target, re.occupied_cells) for re in routed])
    if apart:
        layout = compute_layout(
            graph, padding_x, padding_y, gap, max_label_width, extra, lanes,
            inline_labels=inline_labels, regions_apart=True,
        )
        routed = route_edges(graph, layout)
    # Boxes were made wide for their titles where lines were foreseen to
    # cross the title rows; where the routes cross elsewhere, they are made
    # again for where the lines are.
    cuts = drawn_title_cuts(layout, [re.draw_path for re in routed])
    if cuts is not None:
        layout = compute_layout(
            graph, padding_x, padding_y, gap, max_label_width, extra, lanes,
            inline_labels=inline_labels, title_cuts=cuts, regions_apart=apart,
        )
        routed = route_edges(graph, layout)
    # The passes above each fix what they look for and check no more. A
    # line a later pass put back on a divider gets the divider a lane of
    # its own once more, as a last round.
    if not apart and drawn_on_dividers(layout, [(re.edge.source, re.edge.target, re.draw_path) for re in routed]):
        layout = compute_layout(
            graph, padding_x, padding_y, gap, max_label_width, extra, lanes,
            inline_labels=inline_labels, title_cuts=cuts, regions_apart=True,
        )
        routed = route_edges(graph, layout)
    return layout, routed


def _cramped_arrow_lanes(
    routed: list[RoutedEdge], layout: GridLayout, vertical: bool,
) -> dict[int, int]:
    """The gap lanes too narrow for an edge that turns in them to draw its
    arrowhead apart from its corner, with the size each one needs.

    An edge runs down the middle of a lane, so turning toward its target
    from the far side of a one-character lane leaves no cell between the
    corner and the border, and the arrowhead covers the corner.
    """
    lanes: dict[int, int] = {}
    for re in routed:
        path = re.grid_path
        if not re.edge.has_arrow_end or len(path) < 3 or re.edge.is_self_reference:
            continue
        (c0, r0), (c1, r1) = path[-2], path[-1]
        across = (c1 == c0) if not vertical else (r1 == r0)
        if not across:
            continue
        lane, end = (c0, c1) if vertical else (r0, r1)
        if abs(end - lane) != 1:
            continue
        sizes = layout.col_widths if vertical else layout.row_heights
        size = sizes.get(lane, 1)
        # The edge leaves the lane toward the end: from its first half
        # into a border after it, or from its middle into one before it.
        needed = 3 if end > lane else 2
        if size < needed:
            lanes[lane] = max(lanes.get(lane, 0), needed)
    return lanes


def _crowded_gaps(
    routed: list[RoutedEdge], layout: GridLayout, direction: Direction,
) -> set[int]:
    """Indexes of the layer gaps that hold a crowded cell."""
    return _gaps_of(layout, [cell for re in routed for cell in re.crowded], direction)


def _narrow_two_way_gaps(
    routed: list[RoutedEdge], layout: GridLayout, direction: Direction,
) -> set[int]:
    """Indexes of the layer gaps a two-way edge crosses straight with less
    than a cell for each arrowhead between its boxes."""
    cells = []
    for re in routed:
        e = re.edge
        if not (e.has_arrow_start and e.has_arrow_end) or e.is_self_reference or len(re.draw_path) != 2:
            continue
        (x0, y0), (x1, y1) = re.draw_path
        if abs(x1 - x0) + abs(y1 - y0) < 3:
            (c0, r0), (c1, r1) = re.grid_path[0], re.grid_path[-1]
            cells += [(c, r) for c in range(min(c0, c1), max(c0, c1) + 1) for r in range(min(r0, r1), max(r0, r1) + 1)]
    return _gaps_of(layout, cells, direction)


def _gaps_of(layout: GridLayout, cells: list[tuple[int, int]], direction: Direction) -> set[int]:
    """Indexes of the layer gaps that hold any of the grid cells."""
    coords = layout.layer_coords
    gaps: set[int] = set()
    for col, row in cells:
        flow = row if direction.is_vertical else col
        gaps.update(
            i for i in range(len(coords) - 1)
            if coords[i] + 1 < flow < coords[i + 1] - 1
        )
    return gaps


def route_edges(graph: Graph, layout: GridLayout, find_crowded: bool = True) -> list[RoutedEdge]:
    """Route all edges in the graph, finding where each is crowded only
    when *find_crowded*."""
    direction = graph.direction.normalized()
    routed: list[RoutedEdge] = []
    vertical = direction.is_vertical
    buses = bus_edges(graph)
    bus_of = {i: key for key, idxs in buses.items() for i in idxs}
    spans = _bus_spans(graph, layout, buses, vertical)
    bus_cells: dict[BusKey, _BusCells] = {}

    # Build subgraph bounds lookup
    sg_bounds: dict[str, SubgraphBounds] = {}
    for sb in layout.subgraph_bounds:
        sg_bounds[sb.subgraph.id] = sb

    # Grid regions of each subgraph box: edges that neither start nor end
    # in a subgraph should avoid routing through its box.
    sg_regions = _compute_sg_regions(layout, sg_bounds)
    walls = _title_walls(graph, layout, sg_regions)
    corridors = _corridor_lanes(layout, sg_regions, walls, vertical)
    borders = _border_axes(layout, corridors)
    dividers = divider_walls(layout)
    facing_homes: list[tuple[RoutedEdge, set[str]]] = []

    endpoints = [_resolve_endpoints(edge, layout, sg_bounds) for edge in graph.edges]
    flows = edge_flows(graph)
    places = [_endpoint_places(edge, graph) for edge in graph.edges]
    lanes = _back_edge_lanes(graph, endpoints, flows, direction, {
        (nid, side) for nid, side in layout.loop_sides.items() if not loop_shares_lane(layout, nid)
    })
    ends = {
        i: _end_cells(src, tgt, flows[i])
        for i, (src, tgt) in enumerate(endpoints)
        if src is not None and tgt is not None and not graph.edges[i].is_self_reference
    }

    # Routed paths do not change while routing, so each edge's cell axes
    # are worked out once, the first time a later edge needs them.
    axes_by_index: dict[int, dict[tuple[int, int], bool | None]] = {}

    def cell_axes(re: RoutedEdge) -> dict[tuple[int, int], bool | None]:
        if re.index not in axes_by_index:
            axes_by_index[re.index] = _cell_axes(re)
        return axes_by_index[re.index]

    # Edges are only related when their ends share an id, so each edge
    # tests just the edges standing on one of its ids.
    edges_on: dict[str, set[int]] = {}
    for j, (src_ids, tgt_ids) in enumerate(places):
        for node_id in src_ids | tgt_ids:
            edges_on.setdefault(node_id, set()).add(j)

    # Loops are routed first. A loop on a side no other edge needs owns its
    # cells: every edge routed after it keeps off them.
    loops = self_loops(graph)
    index_of = {id(edge): i for i, edge in enumerate(graph.edges)}
    loop_edges: set[int] = set()
    owned_loops: set[int] = set()
    for nid, side in layout.loop_sides.items():
        for edge in loops[nid]:
            shared = loop_shares_lane(layout, nid)
            re = _route_self_edge(edge, layout.placements[nid], loops[nid], side, shared)
            re.index = index_of[id(edge)]
            routed.append(re)
            loop_edges.add(re.index)
            if not shared:
                owned_loops.add(re.index)

    # A subgraph's loops run out from its border, beside its box.
    box_loops = subgraph_loops(graph)
    for sg_id, edges in box_loops.items():
        if sg_id in sg_bounds:
            for edge in edges:
                re = _route_subgraph_loop(edge, sg_bounds[sg_id], edges, direction)
                re.index = index_of[id(edge)]
                routed.append(re)
                loop_edges.add(re.index)

    member_edges: list[int] = []
    order = _routing_order(graph, layout, buses)
    for pos, i in enumerate(order):
        edge = graph.edges[i]
        src, tgt = endpoints[i]

        # An invisible link (~~~) only places its nodes, so it draws nothing.
        if src is None or tgt is None or edge.style is EdgeStyle.INVISIBLE or i in loop_edges:
            continue

        if joins_own_member(graph, edge):
            member_edges.append(i)
            continue

        forbidden = _foreign_sg_cells(edge, graph, sg_regions)
        facing = _flow_facing_homes(edge, graph, src, tgt, sg_regions, direction)
        penalty = _side_exit_penalty(facing, sg_regions, direction)
        related = {
            j for node_id in places[i][0] | places[i][1] for j in edges_on[node_id]
            if _related(places[i], places[j])
        } - owned_loops
        # A line may cross a border but not run along it, except in the
        # corridor beside a home box it faces: the box grows over the line.
        held_borders = [
            cells for sg_id, (corridor, rest) in borders.items()
            for cells in ((rest,) if sg_id in facing else (corridor, rest))
        ]
        shared, crossings, blocked = _occupancy(
            [(r, r.index in related) for r in routed],
            [ends[j] for j in order[pos + 1:] if j in ends and j not in related] + held_borders,
            cell_axes,
        )
        key = bus_of.get(i)
        bus = bus_cells.setdefault(key, _BusCells()) if key else _BusCells()
        for inside, cells in walls.values():
            if edge.source not in inside and edge.target not in inside:
                blocked = blocked | cells
        for before, after, cells in dividers:
            nodes = {edge.source, edge.target}
            if not (nodes & before and nodes & after):
                blocked = blocked | cells
        re = _route_edge(
            edge, src, tgt, layout, flows[i], (shared - bus.branches) | forbidden,
            _prefer_cells(bus.preferred, penalty), crossings, blocked, find_crowded, lanes.get(i),
        )
        re.index = i
        # A gap is grown for the lines in it, not for a border.
        re.crowded -= {c for cells in held_borders for c, _ in cells}
        routed.append(re)
        facing_homes.append((re, facing))
        bus.branches.update(re.occupied_cells)
        if key and _misalignment(edge, layout, vertical):
            if not bus.preferred:
                bus.preferred.update(_bus_lane(re.grid_path, spans[key], vertical))
            bus.preferred.update(re.occupied_cells)

    routed.sort(key=lambda re: re.index)
    _attach_to_boxes(routed, layout)
    _step_off_four_way_splits(routed, layout, vertical, bus_of)
    _fit_boxes_to_corridors(facing_homes, layout, sg_bounds, corridors, vertical)
    for i in member_edges:
        re = _route_member_edge(graph.edges[i], layout, sg_bounds, sg_regions, direction)
        if re is not None:
            re.index = i
            routed.append(re)
    routed.sort(key=lambda re: re.index)

    # Snap subgraph-endpoint edges onto the subgraph border so they
    # attach to the box, not to the inner node used for routing.
    for re in routed:
        edge = re.edge
        if re.index in member_edges:
            continue
        if edge.source_is_subgraph and edge.source in sg_bounds:
            re.start_dir = _clip_endpoint_to_box(re.draw_path, sg_bounds[edge.source], True) or re.start_dir
        if edge.target_is_subgraph and edge.target in sg_bounds:
            re.end_dir = _clip_endpoint_to_box(re.draw_path, sg_bounds[edge.target], False) or re.end_dir

    # Post-process: spread edges that share the same target endpoint so
    # arrows don't overlap on the same cell.  Start points are NOT spread
    # because edges diverge naturally from a shared T-junction, and
    # spreading the start creates jog segments at the border that produce
    # ┼ artifacts when the jog crosses the node border characters.
    _parallel_lanes(routed, graph, layout, vertical)
    _spread_shared_endpoints(routed, layout, sg_bounds, bus_of)
    _nest_arrivals(routed, layout)
    _split_unlike_departures(routed, layout, vertical)
    _keep_runs_off_titles(routed, layout)
    # Lines that meet at an end share one arrowhead there.
    ends = Counter(point for re in routed if len(re.draw_path) > 1 for point in (re.draw_path[0], re.draw_path[-1]))
    for re in routed:
        if not re.edge.is_self_reference:
            re.draw_path[:] = [p for k, p in enumerate(re.draw_path) if k == 0 or p != re.draw_path[k - 1]]
        if len(re.draw_path) > 1 and ends[re.draw_path[0]] == 1 and ends[re.draw_path[-1]] == 1:
            _square_up(re, layout)

    return routed


_OUT = {
    AttachDir.TOP: (0, -1), AttachDir.BOTTOM: (0, 1), AttachDir.LEFT: (-1, 0), AttachDir.RIGHT: (1, 0),
}


def malformed(re: RoutedEdge) -> bool:
    """Whether a line's path cannot be drawn as it should be: a segment
    that is not level or upright, a point repeated, or an end with an
    arrowhead whose last segment has no cell for it apart from its corner."""
    path = re.draw_path
    if len(path) < 2:
        return False
    for (x0, y0), (x1, y1) in zip(path, path[1:]):
        if (x0 == x1) == (y0 == y1):
            return True
    if re.edge.is_self_reference or len(path) < 3:
        return False
    span = lambda a, b: abs(a[0] - b[0]) + abs(a[1] - b[1])  # noqa: E731
    return (re.edge.has_arrow_end and span(path[-2], path[-1]) < 2) or (
        re.edge.has_arrow_start and span(path[0], path[1]) < 2
    )


def _square_up(re: RoutedEdge, layout: GridLayout) -> None:
    """Route a line whose path is malformed plainly again: out of each end
    square to its side for two cells, and between those with one corner,
    on whichever side keeps the ends whole, crosses no box and runs along
    no subgraph's border. A line too short at an end keeps its path where
    no plain one is clean; a line with a slanted segment, which cannot be
    drawn, takes one anyway."""
    if not malformed(re) or re.edge.is_self_reference:
        return
    start, end = re.draw_path[0], re.draw_path[-1]
    (dx0, dy0), (dx1, dy1) = _OUT[re.start_dir], _OUT[re.end_dir]
    s1, e1 = (start[0] + 2 * dx0, start[1] + 2 * dy0), (end[0] + 2 * dx1, end[1] + 2 * dy1)
    tries = [_corners([start, s1, corner, e1, end]) for corner in ((s1[0], e1[1]), (e1[0], s1[1]))]
    boxes = [
        (p.draw_x, p.draw_y, p.draw_x + p.draw_width - 1, p.draw_y + p.draw_height - 1)
        for p in layout.placements.values()
    ]

    def along_border(a: tuple[int, int], b: tuple[int, int]) -> bool:
        return any(
            (a[1] == b[1] and a[1] in (sb.y, sb.y + sb.height - 1)
             and max(min(a[0], b[0]), sb.x) < min(max(a[0], b[0]), sb.x + sb.width - 1))
            or (a[0] == b[0] and a[0] in (sb.x, sb.x + sb.width - 1)
                and max(min(a[1], b[1]), sb.y) < min(max(a[1], b[1]), sb.y + sb.height - 1))
            for sb in layout.subgraph_bounds
        )

    def square_at_ends(path: list[tuple[int, int]]) -> bool:
        # Dropping a back-and-forth can leave a path that starts along its
        # box's side instead of out of it.
        step = lambda a, b: ((b[0] > a[0]) - (b[0] < a[0]), (b[1] > a[1]) - (b[1] < a[1]))  # noqa: E731
        return step(path[0], path[1]) == (dx0, dy0) and step(path[-2], path[-1]) == (-dx1, -dy1)

    def clean(path: list[tuple[int, int]]) -> bool:
        cells = _draw_cells(path)
        return (
            len(path) > 1 and square_at_ends(path)
            and not malformed(replace(re, draw_path=path))
            and all(x >= 0 and y >= 0 for x, y in cells)
            and not any(x0 < x < x1 and y0 < y < y1 for x, y in cells for x0, y0, x1, y1 in boxes)
            and not any(along_border(a, b) for a, b in zip(path, path[1:]))
        )

    slanted = any((a[0] == b[0]) == (a[1] == b[1]) for a, b in zip(re.draw_path, re.draw_path[1:]))
    path = next((path for path in tries if clean(path)), tries[0] if slanted else None)
    if path is not None:
        re.draw_path[:] = path


def _corners(points: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """The points with repeats left out, and those on a straight run
    between their neighbours, which are no corners."""
    path: list[tuple[int, int]] = []
    for point in points:
        if not path or point != path[-1]:
            path.append(point)
    k = 1
    while k < len(path) - 1:
        (x0, y0), (x2, y2) = path[k - 1], path[k + 1]
        if x0 == path[k][0] == x2 or y0 == path[k][1] == y2:
            del path[k]
            k = max(k - 1, 1)
        else:
            k += 1
    return path


def _route_member_edge(
    edge: Edge,
    layout: GridLayout,
    sg_bounds: dict[str, SubgraphBounds],
    sg_regions: dict[str, tuple[int, int, int, int]],
    direction: Direction,
) -> RoutedEdge | None:
    """A short straight line between a subgraph's border and a node inside
    it, on the nearest side where it crosses no other box, border or title.

    It leaves the subgraph's border toward the node, or the node toward
    the border, so the edge reads as going in or out of the subgraph. A
    two-way line is a cell longer, for an arrowhead at each end. Its grid
    path runs from the subgraph's border lane to the node's side.
    """
    into_member = edge.source_is_subgraph
    sb = sg_bounds.get(edge.source if into_member else edge.target)
    p = layout.placements.get(edge.target if into_member else edge.source)
    region = sg_regions.get(sb.subgraph.id) if sb else None
    if sb is None or p is None or region is None:
        return None
    cx, cy = p.draw_x + p.draw_width // 2, p.draw_y + p.draw_height // 2
    right, bottom = sb.x + sb.width - 1, sb.y + sb.height - 1
    col, row = p.grid.col, p.grid.row
    min_col, max_col, min_row, max_row = region
    # (border point, box point, side of the box, grid border, grid side),
    # flow side first.
    sides = [
        ((cx, sb.y), (cx, p.draw_y), AttachDir.TOP, (col, min_row), (col, row - 1)),
        ((sb.x, cy), (p.draw_x, cy), AttachDir.LEFT, (min_col, row), (col - 1, row)),
        ((cx, bottom), (cx, p.draw_y + p.draw_height - 1), AttachDir.BOTTOM, (col, max_row), (col, row + 1)),
        ((right, cy), (p.draw_x + p.draw_width - 1, cy), AttachDir.RIGHT, (max_col, row), (col + 1, row)),
    ]
    if not direction.is_vertical:
        sides[0], sides[1], sides[2], sides[3] = sides[1], sides[0], sides[3], sides[2]
    if not into_member:
        sides = sides[2:] + sides[:2]
    least = 3 if edge.has_arrow_start and edge.has_arrow_end else 2
    title = (sb.title_row, sb.x + 1, sb.x + 2 + len(sb.subgraph.label))
    # The boxes that hold the member, this one's parents and the boxes
    # between its border and the member, are crossed or run inside; their
    # titles and dividers are kept off.
    holders = [b for b in layout.subgraph_bounds if p.node_id in _sg_member_ids(b.subgraph)]
    boxes = [
        (o.draw_x, o.draw_y, o.draw_x + o.draw_width - 1, o.draw_y + o.draw_height - 1)
        for nid, o in layout.placements.items() if nid != p.node_id
    ] + [
        (b.x, b.y, b.x + b.width - 1, b.y + b.height - 1)
        for b in layout.subgraph_bounds if b not in holders
    ] + [
        (b.x + 1, b.title_row, b.x + 2 + len(b.subgraph.label), b.title_row)
        for b in holders if b is not sb and b.subgraph.label
    ] + [
        (at, b.y, at, b.y + b.height - 1) if upright else (b.x, at, b.x + b.width - 1, at)
        for b in holders for upright, at in b.dividers
    ]

    def clear(a: tuple[int, int], b: tuple[int, int], length: int, past_title: bool) -> bool:
        (x0, y0), (x1, y1) = a, b
        lo_x, hi_x, lo_y, hi_y = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
        if hi_x - lo_x + hi_y - lo_y < length:
            return False
        if not past_title and lo_y <= title[0] <= hi_y and title[1] <= lo_x and hi_x <= title[2]:
            return False
        return not any(
            lo_x <= bx1 and bx0 <= hi_x and lo_y <= by1 and by0 <= hi_y
            for bx0, by0, bx1, by1 in boxes
        )

    # Where no other side is open, the line crosses the title's row and the
    # title moves beside it; where none is long enough for two arrowheads,
    # it is drawn with room for one.
    open_sides: list = []
    for length, past_title in ((least, False), (least, True), (2, False), (2, True)):
        open_sides = open_sides or [side for side in sides if clear(side[0], side[1], length, past_title)]
    if not open_sides:
        return _route_member_edge_around(edge, layout, sb, [s[2:] for s in sides], into_member)
    border, box, side, grid_border, grid_box = min(
        open_sides, key=lambda s: abs(s[0][0] - s[1][0]) + abs(s[0][1] - s[1][1]),
    )
    away = {AttachDir.TOP: AttachDir.BOTTOM, AttachDir.BOTTOM: AttachDir.TOP,
            AttachDir.LEFT: AttachDir.RIGHT, AttachDir.RIGHT: AttachDir.LEFT}[side]
    path = [border, box] if into_member else [box, border]
    grid_path = [grid_border, grid_box] if into_member else [grid_box, grid_border]
    (c0, r0), (c1, r1) = grid_path
    return RoutedEdge(
        edge=edge,
        grid_path=grid_path,
        draw_path=path,
        start_dir=away if into_member else side,
        end_dir=side if into_member else away,
        label=edge.label,
        occupied_cells={
            (c, r) for c in range(min(c0, c1), max(c0, c1) + 1) for r in range(min(r0, r1), max(r0, r1) + 1)
        },
    )


def _route_member_edge_around(
    edge: Edge,
    layout: GridLayout,
    sb: SubgraphBounds,
    sides: list[tuple[AttachDir, tuple[int, int], tuple[int, int]]],
    into_member: bool,
) -> RoutedEdge | None:
    """A line between a subgraph's border and a member that every side of
    the member has something in the way of: the shortest route round the
    boxes from the member's side to the border's lane, ending on the border."""
    best = None
    for side, grid_border, grid_box in sides:
        found = find_path(*grid_box, *grid_border, layout.is_free)
        if found and (best is None or len(found) < len(best[0])):
            best = (found, side)
    if best is None:
        return None
    found, side = best
    grid_path = simplify_path(found)
    path = [layout.grid_to_draw_center(c, r) for c, r in grid_path]
    # The line leaves the member's side square to it, for its end to move
    # onto the drawn box.
    if len(path) > 1 and (path[0][0] == path[1][0]) != (side in (AttachDir.TOP, AttachDir.BOTTOM)):
        path.insert(0, path[0])
    x, y = path[-1]
    at = {
        AttachDir.TOP: (x, sb.y), AttachDir.BOTTOM: (x, sb.y + sb.height - 1),
        AttachDir.LEFT: (sb.x, y), AttachDir.RIGHT: (sb.x + sb.width - 1, y),
    }[side]
    if len(path) > 1 and (path[-2][0] == x) == (at[0] == x):
        path[-1] = at
    else:
        path.append(at)
    away = {AttachDir.TOP: AttachDir.BOTTOM, AttachDir.BOTTOM: AttachDir.TOP,
            AttachDir.LEFT: AttachDir.RIGHT, AttachDir.RIGHT: AttachDir.LEFT}[side]
    re = RoutedEdge(
        edge=edge, grid_path=grid_path, draw_path=path, start_dir=side, end_dir=away,
        label=edge.label, occupied_cells=set(found),
    )
    if into_member:
        re.grid_path.reverse()
        re.draw_path.reverse()
        re.start_dir, re.end_dir = away, side
    _attach_to_boxes([re], layout)
    return re


def _attach_to_boxes(routed: list[RoutedEdge], layout: GridLayout) -> None:
    """Move each end of a path from its node's grid border onto the drawn
    box, which can be smaller than its grid cells. The end moves along the
    path's first or last segment, so the segment only grows."""
    for re in routed:
        path = re.draw_path
        if len(path) < 2:
            continue
        for index, node_id, is_sg, side in (
            (0, re.edge.source, re.edge.source_is_subgraph, re.start_dir),
            (-1, re.edge.target, re.edge.target_is_subgraph, re.end_dir),
        ):
            p = layout.placements.get(node_id)
            if p is None or is_sg:
                continue
            x, y = path[index]
            if side is AttachDir.LEFT:
                x = p.draw_x
            elif side is AttachDir.RIGHT:
                x = p.draw_x + p.draw_width - 1
            elif side is AttachDir.TOP:
                y = p.draw_y
            else:
                y = p.draw_y + p.draw_height - 1
            path[index] = (x, y)


def _split_unlike_departures(routed: list[RoutedEdge], layout: GridLayout, vertical: bool) -> None:
    """Give edges that leave one point but look different there (dotted
    beside solid, two-way beside one-way) their own exits along the border,
    so no edge is drawn on another's trunk.

    The look that turns soonest keeps the point. Each other
    look moves its start and first corner a step toward the side it turns
    to, which only shortens its run along the gap, unless the new first
    run would touch another edge.
    """
    leaving: dict[tuple[int, int], dict[tuple, list[RoutedEdge]]] = {}
    for re in routed:
        e = re.edge
        if len(re.draw_path) >= 2 and not e.is_self_reference and not e.source_is_subgraph:
            look = (e.style, e.has_arrow_start, e.arrow_type_start)
            leaving.setdefault(re.draw_path[0], {}).setdefault(look, []).append(re)
    if all(len(by_look) < 2 for by_look in leaving.values()):
        return

    along = 0 if vertical else 1
    drawn: dict[tuple[int, int], set[int]] = {}
    for re in routed:
        for cell in _draw_cells(re.draw_path):
            drawn.setdefault(cell, set()).add(re.index)

    def side_and_reach(lane: list[RoutedEdge], point: tuple[int, int]) -> tuple[int, int] | None:
        if any(len(re.draw_path) == 2 for re in lane):
            return None
        sides = {
            (re.draw_path[2][along] > re.draw_path[1][along]) - (re.draw_path[2][along] < re.draw_path[1][along])
            for re in lane
        }
        side = sides.pop()
        if sides or side == 0:
            return None
        return side, min(abs(re.draw_path[2][along] - point[along]) for re in lane)

    for point, by_look in leaving.items():
        if len(by_look) < 2:
            continue
        lanes = sorted(by_look.values(), key=lambda lane: (side_and_reach(lane, point) or (0, 0))[1])
        placement = layout.placements.get(lanes[0][0].edge.source)
        if placement is None:
            continue
        lo, hi = (
            (placement.draw_x + 1, placement.draw_x + placement.draw_width - 2) if vertical
            else (placement.draw_y + 1, placement.draw_y + placement.draw_height - 2)
        )
        taken = {point[along]}
        for lane in lanes[1:]:
            move = side_and_reach(lane, point)
            if move is None:
                continue
            side, reach = move
            own = {re.index for re in lane}

            def moved(path: list[tuple[int, int]], spot: int) -> list[tuple[int, int]]:
                out = [list(path[0]), list(path[1])]
                for xy in out:
                    xy[along] = spot
                return [(x, y) for x, y in out]

            def clear(spot: int) -> bool:
                return all(
                    drawn.get(cell, set()) <= own
                    for re in lane for cell in _draw_cells(moved(re.draw_path, spot))
                )

            spot = next(
                (point[along] + side * step for step in (2, 1, 3, 4)
                 if step < reach and lo <= point[along] + side * step <= hi
                 and point[along] + side * step not in taken and clear(point[along] + side * step)),
                None,
            )
            if spot is None:
                continue
            taken.add(spot)
            for re in lane:
                re.draw_path[:2] = moved(re.draw_path, spot)


_OUTWARD = {AttachDir.LEFT: -1, AttachDir.RIGHT: 1, AttachDir.TOP: -1, AttachDir.BOTTOM: 1}


def _nest_arrivals(routed: list[RoutedEdge], layout: GridLayout) -> None:
    """Give each edge that turns into one side of a box its own last turn,
    so edges that reach that side from the same direction nest instead of
    sharing a line.

    An edge whose slot is farther from the direction the edges come from
    turns toward the box farther out, so each L shape sits inside the one
    before it. Only the last turn moves, within the gap in front of the
    side, and only when every moved line stays clear of boxes and of other
    edges except where it crosses one.
    """
    groups: dict[tuple[str, AttachDir, int], dict[tuple[int, int], list[RoutedEdge]]] = {}
    for re in routed:
        path, e = re.draw_path, re.edge
        if len(path) < 4 or e.is_self_reference or e.target_is_subgraph:
            continue
        across = 0 if re.end_dir in (AttachDir.LEFT, AttachDir.RIGHT) else 1
        along = 1 - across
        (a, b, c, d) = path[-4:]
        if not (a[along] == b[along] and b[across] == c[across] and c[along] == d[along] != b[along]):
            continue
        come = (b[along] > c[along]) - (b[along] < c[along])
        groups.setdefault((e.target, re.end_dir, come), {}).setdefault(d, []).append(re)
    groups = {key: lanes for key, lanes in groups.items() if len(lanes) > 1}
    if not groups:
        return

    # The boxes and the other edges' runs by row and by column, gathered
    # the first time two arrivals are found sharing a line.
    boxes: dict[int, list[tuple[int, int]]] = {}
    runs: tuple[dict[int, list], dict[int, list]] = ({}, {})

    def index(re: RoutedEdge, add: bool) -> None:
        for (x0, y0), (x1, y1) in zip(re.draw_path, re.draw_path[1:]):
            lines, at, lo, hi = (runs[0], y0, x0, x1) if y0 == y1 else (runs[1], x0, y0, y1)
            if add:
                lines.setdefault(at, []).append((min(lo, hi), max(lo, hi), re))
            else:
                lines[at] = [run for run in lines[at] if run[2] is not re]

    for (_, side, come), by_slot in groups.items():
        across = 0 if side in (AttachDir.LEFT, AttachDir.RIGHT) else 1
        along = 1 - across
        lanes = list(by_slot.values())
        if any(len({tuple(re.draw_path[-3:]) for re in lane}) > 1 for lane in lanes):
            continue
        tails = [_draw_cells(lane[0].draw_path[-4:]) for lane in lanes]
        if not any(tails[i] & tails[j] for i in range(len(lanes)) for j in range(i)):
            continue
        if not boxes:
            for p in layout.placements.values():
                for y in range(p.draw_y, p.draw_y + p.draw_height):
                    boxes.setdefault(y, []).append((p.draw_x, p.draw_x + p.draw_width - 1))
            for re in routed:
                index(re, True)
        # Nearest the box first: the slot nearest the side the edges come from.
        lanes.sort(key=lambda lane: -come * lane[0].draw_path[-1][along])
        own = {id(re) for lane in lanes for re in lane}

        def taken(cell: tuple[int, int], axis: bool | None) -> bool:
            """Whether a line running *axis* (True across, False up and
            down, None turning) may not be drawn on the cell: a box, a
            subgraph border it does not cross straight over, or another
            line it does not cross straight over."""
            x, y = cell
            if any(x0 <= x <= x1 for x0, x1 in boxes.get(y, ())):
                return True
            for sb in layout.subgraph_bounds:
                x0, y0, x1, y1 = sb.x, sb.y, sb.x + sb.width - 1, sb.y + sb.height - 1
                if axis is not True and x in (x0, x1) and y0 <= y <= y1:
                    return True
                if axis is not False and y in (y0, y1) and x0 <= x <= x1:
                    return True
            for horizontal, lines, at, pos in ((True, runs[0], y, x), (False, runs[1], x, y)):
                for lo, hi, re in lines.get(at, ()):
                    if id(re) in own or not lo <= pos <= hi:
                        continue
                    if axis is not (not horizontal) or pos in (lo, hi) or cell in _arrowheads(re.draw_path):
                        return True
            return False

        moved = _nested_tails([lane[0].draw_path for lane in lanes], _OUTWARD[side], across, taken)
        for lane, path in zip(lanes, moved or ()):
            for re in lane:
                index(re, False)
                re.draw_path[-3:] = path[-3:]
                index(re, True)


def _arrowheads(path: list[tuple[int, int]]) -> tuple[tuple[int, int], tuple[int, int]]:
    """The cells beside a path's ends, where its arrowheads may stand."""
    (x0, y0), (x1, y1) = path[0], path[1]
    (x2, y2), (x3, y3) = path[-1], path[-2]
    return (
        (x0 + (x1 > x0) - (x1 < x0), y0 + (y1 > y0) - (y1 < y0)),
        (x2 + (x3 > x2) - (x3 < x2), y2 + (y3 > y2) - (y3 < y2)),
    )


def _nested_tails(
    paths: list[list[tuple[int, int]]],
    out: int,
    across: int,
    taken: Callable[[tuple[int, int], bool | None], bool],
) -> list[list[tuple[int, int]]] | None:
    """The paths with their last turns moved out from the box one after the
    other, nearest first, the first way that keeps every moved line clear;
    None when no way does.

    Each path ends in a run along the flow into the box, after a run across
    it and the run that comes to it. The moved lines keep off what *taken*
    says, but on cells the path held before, and meet each other only
    straight across where both run straight.
    """
    along = 1 - across
    border = paths[0][-1][across]
    farthest = max(abs(path[-2][across] - border) for path in paths)

    def at(a: int, b: int) -> tuple[int, int]:
        return (a, b) if across == 0 else (b, a)

    # The run into the turn and the run into the box lie across the gap:
    # True when that is horizontally.
    run = across == 0
    held = [_draw_cells(path) for path in paths]
    # How far each path's run into its turn goes clear, in cells past its start.
    reach = [0] * len(paths)
    fits: dict[tuple[int, int], bool] = {}

    def fit(k: int, spot: int) -> bool:
        if (k, spot) in fits:
            return fits[k, spot]
        path, before = paths[k], held[k]

        def clear(cell: tuple[int, int], axis: bool | None) -> bool:
            return cell in before or not taken(cell, axis)

        start, row, slot = path[-4][across], path[-4][along], path[-1][along]
        step = (path[-2][across] > start) - (path[-2][across] < start)
        t = (spot - start) * step
        ok = t > 0
        while ok and reach[k] < t - 1 and clear(at(start + step * (reach[k] + 1), row), run):
            reach[k] += 1
        ok = ok and reach[k] >= t - 1 and clear(at(spot, row), None) and clear(at(spot, slot), None)
        lo, hi = sorted((row, slot))
        ok = ok and all(clear(at(spot, b), not run) for b in range(lo + 1, hi))
        far = (spot - border) * out
        ok = ok and clear(at(border + out, slot), None) and all(
            clear(at(border + out * j, slot), run) for j in range(2, far)
        )
        fits[k, spot] = ok
        return ok

    for step in (2, 1):
        for near in range(2, farthest + 1):
            spots = [border + out * (near + k * step) for k in range(len(paths))]
            if not all(fit(k, spot) for k, spot in enumerate(spots)):
                continue
            moved = []
            for path, spot in zip(paths, spots):
                path = list(path)
                path[-3], path[-2] = at(spot, path[-3][along]), at(spot, path[-2][along])
                moved.append(path)
            if _apart([path[-4:] for path in moved]):
                return moved
    return None


def _apart(tails: list[list[tuple[int, int]]]) -> bool:
    """Whether paths of three runs into a box meet only straight across,
    away from each one's corners, ends and arrowhead."""
    runs = [list(zip(tail, tail[1:])) for tail in tails]
    stops = [{*tail, _arrowheads(tail)[1]} for tail in tails]
    for i in range(len(tails)):
        for j in range(i):
            for (a, b) in runs[i]:
                for (c, d) in runs[j]:
                    meet = _meeting(a, b, c, d)
                    if meet is False or meet is not None and (meet in stops[i] or meet in stops[j]):
                        return False
    return True


def _meeting(
    a: tuple[int, int], b: tuple[int, int], c: tuple[int, int], d: tuple[int, int],
) -> tuple[int, int] | bool | None:
    """Where straight runs a-b and c-d cross; False when they overlap
    lengthwise; None when they do not meet."""
    (ax0, ax1), (ay0, ay1) = sorted((a[0], b[0])), sorted((a[1], b[1]))
    (cx0, cx1), (cy0, cy1) = sorted((c[0], d[0])), sorted((c[1], d[1]))
    if ax1 < cx0 or cx1 < ax0 or ay1 < cy0 or cy1 < ay0:
        return None
    if (ay0 == ay1) == (cy0 == cy1):
        return False
    return (cx0, ay0) if ay0 == ay1 else (ax0, cy0)


def _draw_cells(path: list[tuple[int, int]]) -> set[tuple[int, int]]:
    cells: set[tuple[int, int]] = set()
    for (x1, y1), (x2, y2) in zip(path, path[1:]):
        for x in range(min(x1, x2), max(x1, x2) + 1):
            for y in range(min(y1, y2), max(y1, y2) + 1):
                cells.add((x, y))
    return cells


def _keep_runs_off_titles(routed: list[RoutedEdge], layout: GridLayout) -> None:
    """Move a horizontal run off the borders and title row of each
    subgraph box it passes over.

    A layer gap is one grid row however many lines it spans, and a run is
    drawn on the row's middle line. When the gap holds a box's top border
    and title, that middle line is the title row; below a box it can be
    the bottom border. The run moves to the nearest other line of its
    grid row, so the vertical lines it joins only change length.
    """
    if not layout.subgraph_bounds:
        return
    spans: list[range] = []
    top = layout.offset_y
    for r in range(max(layout.row_heights, default=0) + 1):
        spans.append(range(top, top + layout.row_heights.get(r, 1)))
        top += layout.row_heights.get(r, 1)

    for re in routed:
        path = re.draw_path
        for k in range(1, len(path) - 2):
            (x0, y), (x1, y1) = path[k], path[k + 1]
            if y != y1:
                continue
            lo, hi = min(x0, x1), max(x0, x1)
            header = {
                line
                for sb in layout.subgraph_bounds
                if sb.x <= hi and lo <= sb.x + sb.width - 1
                for line in (sb.y, sb.title_row, sb.y + sb.height - 1)
            }
            span = next((s for s in spans if y in s), None)
            if y not in header or span is None:
                continue
            free = [line for line in span if line not in header]
            if free:
                moved = min(free, key=lambda line: (abs(line - y), line < y))
                path[k], path[k + 1] = (x0, moved), (x1, moved)


_Places = tuple[frozenset[str], frozenset[str]]


def _endpoint_places(edge: Edge, graph: Graph) -> _Places:
    """The ids each end of an edge stands on. A subgraph end stands on its
    members too, since it is routed from one of their cells."""
    def place(endpoint: str, is_sg: bool) -> frozenset[str]:
        ids = {endpoint}
        stack = [graph.find_subgraph_by_id(endpoint)] if is_sg else []
        while stack:
            sg = stack.pop()
            if sg:
                ids.update(sg.node_ids)
                stack.extend(sg.children)
        return frozenset(ids)

    return (
        place(edge.source, edge.source_is_subgraph),
        place(edge.target, edge.target_is_subgraph),
    )


def _related(a: _Places, b: _Places) -> bool:
    """Edges that may share cells: a fan-out trunk, a fan-in trunk, or the
    two directions of one link."""
    (a_src, a_tgt), (b_src, b_tgt) = a, b
    return bool(a_src & b_src or a_tgt & b_tgt or (a_src & b_tgt and a_tgt & b_src))


def _end_cells(
    src: NodePlacement, tgt: NodePlacement, direction: Direction,
) -> list[tuple[tuple[int, int], bool]]:
    """The cells just outside an edge's preferred attachment points, each
    with whether the edge runs horizontally there."""
    (s_dir, t_dir), _ = attach_sides(src, tgt, direction)
    cells = []
    for placement, attach in ((src, s_dir), (tgt, t_dir)):
        c, r = _get_attach_point(placement, attach)
        dc, dr = c - placement.grid.col, r - placement.grid.row
        cells.append(((c + dc, r + dr), dr == 0))
    return cells


def _occupancy(
    routed: list[tuple[RoutedEdge, bool]],
    pending_ends: list[list[tuple[tuple[int, int], bool]]],
    cell_axes: Callable[[RoutedEdge], dict[tuple[int, int], bool | None]] | None = None,
) -> tuple[set[tuple[int, int]], dict[tuple[int, int], bool], set[tuple[int, int]]]:
    """Split the cells routed edges hold into what the next edge may share
    (those related to it), what it may only cross, and what it must avoid.

    An unrelated edge's straight run can be crossed; its corners and ends
    cannot. The cells where unrouted unrelated edges will leave or reach
    their nodes are held the same way, so this edge does not turn in them.
    ``cell_axes`` lets the caller reuse each routed edge's axes.
    """
    shared: set[tuple[int, int]] = set()
    crossings: dict[tuple[int, int], bool] = {}
    blocked: set[tuple[int, int]] = set()
    axes_of = cell_axes or _cell_axes

    held = []
    for other, related in routed:
        if related:
            shared.update(other.occupied_cells)
        else:
            held.append(axes_of(other).items())
    held.extend(pending_ends)
    for cell, horizontal in chain.from_iterable(held):
        if horizontal is None or crossings.setdefault(cell, horizontal) != horizontal:
            blocked.add(cell)
    for cell in blocked:
        crossings.pop(cell, None)
    return shared, crossings, blocked


def _cell_axes(re: RoutedEdge) -> dict[tuple[int, int], bool | None]:
    if re.edge.is_self_reference:
        return {cell: None for cell in re.occupied_cells}
    return _path_axes(re.grid_path)


def _path_axes(path: list[tuple[int, int]]) -> dict[tuple[int, int], bool | None]:
    """Each cell of a path: True where it runs straight horizontally, False
    straight vertically, None at its ends and corners."""
    cells = [path[0]]
    for (c0, r0), (c1, r1) in zip(path, path[1:]):
        dc, dr = (c1 > c0) - (c1 < c0), (r1 > r0) - (r1 < r0)
        while cells[-1] != (c1, r1):
            cells.append((cells[-1][0] + dc, cells[-1][1] + dr))
    axes: dict[tuple[int, int], bool | None] = {cells[0]: None, cells[-1]: None}
    for prev, cell, nxt in zip(cells, cells[1:], cells[2:]):
        straight = cell[0] - prev[0] == nxt[0] - cell[0] and cell[1] - prev[1] == nxt[1] - cell[1]
        axes[cell] = (prev[1] == cell[1]) if straight else None
    return axes


def _routing_order(graph: Graph, layout: GridLayout, buses: dict[BusKey, list[int]]) -> list[int]:
    vertical = graph.direction.normalized().is_vertical

    def misalignment(i: int) -> int:
        return _misalignment(graph.edges[i], layout, vertical)

    order = list(range(len(graph.edges)))
    for indexes in buses.values():
        straightest_first = sorted(indexes, key=lambda i: (misalignment(i), i))
        for slot, i in zip(indexes, straightest_first):
            order[slot] = i
    return order


def _exits_by_cell(paths: list[list[tuple[int, int]]]) -> dict[tuple[int, int], set[tuple[int, int]]]:
    exits: dict[tuple[int, int], set[tuple[int, int]]] = {}
    for path in paths:
        for (c0, r0), (c1, r1) in zip(path, path[1:]):
            dc, dr = (c1 > c0) - (c1 < c0), (r1 > r0) - (r1 < r0)
            c, r = c0, r0
            while (c, r) != (c1, r1):
                exits.setdefault((c, r), set()).add((dc, dr))
                c, r = c + dc, r + dr
                exits.setdefault((c, r), set()).add((-dc, -dr))
    return exits


def _step_off_four_way_splits(
    routed: list[RoutedEdge], layout: GridLayout, vertical: bool, bus_of: dict[int, BusKey],
) -> None:
    """Where three or more lines leaving one node, or merging into one
    fan-in trunk, meet in a ``┼`` that reads as a crossing, move the line
    that runs straight through that cell aside, so the junction becomes a
    ``┴┬`` pair. A fan-in's line moves at its start, keeping the shared
    arrow."""
    groups: dict[tuple[bool, str | BusKey], list[RoutedEdge]] = {}
    for re in routed:
        if not re.edge.is_self_reference:
            groups.setdefault((False, re.edge.source), []).append(re)
        key = bus_of.get(re.index)
        if key and key.fan_in:
            groups.setdefault((True, key), []).append(re)
    for (fan_in, _), lines in groups.items():
        if len(lines) < 3:
            continue
        exits_per_line = [_exits_by_cell([re.grid_path]) for re in lines]
        for cell, exits in _exits_by_cell([re.grid_path for re in lines]).items():
            straight_through = sum(
                len(own.get(cell, ())) == 2 and _is_straight(own[cell]) for own in exits_per_line
            )
            is_crossing = straight_through >= 2
            if len(exits) == 4 and not is_crossing:
                x, y = layout.grid_to_draw_center(*cell)
                for re in lines:
                    path = re.draw_path[::-1] if fan_in else re.draw_path
                    box = layout.placements.get(re.edge.source if fan_in else re.edge.target)
                    if _step_aside(path, x, y, vertical, box):
                        re.draw_path[:] = path[::-1] if fan_in else path
                        break


def _is_straight(exits: set[tuple[int, int]]) -> bool:
    (a, b), (c, d) = exits
    return (a, b) == (-c, -d)


def _step_aside(
    path: list[tuple[int, int]], x: int, y: int, vertical: bool, box: NodePlacement | None,
) -> bool:
    """Move the run of *path* through (x, y) one cell aside, toward a side
    where its end still meets *box* between the box's corners."""
    for k, ((x0, y0), (x1, y1)) in enumerate(zip(path, path[1:])):
        through = (x0 == x1 == x and min(y0, y1) < y < max(y0, y1)) if vertical else (
            y0 == y1 == y and min(x0, x1) < x < max(x0, x1))
        if not through:
            continue
        for step in (1, -1):
            side = (x + step, y) if vertical else (x, y + step)
            end = (x1 + step, y1) if vertical else (x1, y1 + step)
            if k + 2 == len(path) and box is not None and not (
                box.draw_x < end[0] < box.draw_x + box.draw_width - 1 if vertical
                else box.draw_y < end[1] < box.draw_y + box.draw_height - 1
            ):
                continue
            path[k + 1:k + 2] = [(x, y), side, end]
            return True
        return False
    return False


def _misalignment(edge: Edge, layout: GridLayout, vertical: bool) -> int:
    src = layout.placements.get(edge.source)
    tgt = layout.placements.get(edge.target)
    if not src or not tgt:
        return 0
    if vertical:
        return abs(tgt.grid.col - src.grid.col)
    return abs(tgt.grid.row - src.grid.row)


def _bus_spans(
    graph: Graph, layout: GridLayout, buses: dict[BusKey, list[int]], vertical: bool,
) -> dict[BusKey, tuple[int, int]]:
    """The cross-flow extent of each bus, from its shared node to the
    farthest of its other ends."""
    spans: dict[BusKey, tuple[int, int]] = {}
    for key, indexes in buses.items():
        hub = layout.placements.get(key.hub)
        if not hub:
            continue
        a = hub.grid.col if vertical else hub.grid.row
        lo, hi = a, a
        for i in indexes:
            edge = graph.edges[i]
            other = layout.placements.get(edge.source if key.fan_in else edge.target)
            if other:
                b = other.grid.col if vertical else other.grid.row
                lo, hi = min(lo, b), max(hi, b)
        spans[key] = (lo, hi)
    return spans


def _bus_lane(path: list[tuple[int, int]], span: tuple[int, int], vertical: bool) -> set[tuple[int, int]]:
    for (c1, r1), (c2, r2) in zip(path, path[1:]):
        if vertical and r1 == r2 and c1 != c2:
            return {(c, r1) for c in range(span[0], span[1] + 1)}
        if not vertical and c1 == c2 and r1 != r2:
            return {(c1, r) for r in range(span[0], span[1] + 1)}
    return set()


def _prefer_cells(
    cells: set[tuple[int, int]], penalty: Callable[[int, int], float] | None,
) -> Callable[[int, int], float] | None:
    if not cells:
        return penalty

    def cost(c: int, r: int) -> float:
        return (penalty(c, r) if penalty else 0.0) + _OFF_BUS_COST * ((c, r) not in cells)
    return cost


def _parallel_lanes(routed: list[RoutedEdge], graph: Graph, layout: GridLayout, vertical: bool) -> None:
    """Give each edge of a group that runs straight from one node to
    another a lane of its own, spaced so each label keeps clear of the
    next lane. A group that does not run straight keeps its routes."""
    by_index = {re.index: re for re in routed}
    for idxs in parallel_edges(graph):
        lanes = [by_index.get(i) for i in idxs]
        if any(re is None or len(re.grid_path) != 2 or len(re.draw_path) != 2 for re in lanes):
            continue
        offsets = parallel_offsets(graph, idxs)
        a = 0 if vertical else 1
        src, tgt = layout.placements[lanes[0].edge.source], layout.placements[lanes[0].edge.target]
        mid = lanes[0].draw_path[0][a]
        lo = max(p.draw_x if vertical else p.draw_y for p in (src, tgt)) + 1
        hi = min(p.draw_x + p.draw_width if vertical else p.draw_y + p.draw_height for p in (src, tgt)) - 2
        shift = max(0, lo - mid - offsets[0]) - max(0, mid + offsets[-1] - hi)
        if not (lo <= mid + offsets[0] + shift and mid + offsets[-1] + shift <= hi):
            continue
        for re, offset in zip(lanes, offsets):
            offset += shift
            re.draw_path[:] = [
                (x + offset, y) if vertical else (x, y + offset) for x, y in re.draw_path
            ]


def _spread_shared_endpoints(
    routed: list[RoutedEdge],
    layout: GridLayout,
    sg_bounds: dict[str, SubgraphBounds],
    bus_of: dict[int, BusKey],
) -> None:
    """Spread edges that share the same draw-path end point.

    When multiple edges converge on the same cell (e.g. two edges arriving
    at the center of a node's top border), offset them along the border so
    each edge gets its own arrow cell. The edges of one fan-in bus share
    their trunk and its arrow, so they move as one.
    """
    from collections import defaultdict

    end_groups: dict[tuple[int, int], list[RoutedEdge]] = defaultdict(list)
    leaving: dict[tuple[int, int], list[RoutedEdge]] = defaultdict(list)
    for re in routed:
        # A loop's ends are its own: other lines keep off them.
        if len(re.draw_path) >= 2 and not re.edge.is_self_reference:
            end_groups[re.draw_path[-1]].append(re)
            leaving[re.draw_path[0]].append(re)

    for point, edges in end_groups.items():
        departures = leaving.get(point, [])
        # The two directions of one link share a line on purpose: ◄──►.
        two_way = any(
            (d.edge.source, d.edge.target) == (a.edge.target, a.edge.source)
            for d in departures for a in edges
        )
        departure = departures[0] if departures and not two_way else None
        lanes: dict[BusKey | int, list[RoutedEdge]] = {}
        for re in edges:
            lanes.setdefault(bus_of.get(re.index, re.index), []).append(re)
        if len(lanes) + (departure is not None) <= 1:
            continue
        tgt_id = edges[0].edge.target
        tgt = layout.placements.get(tgt_id)
        if not tgt and tgt_id in sg_bounds:
            sb = sg_bounds[tgt_id]
            from ..layout.grid import GridCoord
            tgt = NodePlacement(
                node_id=tgt_id, grid=GridCoord(0, 0),
                draw_x=sb.x, draw_y=sb.y, draw_width=sb.width, draw_height=sb.height,
            )
        if not tgt:
            continue
        _apply_spread(list(lanes.values()), point, tgt, departure, layout.placements, not departures)


def _apply_spread(
    lanes: list[list[RoutedEdge]],
    point: tuple[int, int],
    placement: NodePlacement,
    departure: RoutedEdge | None,
    placements: dict[str, NodePlacement] | None = None,
    keep_straight: bool = False,
) -> None:
    """Offset each lane's endpoint along the node border. A lane is the
    edges that arrive on one line.

    An edge that leaves from the same point keeps it, since moving a start
    leaves a jog across the border, and the arrivals take the slots beside
    it so that no arrival reads as part of the departing line.

    For TOP/BOTTOM attachment (horizontal spread): shifts the adjacent
    corner point to match the new x, avoiding backward horizontal jog
    segments that create stray line artifacts.

    For LEFT/RIGHT attachment (vertical spread): slides the adjacent
    corner along its vertical run, or inserts a short perpendicular jog
    at its x when the approach is straight, so the last segment stays
    horizontal and the arrow direction is correct. A straight edge whose
    source border reaches the new row moves its start there too, so it
    runs beside the line it left rather than jogging along the border.
    """
    px, py = point
    attach = lanes[0][0].end_dir
    along = 0 if attach in (AttachDir.TOP, AttachDir.BOTTOM) else 1

    def edge_order(re: RoutedEdge) -> tuple[int, int]:
        # An edge whose last lane comes from one side takes a slot on that
        # side, and the deeper of two lanes from the same side takes the
        # slot farther from it, so neither crosses the other's lane. The
        # departure's first lane counts the same way.
        path = re.draw_path[::-1] if re is departure else re.draw_path
        corner = path[-2]
        before = path[-3] if len(path) > 2 else corner
        side = (before[along] > corner[along]) - (before[along] < corner[along])
        depth = abs(corner[1 - along] - point[1 - along])
        return side, -side * depth

    def lane_order(lane: list[RoutedEdge]) -> tuple[int, int]:
        # A trunk fed from both sides keeps to the middle.
        keys = {edge_order(re) for re in lane}
        return keys.pop() if len({side for side, _ in keys}) == 1 else (0, 0)

    order = sorted(lanes + ([[departure]] if departure else []), key=lane_order)
    n = len(order)
    # A departure keeps its point. Across a left or right side, so does an
    # arrival straight from its source when nothing leaves there, since it
    # would otherwise jog on its way in; the others take slots on the side
    # they come from.
    straight = [] if along == 0 or not keep_straight else [
        k for k, lane in enumerate(order)
        if lane_order(lane) == (0, 0) and all(len(re.draw_path) == 2 for re in lane)
    ]
    anchor = next((k for k, lane in enumerate(order) if lane[0] is departure), None)
    if anchor is None and len(straight) == 1:
        anchor = straight[0]

    def offsets(lo: int, hi: int, pos: int) -> list[int] | None:
        if hi - lo < n - 1:
            return None
        if anchor is not None:
            for step in (2, 1):
                if lo <= pos - anchor * step and pos + (n - 1 - anchor) * step <= hi:
                    return [(i - anchor) * step for i in range(n)]
            if departure:
                return None
        step = min(2, (hi - lo) // max(n - 1, 1))
        # Centred on pos, or as near as the border allows.
        first = min(max(lo, pos - ((n - 1) * step + 1) // 2), hi - (n - 1) * step)
        return [first + i * step - pos for i in range(n)]

    if attach in (AttachDir.TOP, AttachDir.BOTTOM):
        # Vertical arrival: spread horizontally along the border.
        min_x = placement.draw_x + 1
        max_x = placement.draw_x + placement.draw_width - 2
        shifts = offsets(min_x, max_x, px)
        if shifts is None:
            return
        for lane, offset in zip(order, shifts):
            if offset == 0:
                continue
            new_x = max(min_x, min(max_x, px + offset))
            for re in lane:
                adj_x, adj_y = re.draw_path[-2]
                re.draw_path[-1] = (new_x, py)
                re.draw_path[-2] = (new_x, adj_y)
                _drop_straight_corner(re.draw_path)
    else:
        # Horizontal arrival: spread vertically along the border.
        # Only spread when the approach segment is long enough to fit
        # a clean corner + line + arrow (>= 4 cells from the last turn
        # to the endpoint).  Tight gaps produce cramped ╭► patterns.
        min_y = placement.draw_y + 1
        max_y = placement.draw_y + placement.draw_height - 2
        shifts = offsets(min_y, max_y, py)
        if shifts is not None and anchor is not None and shifts[anchor] and not departure:
            # A straight arrival too short to step across, whose source
            # cannot move with it, would jog along that source's border. It
            # keeps its row, and the others take the slots past it.
            first = order[anchor][0]
            sx = first.draw_path[0][0]
            source = placements.get(first.edge.source) if placements else None
            new_y = py + shifts[anchor]
            if abs(px - sx) < 4 and source and not source.draw_y < new_y < source.draw_y + source.draw_height - 1:
                order.reverse()
                anchor = n - 1 - anchor
                shifts = offsets(min_y, max_y, py)
        if shifts is None:
            return
        # Check that all edges have enough approach distance. Beside a
        # departure one cell less will do: unspread, the arrival reads as
        # part of the departing line. Edges that may share a trunk merge
        # rather than squeeze; others take a tight ``╰►`` rather than
        # lose their own arrowhead.
        min_gap = min(abs(px - re.draw_path[-2][0]) for lane in lanes for re in lane)
        if min_gap < ((3 if departure else 4) if _alike(lanes) else 2):
            return
        for lane, offset in zip(order, shifts):
            if offset == 0:
                continue
            new_y = max(min_y, min(max_y, py + offset))
            for re in lane:
                adj_x, adj_y = re.draw_path[-2]
                re.draw_path[-1] = (px, new_y)
                source = placements.get(re.edge.source) if placements else None
                if (
                    len(re.draw_path) == 2 and source is not None
                    and source.draw_y < new_y < source.draw_y + source.draw_height - 1
                ):
                    re.draw_path[0] = (adj_x, new_y)
                elif len(re.draw_path) > 2 and re.draw_path[-3][0] == adj_x:
                    re.draw_path[-2] = (adj_x, new_y)
                elif len(re.draw_path) == 2 and abs(px - adj_x) >= 4:
                    # A straight edge whose source cannot move steps across
                    # halfway, not along its source's border.
                    mid = (adj_x + px) // 2
                    re.draw_path[1:1] = [(mid, adj_y), (mid, new_y)]
                else:
                    re.draw_path.insert(-1, (adj_x, new_y))
                _drop_straight_corner(re.draw_path)


def _alike(lanes: list[list[RoutedEdge]]) -> bool:
    """Whether the edges are unlabelled and look the same where they
    arrive, so one trunk and arrowhead can stand for them all."""
    looks = {
        (re.edge.style, re.edge.has_arrow_end, re.edge.arrow_type_end)
        for lane in lanes for re in lane
    }
    return len(looks) == 1 and not any(re.edge.label for lane in lanes for re in lane)


def _drop_straight_corner(path: list[tuple[int, int]]) -> None:
    """A moved end can straighten the line through its last corner, such
    as the jog of a line stepped off a four-way junction. Each segment is
    drawn one cell short of its ends, so a point left on a straight run
    leaves a gap where another line should join it."""
    while len(path) > 2:
        (x0, y0), (x1, y1), (x2, y2) = path[-3:]
        if not (x0 == x1 == x2 or y0 == y1 == y2):
            return
        del path[-2]


def _sg_member_placements(
    sb: SubgraphBounds, layout: GridLayout,
) -> list[NodePlacement]:
    """Placements of all nodes inside a subgraph (recursively)."""
    member_ids: set[str] = set()

    def _gather(sg) -> None:
        member_ids.update(sg.node_ids)
        for child in sg.children:
            _gather(child)

    _gather(sb.subgraph)
    return [layout.placements[m] for m in member_ids if m in layout.placements]


def _resolve_endpoints(
    edge: Edge,
    layout: GridLayout,
    sg_bounds: dict[str, SubgraphBounds],
) -> tuple[NodePlacement | None, NodePlacement | None]:
    """Resolve edge endpoints to placements.

    For a subgraph endpoint, synthesize a virtual placement: the draw box
    is the subgraph's bounding box, and the grid cell is borrowed from a
    member node. When a subgraph is involved, the source and target cells
    are chosen jointly (closest member pair) so the edge crosses the box
    border on the facing side without jogs. The routed path is later
    clipped to the box border by ``_clip_endpoint_to_box``.
    """
    if not edge.source_is_subgraph and not edge.target_is_subgraph:
        return layout.placements.get(edge.source), layout.placements.get(edge.target)

    def _candidates(node_id: str, is_sg: bool) -> list[NodePlacement]:
        if not is_sg:
            p = layout.placements.get(node_id)
            return [p] if p else []
        sb = sg_bounds.get(node_id)
        if sb is None:
            return []
        return _sg_member_placements(sb, layout)

    src_cands = _candidates(edge.source, edge.source_is_subgraph)
    tgt_cands = _candidates(edge.target, edge.target_is_subgraph)
    if not src_cands or not tgt_cands:
        return None, None

    def _center(p: NodePlacement) -> tuple[int, int]:
        return (p.draw_x + p.draw_width // 2, p.draw_y + p.draw_height // 2)

    best_s, best_t = min(
        ((s, t) for s in src_cands for t in tgt_cands),
        key=lambda pair: (
            abs(_center(pair[0])[0] - _center(pair[1])[0])
            + abs(_center(pair[0])[1] - _center(pair[1])[1]),
            pair[0].node_id,
            pair[1].node_id,
        ),
    )

    from ..layout.grid import GridCoord

    def _virtualize(node_id: str, is_sg: bool, member: NodePlacement) -> NodePlacement:
        if not is_sg:
            return member
        sb = sg_bounds[node_id]
        return NodePlacement(
            node_id=node_id,
            grid=GridCoord(col=member.grid.col, row=member.grid.row),
            draw_x=sb.x,
            draw_y=sb.y,
            draw_width=sb.width,
            draw_height=sb.height,
        )

    return (
        _virtualize(edge.source, edge.source_is_subgraph, best_s),
        _virtualize(edge.target, edge.target_is_subgraph, best_t),
    )


def _clip_endpoint_to_box(
    draw_path: list[tuple[int, int]],
    sb: SubgraphBounds,
    from_start: bool,
) -> AttachDir | None:
    """Snap one end of a draw path onto a subgraph's border rectangle,
    and give the side of the box it meets there.

    The path was routed from a member node inside the box; drop the part
    inside the box and move the terminal point to where the path crosses
    the border, so the edge visually attaches to the subgraph itself.
    """
    if len(draw_path) < 2:
        return None

    pts = draw_path if from_start else draw_path[::-1]
    x0, y0 = sb.x, sb.y
    x1, y1 = sb.x + sb.width - 1, sb.y + sb.height - 1

    def strictly_inside(p: tuple[int, int]) -> bool:
        return x0 < p[0] < x1 and y0 < p[1] < y1

    k = 0
    while k < len(pts) and strictly_inside(pts[k]):
        k += 1
    if k >= len(pts):
        return None  # path never leaves the box; keep as-is

    if k == 0:
        # Terminal point is already on/outside the border: pull it back
        # onto the box edge along the first segment's axis.
        ax, ay = pts[0]
        bx, by = pts[1]
        if ax == bx:
            new = [(ax, min(max(ay, y0), y1))] + pts[1:]
        else:
            new = [(min(max(ax, x0), x1), ay)] + pts[1:]
    else:
        # Crossing point on the segment pts[k-1] (inside) -> pts[k] (outside).
        px, py = pts[k - 1]
        qx, qy = pts[k]
        if px == qx:
            cross = (px, y1 if qy > py else y0)
        else:
            cross = (x1 if qx > px else x0, py)
        new = [cross] + pts[k:]

    if len(new) >= 2 and new[0] == new[1]:
        new = new[1:]
    if len(new) < 2:
        return None  # degenerate; keep the original path

    # A line that reaches the border running along it meets it square
    # instead: where it comes in level with the box, straight on; else
    # turning onto it from two cells out, two cells in from the corner it
    # comes round.
    if len(new) >= 3:
        (cx, cy), (nx, ny), (mx, my) = new[0], new[1], new[2]
        if cy == ny and cy in (y0, y1) and nx == mx:
            out = -1 if cy == y0 else 1
            step = min(2, (my - ny) * out - 1)
            col = min(max(nx, x0 + 2), x1 - 2)
            if col == nx:
                new[0:2] = [(nx, cy)]
            elif step > 0:
                new[0:2] = [(col, cy), (col, cy + out * step), (nx, ny + out * step)]
        elif cx == nx and cx in (x0, x1) and ny == my:
            out = -1 if cx == x0 else 1
            step = min(2, (mx - nx) * out - 1)
            row = min(max(ny, y0 + 2), y1 - 2)
            if row == ny:
                new[0:2] = [(cx, ny)]
            elif step > 0:
                new[0:2] = [(cx, row), (cx + out * step, row), (nx + out * step, ny)]

    # If the last turn sits right next to the border, the terminal segment
    # has no room for the arrowhead/tee plus a line cell. Shift the turn
    # segment away from the border to open up the approach.
    if len(new) >= 4:
        (cx, cy), (nx, ny), (mx, my) = new[0], new[1], new[2]
        px, py = new[3]
        # The jog stops two cells short of the far end, which keeps a line
        # cell and an arrowhead there too.
        if cx == nx and ny == my and abs(cy - ny) < 3:
            # Perpendicular jog before a vertical approach
            sign = 1 if cy > ny else -1
            new_y = cy - 3 * sign
            new_y = max(new_y, py + 2) if sign > 0 else min(new_y, py - 2)
            if abs(new_y - cy) > abs(ny - cy):
                new[1] = (nx, new_y)
                new[2] = (mx, new_y)
        elif cy == ny and nx == mx and abs(cx - nx) < 3:
            # Perpendicular jog before a horizontal approach
            sign = 1 if cx > nx else -1
            new_x = cx - 3 * sign
            new_x = max(new_x, px + 2) if sign > 0 else min(new_x, px - 2)
            if abs(new_x - cx) > abs(nx - cx):
                new[1] = (new_x, ny)
                new[2] = (new_x, my)

    end, nxt = new[0], new[1]
    if not from_start:
        new = new[::-1]
    draw_path[:] = new
    if end[0] == nxt[0]:
        return AttachDir.TOP if end[1] == y0 else AttachDir.BOTTOM if end[1] == y1 else None
    return AttachDir.LEFT if end[0] == x0 else AttachDir.RIGHT if end[0] == x1 else None


def _compute_sg_regions(
    layout: GridLayout,
    sg_bounds: dict[str, SubgraphBounds],
) -> dict[str, tuple[int, int, int, int]]:
    """Grid extent (min_col, max_col, min_row, max_row) of each subgraph box:
    its member blocks plus their border channels."""
    regions: dict[str, tuple[int, int, int, int]] = {}
    for sg_id, sb in sg_bounds.items():
        members = _sg_member_placements(sb, layout)
        if not members:
            continue
        regions[sg_id] = (
            min(p.grid.col for p in members) - 1,
            max(p.grid.col for p in members) + 1,
            min(p.grid.row for p in members) - 1,
            max(p.grid.row for p in members) + 1,
        )
    return regions


_Axes = list[tuple[tuple[int, int], bool]]


def _border_axes(
    layout: GridLayout, corridors: dict[str, set[tuple[int, int]]],
) -> dict[str, tuple[_Axes, _Axes]]:
    """The grid cells a subgraph's border is drawn through the middle of,
    each with the way the border runs there (True on the top or bottom
    side, False on the left or right), by subgraph: the cells in its
    *corridors*, then the rest.

    A line run along such a cell is drawn on the border and reads as part
    of it; it may only cross it. A run on a top or bottom border is moved
    to another row of its grid row after routing, so those cells are only
    held where the grid row has no other row to move to.
    """
    if not layout.subgraph_bounds:
        return {}
    far_x = max(sb.x + sb.width for sb in layout.subgraph_bounds)
    far_y = max(sb.y + sb.height for sb in layout.subgraph_bounds)
    cols = _centres(layout.col_widths, layout.offset_x, far_x)
    rows = _centres(layout.row_heights, layout.offset_y, far_y)
    boxes = [(sb.x, sb.x + sb.width - 1, {sb.y, sb.title_row, sb.y + sb.height - 1}) for sb in layout.subgraph_bounds]
    borders = {}
    for sb in layout.subgraph_bounds:
        x0, x1, y0, y1 = sb.x, sb.x + sb.width - 1, sb.y, sb.y + sb.height - 1
        corridor = corridors.get(sb.subgraph.id, set())
        cells = [((c, r), False) for x, c, _ in cols if x in (x0, x1) for y, r, _ in rows if y0 <= y <= y1]
        cells += [
            ((c, r), True)
            for y, r, lines in rows if y in (y0, y1)
            for x, c, _ in cols if x0 < x < x1
            and lines <= {line for b0, b1, header in boxes if b0 <= x <= b1 for line in header}
        ]
        borders[sb.subgraph.id] = (
            [cell for cell in cells if not cell[1] and cell[0] in corridor],
            [cell for cell in cells if cell[1] or cell[0] not in corridor],
        )
    return borders


def _centres(sizes: dict[int, int], offset: int, far: int) -> list[tuple[int, int, set[int]]]:
    """The drawn middle of each grid line before *far*, with its index and
    the drawn lines it spans."""
    out = []
    start, i = offset, 0
    while start < far:
        size = sizes.get(i, 1)
        out.append((start + size // 2, i, set(range(start, start + size))))
        start += size
        i += 1
    return out


def _title_walls(
    graph: Graph, layout: GridLayout, sg_regions: dict[str, tuple[int, int, int, int]],
) -> dict[str, tuple[set[str], set[tuple[int, int]]]]:
    """The cells right of each box's region that the box covers where it
    grew for a title a line crosses, or holds a box that did, by subgraph,
    with the ids of the subgraph, its nested subgraphs and their nodes.

    A box hugs its nodes, so a line running past it takes the lane beside
    them. A box grown for its title covers that lane, so a line with no end
    in it keeps out when it can and runs past the wider box.
    """
    crossed = layout.title_cuts
    grown: set[str] = set()
    for sb in layout.subgraph_bounds:
        if grew_for_crossing(sb, crossed):
            sg = sb.subgraph
            while sg:
                grown.add(sg.id)
                sg = sg.parent
    walls: dict[str, tuple[set[str], set[tuple[int, int]]]] = {}
    for sb in layout.subgraph_bounds:
        if sb.subgraph.id not in grown or sb.subgraph.id not in sg_regions:
            continue
        _, c1, r0, r1 = sg_regions[sb.subgraph.id]
        cells = set()
        col = c1 + 1
        while layout.grid_to_draw_center(col, 0)[0] < sb.x + sb.width:
            cells.update((col, r) for r in range(r0, r1 + 1))
            col += 1
        if cells:
            walls[sb.subgraph.id] = (_sg_member_ids(sb.subgraph), cells)
    return walls


def _sg_member_ids(sg: Subgraph) -> set[str]:
    """The ids of a subgraph, its nested subgraphs and all their nodes."""
    ids = {sg.id, *sg.node_ids}
    for child in sg.children:
        ids |= _sg_member_ids(child)
    return ids


def _home_chain(endpoint: str, is_sg: bool, graph: Graph) -> list[str]:
    """The subgraph an endpoint lives in, then its ancestors."""
    sg = graph.find_subgraph_by_id(endpoint) if is_sg else graph.find_subgraph_for_node(endpoint)
    chain: list[str] = []
    while sg:
        chain.append(sg.id)
        sg = sg.parent
    return chain


def _flow_facing_homes(
    edge: Edge,
    graph: Graph,
    src: NodePlacement,
    tgt: NodePlacement,
    sg_regions: dict[str, tuple[int, int, int, int]],
    direction: Direction,
) -> set[str]:
    """Home subgraphs the edge has no reason to leave through the side.

    That is every home subgraph, except one whose layers the far endpoint
    shares from outside the box: an edge to a node beside the box has to
    cross its side border.
    """
    src_chain = _home_chain(edge.source, edge.source_is_subgraph, graph)
    tgt_chain = _home_chain(edge.target, edge.target_is_subgraph, graph)
    facing: set[str] = set()
    for chain, other_chain, other in ((src_chain, tgt_chain, tgt), (tgt_chain, src_chain, src)):
        other_flow = other.grid.row if direction.is_vertical else other.grid.col
        for sg_id in chain:
            if sg_id not in sg_regions:
                continue
            c0, c1, r0, r1 = sg_regions[sg_id]
            f0, f1 = (r0, r1) if direction.is_vertical else (c0, c1)
            if sg_id in other_chain or not f0 <= other_flow <= f1:
                facing.add(sg_id)
    return facing


def _foreign_sg_cells(
    edge: Edge,
    graph: Graph,
    sg_regions: dict[str, tuple[int, int, int, int]],
) -> set[tuple[int, int]]:
    """Cells of subgraph boxes this edge should avoid routing through.

    A subgraph is off-limits unless one of the edge's endpoints lives in it
    (or in a subgraph nested inside/around it).
    """
    if not sg_regions:
        return set()

    allowed = set(
        _home_chain(edge.source, edge.source_is_subgraph, graph)
        + _home_chain(edge.target, edge.target_is_subgraph, graph)
    )
    for endpoint, is_sg in (
        (edge.source, edge.source_is_subgraph),
        (edge.target, edge.target_is_subgraph),
    ):
        if is_sg:
            # Descendants too: the borrowed attachment cell may sit inside
            # a nested child box.
            stack = [graph.find_subgraph_by_id(endpoint)]
            while stack:
                cur = stack.pop()
                if cur:
                    allowed.add(cur.id)
                    stack.extend(cur.children)

    cells: set[tuple[int, int]] = set()
    for sg_id, (c0, c1, r0, r1) in sg_regions.items():
        if sg_id not in allowed:
            cells.update((c, r) for c in range(c0, c1 + 1) for r in range(r0, r1 + 1))
    return cells


def _side_exit_penalty(
    homes: set[str],
    sg_regions: dict[str, tuple[int, int, int, int]],
    direction: Direction,
) -> Callable[[int, int], float] | None:
    """Cost of a cell beside one of the edge's home subgraphs.

    Leaving a subgraph through its side means running alongside it outside
    the box. Charging those cells makes the edge cross the border on the
    flow-facing side and go around sibling nodes in the gap column next to
    them, which ``_fit_boxes_to_corridors`` then keeps inside the box.
    """
    bands = []
    for sg_id in homes:
        c0, c1, r0, r1 = sg_regions[sg_id]
        if direction.is_vertical:
            bands.append((r0, r1, c0 - 1, c1 + 1))
        else:
            bands.append((c0, c1, r0 - 1, r1 + 1))
    if not bands:
        return None

    def penalty(col: int, row: int) -> float:
        flow, cross = (row, col) if direction.is_vertical else (col, row)
        return 2.0 * sum(
            1 for f0, f1, x0, x1 in bands
            if f0 <= flow <= f1 and not x0 <= cross <= x1
        )
    return penalty


def _fit_boxes_to_corridors(
    facing_homes: list[tuple[RoutedEdge, set[str]]],
    layout: GridLayout,
    sg_bounds: dict[str, SubgraphBounds],
    corridors: dict[str, set[tuple[int, int]]],
    vertical: bool,
) -> None:
    """Widen a subgraph box over a corridor beside its nodes when one of its
    edges runs there.

    Boxes hug their nodes, but the gap lane next to the outermost nodes is
    the only corridor an edge has for going around them, and its center
    lies past the border padding.
    """
    runs = _flow_runs([re.draw_path for re, _ in facing_homes], vertical)
    step = (0, 1) if vertical else (1, 0)
    for re, facing in facing_homes:
        for sg_id in facing:
            beside = re.occupied_cells & corridors[sg_id]
            # Only a run along the side counts; a single cell is the edge
            # crossing the corridor on its way into or out of the box.
            corridor = [
                layout.grid_to_draw_center(c, r)
                for c, r in sorted(beside)
                if (c + step[0], r + step[1]) in beside
                or (c - step[0], r - step[1]) in beside
            ]
            if corridor:
                _grow_box(sg_bounds[sg_id], corridor, layout, vertical, runs)

    # Parents come after their children in subgraph_bounds.
    for sb in layout.subgraph_bounds:
        for child in sb.subgraph.children:
            cb = sg_bounds.get(child.id)
            if cb:
                corners = [(cb.x, cb.y), (cb.x + cb.width - 1, cb.y + cb.height - 1)]
                _grow_box(sb, corners, layout, vertical, runs)


def _corridor_lanes(
    layout: GridLayout,
    sg_regions: dict[str, tuple[int, int, int, int]],
    walls: dict[str, tuple[set[str], set[tuple[int, int]]]],
    vertical: bool,
) -> dict[str, set[tuple[int, int]]]:
    """The cells beside each subgraph's nodes that its box grows over when
    one of its edges runs along them, by subgraph.

    They are the gap lane along the flow on each side of the nodes, beside
    the nodes' layers. In TD and BT a box grown for a title covers that
    lane, and the corridor is the one past it, up to a lane a node outside
    the box takes.
    """
    corridors: dict[str, set[tuple[int, int]]] = {}
    for sg_id, (c0, c1, r0, r1) in sg_regions.items():
        f0, f1, x0, x1 = (r0, r1, c0, c1) if vertical else (c0, c1, r0, r1)
        far = x1 + 1
        if vertical and sg_id in walls:
            inside, cells = walls[sg_id]
            last = max(c for c, _ in cells) + 1
            while far < last and all(
                layout.grid_occupied[cell] in inside
                for cell in ((far + 1, r) for r in range(f0, f1 + 1)) if cell in layout.grid_occupied
            ):
                far += 1
        corridors[sg_id] = {
            (lane, f) if vertical else (f, lane)
            for lane in (x0 - 1, *range(x1 + 1, far + 1)) for f in range(f0, f1 + 1)
        }
    return corridors


def _flow_runs(paths: list[list[tuple[int, int]]], vertical: bool) -> list[tuple[int, int, int]]:
    """Each segment of the paths that runs along the flow, as (across, low,
    high): its place across the flow and the span it covers along it."""
    runs = []
    for path in paths:
        for (x0, y0), (x1, y1) in zip(path, path[1:]):
            if vertical and x0 == x1 and y0 != y1:
                runs.append((x0, min(y0, y1), max(y0, y1)))
            elif not vertical and y0 == y1 and x0 != x1:
                runs.append((y0, min(x0, x1), max(x0, x1)))
    return runs


def _grow_box(
    sb: SubgraphBounds,
    points: list[tuple[int, int]],
    layout: GridLayout,
    vertical: bool,
    runs: list[tuple[int, int, int]],
) -> None:
    """Grow the box across the flow axis to keep SG_BORDER_PAD around points.

    A side that would land on a line running beside the box keeps one
    column less from the points, or else goes past the line, so the line
    is never drawn along the border.
    """
    if vertical:
        start, end, f0, f1 = sb.x, sb.x + sb.width - 1, sb.y, sb.y + sb.height - 1
        coords = [x for x, _ in points]
    else:
        start, end, f0, f1 = sb.y, sb.y + sb.height - 1, sb.x, sb.x + sb.width - 1
        coords = [y for _, y in points]
    lo, hi = min(coords) - SG_BORDER_PAD, max(coords) + SG_BORDER_PAD
    along = {a for a, low, high in runs if min(high, f1) - max(low, f0) >= 1}
    lo = _off_runs(lo, 1, min(coords), along) if lo < start else start
    hi = _off_runs(hi, -1, max(coords), along) if hi > end else end
    if vertical:
        sb.x, sb.width = lo, hi - lo + 1
        layout.canvas_width = max(layout.canvas_width, hi + 1)
    else:
        sb.y, sb.height = lo, hi - lo + 1
        layout.canvas_height = max(layout.canvas_height, hi + 1)


def _off_runs(at: int, inward: int, point: int, along: set[int]) -> int:
    """*at*, or the nearest place for a side that is off every run in
    *along*: one step toward *point* while it stays clear of it, else
    outward."""
    if at not in along:
        return at
    if at + inward != point and at + inward not in along:
        return at + inward
    while at in along:
        at -= inward
    return at


def _get_attach_point(
    placement: NodePlacement,
    attach_dir: AttachDir,
) -> tuple[int, int]:
    """Get the grid coordinate of an attachment point on a node."""
    gc = placement.grid
    if attach_dir == AttachDir.TOP:
        return (gc.col, gc.row - 1)
    elif attach_dir == AttachDir.BOTTOM:
        return (gc.col, gc.row + 1)
    elif attach_dir == AttachDir.LEFT:
        return (gc.col - 1, gc.row)
    else:  # RIGHT
        return (gc.col + 1, gc.row)


# A run along the flow (across = its lane) or across it (along = its layer),
# in grid units: (is_along, fixed, low, high).
_Run = tuple[bool, int, int, int]


def _back_edge_lanes(
    graph: Graph,
    endpoints: list[tuple[NodePlacement | None, NodePlacement | None]],
    flows: list[Direction],
    direction: Direction,
    loop_sides: set[tuple[str, AttachDir]],
) -> dict[int, tuple[tuple[AttachDir, AttachDir], tuple[AttachDir, AttachDir]]]:
    """Attachments for the back edges that cross fewer edges in another lane.

    A back edge runs against the flow in a lane beside its nodes: by
    default the one past both of them (right in TD, below in LR). The lane
    before both, and the one between them when they sit in different
    columns, are the others. Each lane is scored by the runs of other
    edges it crosses, with every edge drawn as it would run from the grid
    positions of its ends, and by the boxes in the way of its runs across
    the flow. The default lane keeps ties. A lane is not taken when it
    would meet a box on the side that box's loops run out from.
    """
    vertical = direction.is_vertical
    far, near = (AttachDir.RIGHT, AttachDir.LEFT) if vertical else (AttachDir.BOTTOM, AttachDir.TOP)

    def ends(i: int) -> tuple[int, int, int, int] | None:
        src, tgt = endpoints[i]
        edge = graph.edges[i]
        if (
            src is None or tgt is None or edge.is_self_reference or edge.style is EdgeStyle.INVISIBLE
            or edge.source_is_subgraph or edge.target_is_subgraph or flows[i] is not direction
        ):
            return None
        if vertical:
            return src.grid.row, src.grid.col, tgt.grid.row, tgt.grid.col
        return src.grid.col, src.grid.row, tgt.grid.col, tgt.grid.row

    def back_runs(sa: int, sx: int, ta: int, tx: int, lane: int) -> list[_Run]:
        return [
            (False, sa, min(sx, lane), max(sx, lane)),
            (True, lane, ta, sa),
            (False, ta, min(tx, lane), max(tx, lane)),
        ]

    placed = {i: e for i in range(len(graph.edges)) if (e := ends(i))}
    runs: dict[int, list[_Run]] = {}
    for i, (sa, sx, ta, tx) in placed.items():
        if ta < sa:
            runs[i] = back_runs(sa, sx, ta, tx, max(sx, tx) + 2)
        elif ta == sa:
            runs[i] = [(False, sa, min(sx, tx), max(sx, tx))]
        elif sx == tx:
            runs[i] = [(True, sx, sa, ta)]
        else:
            turn = ta - 2
            runs[i] = [(True, sx, sa, turn), (False, turn, min(sx, tx), max(sx, tx)), (True, tx, turn, ta)]
    # Runs indexed by where they stand, so a run is checked only against
    # the runs it can cross.
    spans: dict[bool, dict[int, list[tuple[int, int]]]] = {True: {}, False: {}}
    for rs in runs.values():
        for is_along, fixed, lo, hi in rs:
            spans[is_along].setdefault(fixed, []).append((lo, hi))
    keys = {is_along: sorted(table) for is_along, table in spans.items()}

    def crossings(run: _Run) -> int:
        is_along, fixed, lo, hi = run
        other, table = keys[not is_along], spans[not is_along]
        return sum(
            s0 < fixed < s1
            for k in other[bisect_right(other, lo):bisect_left(other, hi)]
            for s0, s1 in table[k]
        )

    def crosses(a: _Run, b: _Run) -> bool:
        if a[0] == b[0]:
            return False
        along, across = (a, b) if a[0] else (b, a)
        return along[2] < across[1] < along[3] and across[2] < along[1] < across[3]

    # A box in the way of a run across the flow costs a bend round it and
    # the crossings of its lines on the side with fewer of them.
    lines_in: dict[tuple[int, int], int] = {}
    lines_out: dict[tuple[int, int], int] = {}
    for sa, sx, ta, tx in placed.values():
        lines_out[(sa, sx)] = lines_out.get((sa, sx), 0) + 1
        lines_in[(ta, tx)] = lines_in.get((ta, tx), 0) + 1
    boxes: dict[int, list[tuple[int, int]]] = {}
    for a, x in lines_in.keys() | lines_out.keys():
        boxes.setdefault(a, []).append((x, 1 + min(lines_in.get((a, x), 0), lines_out.get((a, x), 0))))

    chosen: dict[int, tuple[tuple[AttachDir, AttachDir], tuple[AttachDir, AttachDir]]] = {}
    for i, (sa, sx, ta, tx) in placed.items():
        if ta >= sa:
            continue

        def score(lane: int) -> int:
            own = back_runs(sa, sx, ta, tx, lane)
            in_way = sum(
                cost
                for is_along, a, lo, hi in own if not is_along
                for x, cost in boxes.get(a, ()) if lo < x < hi and (a, x) not in ((sa, sx), (ta, tx))
            )
            # The index holds this edge's own default lane too.
            mine = sum(crosses(r, d) for r in own for d in runs[i])
            return sum(crossings(r) for r in own) - mine + in_way

        default = max(sx, tx) + 2
        options = [min(sx, tx) - 2] + ([tx + 2 if sx > tx else tx - 2] if sx != tx else [])
        edge = graph.edges[i]

        def sides(lane: int) -> tuple[AttachDir, AttachDir]:
            return far if lane > sx else near, far if lane > tx else near

        best, best_score = default, score(default)
        for lane in options:
            start, end = sides(lane)
            if (edge.source, start) in loop_sides or (edge.target, end) in loop_sides:
                continue
            if lane >= 0 and (lane_score := score(lane)) < best_score:
                best, best_score = lane, lane_score
        if best != default:
            chosen[i] = (sides(best), (far, far))
    return chosen


def _route_edge(
    edge: Edge,
    src: NodePlacement,
    tgt: NodePlacement,
    layout: GridLayout,
    direction: Direction,
    soft_obstacles: set[tuple[int, int]],
    penalty: Callable[[int, int], float] | None,
    crossings: dict[tuple[int, int], bool],
    blocked: set[tuple[int, int]],
    find_crowded: bool,
    sides: tuple[tuple[AttachDir, AttachDir], tuple[AttachDir, AttachDir]] | None = None,
) -> RoutedEdge:
    """Route a single edge between two nodes.

    The route keeps off ``blocked`` cells and passes ``crossings`` only
    perpendicularly. When neither attachment allows that, it takes the
    path through the fewest such cells. ``sides`` overrides the preferred
    and alternative attachments.
    """
    preferred, alt = sides or attach_sides(src, tgt, direction)

    # Try preferred path
    # Don't exclude source/target from obstacles — edges must not route
    # through node borders. The pathfinder allows start/end points natively.
    start_pref = _get_attach_point(src, preferred[0])
    end_pref = _get_attach_point(tgt, preferred[1])

    def clear(c: int, r: int) -> bool:
        return layout.is_free(c, r) and (c, r) not in blocked

    def crowding(c: int, r: int) -> float:
        held = (c, r) in blocked or (c, r) in crossings
        return (penalty(c, r) if penalty else 0.0) + _CROWDING_COST * held

    def search(start: tuple[int, int], end: tuple[int, int], strict: bool):
        if strict:
            return find_path(
                *start, *end, clear, soft_obstacles, penalty=penalty, crossings=crossings,
            )
        return find_path(*start, *end, layout.is_free, soft_obstacles, penalty=crowding)

    path_pref = search(start_pref, end_pref, strict=True)

    # Try alternative path
    start_alt = _get_attach_point(src, alt[0])
    end_alt = _get_attach_point(tgt, alt[1])

    path_alt = search(start_alt, end_alt, strict=True)

    # The preferred route as it would be if other lines were only soft
    # obstacles. Where it shares one, the gap there has no room to spare.
    ideal = find_crowded and find_path(
        *start_pref, *end_pref, layout.is_free,
        soft_obstacles | blocked | crossings.keys(), penalty=penalty,
    )
    crowded = {
        cell for cell, horizontal in (_path_axes(ideal) if ideal else {}).items()
        if cell in blocked or (cell in crossings and horizontal in (None, crossings[cell]))
    }

    if path_pref is None and path_alt is None:
        path_pref = search(start_pref, end_pref, strict=False)
        path_alt = search(start_alt, end_alt, strict=False)

    # Pick path: prefer the flow-aligned direction unless the alternative
    # is significantly shorter.  A small bias keeps edges exiting in the
    # natural flow direction (BOTTOM for TD, RIGHT for LR) which avoids
    # tight corners next to node borders.
    _PREFER_BIAS = 3  # allow preferred path to be up to 3 cells longer
    if path_pref and path_alt:
        if len(path_pref) <= len(path_alt) + _PREFER_BIAS:
            path, start_dir, end_dir = path_pref, preferred[0], preferred[1]
        else:
            path, start_dir, end_dir = path_alt, alt[0], alt[1]
    elif path_pref:
        path, start_dir, end_dir = path_pref, preferred[0], preferred[1]
    elif path_alt:
        path, start_dir, end_dir = path_alt, alt[0], alt[1]
    else:
        # Crowding costs can spend the step limit before either relaxed
        # search gets around the lines. A route that only keeps off boxes,
        # with steps enough to cover the grid, rarely fails; where both
        # sides it was given are walled in, by loops, say, it leaves and
        # meets the boxes on whichever sides give the shortest route. A
        # subgraph's end is routed from the cells of one of its members
        # and cut back to the border afterwards, so that member's box and
        # loops are no wall to it.
        inside = {
            layout.grid_occupied.get((p.grid.col, p.grid.row))
            for p, is_sg in ((src, edge.source_is_subgraph), (tgt, edge.target_is_subgraph)) if is_sg
        }
        steps = len(layout.col_widths) * len(layout.row_heights)
        start_dir, end_dir = preferred
        path = None
        for sides_tried in (preferred, *((a, b) for a in AttachDir for b in AttachDir)):
            found = find_path(
                *_get_attach_point(src, sides_tried[0]), *_get_attach_point(tgt, sides_tried[1]),
                lambda c, r: layout.is_free(c, r, inside), max_iterations=steps,
            )
            if found and (path is None or len(found) < len(path)):
                path, (start_dir, end_dir) = found, sides_tried
            if path and sides_tried == preferred:
                break
        if path is None:
            # One corner, or none where the ends line up. A diagonal
            # segment is never walked to its end.
            vertical = preferred[0] in (AttachDir.TOP, AttachDir.BOTTOM)
            corner = (start_pref[0], end_pref[1]) if vertical else (end_pref[0], start_pref[1])
            path = [start_pref]
            for cell in (corner, end_pref):
                if cell != path[-1]:
                    path.append(cell)

    simplified = simplify_path(path)

    # Convert to drawing coordinates (center of each cell)
    draw_path = [layout.grid_to_draw_center(c, r) for c, r in simplified]

    # Track occupied cells
    occupied = set(path)

    return RoutedEdge(
        edge=edge,
        grid_path=simplified,
        draw_path=draw_path,
        start_dir=start_dir,
        end_dir=end_dir,
        label=edge.label,
        occupied_cells=occupied,
        crowded=crowded,
    )


def _route_subgraph_loop(
    edge: Edge, sb: SubgraphBounds, box_loops: list[Edge], direction: Direction,
) -> RoutedEdge:
    """A subgraph's own loop, out from its border and back beside its box:
    from its right border, the loops a row apart down it, in TD and BT;
    from its bottom border, side by side along it, in LR and RL."""
    k = next(k for k, e in enumerate(box_loops) if e is edge)
    if direction.is_vertical:
        x = sb.x + sb.width - 1
        y = (sb.y + 1 if sb.title_below else sb.title_row + 1) + 2 * k
        far = x + loop_reach(edge)
        draw_path = [(x, y), (far, y), (far, y + 1), (x, y + 1)]
        side = AttachDir.RIGHT
    else:
        x = sb.x + 2 + sum(loop_reach(e) + 1 for e in box_loops[:k])
        y = sb.y + sb.height - 1
        right = x + loop_reach(edge)
        draw_path = [(x, y), (x, y + 2), (right, y + 2), (right, y)]
        side = AttachDir.BOTTOM
    return RoutedEdge(edge=edge, draw_path=draw_path, start_dir=side, end_dir=side, label=edge.label)


def _route_self_edge(
    edge: Edge,
    src: NodePlacement,
    node_loops: list[Edge],
    side: AttachDir,
    shared: bool,
) -> RoutedEdge:
    """Route a self-referencing edge (A --> A) as a loop of its own beside
    its box, on the side its node's loops take.

    On a left or right side each loop runs out and comes back a row lower,
    the loops stacked down the side. On a top or bottom side each runs out
    two rows and comes back a few columns on, the loops side by side. A
    labelled loop runs out far enough for its label to sit in its run.
    On a side other edges also take, the loops keep to its start.
    """
    k = next(k for k, e in enumerate(node_loops) if e is edge)
    if side in (AttachDir.LEFT, AttachDir.RIGHT):
        x = src.draw_x + src.draw_width - 1 if side is AttachDir.RIGHT else src.draw_x
        y = src.draw_y + 1 + 2 * k
        far = x + (loop_reach(edge) if side is AttachDir.RIGHT else -loop_reach(edge))
        draw_path = [(x, y), (far, y), (far, y + 1), (x, y + 1)]
    else:
        spans = [loop_reach(e) + 1 for e in node_loops]
        inner = src.draw_width - 2
        x = src.draw_x + 1 + (0 if shared else max(0, inner - sum(spans)) // 2) + sum(spans[:k])
        y = src.draw_y + src.draw_height - 1 if side is AttachDir.BOTTOM else src.draw_y
        out = y + 2 if side is AttachDir.BOTTOM else y - 2
        right = x + loop_reach(edge)
        draw_path = [(x, y), (x, out), (right, out), (right, y)]
    occupied = {_get_attach_point(src, side), loop_lane(src, side)}

    return RoutedEdge(
        edge=edge,
        grid_path=sorted(occupied),
        draw_path=draw_path,
        start_dir=side,
        end_dir=side,
        label=edge.label,
        occupied_cells=occupied,
    )
