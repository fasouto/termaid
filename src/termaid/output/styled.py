"""Theme-independent styled output for editors and other non-terminal clients.

A ``StyledDocument`` carries the rendered diagram as lines of chunks. Each
chunk is a run of text sharing one style key. Joining the chunk texts of a
line gives exactly the matching line of ``termaid.render``. Colours are left
to the consumer, which maps style keys to its own palette.

Style keys:

- ``default``: background and anything not drawn with a role.
- ``node``, ``label``, ``bold_label``, ``italic_label``: node boxes and text.
- ``edge``, ``arrow``, ``edge_label``: connectors, arrow heads, edge text.
- ``subgraph``, ``subgraph_label``: subgraph borders and titles.
- ``section:N``, ``section:N:deep``: cells filled with the Nth section or
  series colour (gantt bars, kanban columns, quadrants, chart series).
  ``:deep`` is a lighter shade of the same colour, used for kanban cards.
- ``sectionfg:N``: text in the Nth section colour, without a fill.
- ``class:<name>``: a flowchart node using ``classDef <name>``
  (``class:default`` when the diagram defines a default class).
- ``nodestyle:<id>``: a flowchart node with its own ``style <id>`` line.
- ``class:<name>:text``, ``nodestyle:<id>:text``: the label of such a node,
  for its ``color:``. Without one, draw it as ``label``. The blank cells
  inside the node carry the node's key, for its ``fill:``.
- ``subgraphstyle:<id>``, ``subgraphstyle:<id>:text``: the border and
  inside, and the title, of a subgraph with its own ``style <id>`` line.
- ``linkstyle:<index>``: a flowchart edge covered by ``linkStyle``.

The ``class:``, ``nodestyle:``, ``subgraphstyle:`` and ``linkstyle:`` keys let a consumer apply
the diagram's own colours, so they are passed through rather than collapsed
to ``node`` or ``edge``.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict

if TYPE_CHECKING:
    from ..graph.model import Graph
    from ..renderer.canvas import Canvas


class StyledChunk(TypedDict):
    text: str
    style: str


class StyledDocument(TypedDict):
    version: int
    lines: list[list[StyledChunk]]


def serialize_canvas(canvas: Canvas | None) -> StyledDocument:
    """Group a canvas into styled chunks, trimmed the way ``Canvas.to_string`` trims."""
    lines: list[list[StyledChunk]] = []
    for row in canvas.to_styled_pairs() if canvas is not None else []:
        end = len(row)
        while end and not row[end - 1][0].strip():
            end -= 1
        chunks: list[StyledChunk] = []
        for ch, style in row[:end]:
            if not ch:
                continue
            style = style or "default"
            if chunks and chunks[-1]["style"] == style:
                chunks[-1]["text"] += ch
            else:
                chunks.append({"text": ch, "style": style})
        lines.append(chunks)
    while lines and not lines[-1]:
        lines.pop()
    return {"version": 1, "lines": lines}


def mark_subgraph_styles(canvas: Canvas, graph: Graph) -> list[tuple[str, int, int, int, int]]:
    """Key the cells of each subgraph that has a ``style`` line with ``subgraphstyle:<id>``.

    Its border and the blank cells inside it take the key, its title takes
    ``subgraphstyle:<id>:text``. The box is found from its drawn title: its
    left border is the nearest border cell left of the title on its row.
    Returns ``(key, top, left, bottom, right)`` for each box found.
    """
    pending = []
    stack = list(graph.subgraphs)
    while stack:
        subgraph = stack.pop()
        stack.extend(subgraph.children)
        if subgraph.id in graph.node_styles:
            pending.append(subgraph)
    if not pending:
        return []

    grid, styles, protected = canvas._grid, canvas._style_grid, canvas._protected
    titles: list[tuple[str, int, int, int]] = []  # text, row, first column, last column
    for row in range(canvas.height):
        col = 0
        while col < canvas.width:
            if styles[row][col] != "subgraph_label":
                col += 1
                continue
            start = col
            while col < canvas.width and styles[row][col] == "subgraph_label":
                col += 1
            titles.append(("".join(grid[row][start:col]), row, start, col - 1))

    boxes = []
    for subgraph in pending:
        for text, row, start, end in titles:
            label, top = subgraph.label, row - 1
            if not (text == label or label.startswith(text[:-1]) and text[-1:] in ("…", ".")):
                continue
            # The left border: the nearest subgraph cell left of the title on
            # its row, past any edge lines that cross the row.
            left = next((c for c in range(start - 1, -1, -1) if styles[row][c] == "subgraph"), -1)
            if top < 0 or left < 0 or styles[top][left] != "subgraph":
                continue
            right, bottom = left, top
            while right + 1 < canvas.width and protected[top][right + 1]:
                right += 1
            while bottom + 1 < canvas.height and protected[bottom + 1][left]:
                bottom += 1
            boxes.append((f"subgraphstyle:{subgraph.id}", top, left, bottom, right, row, start, end))
            titles.remove((text, row, start, end))
            break

    # The smallest box first, so a styled box inside another keeps its own key.
    boxes.sort(key=lambda b: (b[3] - b[1]) * (b[4] - b[2]))
    for key, top, left, bottom, right, title_row, start, end in boxes:
        for col in range(start, end + 1):
            styles[title_row][col] = f"{key}:text"
        for row in range(top, bottom + 1):
            edge_row = row in (top, bottom)
            for col in range(left, right + 1):
                if styles[row][col] == "subgraph" and (edge_row or col in (left, right)):
                    styles[row][col] = key
                elif styles[row][col] == "default" and grid[row][col] == " ":
                    styles[row][col] = key
    return [box[:5] for box in boxes]
