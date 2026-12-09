"""Parser for Mermaid ER diagram syntax."""
from __future__ import annotations

import re

from ..model.erdiagram import Attribute, Entity, ERDiagram, Relationship
from ..utils import line_breaks

# Direction line
_DIRECTION_RE = re.compile(r"^\s*direction\s+(TB|LR|BT|RL|TD)\s*$", re.IGNORECASE)

# An entity name, bare or quoted: CUSTOMER, LINE-ITEM, "DELIVERY ADDRESS".
# A style class after it (PERSON:::foo) is read and dropped.
_STYLE_CLASS = r'(?::::[\w-]+)?'
_QUOTED_ENTITY = r'(?:"([^"]+)"|(\w+(?:-\w+)*))' + _STYLE_CLASS

# An entity on its own line, with an optional alias and body:
# CUSTOMER, p[Person] {, "Customer Account" {
_ENTITY_RE = re.compile(
    r'^\s*' + _QUOTED_ENTITY + r'(?:\[("[^"]*"|\w+)\])?' + _STYLE_CLASS + r'\s*(\{)?\s*$'
)

# Subgraphs are not drawn; their entities are
_SUBGRAPH_RE = re.compile(r"^\s*subgraph\b")

# Attribute inside entity body: type name [PK|FK|UK[, PK|FK|UK]] ["comment"]
_ATTR_RE = re.compile(
    r'^\s*(\S+)\s+(\S+)'
    r'(?:\s+((?:PK|FK|UK)(?:\s*,\s*(?:PK|FK|UK))*))?'
    r'(?:\s+"([^"]*)")?\s*$'
)

# Relationship regex (symbol-based). Any cardinality mark may stand on
# either side, and the blanks around the marks are optional: A||--o{B : x
_CARD = r'(\|\||\|o|o\||\}\||\|\{|\}o|o\{)'
_REL_RE = re.compile(
    r'^\s*' + _QUOTED_ENTITY + r'\s*'
    + _CARD +
    r'(--|\.\.)'
    + _CARD +
    r'\s*' + _QUOTED_ENTITY +
    r'\s*:\s*(.+?)\s*$'
)

# Word-based cardinality aliases → (left_symbol, right_symbol)
_CARD_ALIASES: list[tuple[str, str, str]] = [
    ("zero or one", "|o", "o|"),
    ("one or zero", "|o", "o|"),
    ("zero or more", "}o", "o{"),
    ("zero or many", "}o", "o{"),
    ("many(0)", "}o", "o{"),
    ("0+", "}o", "o{"),
    ("one or more", "}|", "|{"),
    ("one or many", "}|", "|{"),
    ("many(1)", "}|", "|{"),
    ("1+", "}|", "|{"),
    ("only one", "||", "||"),
    ("1", "||", "||"),
]

# Line aliases
_LINE_ALIASES: dict[str, str] = {
    "to": "--",
    "optionally to": "..",
}

# Word-based relationship regex:
# ENTITY1 <card-words> <line-word> <card-words> ENTITY2 : label
_REL_WORD_RE = re.compile(
    r'^\s*' + _QUOTED_ENTITY + r'\s+'
    r'(.+?)\s+'
    r'(to|optionally\s+to)\s+'
    r'(.+?)\s+'
    + _QUOTED_ENTITY +
    r'\s*:\s*(.+?)\s*$',
    re.IGNORECASE,
)

# Lines to skip
_SKIP_RE = re.compile(
    r"^\s*(?:style\s|classDef\s|%%)",
    re.IGNORECASE,
)


def _resolve_card_alias(text: str, side: str) -> str:
    """Resolve a word-based cardinality alias to its symbol form.

    side: "left" or "right" — determines which symbol variant to return.
    """
    t = text.strip().lower()
    for alias, left_sym, right_sym in _CARD_ALIASES:
        if t == alias:
            return left_sym if side == "left" else right_sym
    return ""


def _entity_name(quoted: str | None, unquoted: str | None) -> str:
    """Extract entity name from regex groups (quoted or unquoted)."""
    return (quoted or unquoted or "").strip()


def _ensure_entity(diagram: ERDiagram, name: str) -> None:
    """Add entity if not already present."""
    if name not in diagram.entities:
        diagram.entities[name] = Entity(name=name)


def parse_er_diagram(text: str) -> ERDiagram:
    """Parse a Mermaid ER diagram source into an ERDiagram model."""
    # Strip YAML frontmatter
    text = re.sub(r"^---\s*\n.*?\n---\s*\n", "", text, flags=re.DOTALL)

    diagram = ERDiagram()
    lines = text.split("\n")
    i = 0
    open_subgraphs = 0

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
            open_subgraphs += 1
            continue
        if stripped == "end" and open_subgraphs:
            open_subgraphs -= 1
            continue

        # Direction
        m = _DIRECTION_RE.match(stripped)
        if m:
            d = m.group(1).upper()
            if d == "TD":
                d = "TB"
            diagram.direction = d
            continue

        # Relationship - symbol-based (must check before entity to avoid false positive)
        m = _REL_RE.match(stripped)
        if m:
            e1 = _entity_name(m.group(1), m.group(2))
            card1 = m.group(3)
            line = m.group(4)
            card2 = m.group(5)
            e2 = _entity_name(m.group(6), m.group(7))
            label = line_breaks(m.group(8).strip().strip('"'), " ")  # drawn on one row

            _ensure_entity(diagram, e1)
            _ensure_entity(diagram, e2)

            line_style = "dashed" if line == ".." else "solid"

            diagram.relationships.append(Relationship(
                entity1=e1,
                entity2=e2,
                card1=card1,
                card2=card2,
                line_style=line_style,
                label=label,
            ))
            continue

        # Relationship - word-based aliases
        m = _REL_WORD_RE.match(stripped)
        if m:
            e1 = _entity_name(m.group(1), m.group(2))
            card1_text = m.group(3)
            line_text = m.group(4).strip().lower()
            card2_text = m.group(5)
            e2 = _entity_name(m.group(6), m.group(7))
            label = line_breaks(m.group(8).strip().strip('"'), " ")  # drawn on one row

            card1 = _resolve_card_alias(card1_text, "left")
            card2 = _resolve_card_alias(card2_text, "right")
            line = _LINE_ALIASES.get(line_text, "--")

            if card1 and card2:
                _ensure_entity(diagram, e1)
                _ensure_entity(diagram, e2)

                line_style = "dashed" if line == ".." else "solid"

                diagram.relationships.append(Relationship(
                    entity1=e1,
                    entity2=e2,
                    card1=card1,
                    card2=card2,
                    line_style=line_style,
                    label=label,
                ))
                continue

        # An entity on its own line, with or without a body
        m = _ENTITY_RE.match(stripped)
        if m and m.group(2) != "direction":
            entity_name = _entity_name(m.group(1), m.group(2))
            alias = (m.group(3) or "").strip('"')
            _ensure_entity(diagram, entity_name)
            entity = diagram.entities[entity_name]
            if alias:
                entity.alias = alias
            if not m.group(4):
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

    return diagram
