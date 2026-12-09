"""Tests for edge routing (A* pathfinding and direction selection)."""
from __future__ import annotations

import pytest

from termaid.parser.flowchart import parse_flowchart
from termaid.layout.grid import compute_layout
from termaid.routing.router import route_edges, RoutedEdge
from termaid.routing.pathfinder import find_path, simplify_path, heuristic


class TestHeuristic:
    def test_same_point(self):
        assert heuristic(0, 0, 0, 0) == 0.0

    def test_horizontal(self):
        assert heuristic(0, 0, 5, 0) == 5.0

    def test_vertical(self):
        assert heuristic(0, 0, 0, 5) == 5.0

    def test_diagonal_penalty(self):
        # Manhattan distance is 10, but +1 corner penalty
        assert heuristic(0, 0, 5, 5) == 11.0


class TestPathfinder:
    def test_straight_path(self):
        path = find_path(0, 0, 5, 0, lambda c, r: True)
        assert path is not None
        assert path[0] == (0, 0)
        assert path[-1] == (5, 0)

    def test_path_around_obstacle(self):
        # Obstacle at (2, 0)
        def is_free(c, r):
            return not (c == 2 and r == 0)

        path = find_path(0, 0, 4, 0, is_free)
        assert path is not None
        assert (2, 0) not in path
        assert path[0] == (0, 0)
        assert path[-1] == (4, 0)

    def test_no_path(self):
        # Completely walled off
        def is_free(c, r):
            return c == 0 and r == 0

        path = find_path(0, 0, 5, 5, is_free)
        assert path is None

    def test_adjacent_cells(self):
        path = find_path(0, 0, 1, 0, lambda c, r: True)
        assert path == [(0, 0), (1, 0)]


    @staticmethod
    def _ring(horizontal_top: bool) -> dict[tuple[int, int], bool]:
        """Crossing cells around (9..11, 9..11). The sides only let a path
        through when the top and bottom hold horizontal lines."""
        ring = {(c, r): horizontal_top for c in range(8, 13) for r in (8, 12)}
        ring.update({(c, r): not horizontal_top for c in (8, 12) for r in range(9, 12)})
        return ring

    @staticmethod
    def _walled_grid(calls: list):
        """An open grid with no far edge, and a wall at column 5 down to row 60."""
        def is_free(c, r):
            calls.append((c, r))
            return c >= 0 and r >= 0 and not (c == 5 and r <= 60)
        return is_free

    def test_goal_walled_in_by_crossings_fails_without_searching_the_grid(self):
        calls: list = []
        path = find_path(0, 0, 10, 10, self._walled_grid(calls), crossings=self._ring(False))
        assert path is None
        # Searching to max_iterations checked about 6,000 cells.
        assert len(calls) < 2000

    def test_open_goal_far_away_is_not_checked_for_a_wall_across_the_grid(self):
        calls: list = []

        def is_free(c, r):
            calls.append((c, r))
            return True

        path = find_path(0, 0, 150, 0, is_free)
        assert path is not None and path[-1] == (150, 0)
        # Walking back from the goal until it meets the search checked
        # about 5,000 cells; the search itself checks about 250.
        assert len(calls) < 1500

    def test_goal_behind_crossings_is_still_found_after_a_long_search(self):
        path = find_path(0, 0, 10, 10, self._walled_grid([]), crossings=self._ring(True))
        assert path is not None and path[-1] == (10, 10)
        i = next(i for i, (c, r) in enumerate(path) if r in (8, 12) and 8 <= c <= 12)
        assert path[i - 1][0] == path[i][0] == path[i + 1][0]

    def test_crossing_cell_is_passed_straight(self):
        line = {(c, 2): True for c in range(5)}
        path = find_path(0, 0, 4, 4, lambda c, r: True, crossings=line)
        i = next(i for i, (_, r) in enumerate(path) if r == 2)
        assert path[i - 1][0] == path[i][0] == path[i + 1][0]


