"""Tests for state diagram parsing and rendering.

Modeled after beautiful-mermaid's parser.test.ts state diagram section.
"""
from __future__ import annotations

import re

import pytest

from termaid import parse, render
from termaid.parser.statediagram import parse_state_diagram
from termaid.graph.model import Direction, EdgeStyle
from termaid.graph.shapes import NodeShape
from termaid.utils import display_width


# ── Parser tests ──────────────────────────────────────────────────────────────

class TestStateDiagramParser:
    """Parser tests for state diagram syntax."""

    def test_basic_transition(self):
        g = parse_state_diagram("stateDiagram-v2\n  State1 --> State2")
        assert "State1" in g.nodes
        assert "State2" in g.nodes
        assert len(g.edges) == 1
        assert g.edges[0].source == "State1"
        assert g.edges[0].target == "State2"

    def test_transition_with_label(self):
        g = parse_state_diagram("stateDiagram-v2\n  State1 --> State2 : Click")
        assert g.edges[0].label == "Click"

    def test_default_direction_is_tb(self):
        g = parse_state_diagram("stateDiagram-v2\n  A --> B")
        assert g.direction == Direction.TB

    def test_direction_override(self):
        g = parse_state_diagram("stateDiagram-v2\n  direction LR\n  A --> B")
        assert g.direction == Direction.LR

    def test_start_state(self):
        g = parse_state_diagram("stateDiagram-v2\n  [*] --> Active")
        # Should create a start node with ● label
        start_nodes = [n for n in g.nodes.values() if n.label == "●"]
        assert len(start_nodes) == 1
        assert start_nodes[0].shape == NodeShape.START_STATE

    def test_end_state(self):
        g = parse_state_diagram("stateDiagram-v2\n  Active --> [*]")
        end_nodes = [n for n in g.nodes.values() if n.label == "◉"]
        assert len(end_nodes) == 1
        assert end_nodes[0].shape == NodeShape.END_STATE

    def test_start_and_end(self):
        g = parse_state_diagram(
            "stateDiagram-v2\n"
            "  [*] --> Active\n"
            "  Active --> [*]"
        )
        start_nodes = [n for n in g.nodes.values() if n.label == "●"]
        end_nodes = [n for n in g.nodes.values() if n.label == "◉"]
        assert len(start_nodes) == 1
        assert len(end_nodes) == 1

    def test_state_alias(self):
        g = parse_state_diagram(
            'stateDiagram-v2\n'
            '  state "Long Name" as s1\n'
            '  s1 --> s2'
        )
        assert g.nodes["s1"].label == "Long Name"

    def test_choice_stereotype(self):
        g = parse_state_diagram(
            "stateDiagram-v2\n"
            "  state check <<choice>>\n"
            "  A --> check"
        )
        assert g.nodes["check"].shape == NodeShape.DIAMOND

    def test_fork_stereotype(self):
        g = parse_state_diagram(
            "stateDiagram-v2\n"
            "  state fork1 <<fork>>\n"
            "  A --> fork1"
        )
        assert g.nodes["fork1"].shape == NodeShape.FORK_JOIN

    def test_join_stereotype(self):
        g = parse_state_diagram(
            "stateDiagram-v2\n"
            "  state join1 <<join>>\n"
            "  join1 --> B"
        )
        assert g.nodes["join1"].shape == NodeShape.FORK_JOIN

    def test_composite_state(self):
        g = parse_state_diagram(
            "stateDiagram-v2\n"
            '  state "Parent" {\n'
            "    A --> B\n"
            "  }"
        )
        assert len(g.subgraphs) == 1
        assert "A" in g.subgraphs[0].node_ids
        assert "B" in g.subgraphs[0].node_ids

    def test_multiple_transitions(self):
        g = parse_state_diagram(
            "stateDiagram-v2\n"
            "  A --> B\n"
            "  B --> C\n"
            "  C --> A"
        )
        assert len(g.edges) == 3

    def test_states_are_rounded(self):
        """Regular states should be ROUNDED shape."""
        g = parse_state_diagram("stateDiagram-v2\n  State1 --> State2")
        assert g.nodes["State1"].shape == NodeShape.ROUNDED
        assert g.nodes["State2"].shape == NodeShape.ROUNDED

    def test_comments_stripped(self):
        g = parse_state_diagram(
            "stateDiagram-v2\n"
            "  %% this is a comment\n"
            "  A --> B"
        )
        assert len(g.edges) == 1

    def test_statediagram_v1_header(self):
        g = parse_state_diagram("stateDiagram\n  A --> B")
        assert "A" in g.nodes
        assert "B" in g.nodes

    def test_multiple_start_states(self):
        g = parse_state_diagram(
            "stateDiagram-v2\n"
            "  [*] --> A\n"
            "  [*] --> B"
        )
        start_nodes = [n for n in g.nodes.values() if n.label == "●"]
        assert len(start_nodes) == 2

    def test_multiple_end_states(self):
        g = parse_state_diagram(
            "stateDiagram-v2\n"
            "  A --> [*]\n"
            "  B --> [*]"
        )
        end_nodes = [n for n in g.nodes.values() if n.label == "◉"]
        assert len(end_nodes) == 2

    def test_nested_composite_states(self):
        g = parse_state_diagram(
            "stateDiagram-v2\n"
            '  state "Outer" {\n'
            '    state "Inner" {\n'
            "      X --> Y\n"
            "    }\n"
            "  }"
        )
        assert len(g.subgraphs) == 1
        assert len(g.subgraphs[0].children) == 1

    def test_notes_parsed(self):
        g = parse_state_diagram(
            "stateDiagram-v2\n"
            "  A --> B\n"
            '  note right of A : some note'
        )
        assert len(g.edges) == 1
        assert "A" in g.nodes
        assert len(g.notes) == 1
        assert g.notes[0].text == "some note"
        assert g.notes[0].position == "rightof"
        assert g.notes[0].target == "A"

    def test_note_left_of(self):
        g = parse_state_diagram(
            "stateDiagram-v2\n"
            "  A --> B\n"
            '  note left of B : left note'
        )
        assert len(g.notes) == 1
        assert g.notes[0].position == "leftof"
        assert g.notes[0].target == "B"

    def test_note_rendered(self):
        output = render(
            "stateDiagram-v2\n"
            "  A --> B\n"
            '  note right of A : This is a note'
        )
        assert "This is a note" in output


