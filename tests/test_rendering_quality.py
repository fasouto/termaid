"""Tests for rendering quality issues.

These tests document known rendering bugs and verify fixes.
Each test is marked with xfail until the corresponding bug is fixed.
"""
from __future__ import annotations

import re

import pytest

from termaid import render
from tests.conftest import FIXTURES_DIR


class TestTrailingDanglingCharacters:
    """Bug 2: Trailing dangling characters after back-edge junctions."""

    def test_back_edge_no_trailing_chars(self):
        """Back edges should not leave trailing chars after junction characters.

        With D-->A and D-->B back edges, the output shows:
            │  B  │◄─┼─     (trailing ─ after ┼)
            │  D  ├──┴─     (trailing ─ after ┴)
        """
        src = "graph TD\n  A-->B\n  B-->C\n  C-->D\n  D-->A\n  D-->B"
        out = render(src)
        for line in out.split("\n"):
            stripped = line.rstrip()
            if stripped.endswith("┼─") or stripped.endswith("┴─"):
                pytest.fail(f"Trailing '─' after junction: {stripped!r}")

    def test_single_back_edge_no_trailing(self):
        """A single back edge should not leave trailing chars."""
        src = "graph TD\n  A-->B\n  B-->C\n  C-->A"
        out = render(src)
        for line in out.split("\n"):
            stripped = line.rstrip()
            if stripped.endswith("┼─") or stripped.endswith("┴─"):
                pytest.fail(f"Trailing '─' after junction: {stripped!r}")


class TestArrowBorderCollision:
    """Bug 3: Arrow tip ◄ collides with node border ├."""

    def test_hub_node_no_arrow_border_collision(self):
        """A node receiving and sending edges should not have ├◄ collision.

        With 3 inputs and 3 outputs on node D, the output shows:
            │  D  ├◄─╮──────────╯
        The ├ (outgoing border) and ◄ (incoming arrow) should not be adjacent.
        """
        src = "graph TD\n  A-->D\n  B-->D\n  C-->D\n  D-->E\n  D-->F\n  D-->G"
        out = render(src)
        assert "├◄" not in out, f"Arrow-border collision ├◄ found:\n{out}"

    def test_fan_in_edge_touches_border(self):
        """Fan-in edges should not connect directly to unrelated node borders.

        With 4 nodes pointing to E, the output shows:
            │  C  │  ╭─┤  C  │
        The ╭─┤ means the routing edge runs directly into C's border.
        """
        src = "graph TD\n  A-->E\n  B-->E\n  C-->E\n  D-->E"
        out = render(src)
        # ╭─┤ means an edge line runs into a node's right border
        assert "╭─┤" not in out, f"Edge connects to wrong node border:\n{out}"


class TestJunctionCharacters:
    """Bug 5: Wrong junction characters in LR branching."""

    def test_lr_branch_no_corner_before_arrow(self):
        """LR branching edges should not have ╭► or ╯► sequences.

        With cross-connected A->C, A->D, B->C, B->D, the output shows:
            │  A  ├──╭►│  C  │
            │  B  ├──╯►│  D  │
        ╭► and ╯► are wrong: the corner implies a turn but ► goes straight right.
        """
        src = "graph LR\n  A-->C\n  B-->D\n  A-->D\n  B-->C"
        out = render(src)
        assert "╭►" not in out, f"Wrong junction ╭► in LR branch:\n{out}"
        assert "╯►" not in out, f"Wrong junction ╯► in LR branch:\n{out}"


