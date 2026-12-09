"""Tests for ER diagram parsing and rendering."""
from __future__ import annotations

from termaid import render
from termaid.parser.erdiagram import parse_er_diagram


# ── Parser tests ──────────────────────────────────────────────────────────────


class TestERDiagramParser:
    def test_basic_relationship(self):
        d = parse_er_diagram(
            "erDiagram\n"
            "  CUSTOMER ||--o{ ORDER : places"
        )
        assert "CUSTOMER" in d.entities
        assert "ORDER" in d.entities
        assert len(d.relationships) == 1
        assert d.relationships[0].label == "places"

    def test_cardinality_one_to_many(self):
        d = parse_er_diagram(
            "erDiagram\n"
            "  A ||--|{ B : has"
        )
        r = d.relationships[0]
        assert r.card1 == "||"
        assert r.card2 == "|{"

    def test_cardinality_zero_to_many(self):
        d = parse_er_diagram(
            "erDiagram\n"
            "  A ||--o{ B : has"
        )
        r = d.relationships[0]
        assert r.card2 == "o{"

    def test_cardinality_zero_or_one(self):
        d = parse_er_diagram(
            "erDiagram\n"
            "  A ||--o| B : has"
        )
        r = d.relationships[0]
        assert r.card2 == "o|"

    def test_dashed_line(self):
        d = parse_er_diagram(
            "erDiagram\n"
            '  A }|..|{ B : uses'
        )
        assert d.relationships[0].line_style == "dashed"

    def test_entity_attributes(self):
        d = parse_er_diagram(
            "erDiagram\n"
            "  CUSTOMER {\n"
            "    string name\n"
            "    int age\n"
            "  }"
        )
        assert "CUSTOMER" in d.entities
        attrs = d.entities["CUSTOMER"].attributes
        assert len(attrs) == 2
        assert attrs[0].type == "string"
        assert attrs[0].name == "name"

    def test_attribute_keys(self):
        d = parse_er_diagram(
            "erDiagram\n"
            "  CUSTOMER {\n"
            "    int id PK\n"
            "    string email UK\n"
            "  }"
        )
        attrs = d.entities["CUSTOMER"].attributes
        assert "PK" in attrs[0].keys
        assert "UK" in attrs[1].keys

    def test_multiple_relationships(self):
        d = parse_er_diagram(
            "erDiagram\n"
            "  CUSTOMER ||--o{ ORDER : places\n"
            "  ORDER ||--|{ LINE-ITEM : contains"
        )
        assert len(d.relationships) == 2
        assert len(d.entities) == 3

    def test_direction(self):
        d = parse_er_diagram(
            "erDiagram\n"
            "  direction LR\n"
            "  A ||--o{ B : has"
        )
        assert d.direction == "LR"

    def test_entity_with_hyphen(self):
        d = parse_er_diagram(
            "erDiagram\n"
            "  CUSTOMER ||--|{ LINE-ITEM : has"
        )
        assert "LINE-ITEM" in d.entities

    def test_fk_attribute_key(self):
        d = parse_er_diagram(
            "erDiagram\n"
            "  ORDER {\n"
            "    int customer_id FK\n"
            "  }"
        )
        attrs = d.entities["ORDER"].attributes
        assert "FK" in attrs[0].keys

    def test_pk_and_fk_combined(self):
        d = parse_er_diagram(
            "erDiagram\n"
            "  ITEM {\n"
            "    int id PK, FK\n"
            "  }"
        )
        attrs = d.entities["ITEM"].attributes
        assert "PK" in attrs[0].keys
        assert "FK" in attrs[0].keys


# ── Rendering tests ──────────────────────────────────────────────────────────


