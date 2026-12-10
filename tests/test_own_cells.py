"""A drawing is wrong when something is written on cells that belong to
something else: a loop on another edge's lane, a label on another edge's
line, an arrival on another edge's slot."""
from __future__ import annotations

import re

import pytest

import termaid.routing.router as router
from termaid import render


class TestOneCountOfSideEnds:
    def test_a_labelled_fan_in_is_laid_out_and_routed_once(self, monkeypatch):
        calls: list[int] = []
        route = router.route_edges

        def counted(*args, **kwargs):
            calls.append(1)
            return route(*args, **kwargs)

        monkeypatch.setattr(router, "route_edges", counted)
        out = render("graph LR\nA-->|yes|C\nB-->|no|C")
        assert len(calls) == 1, out
        assert out.count("►") == 2, out


SIDES = "│├┤┃"


def box_of(rows: list[str], label: str) -> tuple[int, int, int, int]:
    """Top row, bottom row, left column and right column of the box whose
    label is *label*."""
    mid = next(i for i, r in enumerate(rows) if f" {label} " in r)
    at = rows[mid].index(f" {label} ")
    left = max(c for c in range(at) if rows[mid][c] in SIDES)
    right = min(c for c in range(at + len(label), len(rows[mid])) if rows[mid][c] in SIDES)

    def cell(r: int, c: int) -> str:
        return rows[r][c] if 0 <= r < len(rows) and c < len(rows[r]) else " "

    top = max(r for r in range(mid) if cell(r, left) in "┌╭")
    bottom = min(r for r in range(mid, len(rows)) if cell(r, left) in "└╰")
    return top, bottom, left, right


def arrowheads_into(out: str, label: str) -> int:
    """Arrowheads that point into the box whose label is *label*."""
    rows = out.splitlines()
    top, bottom, left, right = box_of(rows, label)

    def cell(r: int, c: int) -> str:
        return rows[r][c] if 0 <= r < len(rows) and 0 <= c < len(rows[r]) else " "

    return (
        sum(cell(top - 1, c) == "▼" for c in range(left, right + 1))
        + sum(cell(bottom + 1, c) == "▲" for c in range(left, right + 1))
        + sum(cell(r, left - 1) == "►" for r in range(top, bottom + 1))
        + sum(cell(r, right + 1) == "◄" for r in range(top, bottom + 1))
    )


class TestALoopIsALoopOfItsOwn:
    def test_a_loop_beside_a_back_edge_is_drawn_in_lr(self):
        out = render("flowchart LR\n    A[Retry later] -->|yes| B[Send]\n    B --> B\n    B --> A")
        # The arrival from A, and the loop's own arrowhead.
        assert arrowheads_into(out, "Send") == 2, out
        assert arrowheads_into(out, "Retry later") == 1, out

    def test_a_back_edge_does_not_grow_out_of_a_loop(self):
        out = render(
            "stateDiagram-v2\n    [*] --> Idle\n    Idle --> Running : start\n"
            "    Running --> Running : tick\n    Running --> Idle : stop"
        )
        assert arrowheads_into(out, "Running") == 2, out
        assert "┼" not in out and "┴" not in out, out

    def test_a_loop_and_a_back_edge_in_td_keep_apart(self):
        out = render("graph TD\nA-->B\nB-->B\nB-->A\nB-->C")
        assert arrowheads_into(out, "B") == 2, out
        assert "┼" not in out and "┴" not in out, out

    @pytest.mark.parametrize("options", [{}, {"gap": 1, "padding_x": 0, "max_label_width": 1}])
    def test_a_loop_leaves_room_for_an_edge_into_the_next_box(self, options):
        # Every side of n2 is taken, and its loop runs in the lane in front
        # of n3, where n1's edge comes in after going round n2.
        out = render(
            "flowchart BT\n    n0 -.-> n1\n    n0 -.-> n2\n    n0 --> n3\n    n4 --- n7\n"
            "    n2 -->|x| n9\n    n1 --> n10\n    n9 <--> n11\n    n2 --- n2\n"
            "    n5 ---|timeout after 30s| n10\n    n11 <-->|next step5| n1\n"
            "    n3 ==>|next step6| n7\n    n1 ---|valid| n3",
            **options,
        )
        row = next(r for r in out.splitlines() if re.search(r"\bn2\b", r))
        at = re.search(r"\bn2\b", row).start()
        # The box keeps its sides: no line runs through it.
        assert row[:at].rstrip()[-1] in "│├", out
        assert row[at + 2:].lstrip()[0] in "│├┤", out


