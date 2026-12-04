"""Data model for tree view diagrams."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class TreeNode:
    name: str  # as drawn: quotes off, a directory keeps its "/"
    description: str = ""
    highlighted: bool = False
    children: list[TreeNode] = field(default_factory=list)


@dataclass
class TreeView:
    roots: list[TreeNode] = field(default_factory=list)
    title: str = ""  # kept and not drawn, as in Mermaid
    warnings: list[str] = field(default_factory=list)