class TestSimplifyPath:
    def test_already_simple(self):
        assert simplify_path([(0, 0), (5, 0)]) == [(0, 0), (5, 0)]

    def test_straight_line(self):
        path = [(0, 0), (1, 0), (2, 0), (3, 0)]
        assert simplify_path(path) == [(0, 0), (3, 0)]

    def test_one_corner(self):
        path = [(0, 0), (1, 0), (2, 0), (2, 1), (2, 2)]
        result = simplify_path(path)
        assert result == [(0, 0), (2, 0), (2, 2)]

    def test_two_corners(self):
        path = [(0, 0), (1, 0), (2, 0), (2, 1), (2, 2), (3, 2), (4, 2)]
        result = simplify_path(path)
        assert result == [(0, 0), (2, 0), (2, 2), (4, 2)]


def _first_turn_row(re) -> int:
    return re.grid_path[1][1]


class TestEdgeRouting:
    def test_simple_lr_routing(self):
        g = parse_flowchart("graph LR\n  A --> B")
        layout = compute_layout(g)
        routed = route_edges(g, layout)
        assert len(routed) == 1
        re = routed[0]
        assert re.edge.source == "A"
        assert re.edge.target == "B"
        assert len(re.draw_path) >= 2

    def test_all_edges_routed(self):
        g = parse_flowchart("graph LR\n  A --> B\n  A --> C\n  B --> D")
        layout = compute_layout(g)
        routed = route_edges(g, layout)
        assert len(routed) == 3

    def test_self_reference_routing(self):
        g = parse_flowchart("graph LR\n  A --> A")
        layout = compute_layout(g)
        routed = route_edges(g, layout)
        assert len(routed) == 1
        re = routed[0]
        assert len(re.draw_path) >= 3  # Self-loop has multiple points

    def test_no_edge_through_node(self):
        """Edges should not route through node interiors."""
        g = parse_flowchart("graph LR\n  A --> B\n  A --> C\n  B --> D\n  C --> D")
        layout = compute_layout(g)
        routed = route_edges(g, layout)

        # Collect all node grid cells
        node_cells: dict[tuple[int, int], str] = {}
        for nid, p in layout.placements.items():
            for dc in range(-1, 2):
                for dr in range(-1, 2):
                    node_cells[(p.grid.col + dc, p.grid.row + dr)] = nid

        for re in routed:
            for col, row in re.grid_path[1:-1]:  # Skip start and end
                if (col, row) in node_cells:
                    owner = node_cells[(col, row)]
                    # This cell belongs to a node, but it should only be the source or target
                    assert owner in (re.edge.source, re.edge.target), (
                        f"Edge {re.edge.source}->{re.edge.target} routes through "
                        f"node {owner} at ({col}, {row})"
                    )

    def test_draw_path_coordinates_valid(self):
        """Draw path coordinates should be non-negative."""
        g = parse_flowchart("graph LR\n  A --> B --> C")
        layout = compute_layout(g)
        routed = route_edges(g, layout)
        for re in routed:
            for x, y in re.draw_path:
                assert x >= 0, f"Negative x in path: {x}"
                assert y >= 0, f"Negative y in path: {y}"

    def test_soft_obstacles_prevent_overlap(self):
        """Edges routed later should prefer paths that don't overlap earlier edges."""
        g = parse_flowchart("graph LR\n  A --> C\n  B --> D\n  A --> D\n  B --> C")
        layout = compute_layout(g)
        routed = route_edges(g, layout)
        # Check that at least some edges have different paths
        paths = [tuple(re.grid_path) for re in routed]
        # Not all paths should be identical
        assert len(set(paths)) > 1

    def test_fan_out_branches_off_one_bus(self):
        g = parse_flowchart("graph TD\n  A --> B & C & D & E")
        layout = compute_layout(g)
        routed = route_edges(g, layout)
        bent = [re for re in routed if len(re.grid_path) > 2]
        assert len(bent) >= 3
        assert len({_first_turn_row(re) for re in bent}) == 1

    def test_fan_out_is_as_tall_as_a_single_edge(self):
        from termaid import render

        single = render("graph TD\n  A --> B")
        fan_out = render("graph TD\n  A --> B & C & D & E")
        assert len(fan_out.splitlines()) == len(single.splitlines())

    @pytest.mark.parametrize("gap", [1, 2, 3])
    def test_arrowheads_stay_off_the_bus_with_small_gaps(self, gap):
        from termaid import render

        out = render("graph TD\n  A --> B & C & D", gap=gap, padding_y=0)
        arrow_rows = [line for line in out.splitlines() if "▼" in line]
        assert arrow_rows and all("─" not in line for line in arrow_rows)

    def test_labeled_fan_out_keeps_a_lane_per_edge(self):
        g = parse_flowchart("graph TD\n  A -->|one| B\n  A -->|two| C\n  A -->|three| D")
        layout = compute_layout(g)
        routed = route_edges(g, layout)
        bent = [re for re in routed if len(re.grid_path) > 2]
        assert len({_first_turn_row(re) for re in bent}) == len(bent)

    @pytest.mark.parametrize(
        "fan_out", ["B --> B1 & B2 & B3 & B4 & B5 & B6", "B --> B6 & B5 & B4 & B3 & B2 & B1"]
    )
    def test_fan_out_keeps_one_bus_when_another_shares_the_gap(self, fan_out):
        g = parse_flowchart(f"graph LR\n  R --> A & B\n  A --> A1 & A2\n  {fan_out}")
        layout = compute_layout(g, padding_y=0, gap=2)
        routed = route_edges(g, layout)
        lanes: dict[str, set[int]] = {}
        for re in routed:
            for (c1, r1), (c2, r2) in zip(re.grid_path, re.grid_path[1:]):
                if c1 == c2 and r1 != r2:
                    lanes.setdefault(re.edge.source, set()).add(c1)
        assert all(len(cols) == 1 for cols in lanes.values()), lanes

    @pytest.mark.parametrize("direction", ["TD", "LR"])
    def test_odd_fan_out_has_no_crossing(self, direction):
        from termaid import render
        from tests.conftest import edge_targets

        out = render(f"graph {direction}\n  A --> B & C & D")
        assert "┼" not in out
        assert edge_targets(out.split("\n"), "A", ["A", "B", "C", "D"]) == {"B", "C", "D"}

    def test_labeled_sibling_keeps_its_label_and_makes_no_crossing(self):
        from termaid import render
        from tests.conftest import edge_targets

        out = render("graph TD\n  A -->|yes| B\n  A --> C\n  A --> D")
        assert "┼" not in out
        assert "yes" in out
        assert edge_targets(out.split("\n"), "A", ["A", "B", "C", "D"]) == {"B", "C", "D"}


