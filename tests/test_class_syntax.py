"""Class diagram syntax that changes what a class is called or shows."""
from __future__ import annotations

from termaid import render
from termaid.parser.classdiagram import parse_class_diagram


class TestClassNames:
    def test_class_label_with_body(self):
        out = render('classDiagram\n  class Car["Fast car"] {\n    +drive()\n  }')
        assert "Fast car" in out
        assert "+drive()" in out

    def test_class_label_used_in_relationships(self):
        out = render('classDiagram\n  class Animal["Animal with a label"]\n  Animal --> Car')
        assert "Animal with a label" in out
        assert "Car" in out

    def test_backtick_names(self):
        out = render("classDiagram\n  `User Account` --> Order\n  `User Account` : +login()")
        assert "User Account" in out
        assert "`" not in out
        assert "+login()" in out

    def test_generic_class_and_members(self):
        out = render("classDiagram\n  class Box~T~ {\n    +List~T~ items\n    +nested() List~List~int~~\n  }")
        assert "Box<T>" in out
        assert "+List<T> items" in out
        assert "List<List<int>>" in out
        assert "~" not in out

    def test_generic_on_either_side_of_a_relationship(self):
        for src in ("Foo~T~ <|-- Bar", "Foo~T~ --> Bar", "Bar --|> Foo~T~", "Bar<|--Foo~T~"):
            d = parse_class_diagram("classDiagram\n  " + src)
            assert set(d.classes) == {"Foo", "Bar"}, src
            assert len(d.relationships) == 1, src
            out = render("classDiagram\n  " + src)
            assert "Foo<T>" in out and "Bar" in out and "~" not in out, src

    def test_generic_relationship_beside_others_keeps_every_class(self):
        out = render("classDiagram\n  Bar --|> Foo~T~\n  Baz --> Bar")
        assert "Foo<T>" in out and "Bar" in out and "Baz" in out

    def test_generic_declared_then_related(self):
        out = render("classDiagram\n  class Foo~T~\n  Foo~T~ <|-- Bar")
        assert "Foo<T>" in out and "Bar" in out

    def test_nested_generic_in_a_relationship_and_member(self):
        out = render("classDiagram\n  Foo~List~int~~ --> Bar\n  Foo~List~int~~ : +int size")
        assert "Foo<List<int>>" in out and "+int size" in out and "Bar" in out


class TestLollipop:
    def test_lollipop_on_either_end(self):
        for src in ("E ()-- F", "F --() E"):
            d = parse_class_diagram("classDiagram\n  " + src)
            assert set(d.classes) == {"E", "F"}, src
            assert len(d.relationships) == 1, src
            out = render("classDiagram\n  " + src)
            assert "E" in out and "F" in out and "○" in out and "()" not in out, src

    def test_lollipop_is_drawn_at_the_interface(self):
        lines = render("classDiagram\n  E ()-- F").splitlines()
        e_row = next(i for i, line in enumerate(lines) if "E" in line)
        f_row = next(i for i, line in enumerate(lines) if "F" in line)
        circle_row = next(i for i, line in enumerate(lines) if "○" in line)
        assert abs(circle_row - e_row) < abs(circle_row - f_row)

    def test_lollipop_in_ascii(self):
        out = render("classDiagram\n  E ()-- F", use_ascii=True)
        assert "E" in out and "F" in out and "o" in out

    def test_lollipops_beside_a_class_body(self):
        out = render("classDiagram\n  class Class01 {\n    int amount\n  }\n"
                     "  Class01 --() bar\n  Class02 --() bar\n  foo ()-- Class01")
        for name in ("Class01", "Class02", "bar", "foo", "int amount"):
            assert name in out, name