VERTICAL = "│┃║╎┆┊┇┋╏▲▼├┤┼┬┴╭╮╰╯┌┐└┘"


def lines_cut_by(out: str, label: str) -> list[int]:
    """Columns where the row holding *label* breaks a line that runs on
    above and below it."""
    rows = out.splitlines()
    r = next(i for i, row in enumerate(rows) if label in row)
    start = rows[r].index(label)

    def cell(i: int, c: int) -> str:
        return rows[i][c] if 0 <= i < len(rows) and c < len(rows[i]) else " "

    return [
        c for c in range(start, start + len(label))
        if cell(r - 1, c) in VERTICAL and cell(r + 1, c) in VERTICAL
    ]


def word_cells(out: str, label: str) -> set[tuple[int, int]]:
    """The cells of each word of *label*, where it is first drawn."""
    rows = out.splitlines()
    cells = set()
    for word in label.split():
        r = next(i for i, row in enumerate(rows) if word in row)
        start = rows[r].index(word)
        cells |= {(r, c) for c in range(start, start + len(word))}
    return cells


def line_up_into(out: str, label: str) -> set[tuple[int, int]]:
    """The cells of the straight line that comes up into the box whose
    label is *label*, from its arrowhead down."""
    rows = out.splitlines()
    _, bottom, left, right = box_of(rows, label)
    col = next(c for c in range(left, right + 1) if rows[bottom + 1][c] == "▲")
    cells, r = set(), bottom + 1
    while r < len(rows) and col < len(rows[r]) and rows[r][col] in "▲│├┤┼":
        cells.add((r, col))
        r += 1
    return cells


class TestALabelOnlyOnItsOwnLine:
    def test_a_label_covers_no_other_edge(self):
        out = render("flowchart TD\n    n2 -->|check stock levels| n3\n    n2 ==> n4\n    n3 --- n2")
        for word in ("check", "stock", "levels"):
            assert lines_cut_by(out, word) == [], out
        # The thick edge keeps its run across to n4.
        assert "━" in out, out

    def test_a_label_with_no_room_on_its_line_sits_against_it(self):
        out = render(
            "flowchart BT\n"
            '    n0[["Load config"]]\n    n1(("Validate input data"))\n    n2(["Start"])\n    n3{{"Check"}}\n'
            "    n0 -->|check stock levels| n1\n    n0 --- n2\n    n1 -->|fail| n3\n    n3 -.-> n0"
        )
        line = line_up_into(out, "Validate input data")
        touching = {(r, c + dc) for r, c in line for dc in (1, -1)}
        # Broken at a word to fit beside the line, each row against it.
        for word in ("check stock", "levels"):
            assert word_cells(out, word) & touching, out

    def test_a_label_with_no_room_by_its_line_gets_room_there(self):
        out = render("flowchart TD\n    n2 -->|check stock levels| n3\n    n2 ==> n4\n    n3 --- n2")
        rows = out.splitlines()
        top, _, left, right = box_of(rows, "n3")
        col = next(c for c in range(left, right + 1) if rows[top - 1][c] == "▼")
        line, r = set(), top - 1
        while rows[r][col] in "▼│":
            line.add((r, col))
            r -= 1
        touching = {(r, c + dc) for r, c in line for dc in (1, -1)}
        for word in ("check", "stock", "levels"):
            assert word_cells(out, word) & touching, out
        # A few columns more than the 27 it took, not the label's width.
        assert max(map(len, rows)) <= 27 + 3, out