class TestSubgraphLayout:
    """Bug 7: Nodes rendered in wrong subgraph when cross-boundary edges exist."""

    def test_nodes_stay_in_declared_subgraph(self):
        """Nodes should be visually inside their declared subgraph.

        With A,B in S1 and C,D in S2, plus cross-edges B-->C and A-->D,
        node B (belongs to S1) gets rendered inside S2's visual boundary.
        """
        src = (
            "graph TD\n"
            "  subgraph S1\n    A-->B\n  end\n"
            "  subgraph S2\n    C-->D\n  end\n"
            "  B-->C\n  A-->D"
        )
        out = render(src)
        lines = out.split("\n")

        # Find the row where S2 label appears
        s2_start = None
        for i, line in enumerate(lines):
            if "S2" in line:
                s2_start = i
                break

        assert s2_start is not None, f"S2 not found in output:\n{out}"

        # Find row where B appears
        b_row = None
        for i, line in enumerate(lines):
            if "  B  " in line:
                b_row = i
                break

        assert b_row is not None, f"Node B not found in output:\n{out}"

        # B should appear BEFORE S2 starts (it belongs to S1)
        assert b_row < s2_start, (
            f"Node B (row {b_row}) appears after S2 label (row {s2_start}), "
            f"but B belongs to S1:\n{out}"
        )


class TestMissingEdges:
    """Bug 8: Edges missing when labels overlap with crossings."""

    def test_all_four_edges_rendered(self):
        """All 4 edges should be visible even with crossing labels.

        With A-->|left|C, B-->|right|D, A-->D, B-->C, only 2 arrows
        appear in the output instead of 4.
        """
        src = 'graph TD\n  A-->|left|C\n  B-->|right|D\n  A-->D\n  B-->C'
        out = render(src)
        arrow_count = sum(out.count(arrow) for arrow in "▼►◄▲")
        assert arrow_count >= 4, (
            f"Expected 4 arrows for 4 edges, found {arrow_count}:\n{out}"
        )

    def test_crossing_labels_on_separate_lines(self):
        """Edge labels on crossing edges should not merge into one line.

        The output shows:
            ╭left───right╯
        Both labels are on the same horizontal segment, which is wrong.
        """
        src = 'graph TD\n  A-->|left|C\n  B-->|right|D\n  A-->D\n  B-->C'
        out = render(src)
        for line in out.split("\n"):
            if "left" in line and "right" in line:
                pytest.fail(
                    f"Labels merged on same line: {line!r}\n{out}"
                )



