# Changelog

## 0.16.0 (2026-12-10)

Flowcharts, state and architecture diagrams look different in this release: boxes fit their own label, are 3 rows tall, and edge labels sit in their own line. To get the look of 0.15.0 back, pass `--padding-y 2 --no-inline-edge-labels` (or `padding_y=2, inline_edge_labels=False` in Python). Most of the rest are fixes to drawings that read wrongly: lines and labels that were written over each other, subgraph boxes that crossed, and frames for class namespaces and ER subgraphs.

### Added
- Claude Code plugin: a note at the start of each session tells Claude to write diagrams as `mermaid` blocks, not to draw them by hand, which types termaid draws (tree views for file trees among them) and to keep them narrow. Until now only the skill's description said so, and Claude sometimes drew boxes by hand, which the plugin cannot redraw. `TERMAID_SESSION_HINT=off` turns the note off

### Behavior changes
- Flowchart, state and architecture: a box is as wide as its own label needs, and never narrower than 9 columns. Boxes were stretched to the widest box of their column or layer, so a short label could sit in a very wide box
- Flowchart, state and architecture: boxes are 3 rows tall by default. `padding_y` (`--padding-y`) now defaults to 0; pass 2 for the 5-row boxes of earlier versions. A box keeps more rows where it needs them: a label of several lines, a cylinder's lid, a double circle's inner ring, or two edges arriving on one side
- Flowchart and state: an edge label sits in its own line (`──yes──►`) by default, so it cannot be read as the label of the edge beside it. A label that has no room there goes beside its line as before. `--no-inline-edge-labels`, or `inline_edge_labels=False`, gives the earlier placement for every label
- Flowchart and state: an edge that goes back against the flow runs on the side where it crosses fewer edges
- A joined emoji counts as two columns, the way current terminals (iTerm2, kitty, WezTerm, Ghostty, Windows Terminal) draw it: a family such as 👨‍👩‍👧, a skin tone after a hand or a face, and the two letters of a flag. Each part was counted on its own, so a family took six columns and the border after it sat four columns off. A terminal that draws the parts side by side now shows that row too wide instead
- Packet: an explicit `padding_y=2` now means 2; before, 2 was read as "use the packet default"

