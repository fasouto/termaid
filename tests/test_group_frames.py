"""Frames around groups of boxes in class and ER diagrams: class namespaces
and ER subgraphs are drawn as titled frames that hold all their boxes."""
from __future__ import annotations

import pytest

from termaid import render
from termaid.parser.erdiagram import parse_er_diagram

_DIRECTIONS = ("TB", "BT", "LR", "RL")


def _frame(out: str, title: str) -> tuple[int, int, int, int]:
    """(top, left, bottom, right) of the frame whose top border holds ``title``."""
    rows = out.split("\n")
    width = max(len(r) for r in rows)
    grid = [r.ljust(width) for r in rows]
    for top, line in enumerate(grid):
        col = line.find(title)
        while col != -1:
            left = col - 1
            while left >= 0 and grid[top][left] in "─┼┬┴ ":
                left -= 1
            right = col + len(title)
            while right < width and grid[top][right] in "─┼┬┴ ":
                right += 1
            if left >= 0 and right < width and grid[top][left] == "┌" and grid[top][right] == "┐":
                bottom = top + 1
                while bottom < len(grid) and grid[bottom][left] in "│├┼┤":
                    bottom += 1
                if bottom < len(grid) and grid[bottom][left] == "└" and grid[bottom][right] == "┘":
                    return top, left, bottom, right
            col = line.find(title, col + 1)
    raise AssertionError(f"no frame titled {title!r} in\n{out}")


def _box(out: str, name: str) -> tuple[int, int]:
    """(row, col) of a box's name."""
    for r, line in enumerate(out.split("\n")):
        c = line.find(name)
        if c != -1:
            return r, c
    raise AssertionError(f"{name!r} not drawn in\n{out}")


def _inside(inner: tuple[int, int, int, int], outer: tuple[int, int, int, int]) -> bool:
    return outer[0] < inner[0] and outer[1] < inner[1] and inner[2] < outer[2] and inner[3] < outer[3]


def _holds(frame: tuple[int, int, int, int], at: tuple[int, int]) -> bool:
    return frame[0] < at[0] < frame[2] and frame[1] < at[1] < frame[3]


_NESTED = """classDiagram
direction {d}
 namespace Platform {{
  namespace Auth {{
   class Login
  }}
  class Core
 }}
 Login --> Core
"""


class TestClassNamespaces:
    @pytest.mark.parametrize("direction", _DIRECTIONS)
    def test_a_nested_namespace_is_drawn_inside_its_parent(self, direction):
        out = render(_NESTED.format(d=direction))
        platform, auth = _frame(out, "Platform"), _frame(out, "Auth")
        assert _inside(auth, platform), out
        assert _holds(auth, _box(out, "Login")), out
        assert _holds(platform, _box(out, "Core")) and not _holds(auth, _box(out, "Core")), out

    def test_a_link_out_of_a_frame_keeps_its_arrowhead(self):
        out = render(_NESTED.format(d="TB"))
        assert "▼" in out, out

    def test_a_dotted_namespace_is_nested_frames(self):
        out = render("classDiagram\n  namespace Company.Engineering.Backend {\n    class Developer\n  }\n"
                     "  namespace Company.Engineering {\n    class TechLead\n  }\n"
                     "  TechLead --> Developer : leads")
        company, engineering, backend = (_frame(out, t) for t in ("Company", "Engineering", "Backend"))
        assert _inside(engineering, company) and _inside(backend, engineering), out
        assert _holds(backend, _box(out, "Developer")), out
        assert _holds(engineering, _box(out, "TechLead")) and not _holds(backend, _box(out, "TechLead")), out
        assert "Company.Engineering" not in out

    def test_namespaces_whose_classes_link_across_each_other_get_frames(self):
        out = render("classDiagram\n  namespace Left {\n    class A\n    class C\n  }\n"
                     "  namespace Right {\n    class B\n    class D\n  }\n"
                     "  A --> B\n  B --> C\n  C --> D")
        left, right = _frame(out, "Left"), _frame(out, "Right")
        for name in ("A", "C"):
            assert _holds(left, _box(out, name + " ")) or _holds(left, _box(out, " " + name)), out
        assert not (left[0] <= right[2] and right[0] <= left[2] and left[1] <= right[3] and right[1] <= left[3]), out


    def test_a_label_does_not_cover_a_frame_side(self):
        out = render("classDiagram\n namespace Platform {\n  namespace Data {\n   class Repository\n  }\n"
                     "  class Gateway\n }\n Gateway --> Repository : delegates to the repository\n"
                     " Outside --> Repository : reads")
        top, left, bottom, right = _frame(out, "Platform")
        rows = out.split("\n")
        for r in range(top + 1, bottom):
            assert rows[r][left] in "│┼├┤" and rows[r][right] in "│┼├┤", out
        assert "delegates to the repository" in out
        assert _inside(_frame(out, "Data"), (top, left, bottom, right)), out


