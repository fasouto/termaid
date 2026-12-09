"""Tests for XY chart diagram parsing and rendering."""
from __future__ import annotations

from termaid import render
from termaid.parser.xychart import parse_xychart


class TestXYChartParser:
    def test_bar_chart(self):
        d = parse_xychart(
            'xychart-beta\n'
            '    x-axis [Q1, Q2, Q3, Q4]\n'
            '    bar [10, 25, 18, 32]\n'
        )
        assert d.datasets[0].chart_type == "bar"
        assert d.datasets[0].values == [10, 25, 18, 32]
        assert d.x_categories == ["Q1", "Q2", "Q3", "Q4"]

    def test_line_chart(self):
        d = parse_xychart(
            'xychart-beta\n'
            '    x-axis [Jan, Feb, Mar]\n'
            '    line [5, 12, 8]\n'
        )
        assert d.datasets[0].chart_type == "line"
        assert d.datasets[0].values == [5, 12, 8]

    def test_combo(self):
        d = parse_xychart(
            'xychart-beta\n'
            '    x-axis [A, B, C]\n'
            '    bar [10, 20, 30]\n'
            '    line [5, 15, 25]\n'
        )
        assert len(d.datasets) == 2
        assert d.datasets[0].chart_type == "bar"
        assert d.datasets[1].chart_type == "line"

    def test_horizontal(self):
        d = parse_xychart(
            'xychart-beta horizontal\n'
            '    x-axis [A, B]\n'
            '    bar [10, 20]\n'
        )
        assert d.horizontal is True

    def test_title_and_axes(self):
        d = parse_xychart(
            'xychart-beta\n'
            '    title "Revenue Report"\n'
            '    x-axis "Month" [Jan, Feb, Mar]\n'
            '    y-axis "Revenue (M)" 0 --> 50\n'
            '    bar [10, 20, 30]\n'
        )
        assert d.title == "Revenue Report"
        assert d.x_label == "Month"
        assert d.y_label == "Revenue (M)"
        assert d.y_range == (0, 50)


class TestXYChartRendering:
    def test_bar_chart(self):
        output = render(
            'xychart-beta\n'
            '    title "Sales"\n'
            '    x-axis [Q1, Q2, Q3, Q4]\n'
            '    y-axis 0 --> 100\n'
            '    bar [40, 55, 70, 90]\n'
        )
        assert "Sales" in output
        assert "Q1" in output
        assert "Q4" in output
        assert "█" in output

    def test_horizontal_bar(self):
        output = render(
            'xychart-beta horizontal\n'
            '    x-axis [Backend, Frontend, DevOps]\n'
            '    y-axis 0 --> 15\n'
            '    bar [12, 8, 5]\n'
        )
        assert "Backend" in output
        assert "█" in output

    def test_combo(self):
        output = render(
            'xychart-beta\n'
            '    x-axis [Jan, Feb, Mar]\n'
            '    y-axis 0 --> 100\n'
            '    bar [30, 50, 80]\n'
            '    line [30, 50, 80]\n'
        )
        assert "Jan" in output
        assert "█" in output


class TestMalformedXYChartInput:
    def test_invalid_titled_range_does_not_crash(self):
        chart = parse_xychart('xychart-beta\n    x-axis "t" 0.1.2 --> 10\n    bar [1, 2]')
        assert chart.x_range is None

    def test_invalid_bare_range_does_not_crash(self):
        chart = parse_xychart("xychart-beta\n    y-axis 0.1.2 --> 10")
        assert chart.y_range is None


class TestXYChartAxisForms:
    def test_unquoted_title_keeps_its_categories(self):
        chart = parse_xychart("xychart-beta\n    x-axis Quarter [Q1, Q2, Q3]\n    bar [10, 20, 15]\n")
        assert chart.x_label == "Quarter"
        assert chart.x_categories == ["Q1", "Q2", "Q3"]

    def test_quoted_categories_keep_their_commas(self):
        chart = parse_xychart('xychart-beta\n    x-axis ["Jan 1, 2024", "Feb 1, 2024"]\n    bar [10, 20]\n')
        assert chart.x_categories == ["Jan 1, 2024", "Feb 1, 2024"]

    def test_unquoted_title_with_a_range(self):
        chart = parse_xychart("xychart-beta\n    y-axis Revenue 0 --> 50\n    bar [10]\n")
        assert (chart.y_label, chart.y_range) == ("Revenue", (0.0, 50.0))


class TestXYChartOutOfRangeValues:
    def test_a_value_far_past_the_axis_draws_at_once(self):
        """Issue #66: a bar far above its axis range never finished drawing."""
        import time

        start = time.monotonic()
        for header in ("xychart-beta", "xychart-beta horizontal"):
            out = render(f"{header}\n  y-axis 0 --> 1\n  bar [1000000000000, -5]\n  line [3, 0.5]\n")
            assert "█" in out
        assert time.monotonic() - start < 1

    def test_values_that_are_not_finite_do_not_raise(self):
        for value in ("inf", "nan", "1e308", "-1e308"):
            render(f"xychart-beta\n  bar [1, {value}]\n  line [1, {value}]\n")


class TestXYChartHugeAxis:
    def test_tick_labels_stay_left_of_the_axis(self):
        for exponent in (20, 400):
            out = render(f"xychart-beta\n  x-axis [a, b]\n  y-axis 0 --> 1{'0' * exponent}\n  bar [1, 3]\n")
            for line in out.splitlines():
                if "│" in line or "┤" in line:
                    axis = min(i for i in (line.find("│"), line.find("┤")) if i >= 0)
                    assert axis == 8, line
                    assert not any(ch in "0123456789" for ch in line[axis:]), line
