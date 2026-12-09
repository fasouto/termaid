"""Parser for Mermaid ER diagram syntax."""
from __future__ import annotations

import re

from ..model.erdiagram import Attribute, Entity, ERDiagram, Relationship, Subgraph
from ..utils import line_breaks
from .flowchart import _parse_markdown_label

# Direction line
_DIRECTION_RE = re.compile(r"^\s*direction\s+(TB|LR|BT|RL|TD)\s*$", re.IGNORECASE)

# An entity name, bare or quoted: CUSTOMER, LINE-ITEM, a.b, "DELIVERY ADDRESS".
# A bare name holds letters, digits, _, -, *, . and anything outside ASCII.
# A style class after it (PERSON:::foo) is read and dropped.
_STYLE_CLASS = r'(?::::[\w-]+)?'


def _entity(name: str) -> str:
    """An entity name whose groups are ``name`` (quoted) and ``name_bare``."""
    return rf'(?:"(?P<{name}>[^"]+)"|(?P<{name}_bare>[\w.*\-\u0080-\U0010ffff]+))' + _STYLE_CLASS


# An entity on its own line, with an optional alias and body:
# CUSTOMER, p[Person] {, "Customer Account" {
_ENTITY_RE = re.compile(
    r'^\s*' + _entity("e") + r'(?:\[(?P<alias>"[^"]*"|\w+)\])?' + _STYLE_CLASS + r'\s*(?:(?P<body>\{)\s*)?$'
)

# A subgraph: subgraph Sales, subgraph "Customer Domain", subgraph id1 [title 1]
_SUBGRAPH_RE = re.compile(r"^\s*subgraph\b")
_SUBGRAPH_HEAD_RE = re.compile(r'^\s*subgraph\s+(?:"([^"]+)"|([^\s\["]+))(?:\s*\[([^\]]*)\])?\s*$')

# Attribute inside entity body: type name [PK|FK|UK[, PK|FK|UK]] ["comment"]
_ATTR_RE = re.compile(
    r'^\s*(\S+)\s+(\S+)'
    r'(?:\s+((?:PK|FK|UK)(?:\s*,\s*(?:PK|FK|UK))*))?'
    r'(?:\s+"([^"]*)")?\s*$'
)

# Cardinality words → (left symbol, right symbol)
_CARD_WORDS: dict[str, tuple[str, str]] = {
    "zero or one": ("|o", "o|"),
    "one or zero": ("|o", "o|"),
    "zero or more": ("}o", "o{"),
    "zero or many": ("}o", "o{"),
    "many(0)": ("}o", "o{"),
    "0+": ("}o", "o{"),
    "one or more": ("}|", "|{"),
    "one or many": ("}|", "|{"),
    "many(1)": ("}|", "|{"),
    "1+": ("}|", "|{"),
    "only one": ("||", "||"),
    "1": ("||", "||"),
}

# A cardinality, as a symbol or as words; any mark may stand on either side.
# A word that ends in a letter or digit ends there (1 is not the start of 1B).
_CARD = "(?:" + "|".join(
    [r"\|\|", r"\|o", r"o\|", r"\}\|", r"\|\{", r"\}o", r"o\{"]
    + [re.escape(w) + (r"(?!\w)" if w[-1].isalnum() else "")
       for w in sorted(_CARD_WORDS, key=len, reverse=True)]
) + ")"

# A line: -- or "to" is solid, .. or "optionally to" dashed
_LINES = {"--": "solid", "..": "dashed", "to": "solid", "optionally to": "dashed"}
_LINE = r"(?P<line>--|\.\.|(?<!\w)(?:optionally\s+to|to)(?!\w))"

# A relationship, with the label after ':' optional:
# CUSTOMER ||--o{ ORDER : places, A||--|{B, CAR 1 to zero or more DRIVER : allows,
# A one or more--zero or more B
_REL_RE = re.compile(
    r'^\s*' + _entity("e1") + r'\s*(?P<card1>' + _CARD + r')\s*' + _LINE + r'\s*(?P<card2>' + _CARD + ')'
    + r'\s*' + _entity("e2") + r'\s*(?::(?P<label>.*))?$',
    re.IGNORECASE,
)

# Lines to skip
_SKIP_RE = re.compile(
    r"^\s*(?:style\s|classDef\s|%%)",
    re.IGNORECASE,
)


def _card_symbol(text: str, side: int) -> str:
    """A cardinality as its symbol; side 0 is the left end, 1 the right."""
    text = text.lower()
    return _CARD_WORDS[text][side] if text in _CARD_WORDS else text


def _entity_name(m: re.Match[str], group: str) -> str:
    """An entity's name, quoted or bare."""
    return (m.group(group) or m.group(group + "_bare")).strip()


def _markdown(text: str) -> str:
    """Quoted text as drawn: ``**bold**``, ``*italic*`` and ``_italic_`` lose
    their marks; an underscore inside a word (LINE_ITEM) stays."""
    if "*" not in text and "_" not in text:
        return text
    md = _parse_markdown_label('"`' + text + '`"')
    if md is None or not any(seg.bold or seg.italic for seg in md[1]):
        return text
    return md[0]