def _fan_in(direction: str, n: int, extra: str = "") -> str:
    from termaid import render

    return render(f"graph {direction}\n" + "".join(f"  S{i} --> T\n" for i in range(n)) + extra)


def _arrows(out: str) -> list[tuple[int, int]]:
    return [(r, c) for r, line in enumerate(out.split("\n")) for c, ch in enumerate(line) if ch in "▼▲►◄"]


class TestFanIn:
    """Unlabelled edges into one node from nodes with no other outgoing
    edge merge into one trunk with one arrowhead, as a fan-out branches off
    one bus."""

    def test_fan_in_is_as_tall_as_a_single_edge(self):
        from termaid import render

        single = render("graph TD\n  A --> T")
        assert len(_fan_in("TD", 30).splitlines()) == len(single.splitlines())

    @pytest.mark.parametrize("direction", ["LR", "RL"])
    def test_wide_fan_in_is_as_wide_as_a_small_one(self, direction):
        width = lambda out: max(map(len, out.splitlines()))  # noqa: E731
        assert width(_fan_in(direction, 8)) == width(_fan_in(direction, 2))

    @pytest.mark.parametrize("direction", ["TD", "BT", "LR", "RL"])
    @pytest.mark.parametrize("n", [3, 6])
    def test_every_source_reaches_the_one_arrowhead_with_no_crossing(self, direction, n):
        from tests.conftest import edge_targets

        out = _fan_in(direction, n)
        names = [f"S{i}" for i in range(n)] + ["T"]
        assert len(_arrows(out)) == 1
        assert "┼" not in out
        for i in range(n):
            assert edge_targets(out.split("\n"), f"S{i}", names) == {"T"}

    def test_dotted_and_solid_edges_keep_separate_trunks(self):
        from termaid import render

        out = render("graph TD\n  A --> T\n  B --> T\n  C -.-> T\n  D -.-> T")
        assert len(_arrows(out)) == 2

    @pytest.mark.parametrize("arrow, solid", [("==>", "─│"), ("-.->", "─│━┃")])
    def test_a_styled_trunk_keeps_its_style(self, arrow, solid):
        from termaid import render

        lines = render("graph TD\n" + "".join(f"  S{i} {arrow} T\n" for i in range(5))).split("\n")
        target_top = next(r for r in range(5, len(lines)) if "┌" in lines[r])
        assert not any(ch in solid for row in lines[5:target_top] for ch in row)

    def test_a_labelled_edge_keeps_its_lane_and_label(self):
        from tests.conftest import edge_targets

        out = _fan_in("TD", 3, "  L -->|yes| T\n")
        assert "yes" in out
        assert len(_arrows(out)) == 2
        names = ["S0", "S1", "S2", "L", "T"]
        for source in ("S0", "S1", "S2", "L"):
            assert edge_targets(out.split("\n"), source, names) == {"T"}