class TestERDiagramRendering:
    def test_basic_renders(self):
        output = render(
            "erDiagram\n"
            "  CUSTOMER ||--o{ ORDER : places"
        )
        assert "CUSTOMER" in output
        assert "ORDER" in output

    def test_relationship_label_rendered(self):
        output = render(
            "erDiagram\n"
            "  CUSTOMER ||--o{ ORDER : places"
        )
        assert "places" in output

    def test_cardinality_rendered(self):
        output = render(
            "erDiagram\n"
            "  CUSTOMER ||--o{ ORDER : places"
        )
        assert "1" in output     # || = exactly one
        assert "0..*" in output  # o{ = zero or more

    def test_attributes_rendered(self):
        output = render(
            "erDiagram\n"
            "  CUSTOMER {\n"
            "    string name\n"
            "    int age\n"
            "  }"
        )
        assert "CUSTOMER" in output
        assert "string" in output
        assert "name" in output

    def test_box_borders(self):
        output = render(
            "erDiagram\n"
            "  CUSTOMER ||--o{ ORDER : places"
        )
        assert "┌" in output
        assert "┘" in output

    def test_multiple_entities(self):
        output = render(
            "erDiagram\n"
            "  CUSTOMER ||--o{ ORDER : places\n"
            "  ORDER ||--|{ LINE-ITEM : contains"
        )
        assert "CUSTOMER" in output
        assert "ORDER" in output
        assert "LINE-ITEM" in output

    def test_ascii_mode(self):
        output = render(
            "erDiagram\n"
            "  CUSTOMER ||--o{ ORDER : places",
            use_ascii=True,
        )
        assert "CUSTOMER" in output
        assert "ORDER" in output
        unicode_chars = set("┌┐└┘─│├┤┬┴┼╭╮╰╯►◄▲▼┄┆━┃╋")
        for ch in output:
            assert ch not in unicode_chars

    def test_pk_displayed(self):
        output = render(
            "erDiagram\n"
            "  CUSTOMER {\n"
            "    int id PK\n"
            "  }"
        )
        assert "PK" in output

    def test_fk_displayed(self):
        output = render(
            "erDiagram\n"
            "  ORDER {\n"
            "    int customer_id FK\n"
            "  }"
        )
        assert "FK" in output

    def test_dashed_line_rendered(self):
        output = render(
            "erDiagram\n"
            '  A }|..|{ B : uses'
        )
        assert "A" in output
        assert "B" in output
        # Dashed lines rendered with lifeline-style connector
        assert "┆" in output, "Dashed relationship should use ┆ character"

    def test_label_right_of_rightmost_entity_drawn_in_full(self):
        output = render(
            "erDiagram\n"
            "  USER ||--o{ ORDER : places\n"
            "  USER {\n"
            "    int id PK\n"
            "    string name\n"
            "    string email\n"
            "  }\n"
            "  ORDER ||--|{ LINE_ITEM : contains\n"
            "  ORDER {\n"
            "    int id PK\n"
            "    date created\n"
            "    string status\n"
            "  }\n"
            '  PRODUCT ||--o{ LINE_ITEM : "ordered in"\n'
            "  PRODUCT {\n"
            "    int id PK\n"
            "    string name\n"
            "    float price\n"
            "  }"
        )
        assert "ordered in" in output


class TestWideCharBoxes:
    def test_cjk_entity_box_borders_intact(self):
        from termaid.utils import display_width
        output = render(
            "erDiagram\n"
            "  客户表 {\n"
            "    string 名字字段\n"
            "  }"
        )
        widths = {display_width(line) for line in output.split("\n") if line.strip()}
        assert len(widths) == 1


_SYMBOLS = {"||": "1", "|o": "0..1", "o|": "0..1", "}o": "0..*", "o{": "0..*", "}|": "1..*", "|{": "1..*"}
_WORDS = {"only one": "1", "1": "1", "zero or one": "0..1", "one or zero": "0..1",
          "zero or more": "0..*", "zero or many": "0..*", "many(0)": "0..*", "0+": "0..*",
          "one or more": "1..*", "one or many": "1..*", "many(1)": "1..*", "1+": "1..*"}


class TestCardinalityGrammar:
    """Every cardinality mark works on either side, with or without blanks."""

    def test_every_symbol_on_both_sides(self):
        for left, left_text in _SYMBOLS.items():
            for right, right_text in _SYMBOLS.items():
                for line, dashed in (("--", False), ("..", True)):
                    for gap in (" ", ""):
                        src = f"erDiagram\n  A{gap}{left}{line}{right}{gap}B : x"
                        d = parse_er_diagram(src)
                        assert set(d.entities) == {"A", "B"}, src
                        (r,) = d.relationships
                        assert (r.line_style == "dashed") == dashed, src
                        out = render(src)
                        assert left_text in out and right_text in out and "x" in out, src

    def test_every_word_on_both_sides(self):
        for left, left_text in _WORDS.items():
            for right, right_text in _WORDS.items():
                for line in ("to", "optionally to"):
                    src = f"erDiagram\n  A {left} {line} {right} B : x"
                    (r,) = parse_er_diagram(src).relationships
                    assert (r.entity1, r.entity2) == ("A", "B"), src
                    out = render(src)
                    assert left_text in out and right_text in out, src

    def test_right_side_marks_on_the_left(self):
        out = render("erDiagram\n  A o|--|| B : x")
        assert "0..1" in out and "B" in out
        out = render("erDiagram\n  A |{--|| B : x")
        assert "1..*" in out and "B" in out

    def test_no_blanks_around_the_marks(self):
        out = render("erDiagram\n  A||--o{B : x")
        assert "A" in out and "B" in out and "0..*" in out