def _ensure_entity(diagram: ERDiagram, name: str, quoted: bool = False) -> None:
    """Add entity if not already present; a quoted name is shown without
    its Markdown marks."""
    if name not in diagram.entities:
        shown = _markdown(name) if quoted else name
        diagram.entities[name] = Entity(name=name, alias=shown if shown != name else "")


def _subgraph(line: str) -> Subgraph:
    m = _SUBGRAPH_HEAD_RE.match(line)
    if not m:
        rest = line.strip()[len("subgraph"):].strip()
        return Subgraph(rest, rest)
    sid = m.group(1) or m.group(2)
    title = (m.group(3) or "").strip().strip('"')
    return Subgraph(sid, title or sid)


def _subgraphs_named(diagram: ERDiagram) -> None:
    """A name a relationship gives that is a subgraph's id is that subgraph,
    not an entity, unless an entity of that name has attributes."""
    ids: set[str] = set()
    stack = list(diagram.subgraphs)
    while stack:
        sg = stack.pop()
        ids.add(sg.id)
        stack.extend(sg.subgraphs)
    gone = {n for n in ids if n in diagram.entities and not diagram.entities[n].attributes}
    if not gone:
        return
    for n in gone:
        del diagram.entities[n]
    stack = list(diagram.subgraphs)
    while stack:
        sg = stack.pop()
        sg.entities = [e for e in sg.entities if e not in gone]
        stack.extend(sg.subgraphs)


def parse_er_diagram(text: str) -> ERDiagram:
    """Parse a Mermaid ER diagram source into an ERDiagram model."""
    # Strip YAML frontmatter
    text = re.sub(r"^---\s*\n.*?\n---\s*\n", "", text, flags=re.DOTALL)

    diagram = ERDiagram()
    lines = text.split("\n")
    i = 0
    open_subgraphs: list[Subgraph] = []
    in_subgraph: set[str] = set()   # an entity stays in the first subgraph that names it

    def ensure(name: str, quoted: bool) -> None:
        _ensure_entity(diagram, name, quoted)
        if open_subgraphs and name not in in_subgraph:
            in_subgraph.add(name)
            open_subgraphs[-1].entities.append(name)

    while i < len(lines):
        stripped = lines[i].strip()
        i += 1

        # Skip empty lines, header, comments
        if not stripped or stripped.startswith("erDiagram") or stripped.startswith("%%") or stripped == "---":
            continue

        # Skip unsupported constructs
        if _SKIP_RE.match(stripped):
            continue

        # Closing brace (stray)
        if stripped == "}":
            continue

        if _SUBGRAPH_RE.match(stripped):
            sg = _subgraph(stripped)
            (open_subgraphs[-1].subgraphs if open_subgraphs else diagram.subgraphs).append(sg)
            open_subgraphs.append(sg)
            continue
        if stripped == "end" and open_subgraphs:
            open_subgraphs.pop()
            continue

        # Direction
        m = _DIRECTION_RE.match(stripped)
        if m:
            if open_subgraphs:
                diagram.warnings.append(f"Direction inside a subgraph (ignored): {stripped!r}")
                continue
            d = m.group(1).upper()
            if d == "TD":
                d = "TB"
            diagram.direction = d
            continue

        # Relationship (before entity, which would read its first name)
        m = _REL_RE.match(stripped)
        if m:
            e1 = _entity_name(m, "e1")
            e2 = _entity_name(m, "e2")
            label = (m.group("label") or "").strip()
            quoted = label.startswith('"')
            label = line_breaks(label.strip('"'), " ")  # drawn on one row
            if quoted:
                label = _markdown(label)

            ensure(e1, m.group("e1") is not None)
            ensure(e2, m.group("e2") is not None)

            diagram.relationships.append(Relationship(
                entity1=e1,
                entity2=e2,
                card1=_card_symbol(m.group("card1"), 0),
                card2=_card_symbol(m.group("card2"), 1),
                line_style=_LINES[" ".join(m.group("line").lower().split())],
                label=label,
            ))
            continue

        # An entity on its own line, with or without a body
        m = _ENTITY_RE.match(stripped)
        if m and m.group("e_bare") != "direction":
            entity_name = _entity_name(m, "e")
            alias = m.group("alias") or ""
            if alias.startswith('"'):
                alias = _markdown(alias.strip('"'))
            ensure(entity_name, m.group("e") is not None)
            entity = diagram.entities[entity_name]
            if alias:
                entity.alias = alias
            if not m.group("body"):
                continue

            # Read body lines until closing brace
            while i < len(lines):
                body_line = lines[i].strip()
                i += 1
                if body_line == "}" or body_line == "}\n":
                    break
                if not body_line or body_line.startswith("%%"):
                    continue
                # Parse attribute
                am = _ATTR_RE.match(body_line)
                if am:
                    attr_type = am.group(1)
                    attr_name = am.group(2)
                    keys_str = am.group(3) or ""
                    comment = am.group(4) or ""
                    keys = [k.strip() for k in keys_str.split(",") if k.strip()] if keys_str else []
                    entity.attributes.append(Attribute(
                        type=attr_type,
                        name=attr_name,
                        keys=keys,
                        comment=comment,
                    ))
            continue

        # Unrecognized line
        diagram.warnings.append(f"Unrecognized line: {stripped!r}")

    _subgraphs_named(diagram)
    return diagram