class TestLabelsKeepOffOtherLines:
    """A label written over another edge's line cuts that edge."""

    def test_label_leaves_a_sibling_line_whole(self):
        from tests.conftest import edge_targets

        src = (
            "flowchart LR\n"
            "  A[Hard edge] -->|Link text| B(Round edge)\n"
            "  B --> C{Decision}\n"
            "  C -->|One| D[Result one]\n"
            "  C -->|Two| E[Result two]"
        )
        out = render(src)
        reached = edge_targets(out.split("\n"), "Decision", ["Decision", "Result one", "Result two"])
        assert reached == {"Result one", "Result two"}, out

    def test_label_stays_out_of_a_node_box(self):
        from tests.conftest import find_box

        src = (
            "graph LR\n"
            "  A[Client] <-->|sync| B[Server]\n"
            "  B <-.->|heartbeat| C[Monitor]\n"
            "  C <==>|data| D[Storage]"
        )
        out = render(src)
        lines = out.split("\n")
        top, bottom, left, right = find_box(lines, "Storage")
        inside = [line[left + 1:right] for line in lines[top + 1:bottom]]
        assert not any("data" in row for row in inside), out

    @pytest.mark.parametrize(
        "src,boxes,labels",
        [
            ("graph TD\n  A -->|yes| B\n  A -->|no| B", ["B"], ["yes", "no"]),
            (
                "stateDiagram-v2\n"
                "  [*] --> Draft\n"
                "  Draft --> Approved : approve\n"
                "  state Approved {\n"
                "    [*] --> Queued\n"
                "    Queued --> Building : runner free\n"
                "    Building --> Testing : build ok\n"
                "    Testing --> Ready : tests pass\n"
                "  }\n"
                "  Approved --> Released : publish",
                ["Building", "Testing", "Ready"],
                ["runner free", "build ok", "tests pass"],
            ),
        ],
    )
    def test_label_never_lands_on_the_blank_inside_of_a_box(self, src, boxes, labels):
        """A box's blank inside read as free space, so labels with no room
        between boxes were written into the next box."""
        from tests.conftest import find_box

        out = render(src)
        lines = out.split("\n")
        for name in boxes:
            top, bottom, left, right = find_box(lines, name)
            inside = " ".join(line[left + 1:right] for line in lines[top + 1:bottom])
            assert inside.split() == [name], out
        for label in labels:
            assert label in out, out

    def test_label_keeps_off_a_subgraph_title(self):
        """Titles were drawn after the labels, over any label that had
        taken the title's cells: `│ Servicesk│`."""
        src = (
            "flowchart TD\n"
            "  U[User request] --> GW{API gateway}\n"
            "  subgraph Edge\n"
            "    GW -->|static| CDN[CDN cache]\n"
            "    GW -->|api| AUTH[Auth check]\n"
            "  end\n"
            "  subgraph Services\n"
            "    AUTH -->|ok| ORD[Orders]\n"
            "    AUTH -->|ok| CAT[Catalog]\n"
            "    ORD --> PAY[Payments]\n"
            "    ORD --> INV[Inventory]\n"
            "  end\n"
            "  subgraph Data\n"
            "    PAY --> PG[(Postgres)]\n"
            "    INV --> PG\n"
            "    CAT --> RD[(Redis)]\n"
            "    ORD --> MQ[[Event queue]]\n"
            "  end\n"
            "  MQ --> MAIL[Email worker]\n"
            "  MQ --> AN[Analytics]\n"
            "  AUTH -->|denied| ERR[401 response]"
        )
        out = render(src)
        assert "│ Services " in out, out
        assert len(re.findall(r"\bok\b", out)) == 2, out

    @pytest.mark.parametrize(
        "src,kwargs,title,labels",
        [
            (
                "stateDiagram-v2\n"
                "  state Approved {\n"
                "    [*] --> Queued\n"
                "    Queued --> Building : runner free\n"
                "    Building --> Testing : build ok\n"
                "  }",
                {},
                "Approved",
                ["runner free", "build ok"],
            ),
            (
                "flowchart LR\n  subgraph S[Console]\n    A --> B\n  end\n"
                "  B -->|too big?<br>shrink 30%| B2[_shrink]\n  B -->|fits| C[x]",
                {"padding_x": 2, "padding_y": 0, "gap": 2},
                "Console",
                ["too big?", "shrink 30%", "fits"],
            ),
        ],
        ids=["composite-state", "block-label"],
    )
    def test_label_never_cuts_a_subgraph_border(self, src, kwargs, title, labels):
        """With no room inside a subgraph, the last-resort spot ran the label
        through the subgraph's side: `│        │runner free`."""
        from tests.conftest import find_box

        out = render(src, **kwargs)
        lines = out.split("\n")
        top, bottom, left, right = find_box(lines, title)
        for line in lines[top + 1:bottom]:
            assert line[left] in "│├┼" and line[right:right + 1] in ("│", "┤", "┼"), out
        for label in labels:
            assert label in out, out


def _find_label(lines: list[str], label: str) -> tuple[int, int]:
    """Row and column of a label drawn whole on one line."""
    row = next((i for i, line in enumerate(lines) if label in line), None)
    assert row is not None, f"{label!r} not drawn whole\n" + "\n".join(lines)
    return row, lines[row].index(label)


class TestLabelBesideAReturnEdge:
    """A forward edge's label too wide for the room beside its line was
    written over the return edge's line."""

    @pytest.mark.parametrize("label", ["HTTP request", "a much longer request label"])
    def test_both_edges_stay_whole(self, label):
        from tests.conftest import edge_targets

        out = render(f"flowchart TD\n  Client -->|{label}| Server\n  Server -->|response| Client")
        lines = out.split("\n")
        names = ["Client", "Server"]
        assert label in out and "response" in out, out
        assert edge_targets(lines, "Server", names) == {"Client"}, out


