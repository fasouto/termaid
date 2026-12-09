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