# ── Auto-detection tests ─────────────────────────────────────────────────────

class TestAutoDetect:
    """Test that parse() auto-detects diagram type."""

    def test_flowchart_detected(self):
        g = parse("graph LR\n  A --> B")
        assert g.direction == Direction.LR

    def test_state_diagram_detected(self):
        g = parse("stateDiagram-v2\n  A --> B")
        assert g.direction == Direction.TB  # state diagrams default to TB
        assert g.nodes["A"].shape == NodeShape.ROUNDED

    def test_flowchart_keyword_detected(self):
        g = parse("flowchart TD\n  A --> B")
        assert g.direction == Direction.TD


# ── Rendering tests ──────────────────────────────────────────────────────────

class TestStateDiagramRendering:
    """End-to-end rendering tests for state diagrams."""

    def test_basic_renders(self):
        output = render("stateDiagram-v2\n  State1 --> State2")
        assert "State1" in output
        assert "State2" in output
        assert len(output) > 0

    def test_start_end_renders(self):
        output = render(
            "stateDiagram-v2\n"
            "  [*] --> Active\n"
            "  Active --> [*]"
        )
        assert "Active" in output
        assert "●" in output, "Start state should show ●"
        assert "◉" in output, "End state should show ◉"

    def test_labeled_transition_renders(self):
        output = render(
            "stateDiagram-v2\n"
            "  direction LR\n"
            "  Idle --> Active : begin\n"
            "  Active --> Done : finish"
        )
        assert "Idle" in output
        assert "Active" in output
        assert "Done" in output
        assert "begin" in output
        assert "finish" in output

    def test_choice_renders(self):
        output = render(
            "stateDiagram-v2\n"
            "  state check <<choice>>\n"
            "  A --> check\n"
            "  check --> B\n"
            "  check --> C"
        )
        assert "A" in output
        assert "B" in output
        assert "C" in output

    def test_composite_state_renders(self):
        output = render(
            "stateDiagram-v2\n"
            '  state "Parent" {\n'
            "    A --> B\n"
            "  }"
        )
        assert "Parent" in output
        assert "A" in output
        assert "B" in output

    def test_fork_join_renders(self):
        output = render(
            "stateDiagram-v2\n"
            "  state fork1 <<fork>>\n"
            "  state join1 <<join>>\n"
            "  A --> fork1\n"
            "  fork1 --> B\n"
            "  fork1 --> C\n"
            "  B --> join1\n"
            "  C --> join1\n"
            "  join1 --> D"
        )
        for label in ["A", "B", "C", "D"]:
            assert label in output

    def test_complex_state_diagram(self):
        output = render(
            "stateDiagram-v2\n"
            "  [*] --> Idle\n"
            "  Idle --> Processing : submit\n"
            "  Processing --> Done : complete\n"
            "  Processing --> Error : fail\n"
            "  Error --> Idle : retry\n"
            "  Done --> [*]"
        )
        for label in ["Idle", "Processing", "Done", "Error"]:
            assert label in output
        assert "●" in output
        assert "◉" in output