class TestQuotedAndStyledEntities:
    def test_quoted_entity_with_body(self):
        out = render('erDiagram\n  "Customer Account" {\n    string name\n  }')
        assert "Customer Account" in out and "string name" in out

    def test_quoted_entity_with_body_and_relationship(self):
        out = render('erDiagram\n  "Customer Account" {\n    string name\n    int id\n  }\n'
                     '  "Customer Account" ||--o{ ORDER : places')
        assert "string name" in out and "int id" in out and "ORDER" in out

    def test_quoted_entity_alone(self):
        assert "This ❤ Unicode" in render('erDiagram\n    "This ❤ Unicode"')

    def test_style_class_is_not_part_of_the_name(self):
        out = render("erDiagram\n  CAR:::someclass {\n    string make\n  }\n  HOUSE:::someclass\n"
                     "  PERSON:::foo ||--|| CAR : owns\n  PERSON o{--|| HOUSE:::bar : has\n"
                     "  classDef someclass fill:#f96\n  style CAR fill:#f9f")
        assert ":::" not in out and "someclass" not in out
        for text in ("CAR", "HOUSE", "PERSON", "string make", "owns", "has"):
            assert text in out, text
        d = parse_er_diagram("erDiagram\n  PERSON:::foo ||--|| CAR : owns\n  HOUSE:::bar")
        assert set(d.entities) == {"PERSON", "CAR", "HOUSE"}

    def test_subgraph_lines_are_not_entities(self):
        d = parse_er_diagram("erDiagram\n  subgraph title1\n    CUSTOMER\n  end\n"
                             '  subgraph "Customer Domain"\n    ORDER\n  end')
        assert set(d.entities) == {"CUSTOMER", "ORDER"}

    def test_end_is_a_name_outside_a_subgraph(self):
        assert set(parse_er_diagram("erDiagram\n  end ||--|| B : x").entities) == {"end", "B"}


class TestRelationshipStatement:
    """A relationship reads with any mix of mark and line forms, with or without a label."""

    def test_label_is_optional(self):
        out = render("erDiagram\n  A ||--|{ B")
        assert "A" in out and "B" in out and "1..*" in out

    def test_every_form_with_and_without_label(self):
        marks = {**_SYMBOLS, **_WORDS}
        lines = {"--": False, "..": True, "to": False, "optionally to": True}
        for left, left_text in marks.items():
            for line, dashed in lines.items():
                for right, right_text in marks.items():
                    symbols_only = left in _SYMBOLS and right in _SYMBOLS and line in ("--", "..")
                    for gap in (" ", "") if symbols_only else (" ",):
                        for label in ("", " : x"):
                            src = f"erDiagram\n  A{gap}{left}{gap}{line}{gap}{right}{gap}B{label}"
                            d = parse_er_diagram(src)
                            assert not d.warnings, src
                            (r,) = d.relationships
                            assert (r.entity1, r.entity2, r.label) == ("A", "B", label[3:]), src
                            assert (r.line_style == "dashed") == dashed, src
                            out = render(src)
                            assert left_text in out and right_text in out, src

    def test_word_marks_next_to_a_symbol_line(self):
        out = render("erDiagram\n  A one or more--zero or more B : x")
        assert "1..*" in out and "0..*" in out and "x" in out

    def test_names_with_dots_and_dashes(self):
        for src in ("a-b ||--o{ c.d : x", "a-b||--o{c.d", "a-b 1 to 0+ c.d : x", "x.y.z }|..|{ q-r-s"):
            d = parse_er_diagram("erDiagram\n  " + src)
            assert not d.warnings, src
            (r,) = d.relationships
            out = render("erDiagram\n  " + src)
            assert r.entity1 in out and r.entity2 in out, src
        assert set(parse_er_diagram("erDiagram\n  a-b ||--o{ c.d : x").entities) == {"a-b", "c.d"}

    def test_a_name_keeps_its_last_letter(self):
        d = parse_er_diagram("erDiagram\n  foo ||--o{ boo\n  bar||--o{bo")
        assert set(d.entities) == {"foo", "boo", "bar", "bo"}
        assert [r.card2 for r in d.relationships] == ["o{", "o{"]

    def test_a_mark_glued_to_a_name_is_not_read(self):
        assert not parse_er_diagram("erDiagram\n  A ||--ox B : x").relationships
