The termaid plugin is installed: it draws every ```mermaid code block of your replies in place, as a box-drawing diagram in the terminal.

When a reply needs a diagram, write it as a ```mermaid block and nothing else: do not draw boxes, arrows or trees by hand with characters, and do not run termaid on a diagram you are writing.

- Types it draws: flowchart, sequenceDiagram, classDiagram, erDiagram, stateDiagram-v2, gantt, gitGraph, mindmap, timeline, journey, pie, xychart-beta, quadrantChart, kanban, block-beta, packet-beta, architecture-beta, treemap-beta, and treeView-beta for a tree of files and folders (indented names, a folder ends in `/`).
- The terminal is narrow. Keep labels short, and prefer `flowchart TD` over `LR` when a row would hold more than four boxes. A drawing wider than the terminal is shown as source.
