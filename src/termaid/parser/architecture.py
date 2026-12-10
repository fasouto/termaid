"""Parser for Mermaid architecture diagrams.

Converts architecture-beta syntax into a Graph model so it can
be rendered using the existing flowchart renderer. Uses the L/R/T/B
direction hints on edges to position nodes on a 2D grid.

Syntax:
    architecture-beta
        group api(cloud)[API]
        service db(database)[Database] in api
        service server(server)[Server] in api
        db:R --> L:server
"""
from __future__ import annotations

import re
from collections.abc import Sequence

from ..graph.model import Direction, Edge, Graph, Node, Subgraph
from ..graph.shapes import NodeShape
from ..utils import line_breaks


# Map architecture icons to node shapes.
_ICON_SHAPES = {
    "cloud": NodeShape.RECTANGLE,
    "database": NodeShape.RECTANGLE,
    "disk": NodeShape.RECTANGLE,
    "server": NodeShape.RECTANGLE,
    "internet": NodeShape.RECTANGLE,
}

# Icon prefixes for labels
_ICON_PREFIX = {
    "cloud": "☁ ",
    "database": "🗄 ",
    "disk": "💾 ",
    "server": "🖥 ",
    "internet": "🌐 ",
}


def parse_architecture(text: str) -> Graph:
    """Parse an architecture-beta diagram into a Graph model."""
    lines = text.strip().splitlines()
    graph = Graph(direction=Direction.TB)

    if not lines:
        return graph

    groups: dict[str, Subgraph] = {}
    edge_hints: list[tuple[str, str, str, str]] = []  # (src, src_dir, tgt, tgt_dir)

    for line in lines[1:]:  # skip "architecture-beta" header
        comment_idx = line.find("%%")
        if comment_idx >= 0:
            line = line[:comment_idx]

        stripped = line.strip()
        if not stripped:
            continue

        # Group: group id(icon)[label] [in parent]
        m = re.match(r'^group\s+(\w+)(?:\(([^)]*)\))?\[([^\]]*)\](?:\s+in\s+(\w+))?', stripped)
        if m:
            gid = m.group(1)
            label = line_breaks(m.group(3), " ")  # a title has one row
            parent_id = m.group(4)

            sg = Subgraph(id=gid, label=label)
            if parent_id and parent_id in groups:
                groups[parent_id].children.append(sg)
                sg.parent = groups[parent_id]
            else:
                graph.subgraphs.append(sg)
            groups[gid] = sg
            continue

        # Service: service id(icon)[label] [in group]
        m = re.match(r'^service\s+(\w+)(?:\(([^)]*)\))?\[([^\]]*)\](?:\s+in\s+(\w+))?', stripped)
        if m:
            sid = m.group(1)
            icon = m.group(2) or ""
            label = line_breaks(m.group(3), "\\n")  # node labels break on a backslash-n
            parent_id = m.group(4)

            prefix = _ICON_PREFIX.get(icon, "")
            shape = _ICON_SHAPES.get(icon, NodeShape.RECTANGLE)

            node = Node(id=sid, label=prefix + label, shape=shape)
            graph.add_node(node)

            if parent_id and parent_id in groups:
                groups[parent_id].node_ids.append(sid)
            continue

        # Junction: junction id [in group]
        m = re.match(r'^junction\s+(\w+)(?:\s+in\s+(\w+))?', stripped)
        if m:
            jid = m.group(1)
            parent_id = m.group(2)

            node = Node(id=jid, label="", shape=NodeShape.JUNCTION)
            graph.add_node(node)

            if parent_id and parent_id in groups:
                groups[parent_id].node_ids.append(jid)
            continue

        # Edge: id{group}?:DIR arrow--arrow DIR:id{group}?
        m = re.match(
            r'^(\w+)(?:\{(\w+)\})?:([LRTB])\s+'
            r'(<?)--(-?)(>?)\s+'
            r'([LRTB]):(\w+)(?:\{(\w+)\})?',
            stripped,
        )
        if m:
            src = m.group(1)
            src_dir = m.group(3)
            has_arrow_start = m.group(4) == "<"
            has_arrow_end = m.group(6) == ">"
            tgt_dir = m.group(7)
            tgt = m.group(8)

            edge = Edge(
                source=src,
                target=tgt,
                has_arrow_start=has_arrow_start,
                has_arrow_end=has_arrow_end,
            )
            graph.add_edge(edge)
            edge_hints.append((src, src_dir, tgt, tgt_dir))
            continue

        # Simpler edge: id --> id or id -- id
        m = re.match(r'^(\w+)\s*(<?)--(-?)(>?)\s*(\w+)', stripped)
        if m:
            src = m.group(1)
            has_arrow_start = m.group(2) == "<"
            has_arrow_end = m.group(4) == ">"
            tgt = m.group(5)

            edge = Edge(
                source=src,
                target=tgt,
                has_arrow_start=has_arrow_start,
                has_arrow_end=has_arrow_end,
            )
            graph.add_edge(edge)

    # A junction is a point where lines meet: it has no line back to
    # itself, and with no lines it is not drawn and takes no room.
    # An edge to a name that no line declares (a typo in a service line is
    # enough) has nothing to be drawn to.
    graph.edges = [e for e in graph.edges if e.source in graph.nodes and e.target in graph.nodes]
    junctions = {nid for nid, n in graph.nodes.items() if n.shape is NodeShape.JUNCTION}
    graph.edges = [e for e in graph.edges if not (e.is_self_reference and e.source in junctions)]
    linked = {nid for e in graph.edges for nid in (e.source, e.target)}
    for jid in junctions - linked:
        del graph.nodes[jid]
        graph.node_order.remove(jid)
        for sg in groups.values():
            if jid in sg.node_ids:
                sg.node_ids.remove(jid)

    # The sides each edge names give every node its cell on a grid.
    if edge_hints and graph.node_order:
        known = [h for h in edge_hints if h[0] in graph.nodes and h[2] in graph.nodes]
        positions = _compute_grid_positions(graph.node_order, known, list(groups.values()))
        _apply_direction_and_positions(graph, positions)

    return graph


