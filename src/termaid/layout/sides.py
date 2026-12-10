"""The edge ends each side of each box takes, counted once before routing.

Box sizes and the sides loops run out from come from this one count, so a
side that takes several ends is long enough for each to keep its own
arrowhead, and a loop goes where no other edge needs to be.
"""
from __future__ import annotations

from ..graph.model import Direction, Edge, EdgeStyle, Graph
from ..utils import display_width
from .grid import AttachDir, GridLayout, NodePlacement
from .layers import backward_subgraph_nodes, bus_edges

# The ends on one side of one box: (edge index, whether it arrives there).
SideEnds = dict[tuple[str, AttachDir], list[tuple[int, bool]]]

BACKWARD = {Direction.LR: Direction.RL, Direction.TB: Direction.BT}

# Rows inside a box whose side across the flow takes more than one edge
# end: a row above and below the one its edges meet in the middle.
_SIDE_ROWS = 3


def self_loops(graph: Graph) -> dict[str, list[Edge]]:
    """The drawn loops of each node (``A --> A``), in the order written."""
    loops: dict[str, list[Edge]] = {}
    for edge in graph.edges:
        if edge.is_self_reference and not edge.source_is_subgraph and edge.style is not EdgeStyle.INVISIBLE:
            loops.setdefault(edge.source, []).append(edge)
    return loops


def subgraph_loops(graph: Graph) -> dict[str, list[Edge]]:
    """The drawn loops of each subgraph (``S --> S``), in the order written."""
    loops: dict[str, list[Edge]] = {}
    for edge in graph.edges:
        if edge.is_self_reference and edge.source_is_subgraph and edge.style is not EdgeStyle.INVISIBLE:
            loops.setdefault(edge.source, []).append(edge)
    return loops


def loop_reach(edge: Edge) -> int:
    """How far a self-loop runs out from its box before it turns back: one
    line cell, or room for its label written into the run with a line cell
    on each side."""
    if not edge.label:
        return 2
    return max(display_width(line) for line in edge.label.split("\n")) + 3


def attach_sides(
    src: NodePlacement,
    tgt: NodePlacement,
    direction: Direction,
) -> tuple[tuple[AttachDir, AttachDir], tuple[AttachDir, AttachDir]]:
    """Preferred and alternative start/end sides for an edge.

    RL and BT name an edge inside a subgraph that runs against the flow:
    an edge to the node straight before its source runs forward.
    """
    sc, sr = src.grid.col, src.grid.row
    tc, tr = tgt.grid.col, tgt.grid.row
    if direction is Direction.RL and tc < sc and tr == sr:
        return (AttachDir.LEFT, AttachDir.RIGHT), (AttachDir.LEFT, AttachDir.RIGHT)
    if direction is Direction.BT and tr < sr and tc == sc:
        return (AttachDir.TOP, AttachDir.BOTTOM), (AttachDir.TOP, AttachDir.BOTTOM)

    if direction.is_horizontal:
        # Primary flow is left-to-right
        if tc > sc:
            preferred = (AttachDir.RIGHT, AttachDir.LEFT)
        elif tc < sc:
            # Back-edge: exit BOTTOM to separate from other back-edges entering TOP
            preferred = (AttachDir.BOTTOM, AttachDir.BOTTOM)
            return preferred, (AttachDir.BOTTOM, AttachDir.TOP)
        else:
            preferred = (AttachDir.BOTTOM, AttachDir.TOP) if tr > sr else (AttachDir.TOP, AttachDir.BOTTOM)

        # Alternative uses vertical
        if tr > sr:
            alt = (AttachDir.BOTTOM, AttachDir.TOP)
        elif tr < sr:
            alt = (AttachDir.TOP, AttachDir.BOTTOM)
        else:
            alt = preferred
    else:
        # Primary flow is top-to-bottom
        if tr > sr:
            preferred = (AttachDir.BOTTOM, AttachDir.TOP)
        elif tr < sr:
            # Back-edge: exit RIGHT to separate from other back-edges entering LEFT
            preferred = (AttachDir.RIGHT, AttachDir.RIGHT)
            return preferred, (AttachDir.RIGHT, AttachDir.LEFT)
        else:
            preferred = (AttachDir.RIGHT, AttachDir.LEFT) if tc > sc else (AttachDir.LEFT, AttachDir.RIGHT)

        # Alternative uses horizontal
        if tc > sc:
            alt = (AttachDir.RIGHT, AttachDir.LEFT)
        elif tc < sc:
            alt = (AttachDir.LEFT, AttachDir.RIGHT)
        else:
            alt = preferred

    return preferred, alt