class TestInvisibleLinks:
    """An invisible link (~~~) places its nodes and draws nothing, not even
    the stubs where a line would leave or reach a box."""

    @pytest.mark.parametrize("src, box", [
        ("flowchart LR\n  A ~~~ B\n  B --> C", "A"),
        ("flowchart TD\n  A ~~~ B\n  A --> C", "B"),
    ])
    def test_no_stub_on_a_box_only_linked_invisibly(self, src, box):
        from termaid import render
        from tests.conftest import find_box

        out = render(src)
        lines = out.split("\n")
        top, bottom, left, right = find_box(lines, box)
        ring = [lines[top][left:right + 1], lines[bottom][left:right + 1]]
        ring += [lines[r][c] for r in range(top + 1, bottom) for c in (left, right)]
        assert not set("".join(ring)) & set("┬┴├┤┼"), out


class TestNarrowBackEdges:
    """With one-line gaps, a back edge's arrowhead replaced its last
    corner, and its label sat between the boxes under another edge."""

    NARROW = {"gap": 1, "padding_x": 0, "max_label_width": 9}

    def test_arrowhead_and_corner_both_show(self):
        from termaid import render

        out = render("graph LR\n  A --> B --> C --> A", **self.NARROW)
        lines = out.split("\n")
        arrow_row = next(r for r, line in enumerate(lines) if "▲" in line)
        assert "─" not in lines[arrow_row] and "╰" in lines[arrow_row + 1], out

    def test_label_sits_by_its_own_edge(self):
        from termaid import render

        out = render(
            "flowchart LR\n  Draft --> Review\n  Review -->|changes requested| Draft\n  Review --> Merge",
            **self.NARROW,
        )
        lines = out.split("\n")
        box_bottom = next(r for r, line in enumerate(lines) if line.startswith("└"))
        lane = next(r for r, line in enumerate(lines) if "╰" in line)
        label = next(r for r, line in enumerate(lines) if "changes" in line)
        assert label > box_bottom and abs(label - lane) == 1, out
        assert "─" not in lines[lane - 1], out


class TestFanOutKeepsEachEdgeLook:
    """A fan-out shares its trunk only between edges that look alike at the
    source, so a dotted or two-way edge never borrows another's line."""

    def test_a_dotted_edge_stays_dotted_beside_a_solid_one(self):
        from termaid import render

        out = render("graph TD\n  A -.-> B\n  A --> C")
        assert "┆" in out

    def test_a_two_way_edge_does_not_put_its_arrowhead_on_a_one_way_trunk(self):
        from termaid import render

        lines = render("graph TD\n  A --> B\n  A <--> C").split("\n")
        b_col = lines[1].index("A")
        b_top = next(r for r, line in enumerate(lines) if "B" in line) - 1
        assert lines[b_top - 1][b_col] == "▼"