class TestShapePreservation:
    def test_note_preserves_choice_shape(self):
        g = parse_state_diagram(
            "stateDiagram-v2\n"
            "    state if_state <<choice>>\n"
            "    note right of if_state : check\n"
            "    [*] --> if_state"
        )
        assert g.nodes["if_state"].shape == NodeShape.DIAMOND

    def test_plain_redeclaration_preserves_fork_shape(self):
        g = parse_state_diagram(
            "stateDiagram-v2\n"
            "    state f <<fork>>\n"
            "    f"
        )
        assert g.nodes["f"].shape == NodeShape.FORK_JOIN


def _row_of(output: str, text: str) -> int:
    return next(i for i, line in enumerate(output.splitlines()) if text in line)


class TestCompositeDirection:
    def test_direction_inside_composite_sets_only_that_composite(self):
        g = parse_state_diagram(
            "stateDiagram-v2\n"
            "    Idle --> Busy\n"
            "    Busy --> Done\n"
            "    state Busy {\n"
            "        direction LR\n"
            "        Load --> Run\n"
            "    }"
        )
        assert g.direction == Direction.TB
        assert g.subgraphs[0].direction == Direction.LR

    def test_inner_direction_does_not_flip_the_outer_flow(self):
        output = render(
            "stateDiagram-v2\n"
            "    direction LR\n"
            "    Idle --> Busy\n"
            "    state Busy {\n"
            "        direction TB\n"
            "        Load --> Run\n"
            "    }\n"
            "    Busy --> Done"
        )
        assert _row_of(output, "Idle") == _row_of(output, "Done")
        assert _row_of(output, "Load") < _row_of(output, "Run")


class TestStateDescriptions:
    def test_description_is_the_state_label(self):
        output = render("stateDiagram-v2\n    s1 : Waiting for payment\n    s1 --> s2")
        assert "Waiting for payment" in output
        assert "s2" in output

    def test_diagram_of_only_a_description_renders(self):
        output = render("stateDiagram-v2\n    s2 : A state description")
        assert "A state description" in output

    def test_several_descriptions_keep_the_state_name(self):
        g = parse_state_diagram("stateDiagram-v2\n    s1 : first\n    s1 : second")
        assert g.nodes["s1"].label.split("\\n") == ["s1", "first", "second"]

    def test_description_titles_a_composite(self):
        output = render(
            "stateDiagram-v2\n"
            "    [*] --> NamedComposite\n"
            "    NamedComposite: Another Composite\n"
            "    state NamedComposite {\n"
            "        [*] --> namedSimple\n"
            "        namedSimple --> [*]\n"
            "        namedSimple: Another simple\n"
            "    }"
        )
        assert "Another Composite" in output
        assert "Another simple" in output
        assert "NamedComposite" not in output
        assert "namedSimple" not in output