_SALES = """erDiagram
 direction {d}
 subgraph Sales
  ORDER
  ITEM
 end
 CUSTOMER ||--o{{ ORDER : places
 ORDER ||--|{{ ITEM : has
"""


class TestErSubgraphs:
    @pytest.mark.parametrize("direction", _DIRECTIONS)
    def test_a_subgraph_is_a_frame_around_its_entities(self, direction):
        out = render(_SALES.format(d=direction))
        sales = _frame(out, "Sales")
        assert _holds(sales, _box(out, "ORDER")) and _holds(sales, _box(out, "ITEM")), out
        assert not _holds(sales, _box(out, "CUSTOMER")), out

    def test_nested_subgraphs_and_an_explicit_title(self):
        out = render("erDiagram\n  subgraph outer [Outer title]\n    A ||--|| B : x\n"
                     "    subgraph inner\n      C\n    end\n  end\n  B ||--|| C : y")
        outer, inner = _frame(out, "Outer title"), _frame(out, "inner")
        assert _inside(inner, outer), out
        assert _holds(inner, _box(out, "C ")) or _holds(inner, _box(out, " C")), out

    def test_a_relationship_to_a_subgraph_ends_at_its_frame(self):
        src = ("erDiagram\n  subgraph title1\n    A1 ||--|| A2 : links\n  end\n"
               "  subgraph title2\n    B1 ||--|| B2 : links\n  end\n"
               "  title1 ||--|| title2 : joins\n")
        d = parse_er_diagram(src)
        assert set(d.entities) == {"A1", "A2", "B1", "B2"}
        out = render(src)
        assert "joins" in out
        _frame(out, "title1"), _frame(out, "title2")

    def test_a_long_title_fits_in_a_left_to_right_frame(self):
        out = render("erDiagram\n direction LR\n subgraph s [A very long subgraph title here]\n  X\n end\n"
                     " Y ||--|| X : r")
        frame = _frame(out, "A very long subgraph title here")
        assert _holds(frame, _box(out, "X ")) or _holds(frame, _box(out, " X")), out

    def test_direction_inside_a_subgraph_leaves_the_diagram_alone(self):
        d = parse_er_diagram("erDiagram\n  direction LR\n  subgraph S\n    direction TB\n    A\n  end")
        assert d.direction == "LR"
        assert any("direction" in w for w in d.warnings)


class TestErMarkdown:
    def test_markdown_marks_in_a_quoted_name_are_not_printed(self):
        out = render('erDiagram\n    "This **is** _Markdown_"')
        assert "This is Markdown" in out, out

    def test_markdown_marks_in_alias_and_label(self):
        out = render('erDiagram\n  p["*Person*"]\n  p ||--o{ LINE_ITEM : "buys **many** _things_"')
        assert "Person" in out and "*Person" not in out
        assert "buys many things" in out
        assert "LINE_ITEM" in out