class TestArrivalsKeepTheOrderOfTheirSources:
    def test_lr_an_edge_from_below_arrives_below_the_straight_one(self):
        out = render("flowchart LR\n    A-->|yes|C\n    B-->|no|C")
        rows = out.splitlines()
        assert "┼" not in out, out
        a_row = next(i for i, r in enumerate(rows) if " A " in r)
        # The straight edge keeps its slot in line with A, its label on it.
        assert "yes" in rows[a_row] and "►" in rows[a_row], out
        arrows = [i for i, r in enumerate(rows) if "►" in r]
        assert len(arrows) == 2 and arrows[1] > a_row, out

    @pytest.mark.parametrize("direction", ["LR", "TD"])
    def test_labelled_arrivals_from_one_side_nest_without_sharing_a_line(self, direction):
        out = render(
            f"flowchart {direction}\n    A-->|yes|C\n    B-->|no|C\n    D-->|maybe|C\n    A-->B\n    B-->D"
        )
        rows = out.splitlines()
        d_top, d_bottom, d_left, d_right = box_of(rows, "D")
        c_top, _, c_left, _ = box_of(rows, "C")
        if direction == "LR":
            gap = [r[d_right + 1:c_left] for r in rows]
        else:
            gap = rows[d_bottom + 1:c_top]
        # Each edge turns into C on its own line: no junction where two meet.
        assert not any(ch in "┼├┤┬┴" for row in gap for ch in row), out
        assert arrowheads_into(out, "C") == 3, out


class TestParallelLabelledEdges:
    def test_three_labelled_edges_between_one_pair_get_three_readable_lanes(self):
        for direction in ("LR", "TD"):
            out = render(f"flowchart {direction}\n    A -->|ok| B\n    A -->|error| B\n    A -->|timeout| B")
            assert arrowheads_into(out, "B") == 3, out
            for label in ("ok", "error", "timeout"):
                assert label in out, out
                # Written into its own line at most, never across another.
                assert len(lines_cut_by(out, label)) <= 1, out
            if direction == "LR":
                # Each label sits in its own lane, the row of its arrowhead.
                for label in ("ok", "error", "timeout"):
                    row = next(r for r in out.splitlines() if label in r)
                    assert "►" in row, out


class TestUnlikeEdgesBetweenOnePair:
    """A two-way edge and a thick one between the same two nodes, in a
    narrow gap: the arrival moved to a row of its own and its start ran
    along its source's border, so the arrowhead back into the source was
    drawn over by the box corner; and a gap one cell across held only one
    of the two-way line's arrowheads."""

    @pytest.mark.parametrize("d", ["LR", "RL", "TD", "BT"])
    @pytest.mark.parametrize("options", [{"gap": 2}, {"gap": 1}])
    def test_every_arrowhead_is_drawn(self, d, options):
        out = render(f"flowchart {d}\n    a[Start] <--> b[Done]\n    a ==> b", **options)
        assert arrowheads_into(out, "Start") == 1, out
        assert arrowheads_into(out, "Done") == 2, out


def title_row_cuts(out: str, title: str) -> list[str]:
    """What the title row holds under each column where an edge crosses the
    top border of the box whose title starts with *title*."""
    rows = out.splitlines()
    row = next(i for i, r in enumerate(rows) if title in r)
    top = rows[row - 1]
    left = top.rindex("┌", 0, rows[row].index(title))
    right = top.index("┐", left)
    return [rows[row][c] for c in range(left + 1, right) if top[c] in "┼┴"]


