"""Parser for Mermaid sequence diagram syntax."""
from __future__ import annotations

import re

from ..utils import line_breaks
from .flowchart import _decode_entities
from ..model.sequence import (
    ActivateEvent,
    AutonumberEvent,
    Block,
    BlockSection,
    CreateEvent,
    DestroyEvent,
    Message,
    Note,
    Participant,
    ParticipantBox,
    SequenceDiagram,
)

# Arrow patterns ordered by specificity (longest match first)
_ARROW_PATTERNS: list[tuple[str, str, str]] = [
    ("<<-->>", "dotted", "bidirectional"),
    ("<<->>",  "solid",  "bidirectional"),
    ("-->>", "dotted", "arrow"),
    ("->>",  "solid",  "arrow"),
    ("--x",  "dotted", "cross"),
    ("-x",   "solid",  "cross"),
    ("--)",  "dotted", "async"),
    ("-)",   "solid",  "async"),
    ("-->",  "dotted", "open"),
    ("->",   "solid",  "open"),
]

# Regex for message lines: Source<arrow>Target: Label
# Build one big alternation from the arrow patterns
_ARROW_RE_PART = "|".join(re.escape(a) for a, _, _ in _ARROW_PATTERNS)
_MESSAGE_RE = re.compile(
    rf"^\s*(\S+?)\s*({_ARROW_RE_PART})\s*(\S+?)\s*(?::\s*(.*?))?\s*$"
)

# A participant's name may hold spaces, up to an arrow, colon or comma: "API Gateway"
_SPACED_NAME = r"[^\s:,;<>@]+?(?:\s+[^\s:,;<>@]+?)+?"

# Message lines in which either name holds a space; the colon shows where the second one ends
_SPACED_MESSAGE_RE = re.compile(
    rf"^\s*(\S+?|{_SPACED_NAME})\s*({_ARROW_RE_PART})\s*(\S+?|{_SPACED_NAME})\s*:\s*(.*?)\s*$"
)

# Combined regex for all participant types (with optional "create" prefix).
# As in Mermaid, only a name without spaces can have an alias.
_PARTICIPANT_KIND_RE = re.compile(
    r"^\s*(create\s+)?(participant|actor|database|queue|boundary|control|entity|collections)"
    rf"\s+(\S+|(?!.*\sas\s){_SPACED_NAME})(?:\s+as\s+(.+?))?\s*$", re.IGNORECASE)

# Note regex: Note right of A: text, Note left of A: text, Note over A: text, Note over A,B: text
_NOTE_RE = re.compile(
    rf"^\s*Note\s+(right\s+of|left\s+of|over)\s+(\S+?|{_SPACED_NAME})"
    rf"(?:\s*,\s*(\S+?|{_SPACED_NAME}))?\s*:\s*(.*?)\s*$",
    re.IGNORECASE)

# Block start: loop, alt, opt, par, critical, break, rect (with optional label)
_BLOCK_START_RE = re.compile(
    r"^\s*(loop|alt|opt|par|critical|break|rect)\b\s*(.*?)\s*$",
    re.IGNORECASE,
)

# Block section: else, and, option (with optional label)
_BLOCK_SECTION_RE = re.compile(
    r"^\s*(else|and|option)\b\s*(.*?)\s*$",
    re.IGNORECASE,
)

# box [colour] [title]: a CSS colour function or a word, then the title
_BOX_RE = re.compile(r"^\s*box\b\s*((?:rgba?|hsla?)\s*\(.*?\)|\w*)(.*?)\s*$", re.IGNORECASE)

# The CSS colour names; Mermaid takes a box's first word as its colour when it is one.
_CSS_COLOURS = frozenset("""
aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown
burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan
darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid
darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet
deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro
ghostwhite gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki
lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow
lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray
lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine
mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise
mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab
orange orangered orchid palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru
pink plum powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown
seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan
teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen transparent
""".split())

# Block end
_BLOCK_END_RE = re.compile(r"^\s*end\s*$", re.IGNORECASE)