def test_ascii_start_and_end_states_use_ascii_marks():
    output = render("stateDiagram-v2\n    [*] --> A\n    A --> [*]", use_ascii=True)
    assert "A" in output
    assert output.isascii()


def _assert_notes_clear_of_states(source: str, states: list[str], notes: list[str]) -> str:
    output = render(source)
    for text in [*states, *notes]:
        assert re.search(rf"[│├┤] +{text} +[│├┤]", output), f"{text!r} is covered:\n{output}"
    return output


class TestNotes:
    def test_right_note_keeps_off_the_next_state(self):
        _assert_notes_clear_of_states(
            "stateDiagram-v2\n  Alpha --> Beta\n  Alpha --> Gamma\n  note right of Beta : needs review",
            ["Alpha", "Beta", "Gamma"], ["needs review"],
        )

    def test_left_note_at_the_left_edge_keeps_off_its_state(self):
        _assert_notes_clear_of_states(
            "stateDiagram-v2\n  Alpha --> Beta\n  note left of Beta : retry",
            ["Alpha", "Beta"], ["retry"],
        )

    def test_right_note_in_lr_keeps_off_the_following_states(self):
        output = _assert_notes_clear_of_states(
            "stateDiagram-v2\n  direction LR\n  Alpha --> Beta\n  Beta --> Gamma\n"
            "  note right of Alpha : a long right note text\n  note left of Gamma : left",
            ["Alpha", "Beta", "Gamma"], ["a long right note text", "left"],
        )
        assert output.count("►") == 2

    def test_notes_keep_their_side(self):
        for direction in ("LR", "RL", "TB", "BT"):
            output = render(
                f"stateDiagram-v2\n  direction {direction}\n  Alpha --> Beta\n"
                "  note right of Alpha : east\n  note left of Alpha : west"
            )
            row = next(line for line in output.splitlines() if "Alpha" in line)
            assert "west" in output and "east" in output
            west_row = next(line for line in output.splitlines() if "west" in line)
            east_row = next(line for line in output.splitlines() if "east" in line)
            assert west_row.index("west") < row.index("Alpha") < east_row.index("east"), output

    def test_multi_line_note_is_a_note(self):
        g = parse_state_diagram(
            "stateDiagram-v2\n"
            "    Idle --> Running\n"
            "    note right of Running\n"
            "        Retrying\n"
            "        twice\n"
            "    end note"
        )
        assert set(g.nodes) == {"Idle", "Running"}
        assert [(n.position, n.target, n.text) for n in g.notes] == [("rightof", "Running", "Retrying\ntwice")]


def test_a_note_with_nothing_beside_it_does_not_widen_other_rows():
    """Room for a note is kept only where a box sits beside it; a note at
    the end of its row takes blank cells and pushes nothing else apart."""
    from termaid import render
    src = "stateDiagram-v2\n  Idle --> Busy\n  state Busy {\n    direction LR\n    Load --> Run\n  }\n"
    plain = render(src)
    noted = render(src + "  note right of Idle : waits for a job\n")
    assert "waits for a job" in noted
    load_to_run = lambda text: next(line for line in text.split("\n") if "Load" in line and "Run" in line)
    assert load_to_run(noted).strip() == load_to_run(plain).strip()


def _divider_columns(out: str) -> list[int]:
    """Columns where a dashed line runs from a top border tee to a bottom
    border tee, unbroken. A wide character takes two columns."""
    rows = ["".join(ch + " " * (display_width(ch) - 1) for ch in row) for row in out.split("\n")]
    found = []
    for top, row in enumerate(rows):
        for col, ch in enumerate(row):
            if ch != "┬":
                continue
            bottom = top + 1
            while bottom < len(rows) and col < len(rows[bottom]) and rows[bottom][col] == "┆":
                bottom += 1
            if bottom > top + 1 and bottom < len(rows) and col < len(rows[bottom]) and rows[bottom][col] == "┴":
                found.append(col)
    return found