class TestATitleNeverHidesALine:
    def test_td_an_edge_into_a_subgraph_stays_visible_on_its_title_row(self):
        out = render(
            "flowchart TD\nA[Client] --> B[API]\nsubgraph S1 [Backend services]\nB --> C[(DB)]\nend"
        )
        # The title keeps its row, beside the line.
        assert "Backend" in out, out
        cuts = title_row_cuts(out, "Backend")
        assert cuts and all(ch in "│┃┆" for ch in cuts), out

    def test_bt_an_edge_out_of_a_subgraph_stays_visible_on_its_title_row(self):
        out = render(
            "flowchart BT\nn1 --> n2\nsubgraph S1 [Group title]\nn2\nend\nn2 -.-> n4"
        )
        assert "Grou" in out, out
        cuts = title_row_cuts(out, "Grou")
        assert cuts and all(ch in "│┃┆" for ch in cuts), out

    @pytest.mark.parametrize("src", [
        "flowchart TD\n User --> LB[Load balancer]\n subgraph App [{title}]\n  API --> Worker\n end\n LB --> API",
        "flowchart BT\n subgraph App [{title}]\n  API --> Worker\n end\n Worker --> LB[Load balancer] --> User",
    ])
    def test_a_box_whose_title_a_line_crosses_grows_to_hold_the_title_whole(self, src):
        out = render(src.replace("{title}", "Application"))
        rows = [r for r in out.splitlines() if "Application" in r]
        assert len(rows) == 1 and "Applica…" not in out, out
        cuts = title_row_cuts(out, "Application")
        assert cuts and all(ch in "│┃┆" for ch in cuts), out
        # Only the box grows, by no more than its title needs.
        short = render(src.replace("{title}", "A"))
        assert len(out.splitlines()) == len(short.splitlines()), out
        widest = max(map(len, out.splitlines()))
        assert widest <= max(map(len, short.splitlines())) + len("Application") + 3, out

    def test_a_styled_title_is_styled_where_it_is_drawn(self):
        import re

        from termaid import render_styled

        source = (
            "flowchart TD\nA[Client] --> B[API]\nsubgraph S1 [Backend services]\nB --> C[(DB)]\nend\n"
            "style S1 fill:#222,color:#f00"
        )
        drawn = re.search(r"Backend( services|…)?", render(source)).group()
        lines = render_styled(source)["lines"]
        texts = [c["text"] for line in lines for c in line if c["style"] == "subgraphstyle:S1:text"]
        assert texts == [drawn], lines

    def test_bt_a_subgraph_keeps_no_title_room_on_the_side_without_its_title(self):
        src = "subgraph S1 [Group title]\nn2\nend\nn1 --> n2\nn2 -.-> n4"
        heights = []
        for direction in ("TD", "BT"):
            out = render(f"flowchart {direction}\n{src}")
            rows = out.splitlines()
            _, bottom, _, _ = box_of(rows, "n2")
            title = next(i for i, r in enumerate(rows) if "Grou" in r)
            border = next(i for i in range(bottom, len(rows)) if "└" in rows[i][:3])
            # Below n2 only the row its line needs, as in TD.
            assert border - bottom == 2, (direction, out)
            heights.append(border - title)
        assert heights[1] <= heights[0], heights


REROUTED = """\
flowchart LR
    n0(["Start"])
    n1[("Is it valid?")]
    n2(("DB"))
    n3{"A"}
    n4[("A4")]
    n5[("Validate input data")]
    n6(["End"])
    n7[["Save to database now"]]
    n8{"Save to database now8"}
    n9["DB9"]
    n10{"Q"}
    n11["End11"]
    n12["Error"]
    n13[["Save to database now13"]]
    n14["Check"]
    n0 ---|no| n1
    n1 --> n2
    n0 --> n3
    n1 --> n4
    n0 --> n5
    n4 ==>|no1| n6
    n6 <--> n7
    n6 --> n8
    n3 --> n9
    n1 -->|valid| n10
    n3 ==> n11
    n3 -->|no3| n12
    n2 ---|next step| n13
    n11 ==> n14
    n7 <--> n1
    n3 --> n11
    n8 ==> n2
    n6 ==>|valid5| n10
"""


def test_a_rerouted_line_leaves_its_box_square_and_not_along_its_side():
    """A line re-routed after routing kept the corner of the box it left
    only if its first step went out of the box. Dropping a back-and-forth
    once left it running along the box's bottom border instead."""
    out = render(REROUTED, gap=1, padding_x=0, max_label_width=1).split("\n")
    row = next(i for i, line in enumerate(out) if "││  now   ││" in line)
    col = out[row].index("││  now   ││")
    assert out[row + 1][col] == "└", "\n".join(out[row - 3:row + 3])
