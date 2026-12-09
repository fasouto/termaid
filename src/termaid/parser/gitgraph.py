"""Parser for Mermaid gitGraph syntax.

Supports: gitGraph header with direction, commit, branch, checkout/switch,
merge, cherry-pick, tags, commit types, and %%{init}%% configuration.
"""
from __future__ import annotations

import json
import re

from ..model.gitgraph import Branch, Commit, GitGraph
from ..utils import CONTROL_CHARS, DIRECTIVE


def parse_git_graph(text: str, frontmatter: str = "") -> GitGraph:
    """Parse mermaid gitGraph text into a GitGraph model.

    *frontmatter* is the source's YAML frontmatter, whose ``config:``
    may set ``mainBranchName``; a %%{init}%% directive overrides it.
    """
    parser = _GitGraphParser(text)
    name = _FRONTMATTER_MAIN_BRANCH.search(frontmatter)
    if name:
        parser.diagram.main_branch_name = name.group(1).strip().strip("\"'")
    return parser.parse()


_CONTROL_CHARS = re.compile(rf"[\t\n\r]|{CONTROL_CHARS.pattern}")
_DIRECTIVE = re.compile(DIRECTIVE)
_FRONTMATTER_MAIN_BRANCH = re.compile(r"^[ \t]+mainBranchName:[ \t]*(\S.*?)[ \t]*$", re.MULTILINE)


def _generated_id(name: object) -> str:
    # The id: patterns capture no quote, so no written id can equal this.
    return f'"{name}"'