class TestConcurrentRegions:
    """The regions of a composite state parted by `--` have a dashed line
    between them, border to border, and keep the layout they had."""

    SRC = "stateDiagram-v2\n state Active {\n  [*] --> A\n  --\n  [*] --> B\n }\n"

    def test_side_by_side_regions_have_a_divider_between_them(self):
        out = render(self.SRC)
        cols = _divider_columns(out)
        assert len(cols) == 1, out
        row = next(r for r in out.split("\n") if " A " in r)
        assert row.index(" A ") < cols[0] < row.index(" B "), out

    def test_the_regions_keep_their_layout(self):
        out = render(self.SRC)
        merged = render(self.SRC.replace("  --\n", ""))
        assert len(out.split("\n")) == len(merged.split("\n")), out
        assert max(map(len, out.split("\n"))) <= max(map(len, merged.split("\n"))) + 3, out

    def test_stacked_regions_have_a_level_divider(self):
        out = render(self.SRC.replace("stateDiagram-v2\n", "stateDiagram-v2\n direction LR\n"))
        assert re.search(r"├┄+┤", out), out

    def test_a_line_inside_one_region_keeps_off_the_divider(self):
        src = (
            "stateDiagram-v2\n state Active {\n  [*] --> A\n  A --> B\n  A --> C\n  C --> A\n"
            "  --\n  [*] --> D\n  D --> E\n }\n"
        )
        out = render(src)
        assert len(_divider_columns(out)) == 1, out

    def test_a_transition_between_regions_crosses_the_divider(self):
        out = render(self.SRC.replace(" }\n", "  A --> B\n }\n"))
        rows = out.split("\n")
        top = next(i for i, r in enumerate(rows) if "┬" in r)
        col = rows[top].index("┬")
        down = "".join(r[col] if col < len(r) else " " for r in rows[top:])
        assert re.fullmatch(r"┬┆+┼┆+┴.*", down, re.DOTALL), out


def _arrowheads(out: str) -> int:
    return sum(out.count(c) for c in "▲▼◄►")


class TestTransitionsOnCompositeStates:
    """A transition to or from a composite state meets its border square,
    with its arrowhead, whatever its inner states' loops take."""

    def test_a_transition_out_of_a_composite_whose_state_loops_keeps_its_arrowhead(self):
        out = render(
            "stateDiagram-v2\n state Active {\n  Loading --> Ready : loaded\n  Ready --> Loading : refresh\n"
            "  Ready --> Ready : tick\n }\n Active --> Error : crash\n"
        )
        assert _arrowheads(out) == 4, out

    def test_a_transition_back_from_a_composite_whose_state_loops_is_square(self):
        out = render(
            "stateDiagram-v2\n state \"Shipped1\" as S1\n S1 --> S2\n state C3 {\n  S6 --> S6\n }\n"
            " S2 --> C3\n C3 --> S2\n"
        )
        assert _arrowheads(out) == 4, out
        title = next(r for r in out.split("\n") if "C3" in r)
        assert "─" not in title.replace("C3", "").strip(" │"), out

    def test_a_composite_loops_beside_its_box_not_through_its_states(self):
        for direction in ("", " direction LR\n"):
            out = render(
                f"stateDiagram-v2\n{direction} state C2 {{\n  [*] --> S3\n  S3 --> S4\n }}\n"
                " S1 --> C2\n C2 --> C2 : retry\n"
            )
            assert "──S3──" not in out and "retry" in out, out
            assert _arrowheads(out) == 4, out

    def test_a_transition_back_to_a_state_its_loops_wall_in_is_drawn_whole(self):
        out = render(
            "stateDiagram-v2\n S12 --> S12 : check\n S12 --> S12\n state C13 {\n"
            "  state \"Pending payment23\" as S23\n }\n S12 --> C13 : error\n C13 --> S12 : back\n"
            " S12 --> S12 : submit\n"
        )
        assert _arrowheads(out) == 5 and "back" in out, out
        title = next(r for r in out.split("\n") if "C13" in r)
        assert "─" not in title.replace("C13", "").strip(" │"), out


