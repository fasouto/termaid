"""Flowchart drawing fixes from issue #51: loops, fan-ins, duplicate edges,
subgraph-member edges, ASCII junctions, label breaks, shapes and speed."""
from __future__ import annotations

from termaid import render


def lines_of(source: str, **kw) -> list[str]:
    return render(source, **kw).splitlines()


class TestAsciiJunctions:
    def test_a_branch_and_a_crossing_are_plus_signs(self):
        out = render("graph TD\nA-->C\nA-->D\nB-->C\nB-->D\nA-->E", use_ascii=True)
        rows = out.splitlines()
        # Every vertical run is unbroken: a '|' is never directly above a '-'
        # that ends the run (a crossing must read as '+').
        for r in range(len(rows) - 2):
            for c, ch in enumerate(rows[r]):
                below = rows[r + 1][c] if c < len(rows[r + 1]) else " "
                below2 = rows[r + 2][c] if c < len(rows[r + 2]) else " "
                if ch == "|" and below == "-" and below2 in "|v":
                    raise AssertionError(f"crossing drawn as '-' at row {r + 1} col {c}:\n{out}")

    def test_lines_meeting_in_ascii_merge_into_a_plus(self):
        from termaid.renderer.canvas import Canvas

        c = Canvas(3, 3)
        c.draw_horizontal(1, 0, 2, "-")
        c.draw_vertical(1, 0, 2, "|")
        assert c.to_string().splitlines()[1] == "-+-"
        c = Canvas(3, 3)
        c.draw_vertical(1, 0, 2, ":")
        c.draw_horizontal(1, 0, 2, "=")
        assert c.to_string().splitlines()[1] == "=+="


class TestEdgeLabelBreaks:
    def test_backslash_n_breaks_an_edge_label_like_a_node_label(self):
        out = render("graph LR\nA -->|edge1\\nedge2| B")
        assert "\\n" not in out
        rows = [r for r in out.splitlines() if "edge1" in r or "edge2" in r]
        assert len(rows) == 2, out

    def test_br_and_backslash_n_draw_the_same_edge_label(self):
        assert render("graph LR\nA -->|one\\ntwo| B") == render("graph LR\nA -->|one<br>two| B")


class TestShapesFitTheirLabel:
    def test_subroutine_bars_sit_outside_the_label_at_any_padding(self):
        for pad in (0, 1, 2):
            out = render("graph LR\nA[[abcdef]] --> B[[subroutine]]", padding_x=pad)
            flat = out.replace(" ", "")
            assert "││abcdef│" in flat and "││subroutine││" in flat, (pad, out)

    def test_double_circle_label_sits_inside_its_inner_ring(self):
        for pad in (0, 1):
            rows = render("graph LR\nA(((dbl)))", padding_x=pad).splitlines()
            ring = rows[1]
            label = rows[2]
            start, end = ring.index("╭"), ring.index("╮")
            col = label.index("dbl")
            assert start < col and col + 3 <= end, (pad, "\n".join(rows))


class TestMarkdownLabelOrder:
    def styles_of(self, source: str, word: str) -> set[str]:
        from termaid import render_rich

        text = render_rich(source, theme="mono")
        start = text.plain.index(word)
        return {
            str(span.style) for span in text.spans
            if span.start <= start < span.end
        }

    def test_bold_survives_a_node_used_by_its_bare_id_first(self):
        styles = self.styles_of('graph LR\n  B --> A\n  A["`**Urgent** now`"]\n', "Urgent")
        assert any("bold" in s for s in styles), styles

    def test_italic_survives_a_node_used_by_its_bare_id_first(self):
        styles = self.styles_of('graph LR\n  B --> A\n  A["`*soft* now`"]\n', "soft")
        assert any("italic" in s for s in styles), styles


def box_rows(rows: list[str], label: str) -> tuple[int, int]:
    """First and last row of the box whose label is *label*."""
    mid = next(i for i, r in enumerate(rows) if f" {label} " in r)
    col = rows[mid].rindex("│", 0, rows[mid].index(f" {label} "))
    top = max(i for i in range(mid) if col < len(rows[i]) and rows[i][col] in "┌╭├")
    bottom = min(i for i in range(mid + 1, len(rows)) if col < len(rows[i]) and rows[i][col] in "└╰├")
    return top, bottom