class _GitGraphParser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.diagram = GitGraph()
        self.current_branch = "main"
        self.branch_heads: dict[str, str] = {}
        self.auto_id = 0
        self._commit_map: dict[str, Commit] = {}
        self._branch_set: set[str] = set()
        self._seq = 0

    def parse(self) -> GitGraph:
        for directive in _DIRECTIVE.findall(self.text):
            self._parse_init(directive)
        remaining = self._preprocess(_DIRECTIVE.sub("", self.text))
        if not remaining:
            return self.diagram

        # Parse header
        header = remaining[0]
        if header.startswith("gitGraph"):
            rest = header[len("gitGraph"):].strip()
            # Check for direction: "gitGraph TB:" or "gitGraph LR:"
            dir_match = re.match(r"(LR|TB|BT)\s*:?", rest, re.IGNORECASE)
            if dir_match:
                self.diagram.direction = dir_match.group(1).upper()
            remaining = remaining[1:]

        # Update current_branch from config
        self.current_branch = self.diagram.main_branch_name

        # Ensure main branch exists
        self._ensure_branch(self.current_branch)

        for line in remaining:
            self._parse_line(line)

        return self.diagram

    def _preprocess(self, text: str) -> list[str]:
        """Split into lines, strip inline comments and blank lines."""
        result: list[str] = []
        for line in text.split("\n"):
            stripped = line.strip()
            if stripped.startswith("%%"):
                continue
            if stripped:
                result.append(stripped)
        return result

    def _parse_init(self, directive: str) -> None:
        """Extract config from %%{init: {...}}%% directive."""
        m = re.search(r"%%\{\s*init:\s*(\{.*\})\s*\}%%", directive, re.DOTALL)
        if not m:
            return
        try:
            config = json.loads(m.group(1))
        except (ValueError, RecursionError):
            # Try with single quotes replaced
            try:
                fixed = m.group(1).replace("'", '"')
                config = json.loads(fixed)
            except (ValueError, RecursionError):
                return
        git_config = config.get("gitGraph", config)
        if not isinstance(git_config, dict):
            return
        if "mainBranchName" in git_config:
            # JSON escapes such as \u001b decode here, after the source's own
            # control characters were removed, so remove them again.
            self.diagram.main_branch_name = _CONTROL_CHARS.sub("", str(git_config["mainBranchName"]))
        if "mainBranchOrder" in git_config:
            # Will be applied when we create the main branch
            pass

    def _parse_line(self, line: str) -> None:
        # commit
        if line.startswith("commit"):
            self._parse_commit(line)
            return

        # branch
        if line.startswith("branch "):
            self._parse_branch(line)
            return

        # checkout / switch
        if line.startswith("checkout ") or line.startswith("switch "):
            parts = line.split(None, 1)
            if len(parts) >= 2:
                branch_name = parts[1].strip().strip('"')
                if branch_name in self._branch_set:
                    self.current_branch = branch_name
                else:
                    self.diagram.warnings.append(
                        f"Checkout non-existent branch: {branch_name!r}"
                    )
            return

        # merge
        if line.startswith("merge "):
            self._parse_merge(line)
            return

        # cherry-pick
        if line.startswith("cherry-pick"):
            self._parse_cherry_pick(line)
            return

        # reset
        if line.startswith("reset "):
            self._parse_reset(line)
            return

        # Unrecognized line
        self.diagram.warnings.append(f"Unrecognized line: {line!r}")

    def _parse_commit(self, line: str) -> None:
        """Parse a commit line with optional id, type, tag attributes."""
        commit_id = None
        commit_type = "NORMAL"
        tag = ""

        # Extract id: "..."
        id_match = re.search(r'id:\s*"([^"]*)"', line)
        if id_match:
            commit_id = id_match.group(1)

        # Extract type: NORMAL|REVERSE|HIGHLIGHT
        type_match = re.search(r'type:\s*(NORMAL|REVERSE|HIGHLIGHT)', line)
        if type_match:
            commit_type = type_match.group(1)

        # Extract tag: "..."
        tag_match = re.search(r'tag:\s*"([^"]*)"', line)
        if tag_match:
            tag = tag_match.group(1)

        if commit_id is None:
            label = str(self.auto_id)
            commit_id = _generated_id(label)
            self.auto_id += 1
        else:
            label = commit_id

        parents = []
        if self.current_branch in self.branch_heads:
            parents.append(self.branch_heads[self.current_branch])

        commit = Commit(
            id=commit_id,
            branch=self.current_branch,
            label=label,
            type=commit_type,
            tag=tag,
            parents=parents,
            seq=self._seq,
        )
        self._seq += 1
        self.diagram.commits.append(commit)
        self._commit_map[commit_id] = commit
        self.branch_heads[self.current_branch] = commit_id

    def _parse_branch(self, line: str) -> None:
        """Parse a branch line: branch <name> [order: N]."""
        m = re.match(r'branch\s+"?([^"]+?)"?\s*(?:order:\s*(\d+))?\s*$', line)
        if not m:
            return
        name = m.group(1).strip()
        order = int(m.group(2)) if m.group(2) else -1

        start_commit = self.branch_heads.get(self.current_branch, "")
        self._ensure_branch(name, order=order, start_commit=start_commit)

        # Copy head from current branch so the new branch forks from here
        if self.current_branch in self.branch_heads:
            self.branch_heads[name] = self.branch_heads[self.current_branch]

        self.current_branch = name

    def _parse_merge(self, line: str) -> None:
        """Parse a merge line: merge <branch> [id: "..."] [type: ...] [tag: "..."]."""
        m = re.match(r'merge\s+"?([^"]+?)"?(?:\s|$)', line)
        if not m:
            return
        merged_branch = m.group(1).strip()
        if merged_branch not in self._branch_set:
            self.diagram.warnings.append(f"Merge of unknown branch (ignored): {merged_branch!r}")
            return
        if merged_branch == self.current_branch:
            self.diagram.warnings.append(f"Merge of a branch into itself (ignored): {merged_branch!r}")
            return

        commit_id = None
        commit_type = "NORMAL"
        tag = ""

        id_match = re.search(r'id:\s*"([^"]*)"', line)
        if id_match:
            commit_id = id_match.group(1)

        type_match = re.search(r'type:\s*(NORMAL|REVERSE|HIGHLIGHT)', line)
        if type_match:
            commit_type = type_match.group(1)

        tag_match = re.search(r'tag:\s*"([^"]*)"', line)
        if tag_match:
            tag = tag_match.group(1)

        if commit_id is None:
            commit_id = _generated_id(self.auto_id)
            self.auto_id += 1

        parents = []
        if self.current_branch in self.branch_heads:
            parents.append(self.branch_heads[self.current_branch])
        if merged_branch in self.branch_heads:
            parents.append(self.branch_heads[merged_branch])

        commit = Commit(
            id=commit_id,
            branch=self.current_branch,
            # Mermaid labels a merge only by an id: written on the merge line.
            label=commit_id if id_match else "",
            type=commit_type,
            tag=tag,
            parents=parents,
            seq=self._seq,
        )
        self._seq += 1
        self.diagram.commits.append(commit)
        self._commit_map[commit_id] = commit
        self.branch_heads[self.current_branch] = commit_id

    def _parse_cherry_pick(self, line: str) -> None:
        """Parse a cherry-pick line: cherry-pick id: "<id>"."""
        m = re.search(r'id:\s*"([^"]*)"', line)
        if not m:
            return
        source_id = m.group(1)

        if source_id not in self._commit_map:
            self.diagram.warnings.append(
                f"Cherry-pick non-existent commit: {source_id!r}"
            )
            return

        label = f"{source_id}-cherry"
        # Avoid duplicate IDs
        while _generated_id(label) in self._commit_map:
            label += "-cp"
        commit_id = _generated_id(label)

        tag = ""
        tag_match = re.search(r'tag:\s*"([^"]*)"', line)
        if tag_match:
            tag = tag_match.group(1)

        parents = []
        if self.current_branch in self.branch_heads:
            parents.append(self.branch_heads[self.current_branch])
        parents.append(source_id)

        commit = Commit(
            id=commit_id,
            branch=self.current_branch,
            label=label,
            type="NORMAL",
            tag=tag,
            parents=parents,
            seq=self._seq,
        )
        self._seq += 1
        self.diagram.commits.append(commit)
        self._commit_map[commit_id] = commit
        self.branch_heads[self.current_branch] = commit_id

    def _parse_reset(self, line: str) -> None:
        """Parse reset line: reset <ref>[~<N>]."""
        m = re.match(r'reset\s+"?([^"~]+?)"?\s*(?:~(\d+))?\s*$', line)
        if not m:
            return
        ref = m.group(1).strip()
        ancestor = int(m.group(2)) if m.group(2) else 0

        # Resolve ref → commit id
        if ref in self.branch_heads:
            commit_id = self.branch_heads[ref]
        elif ref in self._commit_map:
            commit_id = ref
        else:
            self.diagram.warnings.append(f"Reset to unknown ref: {ref!r}")
            return

        # Walk back N ancestors
        for _ in range(ancestor):
            commit = self._commit_map.get(commit_id)
            if commit and commit.parents:
                commit_id = commit.parents[0]
            else:
                self.diagram.warnings.append(
                    f"Cannot walk back {ancestor} ancestors from {ref!r}"
                )
                return

        # Move current branch HEAD
        self.branch_heads[self.current_branch] = commit_id

    def _ensure_branch(
        self, name: str, order: int = -1, start_commit: str = ""
    ) -> None:
        """Add a branch if it doesn't exist yet."""
        if name not in self._branch_set:
            self._branch_set.add(name)
            self.diagram.branches.append(
                Branch(name=name, order=order, start_commit=start_commit)
            )
