"""Placement for architecture diagrams, whose nodes come with grid cells,
and the junctions their lines meet at."""
from __future__ import annotations

from typing import TYPE_CHECKING

from ..graph.model import Graph
from ..graph.shapes import NodeShape
from .grid import STRIDE, GridCoord, GridLayout, NodePlacement

if TYPE_CHECKING:
    from ..routing.router import RoutedEdge


def place_on_cells(graph: Graph, layout: GridLayout, extra_gaps: dict[int, int]) -> None:
    """Put each node on the cell its edges' sides gave it, so nodes in one
    row of the source share a row of the drawing and nodes in one column
    share a column. ``extra_gaps`` adds grid cells after a layer (a column
    in LR, a row in TB), by its index."""
    cells = {nid: (graph.grid_positions or {}).get(nid, (0, 0)) for nid in graph.node_order}
    cols = sorted({c for c, _ in cells.values()})
    rows = sorted({r for _, r in cells.values()})
    horizontal = graph.direction.normalized().is_horizontal
    layers = cols if horizontal else rows
    coord: dict[int, int] = {}
    extra = 0
    for i, layer in enumerate(layers):
        extra += extra_gaps.get(i - 1, 0) if i else 0
        coord[layer] = i * STRIDE + 1 + extra
    layout.layer_coords = [coord[layer] for layer in layers]
    col_at = coord if horizontal else {c: i * STRIDE + 1 for i, c in enumerate(cols)}
    row_at = {r: i * STRIDE + 1 for i, r in enumerate(rows)} if horizontal else coord

    for nid, (col, row) in cells.items():
        gc = GridCoord(col=col_at[col], row=row_at[row])
        layout.placements[nid] = NodePlacement(node_id=nid, grid=gc)
        for dc in range(-1, 2):
            for dr in range(-1, 2):
                layout.grid_occupied[(gc.col + dc, gc.row + dr)] = nid


# The sides a junction's lines leave it by, as (dx, dy) toward the line.
JunctionArms = dict[tuple[int, int], set[tuple[int, int]]]


def meet_at_junctions(graph: Graph, layout: GridLayout, routed: list[RoutedEdge]) -> JunctionArms:
    """Run each line that ends at a junction on into its middle cell, so
    the lines of a junction meet in one point and branch there.

    Each junction shrinks to that point. Returns the arms each junction's
    point has, by its (x, y).
    """
    arms: JunctionArms = {}
    centres: dict[str, tuple[int, int]] = {}
    for nid, p in layout.placements.items():
        if graph.nodes[nid].shape is NodeShape.JUNCTION:
            centres[nid] = (p.draw_x + p.draw_width // 2, p.draw_y + p.draw_height // 2)
            p.draw_x, p.draw_y = centres[nid]
            p.draw_width = p.draw_height = 0
    for re in routed:
        path = re.draw_path
        if len(path) < 2:
            continue
        for end, nid in ((0, re.edge.source), (-1, re.edge.target)):
            if nid not in centres:
                continue
            cx, cy = centres[nid]
            path = path if end == 0 else path[::-1]
            (ex, ey), (nx, ny) = path[0], path[1]
            if ey == ny:
                lead = [(cx, cy)] if ey == cy else [(cx, cy), (cx, ey)]
            else:
                lead = [(cx, cy)] if ex == cx else [(cx, cy), (ex, cy)]
            path = _drop_repeats(lead + path)
            if len(path) >= 2:
                (ax, ay), (bx, by) = path[0], path[1]
                arms.setdefault((cx, cy), set()).add(((bx > ax) - (bx < ax), (by > ay) - (by < ay)))
            path = path if end == 0 else path[::-1]
        re.draw_path = path
    return arms


def _drop_repeats(path: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """The path without a point that repeats the one before it or lies on
    a straight run between its neighbours."""
    out: list[tuple[int, int]] = []
    for pt in path:
        if out and out[-1] == pt:
            continue
        if len(out) >= 2:
            (ax, ay), (bx, by) = out[-2], out[-1]
            if (ax == bx == pt[0]) or (ay == by == pt[1]):
                out[-1] = pt
                continue
        out.append(pt)
    return out
