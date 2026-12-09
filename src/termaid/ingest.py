"""JSON-to-Mermaid converters for CLI data ingest.

Converts structured JSON data into Mermaid diagram syntax so users
can pipe output from other CLI tools directly into termaid.

Usage:
    du -d1 -k /var | termaid --json treemap
    echo '{"A":30,"B":70}' | termaid --json pie
"""
from __future__ import annotations

import json
import math
from decimal import Decimal


def json_to_mermaid(data: str, diagram_type: str) -> str:
    """Convert JSON string to Mermaid syntax for the given diagram type."""
    converters = {
        "xychart": _to_xychart,
        "treemap": _to_treemap,
        "pie": _to_pie,
        "mindmap": _to_mindmap,
        "flowchart": _to_flowchart,
    }

    converter = converters.get(diagram_type)
    if converter is None:
        supported = ", ".join(converters.keys())
        raise ValueError(f"Unsupported JSON diagram type: {diagram_type}. Supported: {supported}")

    # Try parsing as JSON first
    try:
        parsed = json.loads(data)
        return converter(parsed)
    except json.JSONDecodeError:
        pass

    # Fall back to tabular input (TSV/space-separated: value\tlabel)
    return _from_tabular(data, diagram_type)


def _number(value: object) -> float | int | None:
    """*value* as a number: a boolean counts as 1 or 0; None for anything else."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)) and math.isfinite(value):
        return value
    return None


def _one_line(text: object) -> str:
    """*text* on one line: a line break in a name would start a new statement."""
    return " ".join(str(text).split("\n")).replace("\r", " ")


def _plain(number: float | int) -> str:
    """*number* written without an exponent, which the chart parsers do not read."""
    if isinstance(number, int):
        return str(number)
    text = format(Decimal(repr(number)), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _quoted(text: object) -> str:
    """*text* in double quotes; a quote in it can only be written as an apostrophe."""
    return '"' + _one_line(text).replace('"', "'") + '"'


def _to_treemap(data: object) -> str:
    """Convert JSON to treemap-beta syntax."""
    lines = ["treemap-beta"]

    def _walk(obj: object, indent: int = 4) -> None:
        pad = " " * indent
        if isinstance(obj, dict):
            for key, val in obj.items():
                if isinstance(val, (dict, list)):
                    lines.append(f'{pad}{_quoted(key)}')
                    _walk(val, indent + 4)
                elif (number := _number(val)) is not None:
                    lines.append(f'{pad}{_quoted(key)}: {_plain(number)}')
                else:
                    lines.append(f'{pad}{_quoted(key)}')
        elif isinstance(obj, list):
            for item in obj:
                _walk(item, indent)

    _walk(data)
    return "\n".join(lines)


def _to_pie(data: object) -> str:
    """Convert JSON to pie chart syntax."""
    lines = ["pie"]

    items = [data] if isinstance(data, dict) else data if isinstance(data, list) else []
    for item in items:
        if isinstance(item, dict):
            for key, val in item.items():
                if (number := _number(val)) is not None:
                    lines.append(f'    {_quoted(key)} : {_plain(number)}')

    return "\n".join(lines)


def _to_mindmap(data: object) -> str:
    """Convert JSON to mindmap syntax."""
    lines = ["mindmap"]

    def _walk(obj: object, indent: int = 2) -> None:
        pad = " " * indent
        if isinstance(obj, dict):
            for key, val in obj.items():
                lines.append(f"{pad}{_mindmap_label(key)}")
                if isinstance(val, dict):
                    _walk(val, indent + 2)
                elif isinstance(val, list):
                    for item in val:
                        if isinstance(item, str):
                            lines.append(f"{pad}  {_mindmap_label(item)}")
                        elif isinstance(item, dict):
                            _walk(item, indent + 2)
        elif isinstance(obj, list):
            for item in obj:
                if isinstance(item, str):
                    lines.append(f"{pad}{_mindmap_label(item)}")
                elif isinstance(item, dict):
                    _walk(item, indent)

    _walk(data)
    return "\n".join(lines)


def _mindmap_label(text: object) -> str:
    """*text* as a mindmap node whose brackets and blanks are its text, not a shape."""
    return "[" + _quoted(text) + "]"


def _to_flowchart(data: object) -> str:
    """Convert JSON to flowchart syntax.

    Accepts:
        [{"from": "A", "to": "B"}, ...]
        or {"nodes": [...], "edges": [...]}
    """
    lines = ["graph TD"]
    ids: dict[str, str] = {}

    def node(name: object) -> str:
        # Each name gets a plain id, and the name itself is the node's label.
        key = str(name)
        if key not in ids:
            ids[key] = f"n{len(ids) + 1}"
            return f"{ids[key]}[{_escaped(key)}]"
        return ids[key]

    edges = data if isinstance(data, list) else data.get("edges", []) if isinstance(data, dict) else []
    for item in edges:
        if isinstance(item, dict):
            src = next((item[k] for k in ("from", "source", "src") if item.get(k) is not None), None)
            tgt = next((item[k] for k in ("to", "target", "dst") if item.get(k) is not None), None)
            label = item.get("label", "") if isinstance(data, list) else ""
            if src is not None and tgt is not None:
                arrow = f"-->|{_escaped(label)}|" if label else "-->"
                lines.append(f"    {node(src)}{arrow}{node(tgt)}")

    return "\n".join(lines)


def _escaped(text: object) -> str:
    """*text* as a quoted flowchart label, its quotes and # written as entity codes."""
    return '"' + _one_line(text).replace("#", "#35;").replace('"', "#quot;") + '"'


