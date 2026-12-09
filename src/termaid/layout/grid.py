"""Grid-based layout engine for flowchart diagrams.

Coordinate systems
------------------
**Grid coordinates** (col, row): logical positions on a coarse grid.
Each node occupies a 3x3 block centered at (col, row). The 8 surrounding
cells are border/attachment cells used for edge routing.

**Draw coordinates** (x, y): character positions in the final output.
Column widths and row heights vary (content, padding, gap, subgraph
borders), so a single grid cell may span many characters.

Layout model
------------
Nodes are separated by ``STRIDE`` grid units (default 4 = 3 block + 1 gap).
Gap cells between node blocks provide routing space for edges.

The ``compute_layout`` function orchestrates the full pipeline:
layer assignment, ordering, placement, sizing, and coordinate conversion.

Submodules
----------
- ``layers``      -- layer assignment, ordering, crossing analysis
- ``placement``   -- node placement and cell sizing
- ``subgraphs``   -- subgraph border expansion and bounding boxes
- ``coordinates`` -- grid-to-draw conversion, negative-bounds adjustment
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, auto

from ..graph.model import Direction, Graph, Subgraph


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

STRIDE = 4  # Grid distance between node centers

# Node sizing constants
MAX_LABEL_WIDTH = 20       # Characters before wrapping

# Subgraph layout constants
SG_BORDER_PAD = 2    # Padding between content and subgraph border
SG_LABEL_HEIGHT = 2  # Space for subgraph label + border line
SG_GAP_PER_LEVEL = SG_BORDER_PAD + SG_LABEL_HEIGHT + 1  # Gap per nesting level


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

class AttachDir(Enum):
    """A side of a box, where an edge leaves or arrives."""
    TOP = auto()
    BOTTOM = auto()
    LEFT = auto()
    RIGHT = auto()


@dataclass
class GridCoord:
    col: int
    row: int

    def __hash__(self) -> int:
        return hash((self.col, self.row))

    def __eq__(self, other: object) -> bool:
        if isinstance(other, GridCoord):
            return self.col == other.col and self.row == other.row
        return NotImplemented


@dataclass
class NodePlacement:
    node_id: str
    grid: GridCoord
    # Drawing coordinates (characters), set after column/row sizing
    draw_x: int = 0
    draw_y: int = 0
    draw_width: int = 0
    draw_height: int = 0


@dataclass
class Divider:
    """A dashed line parting two concurrent regions of a composite state,
    along one grid lane: a column when *upright*, else a row."""
    subgraph_id: str
    upright: bool
    lane: int
    # The nodes on each side of it
    before: set[str]
    after: set[str]
    # Whether it has a slot of its own, a node's lanes wide, with no node
    # in it; else it runs down a gap lane
    own_slot: bool = False


@dataclass
class SubgraphBounds:
    subgraph: Subgraph
    x: int = 0
    y: int = 0
    width: int = 0
    height: int = 0
    # Width the nodes need; a wider title makes ``width`` larger.
    content_width: int = 0
    # The title's rows are along the bottom border: in a BT layout before
    # it is turned upside down, so that they end up under the top border.
    title_below: bool = False
    # The dashed lines between concurrent regions, border to border: each
    # one upright (at a column) or level (at a row), and where it is.
    dividers: list[tuple[bool, int]] = field(default_factory=list)

    @property
    def title_row(self) -> int:
        return self.y + self.height - 2 if self.title_below else self.y + 1


@dataclass
class GridLayout:
    """Result of the layout process."""
    placements: dict[str, NodePlacement] = field(default_factory=dict)
    col_widths: dict[int, int] = field(default_factory=dict)
    row_heights: dict[int, int] = field(default_factory=dict)
    grid_occupied: dict[tuple[int, int], str] = field(default_factory=dict)
    canvas_width: int = 0
    canvas_height: int = 0
    subgraph_bounds: list[SubgraphBounds] = field(default_factory=list)
    offset_x: int = 0
    offset_y: int = 0
    # Grid coordinate of each layer along the flow axis
    layer_coords: list[int] = field(default_factory=list)
    # Width and height each node's label needs inside its border
    label_sizes: dict[str, tuple[int, int]] = field(default_factory=dict)
    # The edge ends each side of each box takes, as (edge index, arriving)
    side_ends: dict[tuple[str, AttachDir], list[tuple[int, bool]]] = field(default_factory=dict)
    # The side of its box each node's loops (A --> A) run out from
    loop_sides: dict[str, AttachDir] = field(default_factory=dict)
    # The columns where lines cross each subgraph's title row, by subgraph
    # id, that the boxes were made wide enough for; before the shift out
    # of negative space
    title_cuts: dict[str, list[int]] = field(default_factory=dict)
    # The lanes the dividers between concurrent regions run along
    dividers: list[Divider] = field(default_factory=list)

    def is_free(self, col: int, row: int, exclude: set[str] | None = None) -> bool:
        """Check if a grid cell is not occupied by any node's 3x3 block."""
        if col < 0 or row < 0:
            return False
        key = (col, row)
        if key not in self.grid_occupied:
            return True
        if exclude and self.grid_occupied[key] in exclude:
            return True
        return False

    def grid_to_draw(self, col: int, row: int) -> tuple[int, int]:
        """Convert grid coordinates to drawing (character) coordinates.
        Returns the top-left position of the cell."""
        x = sum(self.col_widths.get(c, 1) for c in range(col)) + self.offset_x
        y = sum(self.row_heights.get(r, 1) for r in range(row)) + self.offset_y
        return x, y

    def grid_to_draw_center(self, col: int, row: int) -> tuple[int, int]:
        """Convert grid coordinates to the center of the cell in drawing coords."""
        x = sum(self.col_widths.get(c, 1) for c in range(col)) + self.offset_x
        y = sum(self.row_heights.get(r, 1) for r in range(row)) + self.offset_y
        w = self.col_widths.get(col, 1)
        h = self.row_heights.get(row, 1)
        return x + w // 2, y + h // 2


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _layer_order_from_grid(graph: Graph) -> list[list[str]]:
    """Build layer_order from precomputed grid_positions.

    In LR mode, layers = columns, position = row.
    In TB mode, layers = rows, position = column.
    """
    positions = graph.grid_positions
    assert positions is not None
    direction = graph.direction.normalized()

    if direction.is_horizontal:
        # layer = col, order within layer = row
        key_layer = lambda nid: positions.get(nid, (0, 0))[0]
        key_pos = lambda nid: positions.get(nid, (0, 0))[1]
    else:
        # layer = row, order within layer = col
        key_layer = lambda nid: positions.get(nid, (0, 0))[1]
        key_pos = lambda nid: positions.get(nid, (0, 0))[0]

    # Group nodes by layer
    from collections import defaultdict
    by_layer: dict[int, list[str]] = defaultdict(list)
    for nid in graph.node_order:
        by_layer[key_layer(nid)].append(nid)

    # Sort layers and nodes within each layer
    result: list[list[str]] = []
    for layer_idx in sorted(by_layer.keys()):
        nodes = by_layer[layer_idx]
        nodes.sort(key=key_pos)
        result.append(nodes)

    return result


