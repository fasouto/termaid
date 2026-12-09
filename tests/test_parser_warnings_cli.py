"""Warnings a parser records reach the user of the command line on stderr."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from termaid import render
from termaid.cli import main

FENCE = "`" * 3


@pytest.mark.parametrize(
    "source, fragment",
    [
        ("packet-beta\n  0-15: \"A\"\n  8-23: \"B\"\n", "8-23"),
        ("gitGraph\n  commit\n  merge nowhere\n", "nowhere"),
        ("gitGraph\n  commit\n  merge main\n", "main"),
        ("quadrantChart\n  Task A: [1.5, 0.5]\n", "Task A"),
        ("quadrantChart\n  Task B: [-0.2, 0.5]\n", "Task B"),
        ("pie\n  \"A\" : 10\n  \"B\" : -3\n", "B"),
    ],
)
def test_warning_printed_with_drawing(tmp_path: Path, capsys, source: str, fragment: str):
    path = tmp_path / "d.mmd"
    path.write_text(source)
    assert main([str(path)]) == 0
    out, err = capsys.readouterr()
    assert out.strip()
    assert err.startswith("Warning: ")
    assert fragment in err


def test_warning_as_json(tmp_path: Path, capsys):
    path = tmp_path / "d.mmd"
    path.write_text("gitGraph\n  commit\n  merge nowhere\n")
    assert main(["--diagnostics-format", "json", str(path)]) == 0
    d = json.loads(capsys.readouterr().err.strip())
    assert d["severity"] == "warning"
    assert d["exit_code"] == 0
    assert "nowhere" in d["message"]


def test_markdown_warning_names_the_block_line(tmp_path: Path, capsys):
    path = tmp_path / "doc.md"
    path.write_text(f"intro\n\n{FENCE}mermaid\ngitGraph\n  commit\n  merge nowhere\n{FENCE}\n")
    assert main(["--diagnostics-format", "json", "--markdown", str(path)]) == 0
    d = json.loads(capsys.readouterr().err.strip())
    assert d["details"] == {"line": 3}
    assert "nowhere" in d["message"]


def test_clean_diagram_prints_no_warning(tmp_path: Path, capsys):
    path = tmp_path / "d.mmd"
    path.write_text("gitGraph\n  commit\n  branch dev\n  commit\n  checkout main\n  merge dev\n")
    assert main([str(path)]) == 0
    assert capsys.readouterr().err == ""


def test_merge_of_unknown_or_current_branch_adds_no_commit():
    plain = render("gitGraph\n  commit\n  commit\n")
    assert render("gitGraph\n  commit\n  merge nowhere\n  commit\n") == plain
    assert render("gitGraph\n  commit\n  merge main\n  commit\n") == plain


def test_frontmatter_main_branch_name():
    body = "gitGraph\n  commit\n  branch dev\n  commit\n  checkout trunk\n  commit\n"
    drawn = render("---\nconfig:\n  gitGraph:\n    mainBranchName: trunk\n---\n" + body)
    assert "trunk" in drawn
    assert "main" not in drawn
    assert drawn == render('%%{init: {"gitGraph": {"mainBranchName": "trunk"}}}%%\n' + body)