class TestSelfLoops:
    def test_a_loop_label_sits_on_the_loop_clear_of_the_box(self):
        rows = lines_of("graph LR\nA --> B\nA -->|loop| A")
        top, bottom = box_rows(rows, "A")
        loop_row = next(i for i, r in enumerate(rows) if "loop" in r)
        assert loop_row > bottom, "\n".join(rows)
        assert "╰─loop─╯" in rows[loop_row], "\n".join(rows)
        assert "▲" in "".join(rows), "\n".join(rows)

    def test_two_loops_on_one_node_each_get_a_line_and_a_label(self):
        for direction in ("TD", "LR"):
            out = render(f"graph {direction}\nA-->B\nB-->|one|B\nB-->|two|B")
            rows = out.splitlines()
            one = next(i for i, r in enumerate(rows) if "one" in r)
            two = next(i for i, r in enumerate(rows) if "two" in r)
            arrow = "◄" if direction == "TD" else "▲"
            assert out.count(arrow) == 2, out
            if direction == "TD":
                assert one != two, out
            else:
                assert rows[one].index("one") != rows[two].index("two"), out

    def test_unlabelled_loops_are_drawn_once_each(self):
        out = render("graph TD\nA-->B\nB-->B\nB-->B")
        assert out.count("◄") == 2, out

    def test_a_loop_does_not_join_the_nodes_other_edges(self):
        rows = lines_of("graph TD\nA-->B\nB-->B\nB-->C")
        top, bottom = box_rows(rows, "B")
        # B's top and bottom borders keep only the arrival and departure.
        assert "┴" not in rows[top] and rows[top].count("┬") == 0, "\n".join(rows)
        assert rows[bottom].count("┬") == 1, "\n".join(rows)

    def test_a_loop_inside_a_subgraph_stays_inside_its_box(self):
        out = render("graph LR\nsubgraph S\nA-->|yes|A\nend\nA-->B")
        assert "┼" not in out.split("yes")[0].splitlines()[-1], out
        out = render("graph TD\nA-->B & C\nsubgraph S\nB-->|again|B\nend")
        assert "again─╮ │" in out, out


class TestBoxBesideATallerShape:
    """A plain box sharing a row with a cylinder keeps three rows, with its
    label on the row its edges leave from."""

    def test_lr(self):
        rows = lines_of(
            "flowchart LR\n Dev[Push] --> CI{Tests pass?}\n"
            " CI -->|yes| Build[Build image]\n Build --> Stage[(Staging)]"
        )
        for label in ("Push", "Tests pass?", "Build image"):
            row = next(r for r in rows if label in r)
            assert "├" in row, "\n".join(rows)
        top, bottom = box_rows(rows, "Push")
        assert bottom - top == 2, "\n".join(rows)

    def test_td(self):
        rows = lines_of("flowchart TD\nAPI --> Worker\nAPI -->|reads| DB[(Postgres)]\nWorker --> X\nWorker --> Y")
        top, bottom = box_rows(rows, "Worker")
        assert bottom - top == 2, "\n".join(rows)


def arrowheads_into(rows: list[str], label: str, arrows: str = "▼►◄▲") -> int:
    """Arrowheads touching the box whose label is *label*."""
    top, bottom = box_rows(rows, label)
    mid = next(i for i, r in enumerate(rows) if f" {label} " in r)
    left = rows[mid].rindex("│", 0, rows[mid].index(f" {label} "))
    right = rows[mid].index("│", rows[mid].index(f" {label} "))
    count = 0
    for r in range(top - 1, bottom + 2):
        row = rows[r] if 0 <= r < len(rows) else ""
        for c in range(left - 1, right + 2):
            inside_cols = left <= c <= right
            inside_rows = top <= r <= bottom
            if inside_cols and inside_rows:
                continue
            if inside_cols or inside_rows:
                if c < len(row) and row[c] in arrows:
                    count += 1
    return count


class TestEveryEdgeKeepsItsArrowhead:
    def test_labelled_edges_into_one_node_each_get_an_arrowhead(self):
        for direction, n in (("TD", 4), ("TD", 6), ("LR", 4)):
            names = "ABCDFG"[:n]
            src = f"graph {direction}\n" + "\n".join(f"{x}-->|{x.lower()}|E" for x in names)
            rows = lines_of(src)
            assert arrowheads_into(rows, "E") == n, "\n".join(rows)

    def test_edges_of_different_styles_never_share_an_arrowhead(self):
        rows = lines_of("graph LR\nA-->E\nB-.->E\nC==>E\nD-->E")
        # A and D are alike and may share one trunk; B and C each need their own.
        assert arrowheads_into(rows, "E") >= 3, "\n".join(rows)