class TestReturnEdgeInASidewaysSubgraph:
    """In a subgraph laid out across the flow, the return edge between two
    nodes lost its line and arrowhead under the forward edge's label."""

    def test_flowchart_return_edge_keeps_its_line_and_arrow(self):
        from tests.conftest import edge_targets

        out = render(
            "flowchart TB\n  subgraph S\n    direction LR\n"
            "    A -->|connect| B --> C\n    B -->|fail| A\n    C --> A\n  end"
        )
        lines = out.split("\n")
        assert "connect" in out and "fail" in out, out
        assert edge_targets(lines, "B", ["A", "B", "C"]) == {"A", "C"}, out

    def test_state_return_edges_keep_their_lines_and_arrows(self):
        from tests.conftest import edge_targets

        out = render(
            "stateDiagram-v2\n  [*] --> Conn\n  state Conn {\n    Off --> On : connect\n"
            "    On --> Off : fail\n    On --> Up\n    Up --> Off : drop\n  }"
        )
        lines = out.split("\n")
        names = ["Off", "On", "Up"]
        assert edge_targets(lines, "On", names) == {"Off", "Up"}, out
        assert edge_targets(lines, "Up", names) == {"Off"}, out


class TestLayoutLeavesRoomForLabels:
    """Each label gets a spot beside its own edge, cutting no line."""

    @pytest.mark.parametrize(
        "src,chain",
        [
            (
                "flowchart TD\n"
                "  A[Start] --> P\n"
                "  subgraph P[Pipeline]\n"
                "    direction LR\n"
                "    B[Build] -->|compile ok| C[Test]\n"
                "    C -->|tests pass| D[Ship]\n"
                "  end",
                [("Build", "compile ok", "Test"), ("Test", "tests pass", "Ship")],
            ),
            (
                "stateDiagram-v2\n"
                "  [*] --> Draft\n"
                "  Draft --> Review : submit\n"
                "  Review --> Approved : approve\n"
                "  state Approved {\n"
                "    direction LR\n"
                "    [*] --> Queued\n"
                "    Queued --> Building : runner free\n"
                "    Building --> Testing : build ok\n"
                "    Testing --> Ready : tests pass\n"
                "  }\n"
                "  Approved --> Released : publish",
                [
                    ("Queued", "runner free", "Building"),
                    ("Building", "build ok", "Testing"),
                    ("Testing", "tests pass", "Ready"),
                ],
            ),
        ],
        ids=["lr-subgraph", "composite-state"],
    )
    def test_label_sits_on_an_arrow_across_the_flow(self, src, chain):
        """A subgraph laid out across a top-down flow got no room between
        its boxes, so its labels went to the empty row above them. A
        label beside its line needs a box with a row above the line."""
        from tests.conftest import edge_targets, find_box

        out = render(src, padding_y=2)
        lines = out.split("\n")
        for source, label, target in chain:
            s_top, s_bottom, _, s_right = find_box(lines, source)
            _, _, t_left, _ = find_box(lines, target)
            row, col = _find_label(lines, label)
            assert s_top < row < s_bottom and s_right < col and col + len(label) <= t_left, out
            assert edge_targets(lines, source, [source, target]) == {target}, out

    def test_label_inside_a_subgraph_keeps_off_its_border(self):
        """A subgraph was only as wide as its nodes, so `runner free` was
        forced across its own line and `build ok` touched the border."""
        from tests.conftest import edge_targets, find_box

        src = (
            "stateDiagram-v2\n"
            "  state Approved {\n"
            "    [*] --> Queued\n"
            "    Queued --> Building : runner free\n"
            "    Building --> Testing : build ok\n"
            "  }"
        )
        out = render(src)
        lines = out.split("\n")
        _, _, left, right = find_box(lines, "Approved")
        for label in ("runner free", "build ok"):
            _, col = _find_label(lines, label)
            assert left + 1 < col and col + len(label) < right, out
        names = ["Queued", "Building", "Testing"]
        assert edge_targets(lines, "Queued", names) == {"Building"}, out
        assert edge_targets(lines, "Building", names) == {"Testing"}, out

    def test_back_edge_label_fits_between_two_lanes(self):
        """The second back edge's lane ran ten columns right of the first,
        so `changes requested` was written across it."""
        from tests.conftest import edge_targets, find_box

        src = (
            "stateDiagram-v2\n"
            "  Draft --> Review : submit\n"
            "  Review --> Draft : changes requested\n"
            "  Review --> Approved : approve\n"
            "  Approved --> Draft : build or tests fail"
        )
        out = render(src)
        lines = out.split("\n")
        names = ["Draft", "Review", "Approved"]
        assert edge_targets(lines, "Review", names) == {"Draft", "Approved"}, out
        assert edge_targets(lines, "Approved", names) == {"Draft"}, out
        boxes = [find_box(lines, name) for name in names]
        for label in ("changes requested", "build or tests fail"):
            row, col = _find_label(lines, label)
            for top, bottom, left, right in boxes:
                if top <= row <= bottom:
                    assert col - 1 != right and col + len(label) != left, out

    def test_back_edge_label_between_node_columns_cuts_no_line(self):
        """A wide composite state put both back-edge lanes between node
        columns, nine columns apart, and `changes requested` was written
        across the outer lane."""
        from tests.conftest import edge_cells, edge_targets

        src = (
            "stateDiagram-v2\n"
            "  [*] --> Draft\n"
            "  Draft --> Review : submit\n"
            "  Review --> Draft : changes requested\n"
            "  Review --> Approved : approve\n"
            "  state Approved {\n"
            "    [*] --> Queued\n"
            "    Queued --> Building : runner free\n"
            "    Building --> Testing : build ok\n"
            "    Testing --> Ready : tests pass\n"
            "  }\n"
            "  Approved --> Released : publish\n"
            "  Approved --> Draft : build or tests fail"
        )
        out = render(src)
        lines = out.split("\n")
        names = ["Draft", "Review", "Approved"]
        assert edge_targets(lines, "Review", names) == {"Draft"}, out
        assert edge_targets(lines, "Approved", names) == {"Draft"}, out
        for source, label in (("Review", "changes requested"), ("Approved", "build or tests fail")):
            row, col = _find_label(lines, label)
            beside = {(row - 1, c) for c in range(col, col + len(label))}
            beside |= {(row + 1, c) for c in range(col, col + len(label))}
            beside |= {(row, col - 1), (row, col + len(label))}
            assert beside & edge_cells(lines, source, names), f"{label!r} is not beside its edge\n{out}"


