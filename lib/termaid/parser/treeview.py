"""Parser for Mermaid tree view diagrams.

Syntax (indentation-based, or pasted from ``tree``):
    treeView-beta
      src/
        cli.py ## the command line
        "my file.txt"
        parser/ icon(folder)
          flowchart.py :::highlight
      README.md

    treeView-beta
    .
    ├── src
    │   └── cli.py
    └── README.md

A name ending in ``/`` is a directory. ``## text`` describes a node,
``:::highlight`` marks its row and ``icon(...)`` is read and not drawn.
"""
from __future__ import annotations

import re

from ..model.treeview import TreeNode, TreeView
from ..utils import line_breaks, without_meta_lines
from .flowchart import _decode_entities

_BRANCH = "├└┣┗"
_BOX = _BRANCH + "─━│┃"
# What may follow a name: an icon, a class or a description, each after a blank.
_ANNOTATION = re.compile(r"[ \t]+(?:icon\([^)]*\)|:::|##)")
_ONLY_ANNOTATIONS = re.compile(r"(?:icon\([^)]*\)|:::[\w-]+|[ \t])+(?:##.*)?")
_CLASS = re.compile(r":::([\w-]+)")
_ICON = re.compile(r"icon\([^)]*\)")
_TAB_WIDTH = 4
_MAX_DEPTH = 64


def parse_treeview(text: str) -> TreeView:
    """Parse a mermaid tree view definition."""
    tree = TreeView()
    lines = text.strip().splitlines()
    if not lines:
        return tree

    body: list[str] = []
    for line in without_meta_lines(lines[1:]):
        stripped = line.strip()
        if not stripped or stripped.startswith("%%"):
            continue
        if re.match(r"title(?:[ \t]|$)", stripped):
            tree.title = stripped[5:].strip()
            continue
        body.append(line.rstrip())

    # The stack holds the open nodes with their levels; a node goes under
    # the nearest earlier node with a smaller level.
    stack: list[tuple[int, TreeNode]] = []
    for level, content in _levels(body):
        node = _node(content)
        if node is None:
            continue
        while stack and stack[-1][0] >= level:
            stack.pop()
        if len(stack) >= _MAX_DEPTH:
            # The drawing is a grid as wide as its deepest row, for every
            # row. Past this depth a node hangs beside the one above it.
            if not tree.warnings:
                tree.warnings.append(f"Tree view nodes nested more than {_MAX_DEPTH} deep are drawn at that depth")
            del stack[_MAX_DEPTH - 1:]
        (stack[-1][1].children if stack else tree.roots).append(node)
        stack.append((level, node))
    return tree


def _levels(lines: list[str]) -> list[tuple[int, str]]:
    """Each line's level and what is written after its indent.

    Without box glyphs the level is the count of blanks before the name.
    Output pasted from ``tree`` is read by its branch glyphs: the column
    of the first one past column 0 is the width of a step.
    """
    # Pasted `tree` output never indents a line without a branch before
    # its name. A source that does is written by indentation, and a box
    # glyph in it is part of a name.
    pasted = any(ch in _BOX for line in lines for ch in line) and not any(
        line[:1] in " \t" and not any(ch in _BOX for ch in line) for line in lines
    )
    if not pasted:
        return [(len(line) - len(line.lstrip()), line.strip()) for line in lines]

    expanded = [line.expandtabs(_TAB_WIDTH) for line in lines]
    step = next(
        (col for line in expanded for col, ch in enumerate(line) if ch in _BRANCH and col > 0),
        _TAB_WIDTH,
    )
    out: list[tuple[int, str]] = []
    for line in expanded:
        col = next((i for i, ch in enumerate(line) if ch in _BRANCH), None)
        if col is not None:
            rest = line[col + 1:].lstrip("─━").strip()
            out.append((round(col / step) + 1, rest))
        elif not line.strip(_BOX + " "):
            continue  # a line of connectors only
        else:
            out.append((0, line.strip()))
    return out


def _node(content: str) -> TreeNode | None:
    """The node a line writes, or None for a line with no name."""
    if not content:
        return None
    if content[0] in "\"'" and content.find(content[0], 1) > 0:
        end = content.find(content[0], 1)
        name, tail = content[1:end], content[end + 1:]
        if tail.startswith("/"):
            name, tail = name + "/", tail[1:]
        tail = " " + tail.lstrip() if tail.strip() else ""
    else:
        # An annotation comes after a name: `icon(x).png` is a name, and a
        # line of annotations alone writes no node.
        if _ONLY_ANNOTATIONS.fullmatch(content):
            return None
        match = _ANNOTATION.search(content)
        cut = match.start() if match else len(content)
        name, tail = content[:cut].rstrip(), content[cut:]

    description = ""
    found = re.search(r"(?:^|[ \t])##", tail)
    if found:
        description = tail[found.end():].strip()
        tail = tail[:found.start()]
    classes = _CLASS.findall(_ICON.sub("", tail))

    name = line_breaks(_decode_entities(name), " ")
    if not name:
        return None
    return TreeNode(
        name=name,
        description=line_breaks(_decode_entities(description), " "),
        highlighted=bool(classes) and classes[-1] == "highlight",
    )
