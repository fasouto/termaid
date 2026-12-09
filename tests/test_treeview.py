"""Tree views: the lines drawn for a `treeView-beta` source.

The expected drawings are what Mermaid 13's own text renderer prints for
the same sources (checked against 13.0.0-alpha.4).
"""
from __future__ import annotations

import time

import pytest

from termaid import render, type_problem
from termaid.parser.treeview import parse_treeview

PROJECT = """treeView-beta
  title My project
  src/
    termaid/
      cli.py ## the command line
      "my file.txt"
      parser/ icon(folder)
        flowchart.py :::highlight
    README.md
  tests/
  pyproject.toml
"""


def test_a_tree_is_drawn_like_tree_prints_it():
    assert render(PROJECT).split("\n") == [
        " src/",
        " ├── termaid/",
        " │   ├── cli.py            the command line",
        " │   ├── my file.txt",
        " │   └── parser/",
        "▶│       └── flowchart.py",
        " └── README.md",
        " tests/",
        " pyproject.toml",
    ]


def test_ascii_uses_plain_branches():
    out = render(PROJECT, use_ascii=True)
    assert out.isascii()
    assert " |   `-- parser/" in out and ">|       `-- flowchart.py" in out


def test_text_pasted_from_tree_reads_back_the_same():
    drawn = ".\n├── src\n│   ├── cli.py\n│   └── parser\n│       └── flowchart.py\n└── README.md"
    assert render("treeView-beta\n" + drawn + "\n") == drawn
    # A drawing of ours pasted back draws itself again.
    again = render("treeView-beta\n  a/\n    b\n    c/\n      d\n  e\n")
    assert render("treeView-beta\n" + again + "\n") == again


def test_a_node_goes_under_the_nearest_earlier_node_with_less_indent():
    assert render("treeView-beta\na\n      deep\n   mid\n shallow\nb/\n").split("\n") == [
        "a", "├── deep", "├── mid", "└── shallow", "b/",
    ]


def test_descriptions_share_one_column_two_cells_past_the_longest_line():
    lines = render("treeView-beta\n  a ## first\n  longer-name/\n    x ## second\n").split("\n")
    assert lines[0].index("first") == lines[2].index("second") == len("longer-name/") + 2


def test_no_gutter_without_a_highlighted_row():
    assert render("treeView-beta\n  a\n    b\n") == "a\n└── b"


@pytest.mark.parametrize("line, name, description", [
    ('"my file.txt"', "my file.txt", ""),
    ('"docs"/ ## notes', "docs/", "notes"),
    ("a b  c/ icon(logos:react) :::highlight ## two  words", "a b  c/", "two  words"),
    ("x##y", "x##y", ""),
    ("icon(x).png icon(folder) ## a name that looks like an icon", "icon(x).png", "a name that looks like an icon"),
    ("a:::b.txt", "a:::b.txt", ""),
    ("C:\\Users\\me\\file.txt", "C:\\Users\\me\\file.txt", ""),
    ("sub ##", "sub", ""),
    ("heart #9829; ## I #9829; it", "heart ♥", "I ♥ it"),
    ("two<br/>lines", "two lines", ""),
])
def test_what_a_line_writes(line, name, description):
    (node,) = parse_treeview(f"treeView-beta\n  {line}\n").roots
    assert (node.name, node.description) == (name, description)


def test_lines_that_are_not_nodes_are_left_out():
    src = "treeView-beta\n  title T\n  accTitle: x\n  accDescr { long\n  text }\n  %% comment\n  icon(none)\n  real\n"
    tree = parse_treeview(src)
    assert [n.name for n in tree.roots] == ["real"] and tree.title == "T"
    assert render(src) == "real"


def test_wide_names_keep_the_description_column_straight():
    lines = render("treeView-beta\n  文档/\n    说明.md ## 项目说明\n  src/\n    main.py ## entry point\n").split("\n")
    from termaid.utils import display_width
    assert display_width(lines[1][:lines[1].index("项目说明")]) == lines[3].index("entry point")


def test_fitting_to_a_width_cuts_descriptions_not_names():
    out = render(PROJECT, max_label_width=3)
    assert "cli.py            th…" in out and "flowchart.py" in out


def test_an_empty_tree_draws_nothing_and_is_a_known_type():
    assert render("treeView-beta\n") == ""
    assert type_problem("treeView-beta\n  a\n") is None