class TestBackEdgesIntoOneNode:
    """Two back-edges spread along one border of the node they both reach."""

    def test_state_back_edges_turn_cleanly_and_do_not_cross(self):
        src = (
            "stateDiagram-v2\n"
            "  Draft --> Review : submit\n"
            "  Review --> Draft : changes requested\n"
            "  Review --> Approved : approve\n"
            "  Approved --> Draft : build or tests fail"
        )
        out = render(src)
        assert "┤" not in out, f"A back-edge turn doubles back on itself:\n{out}"
        assert "┼" not in out, f"The back-edges cross:\n{out}"

    def test_lr_back_edges_do_not_cross(self):
        src = "flowchart LR\n  Draft --> Review\n  Review --> Draft\n  Review --> Approved\n  Approved --> Draft"
        out = render(src)
        assert "┼" not in out, f"The back-edges cross:\n{out}"


_RETRY_CHAIN = (
    "  A --> B\n  B --> C\n  C --> D\n  D --> E\n"
    "  B --> A\n  C --> A\n  D --> B\n  E --> C"
)


class TestBackEdgesLeavingAndReachingOneNode:
    """B --> A left B on the row where D --> B arrived and went on along the
    same lane, so the two read as one line: `│  B  ├◄──────────┤`."""

    @pytest.mark.parametrize(
        "src",
        [
            "stateDiagram-v2\n  A --> B : go\n  B --> C : go\n  C --> D : go\n  D --> E : go\n"
            "  B --> A : first retry\n  C --> A : second retry here\n"
            "  D --> B : third and final retry\n  E --> C : x",
            "flowchart LR\n" + _RETRY_CHAIN,
        ],
        ids=["state-TD", "flowchart-LR"],
    )
    def test_no_arrow_sits_on_a_departing_line(self, src):
        from tests.conftest import find_box

        out = render(src)
        lines = out.split("\n")
        for name in "ABCDE":
            top, bottom, left, right = find_box(lines, name)
            sides = [(r, right, 0, 1, "├", "◄") for r in range(top, bottom + 1)]
            sides += [(r, left, 0, -1, "┤", "►") for r in range(top, bottom + 1)]
            sides += [(bottom, c, 1, 0, "┬", "▲") for c in range(left, right + 1)]
            sides += [(top, c, -1, 0, "┴", "▼") for c in range(left, right + 1)]
            for r, c, dr, dc, leaves, arrives in sides:
                assert not (lines[r][c] == leaves and lines[r + dr][c + dc] == arrives), (
                    f"An edge reaches {name} on the cell where another leaves it:\n{out}"
                )

    @pytest.mark.parametrize("direction", ["TD", "LR"])
    def test_each_back_edge_leads_only_to_its_own_target(self, direction):
        from tests.conftest import edge_targets

        out = render(f"flowchart {direction}\n" + _RETRY_CHAIN)
        lines = out.split("\n")
        names = list("ABCDE")
        targets = {name: edge_targets(lines, name, names) for name in names}
        assert targets == {
            "A": {"B"}, "B": {"A", "C"}, "C": {"A", "D"}, "D": {"B", "E"}, "E": {"C"},
        }, out


