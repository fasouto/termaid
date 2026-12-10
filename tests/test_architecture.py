"""Tests for architecture diagram parsing and rendering."""
from __future__ import annotations

import pytest

from termaid import render
from termaid.parser.architecture import parse_architecture, _compute_grid_positions


class TestArchitectureParser:
    def test_groups_and_services(self):
        g = parse_architecture(
            'architecture-beta\n'
            '    group api(cloud)[API]\n'
            '    service db(database)[Database] in api\n'
            '    service srv(server)[Server] in api\n'
        )
        assert g.subgraphs[0].label == "API"
        assert len(g.subgraphs[0].node_ids) == 2
        assert "Database" in g.nodes["db"].label
        assert "Server" in g.nodes["srv"].label

    def test_edges_with_directions(self):
        g = parse_architecture(
            'architecture-beta\n'
            '    service a(server)[A]\n'
            '    service b(server)[B]\n'
            '    a:R --> L:b\n'
        )
        assert g.edges[0].source == "a"
        assert g.edges[0].target == "b"
        assert g.edges[0].has_arrow_end is True

    def test_nested_groups(self):
        g = parse_architecture(
            'architecture-beta\n'
            '    group outer(cloud)[Outer]\n'
            '    group inner(cloud)[Inner] in outer\n'
            '    service s1(server)[S1] in inner\n'
        )
        assert g.subgraphs[0].label == "Outer"
        assert g.subgraphs[0].children[0].label == "Inner"


class TestGridPositions:
    def test_lr_chain(self):
        pos = _compute_grid_positions(
            ["a", "b", "c"],
            [("a", "R", "b", "L"), ("b", "R", "c", "L")],
        )
        assert pos["a"][0] < pos["b"][0] < pos["c"][0]

    def test_tb_placement(self):
        pos = _compute_grid_positions(
            ["a", "b"],
            [("a", "B", "b", "T")],
        )
        assert pos["b"][1] > pos["a"][1]

    def test_cross_layout(self):
        pos = _compute_grid_positions(
            ["center", "left", "right", "top", "bottom"],
            [
                ("left", "R", "center", "L"),
                ("center", "R", "right", "L"),
                ("top", "B", "center", "T"),
                ("bottom", "T", "center", "B"),
            ],
        )
        assert pos["left"][0] < pos["center"][0] < pos["right"][0]
        assert pos["top"][1] < pos["center"][1] < pos["bottom"][1]


class TestArchitectureRendering:
    def test_render_with_group(self):
        output = render(
            'architecture-beta\n'
            '    group cloud(cloud)[Cloud Infra]\n'
            '    service web(server)[Web App] in cloud\n'
            '    service db(database)[Data Store] in cloud\n'
            '    web:R --> L:db\n'
        )
        assert "Cloud Infra" in output
        assert "Web App" in output
        assert "Data Store" in output
        assert "┌" in output  # box drawing
        assert "►" in output  # arrow