def test_a_very_deep_and_a_very_long_tree_draw_at_once():
    # Sizes a slow CI runner draws in about a second; uncapped, the deep one took minutes.
    start = time.perf_counter()
    deep = "treeView-beta\n" + "".join(" " * i + f"d{i}\n" for i in range(1, 600))
    out = render(deep)
    assert out.count("\n") == 598 and "d599" in out
    # Past 64 levels a node hangs at that depth, so the drawing stays narrow.
    assert max(map(len, out.split("\n"))) < 64 * 4 + 10
    wide = "treeView-beta\n" + "".join(f"  f{i} ## file {i}\n" for i in range(2000))
    assert render(wide).count("\n") == 1999
    assert time.perf_counter() - start < 10


def test_a_box_glyph_in_an_indented_source_is_part_of_a_name():
    """Only text pasted from `tree` is read by its branches; one odd name must not flatten an indented tree."""
    assert render("treeView-beta\n  top/\n    ├── odd name\n    plain\n") == "top/\n├── ├── odd name\n└── plain"


def test_heavy_branches_from_tree_are_read_too():
    assert render("treeView-beta\nroot\n┣━━ a\n┃   ┗━━ b\n┗━━ c\n") == "root\n├── a\n│   └── b\n└── c"


def test_names_in_many_scripts_keep_one_description_column():
    from termaid.utils import display_width
    src = (
        "treeView-beta\n  🚀 launch/ ## rocket\n    ❤️ love.txt ## heart\n    🇪🇸 españa.md ## flag\n"
        "  日本語/ ## Japanese\n    한국어.txt ## Korean\n  العربية/ ## Arabic\n  עברית.txt ## Hebrew\n"
        "  ไทย/ ## Thai\n  e̊x̃.txt ## marks\n"
    )
    lines = render(src).split("\n")
    words = ["rocket", "heart", "flag", "Japanese", "Korean", "Arabic", "Hebrew", "Thai", "marks"]
    columns = {display_width(line[:line.index(word)]) for line, word in zip(lines, words)}
    assert len(columns) == 1, lines


def test_names_made_of_syntax_characters_are_names():
    names = [
        "a:::b.txt", "x##y", "-->.txt", "[brackets] {braces} (parens)", "|pipes| `ticks`",
        "..", ".hidden", "$HOME/*.{js,ts}?", "icon(x).png",
    ]
    out = render("treeView-beta\n  top/\n" + "".join(f"    {name}\n" for name in names))
    assert out.split("\n")[1:] == [("└── " if name == names[-1] else "├── ") + name for name in names]


def test_nodes_past_the_depth_limit_hang_at_the_limit_and_none_is_lost():
    src = "treeView-beta\n" + "".join("  " * i + f"level{i}/\n" for i in range(1, 71)) + "  " * 71 + "bottom.txt\n  sibling.txt\n"
    lines = render(src).split("\n")
    assert len(lines) == 72
    indent = lambda name: next(line.index(name) for line in lines if line.endswith(name))
    assert indent("level64/") == indent("level70/") == indent("bottom.txt") == 63 * 4
    assert lines[-1] == "sibling.txt"


def test_siblings_keep_their_branch_open_until_the_last_one():
    lines = render("treeView-beta\n  a/\n    b/\n      c\n    d\n  e\n").split("\n")
    assert lines == ["a/", "├── b/", "│   └── c", "└── d", "e"]


def test_the_cli_and_the_hook_draw_a_tree(tmp_path, capsys):
    import io
    import json

    from termaid.claude_hook import run_claude_hook
    from termaid.cli import main

    path = tmp_path / "t.mmd"
    path.write_text("treeView-beta\n  src/\n    cli.py ## entry\n", encoding="utf-8")
    assert main([str(path)]) == 0
    assert capsys.readouterr().out == "src/\n└── cli.py  entry\n"

    event = {"message_id": "", "final": True, "delta": "```mermaid\ntreeView-beta\n  src/\n    cli.py\n```\n"}
    out = io.StringIO()
    run_claude_hook(io.StringIO(json.dumps(event)), out, width=80)
    assert json.loads(out.getvalue())["hookSpecificOutput"]["displayContent"] == "```\nsrc/\n└── cli.py\n```\n"