class TestEdgesKeepOffSubgraphTitles:
    """A line may cross a subgraph's title row on its way down, but never
    run along it: `│ Long─subgraph─title │`. Where a line crosses, the
    title moves beside it, clipped if the room there is short."""

    @pytest.mark.parametrize(
        "src,titles",
        [
            (
                "flowchart TD\n  A --> B\n  A --> C\n"
                "  subgraph Long subgraph title\n    B\n    C\n  end",
                ["Long subgraph title"],
            ),
            (
                "flowchart TD\n  A -->|ok| B\n  A -->|ok| C\n"
                "  subgraph Services\n    B\n    C\n  end",
                ["Services"],
            ),
            (
                "flowchart BT\n  A --> B\n  A --> C\n"
                "  subgraph Long subgraph title\n    B\n    C\n  end",
                ["Long subgraph title"],
            ),
            (
                "flowchart TD\n  A --> B\n  C --> D\n  A --> D\n"
                "  subgraph T [A fairly long title]\n    B\n    D\n  end",
                ["A fairly long title"],
            ),
            (
                "flowchart TD\n  A --> B\n  A --> C\n  A --> D\n"
                "  subgraph Outer\n    subgraph Inner title here\n      B\n      C\n    end\n    D\n  end",
                ["Outer", "Inner title here"],
            ),
        ],
        ids=["fan-out", "labelled-fan-out", "bottom-to-top", "crossing-edge", "nested"],
    )
    def test_title_row_holds_only_the_title_and_crossings(self, src, titles):
        out = render(src)
        for title in titles:
            rows = [row.replace("│", " ") for row in out.splitlines()]
            rows = [row for row in rows if f" {title[:5]}" in row]
            assert len(rows) == 1, f"Title {title!r} is not drawn once:\n{out}"
            text = " ".join(rows[0].split())
            assert text == title or text.endswith("…") and title.startswith(text[:-1]), (
                f"A line runs along the {title!r} row:\n{out}"
            )