class TestUnrelatedEdgesStayApart:
    """Edges with no common endpoint may cross but never share a run or a T
    junction, so each line leads only to its own targets."""

    PIPELINE_NODES = [
        "Webhook received", "Signature valid?", "Reject 401", "Parse payload",
        "Event type", "Settle invoice", "Reverse ledger entry", "Open case",
        "Notify ops", "Emit domain event", "Publish to Kafka", "Done",
    ]

    def _targets(self, fixture: str, labels: list[str]) -> dict[str, set[str]]:
        from termaid import render
        from tests.conftest import FLOWCHARTS_DIR, edge_targets

        lines = render((FLOWCHARTS_DIR / fixture).read_text(encoding="utf-8")).split("\n")
        return {label: edge_targets(lines, label, labels) for label in labels}

    def test_pipeline_edges_reach_only_their_targets(self):
        reached = self._targets("subgraph_pipeline.mmd", self.PIPELINE_NODES)
        assert {
            "Reject 401": reached["Reject 401"],
            "Parse payload": reached["Parse payload"],
            "Notify ops": reached["Notify ops"],
        } == {
            "Reject 401": {"Done"},
            "Parse payload": {"Event type"},
            "Notify ops": {"Emit domain event"},
        }

    def _pipeline_lines(self) -> list[str]:
        from termaid import render
        from tests.conftest import FLOWCHARTS_DIR

        return render((FLOWCHARTS_DIR / "subgraph_pipeline.mmd").read_text(encoding="utf-8")).split("\n")

    def test_edge_leaves_through_the_flow_facing_border(self):
        from tests.conftest import find_box

        lines = self._pipeline_lines()
        top, bottom, left, right = find_box(lines, "Parse payload")
        sides = {lines[r][left] + lines[r][right] for r in range(top + 1, bottom)}
        assert (sides, lines[bottom][left:right + 1].count("┬")) == ({"││"}, 1)

    def test_edge_enters_a_stacked_subgraph_through_its_top_border(self):
        from tests.conftest import find_box

        lines = self._pipeline_lines()
        top, bottom, left, right = find_box(lines, "Delivery")
        side_crossings = sum(lines[r][c] == "┼" for r in range(top, bottom + 1) for c in (left, right))
        assert (lines[top].count("┼"), side_crossings) == (2, 0)

    def test_edges_without_subgraphs_reach_only_their_targets(self):
        reached = self._targets("unrelated_edges.mmd", ["A", "B", "C", "D", "E"])
        assert {name: reached[name] for name in "ABC"} == {
            "A": {"E"},
            "B": {"E"},
            "C": {"D", "E"},
        }

    def test_gap_grows_when_no_clean_route_fits(self):
        reached = self._targets("unrelated_edges_gap.mmd", ["A", "B", "C", "D", "E"])
        assert {name: reached[name] for name in "ABC"} == {
            "A": {"B", "C", "D"},
            "B": {"D", "E"},
            "C": {"E"},
        }