# Activate/deactivate keywords
_ACTIVATE_RE = re.compile(
    rf"^\s*(activate|deactivate)\s+(\S+|{_SPACED_NAME})\s*$",
    re.IGNORECASE,
)

# Lines to skip silently
_SKIP_RE = re.compile(
    r"^\s*(?:_NOTHING_MATCHES_THIS_)",
    re.IGNORECASE,
)


def _lookup_arrow(arrow_str: str) -> tuple[str, str]:
    """Return (line_type, arrow_type) for an arrow string."""
    for pattern, line_type, arrow_type in _ARROW_PATTERNS:
        if arrow_str == pattern:
            return line_type, arrow_type
    return "solid", "open"


def _label_text(text: str) -> str:
    """A label as drawn: <br> breaks lines and entity codes such as #9829; are decoded."""
    return _decode_entities(line_breaks(text.strip()))


def _ensure_participant(diagram: SequenceDiagram, pid: str) -> None:
    """Add participant if not already present (auto-create on first mention)."""
    for p in diagram.participants:
        if p.id == pid:
            return
    diagram.participants.append(Participant(id=pid, label=pid))


def parse_sequence_diagram(text: str) -> SequenceDiagram:
    """Parse a Mermaid sequence diagram source into a SequenceDiagram model."""
    diagram = SequenceDiagram()

    # Stack-based parsing for nested blocks
    # event_stack[0] is the top-level events list
    event_stack: list[list] = [diagram.events]
    block_stack: list[Block] = []
    open_box: ParticipantBox | None = None
    in_acc_descr = False

    lines = text.split("\n")
    for line in lines:
        stripped = line.strip()

        # Skip empty lines, header, and comments
        if not stripped or stripped.startswith("sequenceDiagram") or stripped.startswith("%%"):
            continue

        # accDescr { ... } spans lines; accessibility text is not drawn
        if in_acc_descr:
            in_acc_descr = "}" not in stripped
            continue
        m = re.match(r"^(title|accTitle|accDescr)\b\s*:?\s*(.*)$", stripped)
        if m and not _MESSAGE_RE.match(stripped):
            if m.group(1) == "title":
                diagram.title = _label_text(m.group(2)).replace("\n", " ")
            elif m.group(1) == "accDescr" and m.group(2).startswith("{"):
                in_acc_descr = "}" not in m.group(2)
            continue

        # Autonumber keyword, with an optional start value and increment, or off
        m = re.match(r"^autonumber(?:\s+(off)|\s+(\d+)(?:\s+(\d+))?)?$", stripped, re.IGNORECASE)
        if m:
            event_stack[-1].append(AutonumberEvent(
                visible=m.group(1) is None,
                start=int(m.group(2)) if m.group(2) else None,
                step=int(m.group(3)) if m.group(3) else None,
            ))
            continue

        # Skip purely visual constructs
        if _SKIP_RE.match(stripped):
            continue

        # Block end; a box holds only declarations, so an end inside one closes it
        if _BLOCK_END_RE.match(stripped):
            if open_box is not None:
                open_box = None
            elif block_stack:
                block_stack.pop()
                event_stack.pop()
            continue

        # Block section (else / and)
        m = _BLOCK_SECTION_RE.match(stripped)
        if m and block_stack:
            section_keyword = m.group(1).lower()
            section_label = _label_text(m.group(2))
            section = BlockSection(label=section_label, events=[])
            block_stack[-1].sections.append(section)
            # Switch current event target to this section's events
            event_stack[-1] = section.events
            continue

        m = _BOX_RE.match(stripped)
        if m and not _MESSAGE_RE.match(stripped):
            colour, title = m.group(1), m.group(2).strip()
            if not (colour.lower() in _CSS_COLOURS or "(" in colour):
                title = stripped[3:].strip()
            open_box = ParticipantBox(title=_label_text(title))
            diagram.boxes.append(open_box)
            continue

        # Block start (loop, alt, opt, par, critical, break)
        m = _BLOCK_START_RE.match(stripped)
        if m:
            kind = m.group(1).lower()
            # A rect's argument is its background colour, which a terminal does not draw.
            label = "" if kind == "rect" else _label_text(m.group(2))
            block = Block(kind=kind, label=label)
            event_stack[-1].append(block)
            block_stack.append(block)
            event_stack.append(block.events)
            continue

        # Activate/deactivate keywords
        m = _ACTIVATE_RE.match(stripped)
        if m:
            keyword = m.group(1).lower()
            pid = m.group(2)
            _ensure_participant(diagram, pid)
            event_stack[-1].append(ActivateEvent(
                participant=pid,
                active=(keyword == "activate"),
            ))
            continue

        # Note declarations
        m = _NOTE_RE.match(stripped)
        if m:
            position_raw, p1, p2, note_text = m.group(1), m.group(2), m.group(3), m.group(4)
            position = position_raw.lower().replace(" ", "")  # "rightof", "leftof", "over"
            participants = [p1]
            if p2:
                participants.append(p2)
            _ensure_participant(diagram, p1)
            if p2:
                _ensure_participant(diagram, p2)
            note_text = _label_text(note_text)
            event_stack[-1].append(Note(
                text=note_text,
                position=position,
                participants=participants,
            ))
            continue

        # Destroy keyword
        m = re.match(rf'^\s*destroy\s+(\S+|{_SPACED_NAME})\s*$', stripped, re.IGNORECASE)
        if m:
            pid = m.group(1)
            _ensure_participant(diagram, pid)
            event_stack[-1].append(DestroyEvent(participant=pid))
            continue

        # Participant kind declarations (participant, actor, database, etc.)
        m = _PARTICIPANT_KIND_RE.match(stripped)
        if m:
            created, kind, pid, label = m.group(1), m.group(2).lower(), m.group(3), m.group(4)
            label = _label_text(label) if label else pid
            found = False
            for p in diagram.participants:
                if p.id == pid:
                    p.label = label
                    p.kind = kind
                    found = True
                    break
            if not found:
                diagram.participants.append(Participant(id=pid, label=label, kind=kind))
                if created:
                    event_stack[-1].append(CreateEvent(participant=pid))
            if open_box is not None:
                open_box.participants.append(pid)
            continue

        # message lines
        m = _MESSAGE_RE.match(stripped) or _SPACED_MESSAGE_RE.match(stripped)
        if m:
            raw_source, arrow, raw_target, label = m.group(1), m.group(2), m.group(3), m.group(4)

            # Detect inline activation markers (+/-) after the arrow
            source = raw_source
            source_marker = ""
            if source[:1] in ("+", "-"):
                source_marker = source[0]
                source = source[1:]
            target = raw_target
            target_marker = ""
            if target[:1] in ("+", "-"):
                target_marker = target[0]
                target = target[1:].lstrip()

            _ensure_participant(diagram, source)
            _ensure_participant(diagram, target)
            # `destroy X` precedes the message that destroys X; the lifeline
            # ends after that message, so the event moves behind it.
            pending_destroy = None
            current = event_stack[-1]
            if current and isinstance(current[-1], DestroyEvent) and current[-1].participant in (source, target):
                pending_destroy = current.pop()
            line_type, arrow_type = _lookup_arrow(arrow)
            event_stack[-1].append(Message(
                source=source,
                target=target,
                label=_label_text(label) if label else "",
                line_type=line_type,
                arrow_type=arrow_type,
            ))

            # Emit ActivateEvents for inline markers. Mermaid semantics:
            # '+' activates the receiver, '-' deactivates the sender.
            if source_marker:
                event_stack[-1].append(ActivateEvent(
                    participant=source, active=source_marker == "+",
                ))
            if target_marker == "+":
                event_stack[-1].append(ActivateEvent(
                    participant=target, active=True,
                ))
            elif target_marker == "-":
                event_stack[-1].append(ActivateEvent(
                    participant=source, active=False,
                ))
            if pending_destroy is not None:
                event_stack[-1].append(pending_destroy)
            continue

        # Unrecognized line
        diagram.warnings.append(f"Unrecognized line: {stripped!r}")

    return diagram