class TestSubgraphBorderCrossings:
    """Subgraph borders should remain intact when edges cross them."""

    def test_simple_cross_boundary_has_crossing_char(self):
        """Vertical edge through horizontal subgraph border should use ┼."""
        src = (
            "graph TD\n"
            "  subgraph S1\n    A-->B\n  end\n"
            "  subgraph S2\n    C-->D\n  end\n"
            "  B-->C"
        )
        out = render(src)
        assert "┼" in out, f"Expected ┼ at subgraph border crossing:\n{out}"

    def test_three_subgraphs_all_present(self):
        """All three subgraphs should be visible with cross-boundary edges."""
        src = (
            "graph TD\n"
            "  subgraph S1\n    A\n  end\n"
            "  subgraph S2\n    B\n  end\n"
            "  subgraph S3\n    C\n  end\n"
            "  A-->B\n  B-->C"
        )
        out = render(src)
        for sg in ["S1", "S2", "S3"]:
            assert sg in out, f"Subgraph {sg} missing:\n{out}"
        for node in ["A", "B", "C"]:
            assert node in out, f"Node {node} missing:\n{out}"


class TestGapParameter:
    """Test the gap parameter for compact rendering."""

    def test_gap_reduces_width_lr(self):
        """Smaller gap should produce narrower LR output."""
        src = "graph LR\n  A-->B-->C-->D-->E"
        w4 = max(len(l) for l in render(src, gap=4).split("\n"))
        w1 = max(len(l) for l in render(src, gap=1).split("\n"))
        assert w1 < w4

    def test_gap_minimum_clamped_to_one(self):
        """Gap of 0 should be clamped to 1."""
        src = "graph LR\n  A-->B-->C"
        assert render(src, gap=0) == render(src, gap=1)

    def test_gap_preserves_all_nodes(self):
        """All nodes should be visible with compact gap."""
        src = "graph LR\n  A-->B-->C-->D-->E-->F"
        out = render(src, gap=1)
        for node in "ABCDEF":
            assert node in out

    def test_gap_preserves_arrows(self):
        """Arrows should be visible with gap=1."""
        src = "graph LR\n  A-->B-->C"
        out = render(src, gap=1)
        assert "►" in out or ">" in out

    def test_gap_reduces_height_td(self):
        """Smaller gap should produce shorter TD output."""
        src = "graph TD\n  A-->B-->C"
        h4 = render(src, gap=4).count("\n")
        h2 = render(src, gap=2).count("\n")
        assert h2 < h4

    def test_large_gap(self):
        """Large gap values should work."""
        src = "graph LR\n  A-->B-->C"
        out = render(src, gap=20)
        for node in "ABC":
            assert node in out

    def test_gap_with_edge_labels(self):
        """Edge labels should still fit with compact gap."""
        src = 'graph LR\n  A-->|yes|B-->|no|C'
        out = render(src, gap=2)
        assert "yes" in out
        assert "no" in out


class TestEdgesKeepOffSubgraphBottomBorders:
    def test_a_line_crosses_a_bottom_border_but_does_not_run_along_it(self):
        src = (FIXTURES_DIR / "flowcharts" / "subgraph_link_mixed.mmd").read_text(encoding="utf-8")
        from tests.test_subgraph_boxes import subgraph_box

        out = render(src)
        lines = out.split("\n")
        for title in ("A", "B"):
            _, bottom, left, right = subgraph_box(lines, title)
            border = lines[bottom][left:right + 1]
            assert border.endswith("┘") and set(border) <= set("└─┘┼┬"), out


_BOXED_TEXT = {
    "class": "classDiagram\n  class Animal {\n    +String name\n    +makeSound()\n  }\n  Animal <|-- Dog",
    "er": "erDiagram\n  CUSTOMER ||--o{ ORDER : places\n  CUSTOMER {\n    string name PK\n  }",
    "journey": "journey\n  section Work\n    Make tea: 5: Me\n    Do work: 1: Me, Cat",
    "kanban": "kanban\n  Todo\n    Design homepage\n  Done\n    Setup",
}


@pytest.mark.parametrize("kind", _BOXED_TEXT)
def test_padding_below_one_draws_as_padding_one(kind):
    """Box text starts padding_x columns in from the border, so 0 would put it on the border.

    fit_to_width's last spacing step asks for padding_x=0.
    """
    source = _BOXED_TEXT[kind]
    assert render(source, padding_x=0, gap=1) == render(source, padding_x=1, gap=1)