class TestStyleClasses:
    def test_style_class_on_a_bare_class(self):
        d = parse_class_diagram("classDiagram\n  class Animal:::cls\n  class Dog")
        assert set(d.classes) == {"Animal", "Dog"}
        out = render("classDiagram\n  class Animal:::cls\n  class Dog")
        assert "Animal" in out and "Dog" in out and ":::" not in out

    def test_style_class_with_a_body(self):
        out = render("classDiagram\n  class Animal:::cls {\n    +int age\n  }\n  Animal <|-- Dog")
        assert "Animal" in out and "+int age" in out and "Dog" in out and "cls" not in out

    def test_style_class_with_a_label_or_generic(self):
        for src, shown in (('class Animal["Label"]:::cls', "Label"),
                           ('class Animal:::cls["Label"]', "Label"),
                           ("class Box~T~:::cls", "Box<T>")):
            d = parse_class_diagram("classDiagram\n  " + src)
            assert len(d.classes) == 1, src
            out = render("classDiagram\n  " + src)
            assert shown in out and "cls" not in out, src

    def test_style_class_in_a_relationship(self):
        d = parse_class_diagram("classDiagram\n  Animal:::cls <|-- Dog:::other")
        assert set(d.classes) == {"Animal", "Dog"}
        assert len(d.relationships) == 1

    def test_style_lines_are_ignored(self):
        d = parse_class_diagram("classDiagram\n  class A\n  class B\n  cssClass \"A,B\" cls\n"
                                "  style A fill:#f9f\n  classDef cls fill:#f00\n  A --> B")
        assert set(d.classes) == {"A", "B"}
        assert len(d.relationships) == 1


class TestBreaksAndNamespaces:
    def test_br_in_note_and_label(self):
        out = render(
            'classDiagram\n  A --> B : first<br/>second\n  note for A "one<br>two"'
        )
        assert "<br" not in out
        assert "first second" in out
        assert "one" in out and "two" in out

    def test_namespace_is_drawn_around_its_classes(self):
        out = render(
            "classDiagram\nnamespace BaseShapes {\n  class Triangle\n  class Rectangle {\n"
            "    double width\n  }\n}"
        )
        assert "BaseShapes" in out
        assert "Triangle" in out and "Rectangle" in out

    def test_namespace_label_is_its_title(self):
        out = render('classDiagram\n  namespace Auth["Authentication Service"] {\n'
                     "    class UserService {\n      +login()\n    }\n  }")
        assert "Authentication Service" in out and "UserService" in out and "+login()" in out
        assert "Auth[" not in out


class TestNamesWithDotsAndDashes:
    def test_relationships(self):
        src = "classDiagram\n  A-B <|-- C\n  X.Y --> C\n  X.Y..>Z\n  a-b-c--d.e"
        d = parse_class_diagram(src)
        assert not d.warnings
        assert set(d.classes) == {"A-B", "C", "X.Y", "Z", "a-b-c", "d.e"}
        assert [(r.source, r.target, r.line_style) for r in d.relationships] == [
            ("A-B", "C", "solid"), ("X.Y", "C", "solid"), ("X.Y", "Z", "dashed"), ("a-b-c", "d.e", "solid")]
        out = render(src)
        for name in ("A-B", "C", "X.Y", "Z", "a-b-c", "d.e"):
            assert name in out, name

    def test_class_statement_member_and_note(self):
        src = 'classDiagram\n  class A-B {\n    +run()\n  }\n  X.Y : +id\n  note for A-B "hi"'
        d = parse_class_diagram(src)
        assert not d.warnings
        assert set(d.classes) == {"A-B", "X.Y"}
        out = render(src)
        assert "A-B" in out and "X.Y" in out and "+run()" in out and "+id" in out

    def test_a_class_named_through_its_namespace(self):
        src = "classDiagram\n  namespace X {\n    class A\n  }\n  A --> X.B"
        d = parse_class_diagram(src)
        assert not d.warnings
        assert set(d.classes) == {"A", "X.B"}
        assert "X.B" in render(src)


class TestEndMarksBesideNames:
    """An o is an end mark only where it stands apart from the names around it."""

    def test_mark_apart_from_the_name(self):
        d = parse_class_diagram("classDiagram\n  Boo --o Bar\n  Foo o-- Baz\n  Qux --oQuux")
        assert [(r.source, r.source_marker, r.target_marker, r.target) for r in d.relationships] == [
            ("Boo", "", "o", "Bar"), ("Foo", "o", "", "Baz"), ("Qux", "", "", "oQuux")]

    def test_o_that_starts_a_name_is_the_name(self):
        out = render("classDiagram\n  Boo--oBar")
        assert "oBar" in out and "◇" not in out

    def test_names_ending_in_o_or_x_keep_their_last_letter(self):
        src = "classDiagram\n  Fooo--Box\n  Taxo*--Lux\n  Duo<|--Max"
        d = parse_class_diagram(src)
        assert set(d.classes) == {"Fooo", "Box", "Taxo", "Lux", "Duo", "Max"}
        assert [(r.source_marker, r.target_marker) for r in d.relationships] == [("", ""), ("*", ""), ("<|", "")]
        out = render(src)
        for name in ("Fooo", "Box", "Taxo", "Lux", "Duo", "Max"):
            assert name in out, name