def edge_flows(graph: Graph) -> list[Direction]:
    """The flow each edge runs in: against the diagram's inside a subgraph
    drawn backward."""
    direction = graph.direction.normalized()
    backward = backward_subgraph_nodes(graph)
    return [
        BACKWARD[direction]
        if any(edge.source in nodes and edge.target in nodes for nodes in backward) else direction
        for edge in graph.edges
    ]


def side_ends(graph: Graph, layout: GridLayout) -> SideEnds:
    """The ends each side of each box takes, where each edge would attach
    with the boxes where they are. Loops are left out: each node's loops
    take a side of their own."""
    flows = edge_flows(graph)
    ends: SideEnds = {}
    for i, edge in enumerate(graph.edges):
        src = layout.placements.get(edge.source)
        tgt = layout.placements.get(edge.target)
        if (
            src is None or tgt is None or edge.is_self_reference
            or edge.style is EdgeStyle.INVISIBLE or edge.source_is_subgraph or edge.target_is_subgraph
        ):
            continue
        (start, end), _ = attach_sides(src, tgt, flows[i])
        ends.setdefault((edge.source, start), []).append((i, False))
        ends.setdefault((edge.target, end), []).append((i, True))
    return ends


def box_room(
    graph: Graph, layout: GridLayout, ends: SideEnds, loops: dict[str, list[Edge]],
) -> dict[str, tuple[int, int]]:
    """The least inner width and height of each box for the ends its sides
    take.

    Edges arriving on the flow side that cannot share one trunk need a
    cell of that side each, and so does an edge leaving there; one that
    comes straight from its source keeps the middle cell, with the others
    on the side their sources are on, across a left or right side. In TD a
    side across the flow with more than one end gets a row above and below
    the middle one. In LR, where three or more lines leave one node or
    merge into one trunk, the line straight through their junction steps a
    row aside at its other end. A node's loops sit side by side along
    their side.
    """
    vertical = graph.direction.normalized().is_vertical
    forward = AttachDir.TOP if vertical else AttachDir.LEFT
    edges = graph.edges
    buses = bus_edges(graph)
    bus_of = {i: key for key, idxs in buses.items() for i in idxs}
    room: dict[str, tuple[int, int]] = {}

    def need(nid: str, along: int, side: AttachDir) -> None:
        width, height = room.get(nid, (0, 0))
        if side in (AttachDir.TOP, AttachDir.BOTTOM):
            room[nid] = (max(width, along), height)
        else:
            room[nid] = (width, max(height, along))

    for (nid, side), here in ends.items():
        if vertical and side in (AttachDir.LEFT, AttachDir.RIGHT) and len(here) > 1:
            need(nid, _SIDE_ROWS, side)
        arrivals = [i for i, arriving in here if arriving]
        if side is not forward or len(arrivals) < 2:
            continue
        lanes = {bus_of.get(i, i) for i in arrivals}
        looks = {(edges[i].style, edges[i].has_arrow_end, edges[i].arrow_type_end) for i in arrivals}
        if len(lanes) < 2 or (len(looks) == 1 and not any(edges[i].label for i in arrivals)):
            continue
        pairs = {(edges[i].source, edges[i].target) for i in arrivals}
        leaving = any(
            not arriving and (edges[i].target, edges[i].source) not in pairs for i, arriving in here
        )
        # An arrival straight from its source keeps the middle slot, so
        # the others need room on the side their sources are on, across a left or right side.
        at = layout.placements[nid].grid
        where: dict[object, set[int]] = {}
        for i in arrivals:
            src = layout.placements[edges[i].source].grid
            offset = src.col - at.col if vertical else src.row - at.row
            where.setdefault(bus_of.get(i, i), set()).add((offset > 0) - (offset < 0))
        signs = [next(iter(found)) if len(found) == 1 else 0 for found in where.values()]
        slots = len(lanes) + leaving
        if not vertical and signs.count(0) == 1 and all(arriving for _, arriving in here):
            slots = max(slots, 2 * max(signs.count(-1), signs.count(1)) + 1)
        need(nid, slots, side)

    if not vertical:
        fan_ins = {i for key, idxs in buses.items() if key.fan_in and len(idxs) >= 3 for i in idxs}
        for (nid, side), here in ends.items():
            if side is not AttachDir.RIGHT:
                continue
            leaving = [i for i, arriving in here if not arriving]
            for i in leaving:
                target = edges[i].target
                if layout.placements[target].grid.row != layout.placements[nid].grid.row:
                    continue
                if i in fan_ins:
                    need(nid, _SIDE_ROWS, side)
                if len(leaving) >= 3:
                    need(target, _SIDE_ROWS, AttachDir.LEFT)

    for idxs in parallel_edges(graph):
        offsets = parallel_offsets(graph, idxs)
        edge = edges[idxs[0]]
        for nid, arriving in ((edge.source, False), (edge.target, True)):
            side = next((s for (n, s), here in ends.items() if n == nid and (idxs[0], arriving) in here), None)
            if side is not None:
                need(nid, offsets[-1] - offsets[0] + 1, side)

    for nid, side in layout.loop_sides.items():
        node_loops = loops[nid]
        # Each loop leaves and comes back a row apart down a side, or its
        # reach apart along one.
        along = 2 * len(node_loops) if side in (AttachDir.LEFT, AttachDir.RIGHT) else sum(
            loop_reach(e) + 1 for e in node_loops
        )
        others = len(ends.get((nid, side), ()))
        if others:
            # The loops keep to the start of a side they share, clear of
            # the middle the other ends meet it at, a cell apart each.
            along = 2 * along + 2 * (others - 1)
        need(nid, along, side)
    return room




