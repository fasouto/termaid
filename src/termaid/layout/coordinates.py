"""Coordinate conversion for the layout engine.

Converts grid positions to drawing (character) coordinates and adjusts
for subgraph bounds that extend into negative space.
"""
from __future__ import annotations

from .grid import GridLayout


def compute_draw_coords(layout: GridLayout) -> None:
    """Convert grid positions to drawing coordinates."""
    for placement in layout.placements.values():
        gc = placement.grid
        # Top-left of the 3x3 block
        x, y = layout.grid_to_draw(gc.col - 1, gc.row - 1)
        w = sum(layout.col_widths.get(gc.col + dc, 1) for dc in range(-1, 2))
        h = sum(layout.row_heights.get(gc.row + dr, 1) for dr in range(-1, 2))
        placement.draw_x = x
        placement.draw_y = y
        placement.draw_width = w
        placement.draw_height = h


# Narrowest box a label is drawn in, so a one-character label still reads
# as a box rather than a dot between lines.
MIN_BOX_WIDTH = 9


def fit_boxes_to_labels(layout: GridLayout) -> None:
    """Shrink each box to what its own label needs, centred where it was.

    A box's grid cells are as wide as the widest label in its column and as
    tall as the tallest in its row, so without this a short label sits in a
    wide, empty box. The box's middle row and column stay on the cells'
    centre, where straight edges run, so a box beside a taller shape keeps
    its label on its edges' row rather than growing a row. Edges into a
    side are routed to the cells' border and moved onto the box's after
    routing.
    """
    for nid, p in layout.placements.items():
        inner_w, inner_h = layout.label_sizes.get(nid, (p.draw_width, p.draw_height))
        width = min(p.draw_width, max(inner_w + 2, MIN_BOX_WIDTH))
        height = min(p.draw_height, inner_h + 2)
        # The box's middle goes where its edges meet the cells' centre.
        p.draw_x += p.draw_width // 2 - width // 2
        p.draw_y += p.draw_height // 2 - height // 2
        p.draw_width, p.draw_height = width, height


def adjust_for_negative_bounds(layout: GridLayout) -> None:
    """Shift all coordinates if subgraph bounds extend into negative space."""
    if not layout.subgraph_bounds:
        return

    min_x = 0
    min_y = 0
    for sb in layout.subgraph_bounds:
        min_x = min(min_x, sb.x)
        min_y = min(min_y, sb.y)

    if min_x >= 0 and min_y >= 0:
        return

    dx = -min_x + 1 if min_x < 0 else 0
    dy = -min_y + 1 if min_y < 0 else 0

    for p in layout.placements.values():
        p.draw_x += dx
        p.draw_y += dy

    for sb in layout.subgraph_bounds:
        sb.x += dx
        sb.y += dy
        sb.dividers = [(upright, at + (dx if upright else dy)) for upright, at in sb.dividers]

    layout.offset_x += dx
    layout.offset_y += dy