# ---------------------------------------------------------------------------
# Layout orchestrator
# ---------------------------------------------------------------------------

def compute_layout(
    graph: Graph,
    padding_x: int = 4,
    padding_y: int = 0,
    gap: int = 4,
    max_label_width: int | None = None,
    extra_gaps: dict[int, int] | None = None,
    min_lanes: dict[int, int] | None = None,
    *,
    inline_labels: bool = True,
    title_cuts: dict[str, list[int]] | None = None,
    regions_apart: bool = False,
) -> GridLayout:
    """Compute the grid layout for a graph.

    ``extra_gaps`` adds grid cells between layers, by gap index, on top of
    the ones crossing edges get. ``min_lanes`` sets the least size, in
    characters, of grid rows (LR) or columns (TD) across the flow.
    ``inline_labels`` leaves room for edge labels written into their lines
    rather than beside them. ``title_cuts`` gives the columns where lines
    cross each subgraph's title row, as a routed drawing showed them; by
    default they are foreseen from the edge ends. ``regions_apart`` gives
    a divider between concurrent regions side by side a lane of its own,
    off the lanes the regions' lines run in.
    """
    gap = max(gap, 1)  # minimum 1 for arrow visibility
    # Lazy imports to avoid circular references at module load time
    from .layers import (
        assign_layers,
        compute_gap_expansions,
        expand_subgraph_edges,
        order_layers,
        reverse_backward_subgraphs,
        separate_subgraph_layers,
    )
    from .placement import place_nodes, compute_sizes
    from .subgraphs import (
        compute_subgraph_bounds,
        expand_gaps_for_subgraphs,
        fit_titles,
        part_regions,
        title_crossings,
    )
    from .coordinates import adjust_for_negative_bounds, compute_draw_coords, fit_boxes_to_labels

    layout = GridLayout()
    direction = graph.direction.normalized()

    if not graph.node_order:
        return layout

    graph.drop_shared_subgraph_members()

    # For architecture diagrams with precomputed grid positions,
    # build layer_order directly from the positions instead of BFS.
    if graph.grid_positions:
        layer_order = _layer_order_from_grid(graph)
        gap_expansions: dict[int, int] = {}
    else:
        # Step 1: Assign layers via BFS from roots. Edges with subgraph
        # endpoints (A --> B where A/B are subgraphs) are temporarily
        # expanded into member-to-member edges so they constrain layering.
        virtual_edges = expand_subgraph_edges(graph)
        graph.edges.extend(virtual_edges)
        try:
            layers = assign_layers(graph, graph.edges[:len(graph.edges) - len(virtual_edges)])

            # Step 1b: Fix overlapping subgraph layer ranges
            layers = separate_subgraph_layers(graph, layers)
        finally:
            if virtual_edges:
                del graph.edges[len(graph.edges) - len(virtual_edges):]
        layers = reverse_backward_subgraphs(graph, layers)

        # Step 2: Order nodes within layers (barycenter heuristic)
        layer_order = order_layers(graph, layers)

        # Step 2b: Compute extra gap cells for crossing edges
        gap_expansions = compute_gap_expansions(graph, layer_order)

    for gap_idx, extra in (extra_gaps or {}).items():
        gap_expansions[gap_idx] = gap_expansions.get(gap_idx, 0) + extra

    # Step 3: Place nodes on the grid (with expanded gaps for crossings)
    place_nodes(graph, layout, layer_order, direction, gap_expansions)
    part_regions(graph, layout, regions_apart)

    # Step 4: Compute column widths and row heights (with word wrapping)
    compute_sizes(graph, layout, padding_x, padding_y, gap, max_label_width, inline_labels)

    lane_sizes = layout.col_widths if direction.is_vertical else layout.row_heights
    for lane, size in (min_lanes or {}).items():
        lane_sizes[lane] = max(lane_sizes.get(lane, 1), size)
    # A divider has a blank cell each side: in its own slot, the slot's
    # edge lanes, as narrow as a line where no node elsewhere needs more.
    for d in layout.dividers:
        sizes = layout.col_widths if d.upright else layout.row_heights
        if d.own_slot and not any((p.grid.col if d.upright else p.grid.row) == d.lane for p in layout.placements.values()):
            sizes.update({d.lane - 1: 1, d.lane: 1, d.lane + 1: 1})
        else:
            sizes[d.lane] = max(sizes.get(d.lane, 1), 3)

    # Step 5: Expand gaps for subgraph borders and labels
    expand_gaps_for_subgraphs(graph, layout, direction)

    # Step 5b: Make room beside boxes for their notes
    if graph.notes:
        from .notes import reserve_note_room
        reserve_note_room(graph, layout)

    # Step 6: Compute drawing coordinates
    compute_draw_coords(layout)

    # Step 7: Compute subgraph bounds
    layout.title_cuts = title_crossings(graph, layout) if title_cuts is None else title_cuts
    compute_subgraph_bounds(graph, layout)

    # Step 7b: Make room beside boxes stretched by a wide title
    fit_titles(graph, layout)

    # Step 8: Adjust for negative subgraph bounds
    adjust_for_negative_bounds(layout)

    # Step 9: Draw each box only as large as its own label needs
    fit_boxes_to_labels(layout)

    # Step 10: Compute canvas size
    max_x = 0
    max_y = 0
    for p in layout.placements.values():
        max_x = max(max_x, p.draw_x + p.draw_width)
        max_y = max(max_y, p.draw_y + p.draw_height)
    for sb in layout.subgraph_bounds:
        max_x = max(max_x, sb.x + sb.width)
        max_y = max(max_y, sb.y + sb.height)
    layout.canvas_width = max_x
    layout.canvas_height = max_y

    return layout