class TestLongSearches:
    # A search that runs out of steps used to fall back to one corner
    # straight through other boxes, here ch -> Read0.
    CROWDED_STATES = """stateDiagram-v2
  [*] --> Read0
  state Comp99 {
    ConfigX1 --> RefreshX2
    state NestedComp99 {
      deep1 --> deep2
    }
    RefreshX2 --> NestedComp99
    RefreshX2 --> [*]
  }
  Write4 --> Parse6 : write build test timeout refresh
  Read0 --> Ship1
  Ship1 --> Import2
  Ship1 --> Sync3 : next
  Parse6 --> Write7
  Parse6 --> Comp99
  Read0 --> fk
  fk --> Pa
  Pb --> jn
  jn --> Sync3
  Write7 --> ch
  ch --> Read0 : a
  ch --> Parse6 : b
"""

    def test_no_edge_runs_through_a_box(self):
        from termaid import _parse_graph, _source_text
        from termaid.routing.router import _path_axes, layout_and_route

        layout, routed = layout_and_route(_parse_graph(_source_text(self.CROWDED_STATES, False)[1]), 4, 2, 4, None)
        through = set()
        for re in routed:
            ends = {re.grid_path[0], re.grid_path[-1]}
            if any(not layout.is_free(*cell) for cell in _path_axes(re.grid_path).keys() - ends):
                through.add(f"{re.edge.source}->{re.edge.target}")
        assert through == set()


class TestCrowdedGapPasses:
    """A crowded gap is grown and the graph routed again, but only while a
    routing pass is cheap."""

    @staticmethod
    def _passes(source: str, monkeypatch) -> int:
        import termaid.routing.router as router
        from termaid import render

        passes = []
        route = router.route_edges
        monkeypatch.setattr(router, "route_edges", lambda *a, **k: passes.append(1) or route(*a, **k))
        render(source)
        return len(passes)

    def test_small_graph_is_routed_again_with_a_wider_gap(self, monkeypatch):
        from tests.conftest import FLOWCHARTS_DIR

        source = (FLOWCHARTS_DIR / "unrelated_edges_gap.mmd").read_text(encoding="utf-8")
        assert self._passes(source, monkeypatch) == 2

    def test_large_graph_is_routed_once(self, monkeypatch):
        from tests.conftest import FLOWCHARTS_DIR

        source = (FLOWCHARTS_DIR / "unrelated_edges_gap.mmd").read_text(encoding="utf-8")
        source += "".join(f"    X{i} --> Y{i}\n" for i in range(20))
        assert self._passes(source, monkeypatch) == 1


class TestSubgraphEdgeRouting:
    """Edges to/from subgraph IDs attach to the subgraph border (issue #6)."""

    SIMPLE = (
        "flowchart TD\n"
        "subgraph A\n  A1\n  A2\nend\n"
        "subgraph B\n  B1\n  B2\nend\n"
        "A --> B\n"
    )

    def _sg_box(self, layout, sg_id):
        for sb in layout.subgraph_bounds:
            if sb.subgraph.id == sg_id:
                return sb
        raise AssertionError(f"no bounds for subgraph {sg_id}")

    def test_endpoints_on_subgraph_borders(self):
        g = parse_flowchart(self.SIMPLE)
        layout = compute_layout(g)
        routed = route_edges(g, layout)
        assert len(routed) == 1
        path = routed[0].draw_path
        assert len(path) >= 2

        box_a = self._sg_box(layout, "A")
        box_b = self._sg_box(layout, "B")

        # Start point sits on A's border rectangle
        sx, sy = path[0]
        assert sy == box_a.y + box_a.height - 1
        assert box_a.x <= sx <= box_a.x + box_a.width - 1

        # End point sits on B's border rectangle
        ex, ey = path[-1]
        assert ey == box_b.y
        assert box_b.x <= ex <= box_b.x + box_b.width - 1

    def test_endpoints_not_inside_boxes(self):
        """No visible path point may fall strictly inside either subgraph box."""
        g = parse_flowchart(self.SIMPLE)
        layout = compute_layout(g)
        routed = route_edges(g, layout)
        box_a = self._sg_box(layout, "A")
        box_b = self._sg_box(layout, "B")
        for x, y in routed[0].draw_path:
            for box in (box_a, box_b):
                inside = (
                    box.x < x < box.x + box.width - 1
                    and box.y < y < box.y + box.height - 1
                )
                assert not inside, f"path point ({x},{y}) inside subgraph box"

    def test_all_mixed_edges_routed(self):
        src = (
            "flowchart TD\n"
            "subgraph A\n  A1\n  A2\nend\n"
            "subgraph B\n  B1\n  B2\nend\n"
            "A --> C --> B\n"
            "A --> B\n"
            "A --> B1\n"
            "A1 --> A2\n"
            "A1 --> B1\n"
            "A1 --> B\n"
            "A1 --> C\n"
            "C --> B1\n"
        )
        g = parse_flowchart(src)
        layout = compute_layout(g)
        routed = route_edges(g, layout)
        assert len(routed) == len(g.edges) == 9
        # Every routed edge has a drawable path
        for re in routed:
            assert len(re.draw_path) >= 2

    def test_subgraph_self_edge_does_not_crash(self):
        src = "flowchart TD\nsubgraph A\n  A1\nend\nA --> A\n"
        g = parse_flowchart(src)
        layout = compute_layout(g)
        route_edges(g, layout)  # must not raise