class TestDuplicateEdges:
    """Repeated unlabelled edges of one look between the same two nodes
    draw as one line, at any count; labelled ones each keep their label."""

    def test_any_count_of_plain_duplicates_draws_one_line(self):
        for n in (2, 3, 5):
            out = render("graph TD\n" + "A --> B\n" * n)
            assert out == render("graph TD\nA --> B"), (n, out)

    def test_duplicates_beside_another_edge_draw_as_one(self):
        assert render("graph TD\nA-->B\nA-->B\nC-->B") == render("graph TD\nA-->B\nC-->B")

    def test_labelled_duplicates_keep_every_label(self):
        out = render("graph TD\nA -->|x| B\nA -->|y| B\nA -->|z| B")
        assert all(label in out for label in "xyz"), out

    def test_duplicates_of_different_styles_stay_apart(self):
        out = render("graph LR\nA --> B\nA -.-> B")
        assert "┄" in out and "─►" in out, out


class TestSubgraphToItsOwnMember:
    """An edge between a subgraph and a node inside it is a short arrow
    across the subgraph's border that runs through no box."""

    def test_into_a_member(self):
        rows = lines_of("graph TD\nsubgraph S\nA --> B\nend\nS --> A")
        a_row = next(r for r in rows if " A " in r)
        assert "──A──" not in a_row and "A" in a_row, "\n".join(rows)
        top, bottom = box_rows(rows, "A")
        # An arrowhead touches A's box from outside.
        assert arrowheads_into(rows, "A") == 1, "\n".join(rows)

    def test_out_of_a_member(self):
        rows = lines_of("graph TD\nsubgraph S\nA --> B\nend\nB --> S")
        assert not any("──B──" in r for r in rows), "\n".join(rows)
        top, bottom = box_rows(rows, "B")
        # B's edge leaves its box and ends on the subgraph's border.
        assert "┬" in rows[bottom] or "├" in rows[top + 1] or "┤" in rows[top + 1], "\n".join(rows)

    def test_a_two_way_edge_draws_both_arrowheads(self):
        for direction in ("TD", "LR", "RL"):
            for link in ("S <--> A", "A <--> S"):
                out = render(f"graph {direction}\nsubgraph S\nA\nend\n{link}")
                assert sum(out.count(c) for c in "▲▼◄►") == 2, (direction, link, out)

    def test_a_two_way_edge_in_a_box_with_no_room_for_two_arrowheads_still_draws(self):
        out = render("graph BT\nsubgraph S\nA\nend\nS <--> A")
        assert sum(out.count(c) for c in "▲▼◄►") == 1, out

    def test_a_nested_box_draws_its_edge_to_its_own_member(self):
        for direction in ("TD", "LR", "BT", "RL"):
            out = render(
                f"graph {direction}\nsubgraph O [Outer]\nC\nsubgraph I [Inner]\nA --> B\nend\nend\nI -->|load| A"
            )
            assert "load" in out and sum(out.count(c) for c in "▲▼◄►") == 2, (direction, out)

    def test_a_member_edge_does_not_stretch_the_layout(self):
        plain = render("graph TD\nsubgraph S\nA --> B\nend\nC-->S")
        linked = render("graph TD\nsubgraph S\nA --> B\nend\nS --> A\nC-->S")
        assert len(linked.splitlines()) == len(plain.splitlines()), linked


class TestNestedSubgraphGapsInLR:
    SRC = "graph LR\nsubgraph outer\n  A\n  subgraph inner\n    B\n  end\n  C\nend\nD"

    def test_a_node_below_a_subgraph_sits_just_past_its_border(self):
        rows = lines_of(self.SRC)
        outer_bottom = max(i for i, r in enumerate(rows) if r.lstrip().startswith("└──") and r.rstrip().endswith("┘") and len(r.strip()) > 15)
        d_top = next(i for i, r in enumerate(rows) if i > outer_bottom and "┌" in r)
        assert d_top - outer_bottom <= 3, "\n".join(rows)

    def test_a_nested_box_ends_without_extra_rows(self):
        rows = lines_of(self.SRC)
        inner_bottom = next(i for i, r in enumerate(rows) if "└─────────┘" in r)
        c_top = next(i for i, r in enumerate(rows) if i > inner_bottom and "┌─────┐" in r)
        assert c_top - inner_bottom <= 3, "\n".join(rows)


class TestArrivalsOnASubgraph:
    def test_a_line_into_a_subgraph_meets_its_border_square_in_bt(self):
        out = render(
            "flowchart BT\nsubgraph be [Backend]\napi\nend\nclient <--> lb\nlb ==> api\nlb -.-> cache\nclient --> be"
        )
        rows = out.split("\n")
        bottom = next(i for i, r in enumerate(rows) if r.startswith(" └"))
        # The line from client arrives under the box, not along its border
        # to a corner.
        right = rows[bottom].find("┘")
        assert right > 0, out
        assert "▲" in rows[bottom + 1][:right], out