# Where a line leaving a node's side goes, as (columns, rows).
_SIDE_STEP = {"R": (1, 0), "L": (-1, 0), "B": (0, 1), "T": (0, -1)}


def _offset(src_dir: str, tgt_dir: str) -> tuple[int, int]:
    """Where the target sits from the source.

    ``a:R -- L:b`` puts b right of a in its row and ``a:B -- T:b`` below it
    in its column. A line that turns (``a:T -- L:b``) leaves a upward and
    comes into b from its left, so b is above a and to its right.
    """
    dc, dr = _SIDE_STEP[src_dir]
    tc, tr = _SIDE_STEP[tgt_dir]
    if (dc == 0) != (tc == 0):
        return dc - tc, dr - tr
    return dc, dr


def _compute_grid_positions(
    node_ids: list[str],
    hints: list[tuple[str, str, str, str]],
    groups: Sequence[Subgraph] = (),
) -> dict[str, tuple[int, int]]:
    """Give each node a (col, row) cell from the sides its edges name.

    Starting from the first node, each node is placed by the first written
    edge that joins it to a node already placed. When that cell is taken,
    or would put the node inside a group it is not in, or stretch its own
    group over another node or group, the node takes the nearest cell that
    does not, and its edge is routed around. A node no edge reaches starts
    a new block right of the others.
    """
    def members(sg: Subgraph) -> frozenset[str]:
        return frozenset(sg.node_ids).union(*(members(child) for child in sg.children))

    boxes = [members(sg) for sg in groups]
    nested = {(i, k) for i, a in enumerate(boxes) for k, b in enumerate(boxes) if a <= b or b <= a}
    groups_of = {nid: [i for i, box in enumerate(boxes) if nid in box] for nid in node_ids}
    # The cells each group's box spans so far: (col0, row0, col1, row1).
    spans: list[tuple[int, int, int, int] | None] = [None] * len(boxes)
    pos: dict[str, tuple[int, int]] = {}
    taken: dict[tuple[int, int], str] = {}

    def inside(cell: tuple[int, int], s: tuple[int, int, int, int]) -> bool:
        return s[0] <= cell[0] <= s[2] and s[1] <= cell[1] <= s[3]

    def grown(i: int, cell: tuple[int, int]) -> tuple[int, int, int, int]:
        s = spans[i]
        if s is None:
            return (*cell, *cell)
        return min(s[0], cell[0]), min(s[1], cell[1]), max(s[2], cell[0]), max(s[3], cell[1])

    def fits(nid: str, cell: tuple[int, int]) -> bool:
        mine = groups_of[nid]
        if any(s is not None and i not in mine and inside(cell, s) for i, s in enumerate(spans)):
            return False
        for i in mine:
            s = grown(i, cell)
            if s == spans[i]:
                continue
            if any(inside(c, s) for c, n in taken.items() if n not in boxes[i]):
                return False
            if any(t is not None and (i, k) not in nested
                   and s[0] <= t[2] and t[0] <= s[2] and s[1] <= t[3] and t[1] <= s[3]
                   for k, t in enumerate(spans)):
                return False
        return True

    def place(nid: str, want: tuple[int, int], along_row: bool) -> None:
        cols = [c for c, _ in taken] + [want[0]]
        rows = [r for _, r in taken] + [want[1]]
        # One cell round everything placed is always free.
        cells = [(c, r) for c in range(min(cols) - 1, max(cols) + 2)
                 for r in range(min(rows) - 1, max(rows) + 2) if (c, r) not in taken]
        # Right and down before left and up, so nodes that want one cell
        # line up in the order written; then nearest first, straight before
        # diagonal, and off the edge's own line before along it.
        cells.sort(key=lambda cell: (
            cell[0] < want[0] or cell[1] < want[1],
            abs(cell[0] - want[0]) + abs(cell[1] - want[1]),
            cell[0] != want[0] and cell[1] != want[1],
            (cell[0] != want[0]) == along_row,
        ))
        cell = next((c for c in cells if fits(nid, c)), cells[0])
        pos[nid] = cell
        taken[cell] = nid
        for i in groups_of[nid]:
            spans[i] = grown(i, cell)

    for start in node_ids:
        if start in pos:
            continue
        right = max((c for c, _ in pos.values()), default=-1) + 1
        top = min((r for _, r in pos.values()), default=0)
        place(start, (right, top), along_row=True)
        placed_one = True
        while placed_one:
            placed_one = False
            for src, src_dir, tgt, tgt_dir in hints:
                if (src in pos) == (tgt in pos):
                    continue
                dc, dr = _offset(src_dir, tgt_dir)
                if src in pos:
                    sc, sr = pos[src]
                    place(tgt, (sc + dc, sr + dr), along_row=dr == 0)
                else:
                    tc, tr = pos[tgt]
                    place(src, (tc - dc, tr - dr), along_row=dr == 0)
                placed_one = True
                break

    min_col = min(c for c, _ in pos.values())
    min_row = min(r for _, r in pos.values())
    return {nid: (c - min_col, r - min_row) for nid, (c, r) in pos.items()}