class TestCrossingEdgeBetweenStackedSubgraphs:
    """An edge from one subgraph into the one below leaves through the bottom
    border and enters through the top border, without running outside."""

    def _render(self) -> list[str]:
        from termaid import render
        from tests.conftest import FLOWCHARTS_DIR

        return render((FLOWCHARTS_DIR / "subgraph_crossing_edge.mmd").read_text(encoding="utf-8")).split("\n")

    def test_edge_stays_within_subgraph_columns(self):
        from tests.conftest import find_box

        lines = self._render()
        a, b = find_box(lines, "A"), find_box(lines, "B")
        lo, hi = min(a[2], b[2]), max(a[3], b[3])
        outside = [
            (row, col, ch)
            for row, line in enumerate(lines)
            for col, ch in enumerate(line)
            if ch != " " and not lo <= col <= hi
        ]
        assert outside == []

    def test_edge_crosses_facing_borders(self):
        from tests.conftest import find_box

        lines = self._render()
        a, b = find_box(lines, "A"), find_box(lines, "B")
        assert "┼" in lines[a[1]][a[2]:a[3] + 1]
        assert "┼" in lines[b[0]][b[2]:b[3] + 1]


class TestBackEdgeSide:
    """A back edge runs up the side where it crosses fewer edges, rather
    than always round the right of the drawing."""

    ORDER = (
        "flowchart TD\n"
        "  Order[New order] --> Stock{In stock?}\n"
        "  Stock -->|yes| Pay[Take payment]\n"
        "  Stock -->|no| Back[Backorder]\n"
        "  Back -.-> Notify([Email customer])\n"
        "  Pay --> Paid{Paid?}\n"
        "  Paid -->|yes| Ship[Ship it]\n"
        "  Paid -->|no| Retry[Retry card]\n"
        "  Retry --> Pay\n"
        "  Ship --> Done((Done))\n"
        "  Notify --> Done"
    )
    LABELS = ["New order", "In stock?", "Take payment", "Backorder", "Paid?", "Ship it", "Retry card"]

    def test_a_retry_edge_takes_the_gap_between_its_columns(self):
        from termaid import render
        from tests.conftest import edge_cells, edge_targets, find_box

        out = render(self.ORDER)
        lines = out.split("\n")
        assert edge_targets(lines, "Retry card", self.LABELS) == {"Take payment"}
        # Round the right it crossed the line out of Backorder, and pushed
        # the line into Done across the one into Retry card.
        assert out.count("┼") == 1, out
        cells = edge_cells(lines, "Retry card", self.LABELS)
        _, _, _, pay_right = find_box(lines, "Take payment")
        _, _, retry_left, _ = find_box(lines, "Retry card")
        assert all(pay_right < c < retry_left for _, c in cells), "\n".join(lines)

    def test_a_back_edge_with_nothing_in_its_way_keeps_to_the_right(self):
        from termaid import render
        from tests.conftest import edge_cells, find_box

        lines = render("flowchart TD\n  A --> B --> C\n  C --> A").split("\n")
        _, _, _, right = find_box(lines, "C")
        lane = {c for r, c in edge_cells(lines, "C", ["A", "B", "C"]) if lines[r][c] == "│"}
        assert lane and min(lane) > right