class TestJunctions:
    """A junction joins every edge that meets it, keeping each edge's arrowheads."""

    T_SHAPE = (
        "architecture-beta\n"
        "    service a(server)[A]\n    service b(server)[B]\n    service c(server)[C]\n"
        "    junction j\n"
        "    a:R -- L:j\n    j:R -- L:b\n    j:B -- T:c\n"
    )

    def test_services_sit_where_the_junction_sides_put_them(self):
        lines = render(self.T_SHAPE).splitlines()
        top = next(i for i, line in enumerate(lines) if "A" in line)
        row = lines[top]
        assert "B" in row and "C" not in row, "A and B share a row"
        branch = row.index("┬")
        assert row.index("A") < branch < row.index("B"), "the line from A to B branches between them"
        below = next(i for i, line in enumerate(lines) if "C" in line)
        assert below > top
        assert all(lines[i][branch] == "│" for i in range(top + 1, below - 1)), "the branch runs straight down"
        assert lines[below - 1][branch] == "┴", "into the top of C"

    def test_junctions_join_lines_in_one_point(self):
        lines = render(
            "architecture-beta\n"
            "    service left_disk[Left]\n    service top_disk[Top]\n"
            "    service bottom_disk[Bottom]\n    service top_gateway[Up]\n"
            "    service bottom_gateway[Down]\n"
            "    junction junctionCenter\n    junction junctionRight\n"
            "    left_disk:R -- L:junctionCenter\n    top_disk:B -- T:junctionCenter\n"
            "    bottom_disk:T -- B:junctionCenter\n    junctionCenter:R -- L:junctionRight\n"
            "    top_gateway:B -- T:junctionRight\n    bottom_gateway:T -- B:junctionRight\n"
        ).splitlines()
        mid = next(i for i, line in enumerate(lines) if "Left" in line)
        row = lines[mid]
        assert row.rstrip().endswith("┤"), "the right junction ends the line from Left"
        cross, right = row.index("┼"), row.rindex("┤")
        for i in (mid - 1, mid + 1):
            assert lines[i][cross] == "│" and lines[i][right] == "│", "lines run on up and down"
        top = next(i for i, line in enumerate(lines) if "Top" in line)
        bottom = next(i for i, line in enumerate(lines) if "Bottom" in line)
        assert top < mid < bottom
        assert lines[top].index("Top") < lines[top].index("Up")
        assert lines[bottom].index("Bottom") < lines[bottom].index("Down")

    def test_plain_links_get_no_arrowheads(self):
        g = parse_architecture(self.T_SHAPE)
        assert not any(e.has_arrow_start or e.has_arrow_end for e in g.edges)
        assert "►" not in render(self.T_SHAPE) and "◄" not in render(self.T_SHAPE)

    def test_an_arrow_into_a_junction_reaches_the_service(self):
        g = parse_architecture(self.T_SHAPE.replace("j:R -- L:b", "j:R --> L:b"))
        (edge,) = [e for e in g.edges if "b" in (e.source, e.target)]
        assert (edge.has_arrow_end if edge.target == "b" else edge.has_arrow_start) is True


class TestEdgeSides:
    def test_the_written_order_does_not_change_the_route(self):
        head = "architecture-beta\n    service db(database)[Database]\n    service server(server)[Server]\n"
        assert render(head + "    db:L -- R:server\n") == render(head + "    server:R -- L:db\n")
        assert render(head + "    db:T --> B:server\n") == render(head + "    server:B <-- T:db\n")

    def test_ascii_output_has_no_icons(self):
        out = render(
            "architecture-beta\n    service db(database)[Database]\n    service s(server)[Server]\n    s:R -- L:db\n",
            use_ascii=True,
        )
        assert out.isascii()
        assert "Database" in out and "Server" in out


def test_br_tags_break_or_join_lines():
    out = render('architecture-beta\n  group api(cloud)[API<br/>tier]\n  service db(database)[Main<br/>db] in api\n  service s(server)[Web<br>app] in api\n  s:R -- L:db\n')
    assert "<br" not in out.lower()
    for words in ['API tier', 'Main', 'db', 'Web', 'app']:
        assert words in out, words


class TestEdgesToNamesNothingDeclares:
    """A typo in a `service` line leaves an edge with an end that does not exist; render() must not raise."""

    @pytest.mark.parametrize("source", [
        "architecture-beta\na:R -- L:b",
        "architecture-beta\na{group}:R -- L:b{group}",
        "architecture-beta\n    service arver)[B]\n    a:R --> L:b\n",
        "architecture-beta\nservice a(server)[A]\nb --> c\na --> b\n",
        "architecture-beta\nservice a(server)[A]\nservice b(server)ervi\na --> b\nb --> c\n",
    ])
    def test_nothing_raises(self, source):
        from termaid import render_styled
        assert isinstance(render(source), str)
        assert isinstance(render_styled(source), dict)

    def test_the_declared_part_is_still_drawn(self):
        out = render("architecture-beta\nservice a(server)[A]\nservice b(server)[B]\na:R -- L:b\nb:R -- L:nope\n")
        assert "A" in out and "B" in out and "nope" not in out
