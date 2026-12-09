"""JSON input draws what the data says, whatever characters its names hold."""
from __future__ import annotations

import json

from termaid import render
from termaid.ingest import json_to_mermaid
from termaid.parser.flowchart import parse_flowchart
from termaid.parser.piechart import parse_pie_chart
from termaid.parser.treemap import parse_treemap
from termaid.parser.xychart import parse_xychart


def _xychart(data: object):
    return parse_xychart(json_to_mermaid(json.dumps(data), "xychart"))


class TestXYChart:
    def test_a_value_that_is_no_number_keeps_its_place_as_zero(self):
        chart = _xychart({"Jan": 10, "Feb": "n/a", "Mar": 30})
        assert chart.x_categories == ["Jan", "Feb", "Mar"]
        assert chart.datasets[0].values == [10, 0, 30]

    def test_a_comma_in_a_category(self):
        chart = _xychart({"Jan, 2024": 10, "Feb": 20})
        assert chart.x_categories == ["Jan, 2024", "Feb"]

    def test_a_list_with_a_value_that_is_no_number(self):
        assert _xychart([10, "x", 30]).datasets[0].values == [10, 0, 30]

    def test_booleans_count_as_one_and_zero(self):
        assert _xychart({"a": True, "b": False, "c": 2}).datasets[0].values == [1, 0, 2]


class TestPie:
    def test_a_quote_in_a_label_keeps_the_slice(self):
        chart = parse_pie_chart(json_to_mermaid('{"say \\"hi\\"": 10, "B": 5}', "pie"))
        assert len(chart.slices) == 2
        assert "hi" in chart.slices[0].label

    def test_a_boolean_is_a_value(self):
        chart = parse_pie_chart(json_to_mermaid('{"A": true, "B": 3}', "pie"))
        assert [s.value for s in chart.slices] == [1, 3]


def test_treemap_label_with_a_quote():
    tree = parse_treemap(json_to_mermaid('{"say \\"hi\\"": 10, "B": 5}', "treemap"))
    assert len(tree.roots) == 2


class TestFlowchart:
    def test_names_and_labels_are_quoted(self):
        source = json_to_mermaid('[{"from":"A B","to":"C-->D","label":"x|y"}]', "flowchart")
        graph = parse_flowchart(source)
        assert sorted(node.label for node in graph.nodes.values()) == ["A B", "C-->D"]
        assert [edge.label for edge in graph.edges] == ["x|y"]

    def test_a_name_used_twice_is_one_node(self):
        graph = parse_flowchart(json_to_mermaid('[{"from":"a","to":"b"},{"from":"b","to":"a"}]', "flowchart"))
        assert len(graph.nodes) == 2 and len(graph.edges) == 2

    def test_a_quote_in_a_name(self):
        assert 'say "hi"' in render(json_to_mermaid('[{"from":"say \\"hi\\"","to":"b"}]', "flowchart"))


class TestWhatIsWrittenReadsBackAsGiven:
    """The source written for a chart has to draw the data it was given."""

    def test_large_and_small_numbers_are_written_without_an_exponent(self):
        from termaid.ingest import json_to_mermaid
        source = json_to_mermaid('{"a":1e22,"b":5,"c":1e-07}', "treemap")
        assert '"a": 10000000000000000000000' in source and '"c": 0.0000001' in source and "e" not in source.split("\n", 1)[1]

    def test_a_tabular_value_that_is_not_a_finite_number_is_not_a_value(self):
        from termaid.ingest import json_to_mermaid
        source = json_to_mermaid("x inf\ny 1e999\nz 1_0\nnan 1\n5 ok", "pie")
        assert source.split("\n")[1:] == ['    "nan" : 1', '    "ok" : 5']

    def test_a_line_break_in_a_name_starts_no_new_statement(self):
        from termaid import render
        from termaid.ingest import json_to_mermaid
        out = render(json_to_mermaid('{"root":["a\\n  injected(( x ))","b[c]"]}', "mindmap"))
        assert "injected(( x ))" in out and "b[c]" in out and len(out.split("\n")) == 2
        assert "a b" in render(json_to_mermaid('{"a\\nb":1,"c":2}', "pie"))

    def test_an_edge_between_nodes_named_zero_and_one_is_drawn(self):
        from termaid import render
        from termaid.ingest import json_to_mermaid
        out = render(json_to_mermaid('[{"from":0,"to":1}]', "flowchart"))
        assert "0" in out and "1" in out and "►" in out or "▼" in out