def _apply_direction_and_positions(
    graph: Graph,
    positions: dict[str, tuple[int, int]],
) -> None:
    """Set graph direction and grid_positions for the layout engine.

    Each edge is turned to run along the direction, so ``db:L -- R:server``
    is drawn like ``server:R -- L:db`` and not routed as a back edge.
    """
    if not positions:
        return

    # The diagram flows the way most of its lines run.
    ends = [(positions[e.source], positions[e.target]) for e in graph.edges
            if e.source in positions and e.target in positions]
    across = sum(a[1] == b[1] for a, b in ends)
    down = sum(a[0] == b[0] for a, b in ends)
    graph.direction = Direction.LR if across >= down else Direction.TB

    graph.grid_positions = positions

    def key(nid: str) -> tuple[int, int]:
        c, r = positions[nid]
        return (c, r) if graph.direction == Direction.LR else (r, c)

    for e in graph.edges:
        if e.source in positions and e.target in positions and key(e.source) > key(e.target):
            e.source, e.target = e.target, e.source
            e.has_arrow_start, e.has_arrow_end = e.has_arrow_end, e.has_arrow_start


def drop_icons(graph: Graph) -> None:
    """Take the emoji icons off service labels, for ASCII output."""
    for node in graph.nodes.values():
        for prefix in _ICON_PREFIX.values():
            if node.label.startswith(prefix):
                node.label = node.label[len(prefix):]
                break
