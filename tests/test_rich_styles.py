"""A diagram's own fill and stroke colours show in coloured output, as written."""
from __future__ import annotations

import pytest

from termaid import render_styled

rich = pytest.importorskip("rich")
from rich.color import Color  # noqa: E402
from rich.console import Console  # noqa: E402
from rich.style import Style  # noqa: E402

from termaid import render_rich  # noqa: E402

_CONSOLE = Console()


def _style(text, row: int, col: int) -> Style:
    lines = text.plain.split("\n")
    offset = sum(len(line) + 1 for line in lines[:row]) + col
    return text.get_style_at_offset(_CONSOLE, offset)


def _find(text, needle: str) -> tuple[int, int]:
    for row, line in enumerate(text.plain.split("\n")):
        if needle in line:
            return row, line.index(needle)
    raise AssertionError(needle)


def _all_styles_valid(text) -> None:
    for span in text.spans:
        Style.parse(str(span.style))


def _box_of(text, label: str) -> tuple[int, int, int]:
    """Row of the label, and the columns of the box sides on that row."""
    row, col = _find(text, label)
    line = text.plain.split("\n")[row]
    left = line.rindex("│", 0, col)
    return row, left, line.index("│", col)


class TestNodeStyles:
    def test_named_fill_is_a_valid_colour_and_fills_the_inside(self):
        text = render_rich("graph LR\n  A[Hi] --> B\n  style A fill:red\n")
        _all_styles_valid(text)
        row, left, right = _box_of(text, "Hi")
        red = Color.parse("#ff0000")
        assert _style(text, row, left + 1).bgcolor == red
        assert _style(text, row, text.plain.split("\n")[row].index("Hi")).bgcolor == red
        assert _style(text, row - 1, left + 1).bgcolor == red

    def test_named_stroke_colours_the_border(self):
        text = render_rich("graph LR\n  A[Hi] --> B\n  style A fill:#f00,stroke:blue\n")
        row, left, _ = _box_of(text, "Hi")
        assert _style(text, row, left).color == Color.parse("#0000ff")

    def test_fill_wins_over_a_solid_theme_background(self):
        text = render_rich("graph LR\n  A[Hi] --> B\n  style A fill:#ff0000\n", theme="dracula")
        row, left, _ = _box_of(text, "Hi")
        assert _style(text, row, left).bgcolor == Color.parse("#ff0000")
        assert _style(text, row, left + 1).bgcolor == Color.parse("#ff0000")

    def test_class_def_and_style_combine(self):
        text = render_rich(
            "graph LR\n  A[Hi] --> B\n  classDef c stroke:#00ff00\n  class A c\n  style A fill:#ff0000\n"
        )
        row, left, _ = _box_of(text, "Hi")
        style = _style(text, row, left)
        assert style.color == Color.parse("#00ff00")
        assert style.bgcolor == Color.parse("#ff0000")

    def test_unknown_colour_is_dropped(self):
        text = render_rich("graph LR\n  A[Hi] --> B\n  style A fill:notacolour,stroke:#0f0\n")
        _all_styles_valid(text)
        row, left, _ = _box_of(text, "Hi")
        assert _style(text, row, left).color == Color.parse("#00ff00")


class TestSubgraphStyle:
    SOURCE = "graph LR\n  subgraph S [Sub]\n    A\n  end\n  style S fill:#ff0000,stroke:#00ff00\n"

    def test_fill_and_stroke(self):
        text = render_rich(self.SOURCE)
        _all_styles_valid(text)
        row, col = _find(text, "Sub")
        lines = text.plain.split("\n")
        corner_row, corner_col = row - 1, col - 2
        assert lines[corner_row][corner_col] in "┌╭"
        assert _style(text, corner_row, corner_col).color == Color.parse("#00ff00")
        assert _style(text, row, corner_col + 1).bgcolor == Color.parse("#ff0000")

    def test_styled_json_keys(self):
        doc = render_styled(self.SOURCE)
        styles = {chunk["style"] for line in doc["lines"] for chunk in line}
        assert "subgraphstyle:S" in styles
        assert "subgraphstyle:S:text" in styles


def test_styled_json_marks_the_inside_of_a_styled_node():
    doc = render_styled("graph LR\n  A[Hi] --> B\n  style A fill:#f00\n")
    row = next(line for line in doc["lines"] if any(chunk["text"] == "Hi" for chunk in line))
    inside = [chunk for chunk in row if chunk["style"] == "nodestyle:A" and " " in chunk["text"]]
    assert inside