class TestDividersStayBetweenRegions:
    def test_a_divider_moves_with_the_columns_added_for_a_label(self):
        out = render(
            "stateDiagram-v2\n state C2 {\n  state C4 {\n   state C9 {\n    S11 --> S12\n"
            "    S12 --> S11 : 支付失败9\n    S13 --> S14 : timeout11\n    S13 --> S14\n   }\n  }\n"
            "  S3 --> C4 : 确认13\n  --\n  [*] --> S15 : yes14\n }\n"
        )
        assert len(_divider_columns(out)) == 1, out

    def test_a_parents_divider_passes_a_nested_composite_and_its_title(self):
        out = render(
            "stateDiagram-v2\n state Outer {\n  state Inner {\n   A --> B\n   --\n   C --> D\n  }\n"
            "  --\n  E --> F\n }\n"
        )
        assert "│ Inner" in out and sum(bool(re.search(r"├┄+┤", r)) for r in out.split("\n")) == 1, out
        assert len(_divider_columns(out)) == 1, out

    def test_a_parents_divider_passes_the_states_a_nested_composite_moved(self):
        out = render(
            "stateDiagram-v2\n direction LR\n state Outer {\n  state Inner {\n   A --> A : tick\n   --\n"
            "   state \"Waiting\" as W\n  }\n  Inner --> B\n  --\n  C --> C : poll\n }\n"
        )
        assert "Waiting" in out and sum(bool(re.search(r"├┄+┤", r)) for r in out.split("\n")) == 2, out

    def test_a_nested_composite_keeps_its_shape_when_its_region_moves(self):
        out = render(
            "stateDiagram-v2\n state C3 {\n  S4 --> S6\n  --\n  state C15 {\n   S9 --> C10 : go\n"
            "   S8 --> S7 : pay\n   --\n   [*] --> S22\n   S22 --> S23\n  }\n }\n S1 --> S1\n"
        )
        assert len(_divider_columns(out)) == 1, out

    def test_each_regions_lines_and_labels_stay_inside_it(self):
        out = render(
            "stateDiagram-v2\n state Active {\n  [*] --> NumOff\n  NumOff --> NumOn : EvNumLockPressed\n"
            "  NumOn --> NumOff : EvNumLockPressed\n  --\n  [*] --> CapsOff\n  CapsOff --> CapsOn : EvCapsLockPressed\n"
            "  CapsOn --> CapsOff : EvCapsLockPressed\n  --\n  [*] --> ScrollOff\n"
            "  ScrollOff --> ScrollOn : EvScrollLockPressed\n  ScrollOn --> ScrollOff : EvScrollLockPressed\n }\n"
        )
        first, second = _divider_columns(out)
        for row in out.split("\n"):
            for label, lo, hi in (("EvNumLock", 0, first), ("EvCapsLock", first, second), ("EvScrollLock", second, len(row))):
                at = row.find(label)
                while at >= 0:
                    assert lo < at < hi, out
                    at = row.find(label, at + 1)


class TestNotesKeepOffLines:
    def test_a_note_with_a_line_beside_its_state_moves_past_the_line(self):
        out = render(
            "stateDiagram-v2\n [*] --> S1\n S1 --> S2\n S2 --> S3\n S2 --> S4\n S2 --> C5\n state C5 {\n"
            "  [*] --> S6\n  note left of S6 : remember this\n }\n C5 --> S4 : line one\n"
        )
        rows = out.split("\n")
        at = next(i for i, r in enumerate(rows) if "remember this" in r)
        assert not any("┼" in r for r in rows[at - 1:at + 2]), out