def _to_xychart(data: object) -> str:
    """Convert JSON to xychart-beta syntax.

    Accepts:
        [10, 25, 18, 32]  -- simple array of numbers
        {"Jan": 10, "Feb": 25}  -- object with categories
        {"bar": [10, 25], "line": [8, 20]}  -- multiple datasets
    """
    lines = ["xychart-beta"]

    def values(items: list) -> str:
        # A value that is no number keeps its place as 0.
        return ", ".join(_plain(_number(v) or 0) for v in items)

    if isinstance(data, list):
        cats = [str(i + 1) for i in range(len(data))]
        lines.append(f"    x-axis [{', '.join(cats)}]")
        lines.append(f"    bar [{values(data)}]")

    elif isinstance(data, dict):
        # Check if keys are dataset types (bar/line)
        if "bar" in data or "line" in data:
            max_len = 0
            for key in ("bar", "line"):
                if key in data and isinstance(data[key], list):
                    max_len = max(max_len, len(data[key]))
            cats = [str(i + 1) for i in range(max_len)]
            lines.append(f"    x-axis [{', '.join(cats)}]")
            for key in ("bar", "line"):
                if key in data and isinstance(data[key], list):
                    lines.append(f"    {key} [{values(data[key])}]")
        else:
            # Keys are categories, values are numbers
            lines.append(f"    x-axis [{', '.join(_quoted(k) for k in data)}]")
            lines.append(f"    bar [{values(list(data.values()))}]")

    return "\n".join(lines)


def _tabular_number(token: str) -> float | None:
    """*token* as a finite number written with digits, or None."""
    if not token[:1].isdigit() and token[:1] not in "+-.":
        return None
    try:
        value = float(token.replace("_", "x"))
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _from_tabular(data: str, diagram_type: str) -> str:
    """Parse tabular input (like du output) into Mermaid syntax.

    Expects lines with: number<tab>label or number<space>label
    """
    entries: list[tuple[str, float]] = []
    for line in data.strip().splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) == 2:
            first, second = _tabular_number(parts[0]), _tabular_number(parts[1])
            if first is not None:
                entries.append((parts[1], first))
            elif second is not None:
                # Reversed: label<tab>number
                entries.append((parts[0], second))

    if not entries:
        raise ValueError("Could not parse input as JSON or tabular data")

    if diagram_type == "treemap":
        lines = ['treemap-beta', '    "data"']
        for label, val in entries:
            lines.append(f'        {_quoted(label)}: {_plain(val)}')
        return "\n".join(lines)

    if diagram_type == "pie":
        lines = ["pie"]
        for label, val in entries:
            lines.append(f'    {_quoted(label)} : {_plain(val)}')
        return "\n".join(lines)

    raise ValueError(f"Tabular input not supported for {diagram_type}")