def loop_sides(
    graph: Graph, layout: GridLayout, ends: SideEnds, loops: dict[str, list[Edge]],
) -> dict[str, AttachDir]:
    """The side of its box each node's loops run out from: the first side
    no other edge end needs, across the flow first, where the grid has a
    lane for the loop that no other loop or edge end needs. With every
    such side taken, the one with the fewest ends, which the loop shares."""
    vertical = graph.direction.normalized().is_vertical
    order = (
        (AttachDir.RIGHT, AttachDir.LEFT, AttachDir.BOTTOM, AttachDir.TOP) if vertical
        else (AttachDir.BOTTOM, AttachDir.TOP, AttachDir.RIGHT, AttachDir.LEFT)
    )
    # The lanes just past every side other edges take: a loop there would
    # stand in their way.
    claimed = {loop_lane(layout.placements[nid], side) for nid, side in ends}
    sides: dict[str, AttachDir] = {}
    for nid in loops:
        p = layout.placements.get(nid)
        if p is None:
            continue
        open_sides = [
            side for side in order
            if min(lane := loop_lane(p, side)) >= 0 and lane not in claimed
        ] or [order[0]]
        side = min(open_sides, key=lambda s: len(ends.get((nid, s), ())))
        sides[nid] = side
        claimed.add(loop_lane(p, side))
    return sides


def loop_shares_lane(layout: GridLayout, nid: str) -> bool:
    """Whether a node's loops run in a lane other edges need too: past a
    side its own edges take, or in front of a side of the next box that
    edges reach. Such loops keep short of the middle of the lane, where
    those edges run, and leave the lane open to them."""
    lane = loop_lane(layout.placements[nid], layout.loop_sides[nid])
    return any(loop_lane(layout.placements[n], side) == lane for n, side in layout.side_ends)


def loop_depth(edge: Edge, side: AttachDir) -> int:
    """How far a loop runs out from its side of the box."""
    return loop_reach(edge) if side in (AttachDir.LEFT, AttachDir.RIGHT) else 2


def loop_lane(p: NodePlacement, side: AttachDir) -> tuple[int, int]:
    """The grid cell past a box's side that a loop on that side runs in."""
    col, row = p.grid.col, p.grid.row
    return {
        AttachDir.RIGHT: (col + 2, row), AttachDir.LEFT: (col - 2, row),
        AttachDir.BOTTOM: (col, row + 2), AttachDir.TOP: (col, row - 2),
    }[side]


def parallel_edges(graph: Graph) -> list[list[int]]:
    """Groups of two or more edges from one node to another that do not
    all look alike: one is labelled, or their lines or ends differ. Each
    edge of a group keeps a lane of its own, so its label and its
    arrowheads sit on its own line."""
    groups: dict[tuple[str, str], list[int]] = {}
    for i, edge in enumerate(graph.edges):
        if not (
            edge.is_self_reference or edge.style is EdgeStyle.INVISIBLE
            or edge.source_is_subgraph or edge.target_is_subgraph
        ):
            groups.setdefault((edge.source, edge.target), []).append(i)

    def look(i: int) -> tuple:
        e = graph.edges[i]
        return e.label, e.style, e.has_arrow_start, e.arrow_type_start, e.has_arrow_end, e.arrow_type_end

    return [idxs for idxs in groups.values() if len({look(i) for i in idxs}) > 1]


def parallel_offsets(graph: Graph, idxs: list[int]) -> list[int]:
    """How far across the flow each edge of a parallel group runs from the
    middle. In LR the lanes are two rows apart, so a blank row parts each
    label from the next lane; in TD each lane is its label's width and a
    blank column from the next, as the label sits right of its line."""
    vertical = graph.direction.normalized().is_vertical
    positions = [0]
    for i in idxs[:-1]:
        label = graph.edges[i].label
        width = max((display_width(line) for line in label.split("\n")), default=0) if label else 0
        positions.append(positions[-1] + (width + 2 if vertical and width else 2))
    middle = positions[-1] // 2
    return [p - middle for p in positions]