### Fixes
- Architecture: services, junctions and groups are placed by the sides written on their edges, so `a:R -- L:b` puts `b` right of `a` and `j:B -- T:c` puts `c` under `j`. A junction is a point the lines meet at. Services joined through a junction were laid out in one row with a line looping under the middle one
- State: concurrent regions of a composite state (`--`) are parted by a dashed line, and one region's states are no longer placed under another's
- Flowchart: a subgraph inside another keeps to its parent when subgraphs link in a cycle, and a box that grows over a lane no longer reaches the node or box past it. Two boxes could cross, or a node sit on a box it is not in
- Flowchart: a subgraph's title is kept whole in more cases: in LR and RL charts, and where several lines enter one node
- Flowchart: a subgraph's title no longer hides an edge that crosses its row. The title is written beside the line, and the box widens by what the title needs to stay whole. It is clipped with `…` only where a wider box would reach a neighbour, or the drawing is being fitted to a width
- Flowchart: a BT chart's subgraph no longer keeps three blank rows at its bottom
- Flowchart and state: an edge between a subgraph or composite state and a node inside it is always drawn. A two-way one raised an error, and one from a subgraph nested in another vanished
- Flowchart and state: an edge that starts or ends on a composite state or a subgraph keeps its arrowhead and is drawn level and upright. Some were drawn without an arrowhead or as a slanted run of `─`; a line re-routed at the end always leaves its box square
- State: a composite state's link to itself is a loop beside its box, no longer drawn through the states inside it
- State: each concurrent region's own transitions and labels stay inside it, a nested composite's dividers stay inside it, and a divider moves with the drawing when a label needs more room
- State: a note with no clear place beside its state moves along its rows past the lines before it covers one
- Flowchart: a line crosses a subgraph's border at one cell and no longer runs along it, where the two were drawn as one stroke
- Flowchart: two edges between the same nodes that look different (a two-way and a thick one, say) each get a lane and keep both arrowheads. One arrowhead could land on the box's corner and be lost
- Flowchart: labelled edges that turn into the same side of a box each keep a line of their own; the one arriving farther along turns farther out, so the lines nest. Two of them could share one vertical line
- Flowchart and state: a label that has no place by its own line gets the few columns it needs there, so it is never written away from its edge
- Flowchart: a loop on a box whose sides are all taken no longer closes the lane another edge needs. The edge was then drawn straight through a box
- Flowchart and state: a label with no room in or beside its line is written on blank cells that touch the line, on two or three rows if it has to be, before it is placed anywhere else
- Flowchart and state: an edge label is written only in its own line or on blank cells. Where it had no room it was written across other edges' lines and arrowheads, and read as their label
- Flowchart and state: a loop takes a side of its box that no other edge needs, and no other edge runs through it. Next to an edge going back from the same node the loop vanished or merged with that edge
- Flowchart: edges arriving on the left or right side of a box take slots in the order of where they come from, so a yes/no merge in an LR chart no longer crosses itself
- Flowchart: labelled edges between the same two nodes each get a lane wide enough for their label
- Flowchart: a chart with labelled edges into one node is laid out and routed once. It was done twice, which doubled the time of large LR charts
- Flowchart and state: a node's link to itself is drawn as a loop of its own beside its box, with its label in the loop. The label was written over the box's border, and two loops on one node were drawn as one
- Flowchart: labelled edges, or edges of different styles, into one node each arrive with their own arrowhead; the node is widened when its side has no room. Four labelled edges showed three arrowheads
- Flowchart: an edge between a subgraph and one of its own nodes is a short arrow between the subgraph's border and the node. It was drawn through the node
- Flowchart: the same unlabelled edge written several times between two nodes is drawn once, however many times it is written. Three were drawn as three lines and five as one
- Flowchart and state: a box beside a taller shape, such as a cylinder, stays three rows tall and its edges leave from its label's row
- Flowchart: `\n` in an edge label breaks the line, as it does in a node label
- Flowchart: a subroutine or double-circle box is never narrower than its label and its inner border, so `--padding-x 0` no longer cuts the label
- Flowchart: bold and italic in a Markdown label are kept when the node is used before the line that declares it
- `--ascii`: where two lines branch or cross, the cell is `+`. It was `-`, which cut the vertical line
- Flowchart: LR drawings with nested subgraphs no longer leave blank rows between the subgraph borders
- `render()` no longer raises on a number of more than 4,300 digits (a block's `columns`, a `linkStyle` index, a packet bit) or on a diagram nested too deep to walk (about 1,000 levels of mindmap, treemap, block or subgraph): the first is cut to 400 digits, and the second draws nothing
- `--json` input: a large or small number is written without an exponent, which pie and treemap did not read (`1e22` drew as 1); a tabular value of `inf`, `nan` or `1_0` is not a number; a line break in a name no longer starts a new line of the diagram; mindmap names keep their brackets; an edge between nodes named `0` and `1` is drawn
- A joiner joins only emoji into one glyph. Two CJK letters with a joiner between them, or a plain letter after one, keep their own cells, and a letter followed by a stray variation selector is one column
- Tree view: a branch with no name after it (`├── `) no longer raises
- CLI: a parser's warnings are printed on stderr, as text or with `--diagnostics-format json`, and the drawing is still printed. They were recorded and never shown: a dropped packet field, a line that is not understood, a quadrant point outside 0..1
- gitGraph: a `merge` of an unknown branch or of the current branch adds no commit and gives a warning, and the frontmatter `config: gitGraph: mainBranchName` is read
- Quadrant: a point outside 0..1 is drawn at the edge with a warning. A negative one was dropped
- Block: a label with `<` or `>` in it (`a["x < y"]`) is kept whole, and a link from a block with a quoted label is drawn. A `space` no longer shares an id with another, which could make a block inside a group vanish
- Gantt: a task written with one date ends on that date and starts when the task before it ends, and `after` reads an id with a dash in it (`after task-one`). Neither task was drawn
- Sequence: a note over one participant that is wider than the gaps beside it widens those gaps, and no longer covers the neighbouring lifelines
- `--json` input: a value that is not a number keeps its place as 0, a comma in a category no longer splits it, a quote in a label no longer drops the slice, and flowchart names and labels are quoted, so `-->` or `|` in one is text
- `render_rich` and `render_styled`: `style` and `classDef` colours apply as written. A colour name such as `red` gave an invalid style; `stroke` was dropped; a fill coloured only the border; a theme's background hid a fill; a `style` on a subgraph did nothing
- `--markdown`: a byte order mark at the start of the file no longer hides a fence on the first line
- `partial=True`: a source that starts with frontmatter, a directive or a comment is read as its real diagram type
- Claude Code hook: a line with no line break is held up to 8,192 characters, like a block, and shown as written past that
- Treemap: a value too large to be a number is left out with a warning. It raised from `render()`
- Class: a namespace always gets its frame, a namespace inside another is drawn inside it, and `A.B.C` is three nested namespaces. A frame was skipped when another class sat among its classes, nested frames were drawn apart, and a link lost its arrowhead where it crossed a frame
- ER: a `subgraph` is drawn as a titled frame around its entities, nested ones inside their parent, and a relationship may name a subgraph. A `direction` inside a subgraph is ignored with a warning; it used to turn the whole diagram
- ER: Markdown marks in a quoted name or label are dropped (`"This **is** _Markdown_"`), and an underscore inside a word such as `LINE_ITEM` is kept
- ER: a relationship written with words (`A one or more--zero or more B : x`, `A only one to zero or more B : x`) is read, a name may hold dots and dashes (`a-b`, `c.d`), and a relationship with no `: label` is drawn without one
- Class: a class name may hold dots and dashes (`A-B <|-- C`, `X.Y --> C`). An `o` counts as an end mark only when no letter follows it, so `Boo--oBar` links `Boo` and a class named `oBar`; it was read as an aggregation to `Bar`
- ER: a relationship is read with every cardinality mark on either side (`o|`, `|{` and the others), with `--` or `..`, with or without blanks around it. `A||--o{B : x` and `A o|--|| B : x` drew nothing. A quoted entity name keeps its attributes, and `NAME:::class` and `subgraph` lines no longer break the diagram
- Class: a generic on either side of a relationship is read, so `Foo~T~ <|-- Bar` draws `Foo<T>` above `Bar`. It drew nothing
- Class: a lollipop interface, `E ()-- F`, is drawn as a line ending in `○`. `class Animal:::cls` is read as the class `Animal`, with or without a body; the class was dropped
- Class: a namespace written with a label, `namespace Auth["Authentication Service"]`, keeps its frame
- Class and ER: two links whose ends meet at one column no longer share a stretch of line

## 0.15.0 (2026-12-04)

### Added
- Tree view diagrams (`treeView-beta`, new in Mermaid 13): a file or folder tree, drawn the way `tree` prints one. Nodes are written by indentation or pasted from `tree` output; `## text` describes a node, `:::highlight` marks its row, and quoted names may hold blanks. The drawings match Mermaid 13's own text renderer

### Behavior changes
- Class and ER diagrams have a new layout. Boxes are placed in rows by their longest chain of links, so every link runs down to a later row, as in Mermaid. Diagrams that drew a chain as boxes side by side joined by a level line now stack it, and come out taller and narrower
- Class: a note is a box of its own, joined to its class by a dashed line

- Flowchart and state: a node is placed after the longest path that leads to it, as in Mermaid, where it was placed after the shortest. With `Validate --> Process --> Save --> Done` and `Validate --> Done`, Done sits below Save and no edge points backwards. Some drawings change shape: a few LR flowcharts with back links become one row, and composite states run top to bottom. Very dense graphs keep the old placement

### Fixes
- State: `direction` inside a composite state sets the direction of that state. It changed the whole diagram, and the composite kept the old one
- State: a description, `s1 : Waiting for payment`, is the state's label. It was dropped, and a diagram made only of descriptions drew nothing
- State: a note keeps off the states beside it. The layout leaves room on the note's side, so `note right of B` no longer covers the next state. A note written over several lines, ending in `end note`, is a note and no longer a state
- Flowchart: circle and cross ends on thick and dotted links (`==x`, `-.-o`, `x-.-x`) and without a space (`A --oB`) are links. `A ==x B` was drawn as one box
- Flowchart: Markdown strings drop their marks in link text and subgraph titles too, and `_italic_` and `__bold__` are read
- State: `--ascii` draws the start and end states as `*` and `@`
- Gantt: a task with no start date starts when the task written before it ends, also after an `after` task and across sections. Such tasks had no bar. `until <id>` is read, and `after` may name a task written later
- Gantt: `excludes weekends`, `excludes <dates>`, `includes` and `weekend friday` are applied. Later dates came out early
- Gantt: `--width` is honoured down to about 40 columns, with clipped names below that. A gantt was always 81 columns, so narrow Claude Code panes showed it as source. The default drawing is one column narrower
- Timeline: a line starting with `:` adds an event to the period above, `a : b : c` is three parts, and a comma is plain text. `: Google` was drawn as a period and `YouTube, then Vimeo` as two events
- Treemap: a value shows whole with thousands separators, or in a short form (`1.5M`, `120k`), or not at all. `120000` was cut to `12`
- Architecture: every service joined at a junction is connected, and a `--` edge through a junction has no arrowhead. An edge runs the way its `L`/`R`/`T`/`B` sides say, whichever end is written first. `--ascii` drops the emoji icons
- Block: a link label wider than the gap between two blocks goes on the row above them, and a block is never narrower than its label
- Gantt, timeline and block: `accTitle`, `accDescr` and `click` lines are no longer drawn as content, and `<br/>` in their labels is a break or a space
- Sequence: `Note left of` the first participant stays left of its lifeline, and the diagram makes room for it. It slid right over the other lifelines and read as a note over several participants
- Sequence: fitting to a width wraps a note beside the first or last participant before it squeezes participant names and message text
- Sequence: `box ... end` draws a frame with its title around its participants; `create participant` draws the participant at the message that creates it; `rect rgb(...)` is an untitled frame; entity codes such as `#9829;` are decoded; `autonumber off` and `autonumber` in mid-diagram work; a `title` line is drawn above the diagram
- Sequence: the corners of a `collections` participant
- gitGraph: a branch or merge point is drawn with a tee or a corner, and `┼` only where a line crosses another branch. In TB and BT a commit label is no longer cut by the branch line
- Class and ER: a link between two boxes in one row was drawn through the box between them; a link going up joined another link and lost its arrowhead or overprinted a cardinality; two links between the same boxes, and links in a cycle, lost one line. Each link is now drawn whole, with its own label
- Class and ER: a class or entity related to itself draws a small loop beside its box, with its label and cardinalities
- Class and ER: labels on neighbouring links no longer overwrite each other, and lines leaving one box are ordered by where they go, so they do not cross
- Class and ER: `direction LR` keeps labels and cardinalities whole, and `RL` and `BT` are honoured
- Class: `note for X` no longer covers the class beside X, and a free-standing note no longer sends lines through a box
- Class: `class Car["Fast car"]` and backtick names are read, generics show as `Box<T>` and `List<T>`, `<br/>` breaks a note's line, and a `namespace` gets a frame when its classes sit together
- Class with `--ascii`: lines have `+` corners, and inheritance is drawn `A`/`V`, apart from an association's `^`/`v`
- Claude Code hook: a batch whose hook starts late no longer leaves the reply with code and prose swapped (#69). The batch after it went on without its saved state, lost the opening line of a held Mermaid block and left the fences off by one. A batch now waits 4 seconds for that state, where it waited 1. If it still has none, that batch and those after it show their text as written, and the late batch shows what was held for it, so the worst case is a diagram shown as source
- Claude Code hook: after a Mermaid block longer than 8 KB, the next diagram in the same reply is drawn. The long block's closing fence was read as the start of a new block, which swallowed it
- Claude Code hook and `--markdown`: a Mermaid block inside a blockquote (`> ```mermaid`) is drawn, inside the quote
- `--show-ids` leaves every type but flowcharts as it is. It rewrote mindmap, kanban and block sources as if they were flowcharts
- `--width` narrows packet (16 or 8 bits to a row), pie, quadrant, xychart, mindmap and kanban drawings. They ignored it, so narrow Claude Code panes showed them as source
- Kanban: `@{ assigned: ..., ticket: ..., priority: ... }` at the end of a card is read. The ticket and assignee go on a second line and the priority shows on the card's left border. It was printed raw, and any `@` split the card's text
- xychart: `x-axis Quarter [Q1, Q2, Q3]` keeps its title and its categories, quoted categories keep their commas, and a value outside the y-axis is held at the axis limit. A value far outside it never finished drawing (#66)
- Quadrant: the y-axis label is drawn, `:::class` is dropped from a point's label, a quadrant title wraps inside its quadrant, and a point's label moves to a free spot before it covers a title or another label
- Packet: one-bit fields get a letter each (`U`, `A`, `P`) with a legend, where every one was a `.`; bit numbers show where they fit; `title` is drawn; a short last row ends at its last field
- Mindmap: Markdown strings lose their marks and may span lines
- Journey, mindmap, kanban, pie, quadrant and packet: `accTitle`, `accDescr` and `click` lines are no longer drawn as content, and `<br/>` in their labels is a break or a space
- CLI: `termaid -` reads stdin; `--markdown` with `--json` or `--tui`, and an unknown `--demo` type, exit 2 like other argument errors; the `--strict-width` message for Markdown names the line that is too wide
- Flowchart: a node outside a subgraph is no longer drawn inside the subgraph's box when its links leave the subgraph and come back
- Flowchart: a chain inside a subgraph that an edge points into is no longer laid sideways, and a node after a subgraph sits below it
- Flowchart: edges out of one node that look different leave from their own points. A dotted edge sharing a line with a solid one was drawn solid, and a two-way edge put its arrowhead on a line shared with one-way edges
- Flowchart: a long label on an edge no longer cuts the return edge beside it. It sits across its own line, and the return edge moves aside when the label is wider still
- Flowchart: a return edge inside a sideways subgraph keeps its line and arrowhead
- Flowchart: at narrow widths an edge turning into its target keeps both its corner and its arrowhead
- Flowchart: `direction RL` and `direction BT` in a subgraph are honoured, and `~~~` invisible links leave no stubs on the boxes
- Packet: a field that ends past bit 4095 is not drawn. One field of a hundred million bits never finished
- Class: a line with a very long run of blanks is read at once. 20,000 blanks took 17 seconds
- xychart: a value that is not a number keeps its place as 0, so the values after it stay under their own labels
- Bidi embeddings, overrides and isolates (`U+202A`-`U+202E`, `U+2066`-`U+2069`, `U+061C`), the line and paragraph separators and a byte order mark in mid-text are removed from labels, also when written as entity codes. An override made the terminal reverse the rest of the line, border included. The joiners and the left-to-right and right-to-left marks are text and are kept (#68, thanks @lyn1dev)
- Mindmap: a node written with an id and a shape, such as `root((Project))` or `id[Text]`, shows only its text. The id and brackets were drawn, and `((Text))` kept one pair of brackets. `::icon(...)` and `:::class` lines are no longer drawn as nodes

## 0.14.1 (2026-11-25)

### Behavior changes
- Flowchart: the extra passes that add space between crowded layers now run only on graphs of up to 24 edges. Larger flowcharts draw several times faster and can come out a little narrower or shorter, with a few more lines sharing a gap
- Flowchart: unlabelled edges of one style into the same box share one line and one arrowhead, the way edges out of one box already do. A box with 60 incoming edges draws in 0.05 s where it took 1.3 s, on 13 rows where it took 195. Labelled edges keep their own line
- Flowchart: a subgraph title wider than its nodes is clipped with `…` where the whole title would push the box onto the node or subgraph beside it. With nothing beside it the box still grows to show the whole title

### Fixes
- Flowchart: large diagrams draw faster. An 80-node flowchart went from 1.3 s to about 0.25 s
- Flowchart: an edge whose path search ran out of steps is no longer drawn straight through other boxes. One more plain search finds a path around them
- Fitting a diagram to a width picks the label width from the layout's measure and draws once or twice, not five or six times. Fitting a 67-line flowchart to 200 columns went from 5.8 s to 0.3 s
- Flowchart: two subgraphs with links in both directions are drawn as two boxes. They were merged into one box and one title was lost
- Flowchart: a subgraph box stretched by a long title no longer covers the node or subgraph next to it
- Claude Code hook: each call starts faster, about 40 ms where it took 65 ms on a reply with no diagram. The version lookup, the parsers and `dataclasses` are no longer loaded before they are needed
- Claude Code plugin: the hook tries `python` when `python3` is missing or fails, which is how Python is usually installed on Windows. Windows itself is untested and needs Git Bash
- `--theme` output sent to a pipe or a file is no longer wrapped at 80 columns, which broke every wider drawing
- Class, ER, journey and kanban diagrams keep one column of padding inside their boxes. At `padding_x=0`, which fitting to a width tries last, text was written over the box borders or cut short. Three fitted drawings come out 2 to 9 columns wider and correct
- Negative `--padding-x`, `--padding-y` and `--gap` are rejected by the CLI, and `render()` treats them as 0. A negative gap could raise `IndexError`
- `termaid file.mmd | head -1` exits quietly, without a broken pipe error
- Textual widget and `--tui`: square brackets in a label, such as `[/]` or `[red]`, are shown as written. Textual read them as markup and dropped them
- `--demo` applies the drawing flags (`--ascii`, `--width`, `--gap`, the padding flags, `--sharp-edges`, `--arrow-style`)
- Flowchart: a quoted or Markdown label written over several source lines draws on those lines, and bold and italic in Markdown labels reach the styled output

## 0.14.0 (2026-11-25)

### Behavior changes
- Flowchart: the text of a `-- text -->` link can no longer contain the pair that opens it (`--`, `==` or `-.`), as in Mermaid. `A -- run with --force --> B` kept the whole text as its label and is now misread; write it as `A -->|run with --force| B`
- A symbol that is not wide in Unicode's East Asian Width table, such as `♥`, `❤`, `☁` or a bare `🖥`, now counts as 1 column instead of 2, which is how terminals draw it. Boxes around such labels come out one column narrower, including the icons of architecture diagrams
- Flowchart: a cylinder's label no longer shares a row with the lid's rim. With `padding_y=0`, and with `padding_y=1` for a label of two or more lines, the label was written over the rim (`│╰─Store─╯│`). The rim now always has its own row, so the most compact cylinder is four rows tall instead of three, and a label is centred in the body below the rim (#47)

### Fixes
- Claude Code hook: the text after a diagram that takes more than a second to draw is no longer lost or left inside an unclosed code block. The hook saves what the next batch needs before it draws, not after, and a batch that runs late no longer undoes the batches after it
- Claude Code hook: the 3 second drawing limit covers every diagram in a batch together, so a batch with several slow diagrams is no longer stopped by Claude Code's own 10 second limit; the diagrams left over are shown as source
- Claude Code hook: the first batch of a message starts from nothing, even when a state file is left from an earlier run of the same message
- `render_rich()` and `--theme` no longer fail with `'NoneType' object has no attribute 'to_styled_pairs'` on a source whose type termaid does not draw. Like `render()`, they give an empty drawing, and the command line says why. It broke in 0.13.0
- A flowchart with no header whose first id starts like a diagram keyword (`graphql --> api`, `pieces --> board`, `timelineStart --> done`) is drawn again; `blocker --> fix` was drawn as a block diagram. The keyword has to be the whole first word. It broke in 0.13.0
- Claude Code hook: a diagram is drawn even when Claude Code starts the hook for a batch before the hook for the batch before it has saved its state. The hook now waits for that batch, by its `index`, for up to 1 second. Before, the diagram was sometimes shown as Mermaid source
- Labels with combining marks (Thai, Khmer, Hebrew with niqqud, Arabic with harakat, decomposed Vietnamese) no longer push box borders out of line, in every diagram type. A mark is drawn in the cell of the letter it sits on and counts as zero columns. `❤️` with its emoji selector counts as 2 columns instead of 4, and colours in `render_rich` no longer drift after a CJK label (#42, #43, thanks @nontravis)
- Packet: a field wider than one row, such as `0-63: "Payload"`, keeps its continuation rows. Only the first 32 bits were drawn (#66, #67, thanks @anubhavlal07)
- Gantt: `dateFormat` with month names (`MMM D YYYY`, `MMMM D YYYY`) no longer fails; `axisFormat` padding flags such as `%-d` work on Windows; a duration or date that runs past year 9999 no longer raises (#63, thanks @developingchet)
- Flowchart: an id with a dash, such as `go-on`, is one node. The `o-o` inside it was read as a circle link between `g` and `n`. Circle and cross links need two dashes, as in Mermaid (#61, thanks @developingchet)
- Flowchart: an arrow, `;`, `%%` or `:::` inside an unquoted node label, as in `A[Load --> Parse]`, is label text instead of breaking the statement (#61, thanks @developingchet)
- Flowchart: an entity code in an edge label, such as `A -->|#quot;hi#quot;| B`, is no longer cut at its `;` (#61, thanks @developingchet)
- Flowchart: a pipe label is recognised after a space (`A --> |text| B`) and on circle and cross links (`A --o|text| B`, `A o--o|text| B`) (#61, thanks @developingchet)
- Flowchart: text is recognised on every kind of link, not only `-- text -->`: open links (`A -- yes --- B`), two-way links (`A <-- yes --> B`), circle and cross ends, and the thick and dotted forms (#61, thanks @developingchet)
- Flowchart: `@{ shape: trap-t }` and `trap-b` were swapped. Shape names from Mermaid's table that map to shapes termaid draws now work (`decision`, `database`, `process`, `pill`, `subproc`, `in-out`, `manual`, `odd` and the long names such as `lean-right`) (#60, thanks @developingchet)
- Flowchart: `@{ ... }` works on an id with a dash or a dot and when its keys are on separate lines. A forgotten `}` no longer swallows the rest of the diagram (#60, thanks @developingchet)
- Flowchart: an edge id (`A e1@--> B`, `e1@{ animate: true }`) is no longer drawn as part of a node or as a node of its own (#60, thanks @developingchet)
- Flowchart: `class A,B name` styles every node in the list and `classDef a,b ...` defines every name (#60, thanks @developingchet)
- Flowchart: `accTitle:` and `accDescr:` lines and `accDescr { ... }` blocks are skipped instead of drawn as nodes, and an open dotted link takes any number of dots (`A -..- B`) (#60, thanks @developingchet)

## 0.13.0 (2026-11-18)

### Behavior changes
- A source whose first line names no diagram termaid draws is no longer drawn as a flowchart. A Mermaid type with no renderer here (`sankey-beta`, `C4Context`, `radar-beta`, `zenuml`, `requirementDiagram`) and a mistyped keyword (`grpah LR`) used to come out as boxes of raw syntax, or as a top-down flowchart; `render()` now returns an empty string for them, the command line exits 1 and says why (`termaid does not draw sankey diagrams.`, `Unknown diagram type 'grpah'. Start the diagram with its type, such as flowchart TD, sequenceDiagram or classDiagram.`), and the Claude Code hook shows the Mermaid source. `termaid.type_problem(source)` returns that message, or `None`
- A flowchart with no `graph` or `flowchart` line, whose first line is already an edge (`A --> B`), keeps that line. It was read as the header and dropped

### Changes
- Claude Code plugin: the skill's description now tells Claude to write a diagram in a reply as a `mermaid` block, which the hook draws, instead of drawing boxes by hand
- Flowchart and state diagrams: fitting to a width is much faster, and so is routing in general. A 16-node flowchart with five loop-back edges fits to 100 columns in about 0.2 seconds instead of 4, and draws unfitted in 50 ms instead of 315. A spacing or label width whose layout is already too wide is skipped without drawing it, and a path search whose target is walled in stops at once instead of walking the whole grid. The drawings are unchanged. In Claude Code such a diagram was shown as its Mermaid source once the hook's 3 second limit applied
- `fit_to_width()` takes an optional `measure=` callable that returns a lower bound on a candidate's width without drawing it

### Fixes
- Flowchart: a dense diagram no longer hangs. When no route was found for an edge, the fallback was a diagonal line that the router never finished walking; six nodes linked to six others (`A0 & ... & A5 --> B0 & ... & B5`) was enough (#53, thanks @developingchet)
- Flowchart: an unmatched `*` in a Markdown label, as in ``A["`2*3`"]``, no longer hangs the parser. The `*` is kept as text (#53, thanks @developingchet)
- Flowchart: a very long link (thousands of `-` or `=`) parses in milliseconds instead of taking cubic time (#53, thanks @developingchet)
- Packet: a field far from bit 0, such as `3200000: "x"`, no longer draws hundreds of thousands of empty rows. A field that does not start where the last one ended is dropped with a warning, as Mermaid rejects it (#53, thanks @developingchet)
- Flowchart and state diagrams: an edge label is no longer written inside a node's box, over a subgraph's title or through a subgraph's border. `A -->|yes| B` with `A -->|no| B` drew `yes` inside B, and a label next to a subgraph title gave `Servicesk`. A label with no clean spot now looks a few rows up and down before it crosses an edge line
- Flowchart and state diagrams: two edges that come back into the same side of a node no longer cross each other, and the outer one no longer turns with a stray `┤`. The edge that comes from farther away takes the outer row
- Flowchart and state diagrams: an edge line no longer runs along a subgraph's title row, where it showed through the title's spaces (`│ Long─subgraph─title │`), or along its bottom border. The line takes the next free row of the same gap
- Flowchart and state diagrams: the layout leaves room for three kinds of edge label that had none, so they no longer cut a line or touch a border: a label on an edge that loops back beside another one, a label inside a subgraph only as wide as its nodes, and a label between nodes laid out left to right inside a top-down diagram (a composite state, or a subgraph with `direction LR`). Such a diagram can come out a few columns wider
- Flowchart and state diagrams: a label on a looping-back edge that has no room beside its line is drawn above or below the edge's last run, on blank cells, before it is allowed to cross another line
- Windows: non-ASCII text is no longer garbled. The Claude Code hook read its input with the system code page, so every reply with an accent or an arrow came back as `cafÃ© â†’ ok`; the command line failed with a `'charmap'` error whenever its output was piped or redirected. Both now read and write UTF-8 whatever the locale (#55, thanks @developingchet)
- Claude Code hook: a Mermaid block quoted inside another code block, such as an example in a ```` ````markdown ```` block, is left as written. A batch with no message id shows its lines instead of dropping them, a malformed event or saved state no longer breaks the following batches, and state files left by interrupted messages are removed after a day (#56, thanks @developingchet)
- Sequence: an activation bar starts and ends with its own messages instead of one message late. A long self-message label no longer covers the next lifeline. `destroy X` ends the lifeline after the message that destroys X, and `autonumber 10 5` numbers from 10 in steps of 5 (#57, thanks @developingchet)
- State: `state "Name" as id {` opens a composite state with that title; its states were drawn outside any frame. A `:::class` suffix on a transition is no longer drawn as part of the label or the state name (#58, thanks @developingchet)
- Class and ER: a `%%` comment line inside a class or entity body is skipped instead of drawn as a member or attribute (#59, thanks @developingchet)
- Flowchart and state diagrams: an edge that loops back into a node no longer lands on the row where another edge leaves that node (`├◄───┤`), which made two edges read as one line. The arriving edge takes the row beside it
- Flowchart and state diagrams: right-to-left and bottom-to-top diagrams (`graph RL`, `graph BT`, `direction RL`) no longer mirror their text. Labels came out reversed (`dlroW olleH`), multi-line labels bottom-up with letters swapped (`Vi^id`), subgraph titles on the bottom row, slanted shapes leaning the wrong way and four blank rows or columns in front. The layout is mirrored before drawing instead of flipping the finished drawing
- Claude Code hook: a diagram that takes more than 3 seconds to draw is shown as its Mermaid source. Before, Claude Code stopped the hook at 10 seconds and the rest of the reply was shown inside an unclosed code block (#54, thanks @developingchet)

## 0.12.1 (2026-11-18)

### Changes
- The Claude Code plugin now carries its own copy of termaid, so it no longer needs the `termaid` command, only Python 3.9 or later as `python3`. The plugin is installed from the `claude-plugin` branch, which each release rebuilds

### Fixes
- Flowchart: a `>` inside an unquoted square-bracket label, such as `A[x > 0]`, `A[a -> b]` or the `<br/>` in `A[one<br/>two]`, no longer turns the node into an asymmetric (`>text]`) node with a broken id. The label stays on its rectangle and edges reach the right node (#44, thanks @visionik)
- `<br>`, `<br/>` and `<br />` now break lines in every kind of label, not only node labels and notes: flowchart edge labels, sequence messages and participant aliases, state transitions and `state "name" as id`. In a subgraph title or an ER relationship label, which have one row, the tag becomes a space. A multi-line edge label that finds no clean spot is drawn across an edge line instead of being dropped (#46, thanks @visionik)
- Flowchart: quoted text between dashes, as in `A -- "yes" --> B`, is the edge label again; it drew as a pair of empty quotes. `subgraph S["Title"]` with no space before the bracket takes `Title` as its title (#46, thanks @visionik)
- Flowchart: a cycle inside a subgraph (`A --> B --> C`, `C -.-> A`) no longer stretches the subgraph with dozens of empty rows and draws its nodes in reverse order. A cycle with no root outside subgraphs no longer puts every node on the first rank (#48, thanks @fivepeople-art)

## 0.12.0 (2026-11-06)

### New
- Arrowhead styles: `arrow_style=` in `render()`, `render_rich()`, `render_styled()` and `MermaidWidget`, `--arrow-style` on the command line, and `--arrow-styles` to list them. `pointer` is the default and draws as before (`► ◄ ▼ ▲`); `triangle` uses solid triangles in all four directions (`▶ ◀ ▼ ▲`), matching the up and down arrows; `outline` uses open triangles (`▷ ◁ ▽ △`). Class-diagram dependency arrows never take the shape of the inheritance markers, so with `outline` they stay solid. ASCII output is unchanged (#36, #37, thanks @visionik)
- Streaming: `partial=True` on `render()`, `render_rich()`, `render_styled()` and `parse()` draws the start of a diagram that is still arriving, such as a streamed reply. Unless the source ends with a newline, its last line may be unfinished: open brackets and quotes are closed, so a label shows the text so far (`C[Send sess`), and an edge or message whose target hasn't arrived is left out until it has (`B -->|ye`), instead of being drawn as nodes made of raw syntax. Default output is unchanged. An unfinished line longer than 1,000 characters waits for its newline (#38, thanks @visionik)

### Fixes
- Flowchart: a longer link such as `A ---> B` or `A ===> B`, which spans an extra rank, no longer fails with "division by zero". It broke in 0.9.1
- Flowchart: edge routing is faster. A chain of 100 nodes draws in about 15 ms instead of 22, and a cycle of two-way links in 6 ms instead of 10. The drawings are unchanged (#39, #40, thanks @dexhunter)
- Claude Code hook: a diagram too wide for the pane now wraps its labels to fit, as `--width` does, so a sequence diagram with long messages no longer comes out wider than the terminal and wraps into a mess. When Claude Code tells the hook the pane width (`COLUMNS`) or `--width` is given, a diagram that still does not fit is shown as its Mermaid source

## 0.11.0 (2026-11-06)

### New
- Colored output: `classDef` and `style` now color a node's label with `color:`, as in Mermaid (`stroke:` colors the border). Labels without `color:` keep the theme's label style. In `--format styled-json` such a label carries the new key `class:<name>:text` or `nodestyle:<id>:text` instead of `label`
- Flowchart: `<br>`, `<br/>` and `<br />` break a node label into lines, as in Mermaid

### Behavior changes
- Flowchart LR/RL: nodes stacked in the same column keep the height of their own label instead of all growing to the tallest one, as in Mermaid. Diagrams with a mix of short and long labels get much shorter

### Fixes
- Class and ER diagrams: a relationship label or cardinality right of the rightmost box is drawn in full. Since 0.9.0, a label hanging beside a vertical line could be cut at the right edge (`ordered i` for `ordered in`)
- Flowchart and state diagrams: an edge label first looks for a spot that covers no other edge's line, and may share a row with another label at least three columns away. Before, it fell back to writing over whatever was there, which cut lines (`fail┼`), hid arrowheads and put labels inside node boxes (`│data       │`)
- Flowchart: a `;` inside a `%%` comment line no longer splits the comment, so the text after it isn't parsed as nodes and edges
- Flowchart: unlabeled edges leaving one node branch off one shared line instead of staggered lanes that crossed each other, so fan-outs are shorter (a node with five children is as tall as one with a single child). A three-way split draws as `┴┬`, since `┼` reads as two lines crossing. An edge into a node that other edges also enter keeps its own route, so a fan-out never joins a fan-in into one line. Labeled edges keep a lane each so every label stays on its own segment
- Flowchart: with `gap` below 4, an edge that turned just before its target drew its sideways run on the same line as the arrowheads (`▼────▼`). The gap in front of such a target is now at least three cells deep
- Sequence: a message label keeps its spaces where it crosses another participant's lifeline, so the lifeline no longer shows through a gap between two words (`no opening┆hours`)
- gitGraph: a merge commit without `id:` has no label, as in Mermaid. Before, it showed a number such as `0` that matched no commit
- gitGraph: a written id such as `id: "1"` no longer collides with the numbers given to commits without an id, which made one of the two commits disappear. A commit without an id, or a cherry-picked commit, can no longer be referenced by the label it shows (`cherry-pick id: "0"`, `cherry-pick id: "B-cherry"`, `reset 0`), as in Mermaid, where such ids are random. In the Python model (`parse_git_graph`), such commits now have a quoted id such as `"0"`, and `Commit.label` holds the text drawn
- gitGraph TB and BT: a label, tag or branch name wider than the space left of the first branch is no longer cut off (`elease` for `release`)
- Block diagrams: groups nested many levels deep render in milliseconds. Each level sized its children twice, so every level doubled the work and 20 levels took 1.5 seconds
- Block diagrams: a grid is capped at 64 columns, already wider than any terminal, and so is a block's `:N` span and `space:N`. A grid with no `columns` line whose spans add up past 64 wraps into rows. A diagram that would still need more than a million characters, such as dozens of nested 64-column groups, is refused with an error. `columns 1000000` took 9 seconds and over 3 GB of memory to draw a single block (#15)
- Control characters in diagram text, such as ESC or a raw carriage return, no longer reach a drawn diagram (tabs are kept). The source is filtered before parsing (#19, thanks @TheeCoderAhmed). A flowchart entity code such as `#13;` that decodes to a control character becomes a space if it is whitespace and is dropped otherwise. A control character written as a JSON escape in a gitGraph `%%{init}%%` branch name is dropped too (#16)
- A `%%{init: ...}%%` directive or a `%%` comment line before the diagram keyword no longer turns a sequence, class or other diagram into one flowchart box. Type detection skips them, including a directive that spans several lines, and gitGraph still reads `mainBranchName` from its directive. A byte order mark at the start of a file is ignored too
- `--show-ids` works when a directive, a `%%` comment or frontmatter comes before `graph`. Before, it drew the first line as a node or dropped the ids
- gitGraph: a `%%{init}%%` whose `gitGraph` value is not an object, or whose JSON nests thousands of levels deep, is ignored instead of crashing the render
- Claude Code hook: on Linux and macOS, the state kept between streaming batches lives in a folder only you can open (`termaid-claude-hook-<uid>` in the temp folder, mode 700, files 600). If that folder exists but another user could open it, or it is a symlink, the hook leaves the reply as Claude wrote it instead of using the folder (#17)
- Claude Code hook: a Mermaid block that never closes no longer hides the rest of the reply. Once the held text passes 8,192 characters (line breaks count), a few hundred typical lines, it is shown as written and the state saved between batches stops growing. A diagram larger than that now shows as its source in Claude Code instead of being drawn; `termaid` itself still draws it (#18)
- Pie: `pie title Pets adopted by volunteers`, the form in Mermaid's docs, keeps its title. Before, only a title on its own line was read
- Pie: the row under the stacked bar names every slice or none of them. When a name does not fit, the row shows only percentages, and the bars below name each slice. Before, one slice could get its name and the others only `33%`
- Pie: CJK and emoji slice names are no longer cut short in front of their bars, and a title wider than the chart is no longer cut off
- Pie: every slice gets at least one cell in the stacked bar, which grows past 40 cells when there are more slices than that. Before, a small last slice could get none (97/1/2), and many small slices ran the bar past its width or off the chart. A value too large for a float is skipped instead of crashing
- Treemap: a small box is at least as wide as its label, so the README example draws `Auth` instead of `Au…`. Since 0.2.0 a box could shrink to 4 cells whatever its label
- Claude Code plugin: asking Claude for a diagram shows it once. The `/termaid:mermaid` skill told Claude to run termaid on diagrams it wrote itself, which the hook already draws, so a second and often wider copy followed. The skill is now for diagrams that already exist (files, READMEs, PR descriptions) and passes `--width`, since the Bash tool can't see the terminal's width

## 0.10.0 (2026-10-25)

### New
- Claude Code integration: `termaid --claude-hook` runs as a `MessageDisplay` hook and draws the mermaid blocks in Claude's replies in place while they stream, holding a fence that spans batches until it closes. The repo doubles as a plugin marketplace (`/plugin install termaid --marketplace fasouto/termaid`) that installs the hook and a `/termaid:mermaid` skill
- Wrap-mode fitting: when `--width` cannot fit a diagram by tightening spacing alone, labels now wrap at word boundaries (sequence participants, messages, notes and frame titles; flowchart node and edge labels) and termaid keeps the widest wrap that fits. A diagram that already fits renders exactly as before
- `--strict-width`: exit with status 2 instead of a warning when the output is still wider than `--width`
- `--max-height ROWS`: exit with status 2 when the output has more lines than `ROWS`
- `--format styled-json` prints the diagram as one JSON document of text chunks tagged with style keys (`node`, `edge`, `class:<name>`, ...), for editors and tools that color the output themselves. `termaid.render_styled()` returns the same document
- `--diagnostics-format json` prints each error and warning on stderr as a versioned JSON line with a stable `code`, argument errors included
- Python API: `render()` and `render_rich()` take `max_label_width` to wrap labels in flowcharts and sequence diagrams
- Gantt charts at any time scale: dates keep their time of day, `dateFormat` accepts the dayjs tokens `HH:mm:ss`, `SSS`, `x` (Unix milliseconds) and `X` (Unix seconds, both read as UTC), durations take Mermaid's units `ms`, `s`, `m`, `h`, `d`, `w`, `M`, `y` with decimals (`1.5h`), `axisFormat` labels the axis with d3 directives including `%L`, and `tickInterval` places ticks every N units
- The styled output, the JSON diagnostics, the wrap-mode fitting and the two strict flags come from @BeckWlim's proposal and fork in #11, ported to the current layout code

### Behavior changes
- `--width` must be positive. `--width 0` now exits with status 2 instead of being accepted
- `render_rich()` honors `padding_x`, `padding_y`, `gap` and `rounded_edges` for architecture, journey, mindmap and packet diagrams the way `render()` does, so colored and plain output have the same layout
- `termaid --demo` with an unknown type now prefixes its message with `Error:` like every other error
- Input that draws nothing (a comment-only file, text that is not a diagram) now exits with status 1 and the `render_empty` diagnostic instead of printing nothing with status 0
- Gantt durations follow Mermaid's case-sensitive units: `3m` is now 3 minutes (it was 90 days) and `3M` is 3 calendar months. `30D` is no longer a duration. The long spellings `days`, `weeks` and `months` still work
- The blank between two words of a label now carries the label's style, so solid themes (`dracula`, `nord`, ...) no longer leave a differently colored gap inside a label, and styled JSON emits one chunk per label

### Fixes
- Flowchart subgraphs: a node mentioned inside two subgraphs now belongs only to the first one that closes, as in Mermaid. The two boxes no longer overlap or share a border row, and every subgraph border gets its own row with its padding and label space
- Flowchart subgraphs: an edge from a node in one subgraph to a node in the subgraph below now leaves through the bottom border and enters through the top border, going around sibling nodes inside the box instead of running down outside it. A box widens over the gap column beside its nodes only when one of its own edges runs there
- Flowcharts: two edges with neither a source nor a target in common no longer run along the same line or meet at a T junction, so a line no longer appears to lead to a node it does not reach. Such edges may still cross. Where an edge would otherwise have to share a line between two layers, that gap grows by one row (one column in LR diagrams), so it keeps its usual sides instead of leaving or arriving sideways
- Cylinder nodes (`[(DB)]`, sequence `database` participants): the second row is now the front rim of the lid, drawn inside the sides (`│╰──╯│`, `|\__/|` in ASCII), so the top no longer reads as a flat box stacked on another box
- Gantt: a task written as `after x, 2024-04-05` ends on that date instead of starting on it, so the tasks chained after it get their bars
- Flowchart: `%%` inside a quoted label is label text, not the start of a comment, so `A["50%% off"] --> B` keeps its edge
- Flowchart: `:::` inside a quoted label no longer assigns a class, so `A["a:::b"]` keeps its whole label
- Flowchart: entity codes in node labels, edge labels and subgraph titles are decoded, as in Mermaid (`#quot;`, `#amp;`, `#lt;` and other HTML names, decimal codes such as `#9829;`)

## 0.9.1 (2026-10-18)

### New
- `--markdown`: read a Markdown document (a README, a PR description, an LLM's reply) and draw each ```` ```mermaid ```` block in place, passing the rest of the text through. Diagrams inside list items keep their indentation, mermaid examples quoted inside a longer code fence are left alone, and a block that cannot be drawn is kept as source with a warning on stderr

### Fixes
- Flowchart layout: nodes now line up with their own parents and parents are centred over their children, so a node is no longer drawn next to an unrelated node in the same rank (#14). Fan-outs are symmetric and trees spread like trees; diagrams with subgraphs keep the previous packed layout.

## 0.9.0 (2026-09-15)

### New
- XY charts: the y-axis title is drawn (above the ticks in vertical charts, under the value axis in horizontal ones), and horizontal charts now render line series instead of falling back to vertical

### Behavior changes
- Sequence: block frames (alt, loop, par, ...) span only the participants they involve, matching Mermaid, instead of every lifeline
- Class and ER diagrams: several relationships leaving or entering the same box are spread further apart, and lines that jog sideways between layers each get their own row, so the gap between layers grows with the number of crossings

### Fixes
- Sequence scope frames now enclose their messages, notes, branches, and nested frames. Deep nesting no longer crosses message arrows, and long scope titles remain inside their borders.
- Sequence: else/and section labels keep their spaces instead of being drawn with dashes
- Flowchart: open links with a label (`A ---|text| B`) no longer get an arrowhead
- Flowchart: `A -- text --> B` is a normal-length link again; the leading dashes were being counted as extra length, which stretched the layout
- Flowchart: sibling subgraphs kept the same order between runs only by luck (hash order); layout is now deterministic
- State diagrams: transitions to or from a composite state attach to its border instead of drawing a duplicate plain state next to it
- Class and ER diagrams: relationship labels and cardinalities are drawn after all lines, so a later line no longer erases them; side-by-side boxes are joined with a straight line instead of a kinked one; two relationships between the same pair of classes get separate rows instead of overwriting each other; cardinalities no longer land on a box border

## 0.8.0 (2026-07-29)

### New
- Flowchart: edges can link subgraphs directly (`A --> B` where A and B are subgraphs), matching Mermaid semantics. All mixed forms work too: subgraph to node, node to subgraph, and links across subgraphs. Edges attach to the subgraph border with a proper tee and arrowhead instead of grabbing an inner node (#6)

### Fixes
- Flowchart layout: edges with subgraph endpoints now constrain layer assignment, so chains like `A --> C --> B` stack vertically instead of piling into overlapping rows
- Flowchart layout: the space between subgraph boxes is sized by counting the actual borders in each gap; sibling boxes no longer touch when a standalone node shares a row, and the workaround of passing a large `--gap` is no longer needed
- Flowchart routing: edges no longer cut through unrelated subgraph boxes when a route around them exists

## 0.7.1 (2026-06-11)

### Fixes
- Gantt: the widest task label is no longer truncated (the margin was sized 2 columns short of its own content)
- Kanban: the widest card is no longer truncated (same off-by-two in column sizing); `id[Title]` cards with trailing `@metadata` now unwrap correctly
- CJK/emoji labels no longer overflow boxes or destroy borders in class, ER, gantt, kanban, packet, and treemap renderers; new shared `truncate_to_width()` helper never splits a wide character
- Sequence: self-messages reserve the rows they draw, so the next message's label no longer overwrites the loop's return arrow; CJK message labels are no longer clipped
- Block diagrams: blocks nested two or more groups deep are rendered instead of silently dropped

## 0.7.0 (2026-06-11)

### Behavior changes
- `render()` and `render_rich()` now raise exceptions on failure instead of returning an error string; the CLI reports errors on stderr and exits with code 1 (previously it exited 0 with the error in stdout or the `-o` file)
- `render_rich()` accepts a `gap` parameter

### Fixes
- `--theme` no longer silently ignores `-o` (ANSI output is written to the file), `--show-ids`, `--gap`, and `--width`/auto-fit
- Missing `rich` with `--theme` now prints the install hint instead of a raw ImportError
- Flowchart: semicolons inside quoted labels (`A["a;b"]`) no longer split the statement
- Sequence: inline `-` activation marker deactivates the sender, not the receiver, matching Mermaid semantics
- Gantt: the `dateFormat` directive is honored (e.g. `DD-MM-YYYY`); non-ISO dates no longer silently drop task bars
- Kanban: `id[Title]` syntax is supported for columns and cards
- Quadrant/XY chart: malformed numbers like `0.1.2` no longer crash the parser
- State diagram: notes and redeclarations no longer reset `<<choice>>`/`<<fork>>`/`<<join>>` shapes
- Canvas: wide (CJK) characters at out-of-bounds positions no longer crash or corrupt rows
- Layout: orthogonal subgraphs containing a cycle no longer drop or duplicate nodes
- File I/O uses explicit UTF-8 encoding
- `--version` fallback no longer reports a stale version

## 0.6.1 (2026-03-30)

### Fixes
- Fix emoji display width: characters like 🗄 and 🖥 now correctly treated as 2 columns wide, fixing box alignment in architecture diagrams and any label containing emoji

## 0.6.0 (2026-03-30)

### New diagram types
- **Gantt chart** (`gantt`): horizontal bar chart with sections, task tags (done/active/crit/milestone), `after` dependencies, duration syntax, auto-chaining, vertical markers, today marker
- **Architecture diagram** (`architecture-beta`): service/group/junction layout with L/R/T/B direction hints for 2D grid positioning, icon prefixes, invisible junction elimination
- 18 diagram types now supported

## 0.5.0 (2026-03-29)

### New diagram types
- **XY Chart** (`xychart-beta` / `xychart`): bar charts, line charts, bar+line combos, horizontal orientation, rounded/sharp line corners, JSON ingest
- **User Journey** (`journey`): horizontal task timeline with sections, satisfaction emoji scores, multi-actor symbols (●◆■▲), rounded/sharp/ASCII corners
- **Packet diagram** (`packet` / `packet-beta`): bit-aligned network packet layouts with separated boxes per row, boundary numbers, auto-increment (`+N`) syntax, truncated label legend with bit ranges
- 16 diagram types now supported

### Improvements
- CJK/wide character display width fix (merged from community PR)
- Applied `display_width()` to all new renderers
- XY chart: even y-axis proportions, rounded line corners
- Packet: smart number placement (skip crowded single-bit fields)

## 0.4.0 (2026-03-26)

### New diagram types
- **Timeline** (`timeline` syntax): vertical event list with sections and details
- **Kanban** (`kanban` syntax): column-based task boards with cards
- **Quadrant chart** (`quadrantChart` syntax): 2x2 grid with plotted data points
- 13 diagram types now supported

### New themes
- **Solid-background themes**: `gruvbox`, `monokai`, `dracula`, `nord`, `solarized` with filled region backgrounds
- Per-section coloring: kanban columns, quadrant regions, and timeline sections get distinct colors
- Depth shading: kanban cards use a lighter shade of the column color
- `--themes` flag to list all available themes

### New features
- **JSON ingest** (`--json TYPE`): pipe structured data and render as treemap, pie, mindmap, or flowchart
- **`--demo [TYPE]`**: render sample diagrams for any diagram type
- **`padding_x` and `gap`** now supported by sequence, class, ER, block, and kanban renderers
- Parser fix: edge labels with quoted text (`-->|"Yes"|`) no longer rendered as spaces

## 0.3.0 (2026-03-25)

### Rendering engine overhaul

- **Directional canvas**: junction characters derived from direction bitfields instead of a lookup table, producing correct junctions in all cases
- **Gap expansion**: crossing edges between layers automatically get extra routing space so they no longer overlap
- **Endpoint spreading**: overlapping arrows on the same node border are spread apart so all edges are visible
- **Subgraph separation**: nodes stay inside their declared subgraph even with cross-boundary edges
- **Routing bias**: edges prefer the natural flow direction, avoiding tight corners next to node borders
- **Label separation**: edge labels from different edges no longer merge onto the same output line
- **Parser fix**: arrow syntax inside quoted labels (`A["has --> arrow"]`) no longer confuses the parser

### New diagram type

- **Mindmaps** (`mindmap` syntax): indentation-based tree layout with automatic overflow to the left for crowded roots, rounded/sharp/ASCII branch characters

### CLI improvements

- `--width N`: set max output width, re-renders with smaller gap/padding if exceeded
- `-o FILE` / `--output FILE`: write output to file instead of stdout
- `--show-ids`: show node IDs alongside labels for debugging
- `--no-auto-fit`: disable automatic terminal width compaction
- `NO_COLOR` environment variable respected
- `--version` reads from package metadata instead of hardcoded string
- Auto-fit: diagrams that exceed terminal width are automatically re-rendered with compact settings

### Code quality

- Layout engine split from 1 file (1095 lines) into 5 focused modules
- 1066 tests, 0 failures, 0 xfails (up from 1004 tests, 5 xfails)
- Gallery script and docs/gallery.md with all 78 fixture diagrams

## 0.2.1 (2026-03-25)

- Add `--gap` CLI flag and `gap` parameter for compact diagram spacing
- Document wide LR diagram workarounds in README

## 0.2.0 (2026-03-20)

- Add pie chart support (`pie` syntax, rendered as horizontal bar charts)
- Add treemap support (`treemap-beta` syntax with nested sections and proportional sizing)
- 9 diagram types now supported

## 0.1.3 (2026-03-04)

- Add `--tui` flag to CLI for interactive TUI viewer
- Update demo GIF with pipe and TUI examples

## 0.1.1 (2026-03-04)

- Rename package from `termmaid` to `termaid`

## 0.1.0 (2026-03-04)

Initial release.

### Features

- **7 diagram types:** flowcharts, sequence, class, ER, state, block, and git graphs
- **Flowcharts** (`graph`/`flowchart`) with all 5 directions (`LR`, `RL`, `TD`/`TB`, `BT`)
- **Sequence diagrams** with participants, actors, solid/dashed messages
- **Class diagrams** with attributes, methods, visibility, and 6 relationship types
- **ER diagrams** with cardinality, attributes, keys, and relationship labels
- **State diagrams** (`stateDiagram-v2`) with transitions, composite states, stereotypes
- **Block diagrams** (`block-beta`) with column layout and spanning
- **Git graphs** (`gitGraph`) with branches, merges, cherry-picks, tags, and 3 orientations
- 14 flowchart node shapes: rectangle, rounded, stadium, subroutine, diamond, hexagon, circle, double circle, asymmetric, cylinder, parallelogram, parallelogram alt, trapezoid, trapezoid alt
- 3 edge styles: solid, dotted, thick
- Bidirectional edges (`<-->`, `<-.->`, `<==>`)
- Edge labels (`-->|label|`)
- Subgraphs with nesting and cross-boundary edges
- `classDef`, `style`, and `linkStyle` directives
- `@{shape}` node syntax
- Link length control (`--->`, `---->`)
- Markdown labels (`**bold**`, `*italic*`)
- ASCII mode (`--ascii`) for terminals without Unicode support
- Colored output via Rich (`--color`) with 6 built-in themes
- Textual widget for TUI applications
- CLI tool with stdin/file input
- Pure Python, zero runtime dependencies
