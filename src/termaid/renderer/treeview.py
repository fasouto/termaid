"""Renderer for tree view diagrams.

Draws a tree the way ``tree`` prints one: a node at the top on a line of
its own, a node under it hanging from its parent by a branch.
"""
from __future__ import annotations

from ..model.treeview import TreeNode, TreeView
from ..utils import display_width, truncate_to_width
from .canvas import Canvas

_UNICODE = {"tee": "├── ", "last": "└── ", "bar": "│   ", "mark": "▶", "ellipsis": "…"}
_ASCII = {"tee": "|-- ", "last": "`-- ", "bar": "|   ", "mark": ">", "ellipsis": "."}
# Cells between the longest line and the description column
_DESCRIPTION_GAP = 2


def render_treeview(
    diagram: TreeView,
    *,
    use_ascii: bool = False,
    max_label_width: int | None = None,
) -> Canvas:
    """Render a TreeView model to a Canvas.

    *max_label_width* is the room a description may take; one longer than
    that is cut, which is how a tree is fitted to a width.
    """
    glyphs = _ASCII if use_ascii else _UNICODE
    rows = _rows(diagram.roots, glyphs)
    if not rows:
        return Canvas(1, 1)

    # A one-cell gutter marks highlighted rows, there only when one is.
    gutter = 1 if any(node.highlighted for node, _ in rows) else 0
    column = max(display_width(prefix + node.name) for node, prefix in rows) + _DESCRIPTION_GAP
    described = [
        truncate_to_width(node.description, max(max_label_width, 1), glyphs["ellipsis"])
        if max_label_width is not None else node.description
        for node, _ in rows
    ]
    width = max(
        gutter + (column + display_width(text) if text else display_width(prefix + node.name))
        for (node, prefix), text in zip(rows, described)
    )

    canvas = Canvas(width, len(rows))
    for r, ((node, prefix), text) in enumerate(zip(rows, described)):
        if node.highlighted:
            canvas.put_text(r, 0, glyphs["mark"], style="label")
        canvas.put_text(r, gutter, prefix, style="edge")
        canvas.put_text(r, gutter + display_width(prefix), node.name, style="label")
        if text:
            canvas.put_text(r, gutter + column, text, style="edge_label")
    return canvas


def _rows(roots: list[TreeNode], glyphs: dict[str, str]) -> list[tuple[TreeNode, str]]:
    """Every node in the order drawn, with the branch its line starts with.

    Walked with a stack of its own: a deep tree cannot run out of recursion.
    """
    rows: list[tuple[TreeNode, str]] = []
    todo = [(node, "", "") for node in reversed(roots)]
    while todo:
        node, own, under = todo.pop()
        rows.append((node, own))
        last = len(node.children) - 1
        for i in range(last, -1, -1):
            todo.append((
                node.children[i],
                under + (glyphs["last"] if i == last else glyphs["tee"]),
                under + ("    " if i == last else glyphs["bar"]),
            ))
    return rows
