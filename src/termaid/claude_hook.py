"""Draw Mermaid blocks in Claude Code's responses as they stream.

Claude Code's ``MessageDisplay`` hook hands the assistant's text to a
command in batches of completed lines and shows the command's answer in
their place. This module is that command::

    termaid --claude-hook

The hard part is that a fence can straddle batches, so the diagram's
lines are held back until the closing fence arrives and the drawing is
then emitted in their place. Nothing changes in the transcript: Claude
keeps seeing the Mermaid source, only the screen shows the diagram.

:class:`StreamRenderer` knows nothing about Claude Code. It is a line
filter whose state can be saved between calls, so another tool with a
similar streaming display can wrap it the same way :func:`run_claude_hook`
does here.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import sys
import tempfile
import threading
import time
from functools import partial

from .utils import OPEN_FENCE, closes_fence, display_width, fit_to_width, max_line_width, unfence

_DEFAULT_WIDTH = 80
_MARGIN = 4  # Claude Code indents messages; keep diagrams clear of the edge
# A fence that never closes would hide the rest of the reply until it ends,
# and every batch saves the held lines again, so past this many characters
# they are shown as written.
_MAX_HELD_CHARS = 8_192
# Claude Code kills the hook after 10 seconds, so all the diagrams of one
# batch share this limit, and those it does not reach are shown as source.
_RENDER_SECONDS = 3
# Claude Code can start the hook for a batch before the one for the batch
# before it has saved its state. Wait this long for that state. Recorded
# waits were under 0.1 seconds, as a batch saves before it draws, so the
# full wait is only spent when the earlier batch itself starts late, on a
# loaded machine. A batch that still has no state then gives up on the
# message: see `_give_up`. One second was too short: late batches lost the
# opening of a block and left the fences of the reply off by one.
_WAIT_SECONDS = 4
# A message that is interrupted never sends its final batch, so its state
# file stays behind; one untouched for this long belongs to no live message.
_STALE_STATE_SECONDS = 24 * 60 * 60


# Plain classes rather than dataclasses: importing dataclasses would add a
# fifth to the start-up the hook pays for every batch.
class Diagram:
    """A closed Mermaid block that :meth:`StreamRenderer.draw` will draw."""

    def __init__(self, held: list[str], indent: str, end: str = "\n") -> None:
        self.held = held  # the block as written, shown when it cannot be drawn
        self.indent = indent
        self.end = end  # "" when the reply ends on the closing fence's line


class StreamRenderer:
    """Line filter that replaces fenced Mermaid blocks with drawings.

    Feed it text with :meth:`feed` and print what comes back. Lines inside
    a Mermaid fence are held until the fence closes, so a call may return
    less text than it was given, and a later call returns the drawing.
    :meth:`feed` is :meth:`scan` followed by :meth:`draw`; call them apart
    to save the state between them, before the slow part.
    """

    def __init__(
        self,
        width: int | None = None,
        use_ascii: bool = False,
        fence: str = "",
        indent: str = "",
        held: list[str] | None = None,
        carry: str = "",
        other_fence: str = "",
        released: bool = False,
        continued: bool = False,
    ) -> None:
        self.width = width
        self.use_ascii = use_ascii
        # Fence state, kept simple so it survives a round trip through JSON.
        self.fence = fence              # the opening fence's characters, "" when outside
        self.indent = indent
        self.held = [] if held is None else held  # original lines, fence included
        self.carry = carry              # a final batch may end mid-line
        self.other_fence = other_fence  # an open block of another language, passed through unsearched
        # other_fence is a Mermaid block too long to hold. It may never close,
        # so a new Mermaid fence ends it, which CommonMark would not do.
        self.released = released
        # The start of the current line was shown before its end arrived, as
        # a line too long to hold is; the rest of it is passed through.
        self.continued = continued
        self.held_size = sum(len(line) + 1 for line in self.held)  # held's characters, line breaks included

    def feed(self, text: str, final: bool = False) -> str:
        return self.draw(self.scan(text, final))

    def scan(self, text: str, final: bool = False) -> list[str | Diagram]:
        """Take in *text* and return what to show, with its diagrams not yet drawn.

        The state this leaves does not depend on the drawings.
        """
        parts: list[str | Diagram] = []
        text = self.carry + text
        self.carry = ""
        if self.continued:
            rest, newline, text = text.partition("\n")
            parts.append(rest + newline)
            self.continued = not newline
        lines = text.split("\n")
        tail = lines.pop()  # "" when the text ended on a newline
        if tail and final:
            lines.append(tail)
        elif tail:
            self.carry = tail
        for line in lines:
            parts.extend(self._line(line))
        if self.held_size + len(self.carry) > _MAX_HELD_CHARS:
            # A line with no end yet is bounded like a held block: what is
            # held is shown as written, and the rest of the line follows.
            if self.fence:
                parts.extend(self._release())
            parts.append(self.carry)
            self.carry, self.continued = "", True
        if final:
            if self.fence:
                # Message ended inside a fence: show it as Claude wrote it
                parts.extend(line + "\n" for line in self.held)
                self._reset()
            self.other_fence = ""
            self.released = False
            if tail:
                last = parts[-1]
                if isinstance(last, Diagram):
                    last.end = ""
                else:
                    parts[-1] = last[:-1]
        return parts

    def draw(self, parts: list[str | Diagram]) -> str:
        """Join what :meth:`scan` returned, drawing its diagrams."""
        deadline = time.monotonic() + _RENDER_SECONDS
        return "".join(part if isinstance(part, str) else self._show(part, deadline) for part in parts)

    def _line(self, line: str) -> list[str | Diagram]:
        if self.fence:
            inner = unfence(line, self.indent)
            if inner is None:
                # The blockquote holding the fence ended first: it was never a diagram.
                held = self.held
                self._reset()
                return [held_line + "\n" for held_line in held] + self._line(line)
            self.held.append(line)
            self.held_size += len(line) + 1
            if not closes_fence(inner, self.fence):
                if self.held_size > _MAX_HELD_CHARS:
                    return self._release()
                return []
            diagram = Diagram(self.held, self.indent)
            self._reset()
            return [diagram]
        match = OPEN_FENCE.match(line)
        if match and match.group("fence")[0] == "`" and "`" in match.group("info"):
            match = None
        if self.other_fence and not (self.released and match and _is_mermaid(match)):
            # other_fence is the fence after one > per blockquote level around it.
            inner = unfence(line, ">" * self.other_fence.count(">"))
            if inner is not None:
                if closes_fence(inner, self.other_fence.lstrip(">")):
                    self.other_fence = ""
                    self.released = False
                return [line + "\n"]
        self.other_fence = ""
        self.released = False
        if match:
            if _is_mermaid(match):
                self.fence = match.group("fence")
                self.indent = match.group("indent")
                self.held = [line]
                self.held_size = len(line) + 1
                return []
            self.other_fence = ">" * match.group("indent").count(">") + match.group("fence")
        return [line + "\n"]

    def _release(self) -> list[str | Diagram]:
        """Show the held block as written; the rest of it passes through, up to its own closing fence."""
        held, self.released = self.held, True
        self.other_fence = ">" * self.indent.count(">") + self.fence
        self._reset()
        return [held_line + "\n" for held_line in held]

    def _reset(self) -> None:
        self.fence = ""
        self.indent = ""
        self.held = []
        self.held_size = 0

    def _show(self, diagram: Diagram, deadline: float) -> str:
        lines = self._draw(diagram, deadline) or diagram.held
        return "\n".join(lines) + diagram.end

    def _draw(self, diagram: Diagram, deadline: float) -> list[str] | None:
        """Render one diagram before ``deadline``, or None when it cannot be drawn."""
        from . import _layout_width, render

        indent = diagram.indent
        source = "\n".join(unfence(raw, indent).rstrip("\r") for raw in diagram.held[1:-1])
        if not source.strip() or time.monotonic() >= deadline:
            return None
        width = self.width
        # Claude Code sets COLUMNS to the pane width; older versions did not.
        columns = os.environ.get("COLUMNS", "").strip()
        known = width is not None or (columns.isdigit() and int(columns) > 0)
        if width is None:
            width = max(shutil.get_terminal_size((_DEFAULT_WIDTH, 24)).columns - _MARGIN, 20)
        width = max(width - display_width(indent), 20)
        result: list[str] = []

        def run() -> None:
            try:
                draw = partial(render, source, use_ascii=self.use_ascii)
                measure = partial(_layout_width, source)
                result.append(fit_to_width(draw, draw(), width, measure=measure))
            except Exception:
                pass

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        worker.join(deadline - time.monotonic())
        if not result:
            return None
        text = result[0]
        # A drawing wider than the pane wraps into a garble; the source reads better.
        if not text.strip() or (known and max_line_width(text) > width):
            return None
        # A code fence keeps the box characters monospaced and unformatted
        # when the display renders Markdown.
        fence = "```"
        while fence in text:
            fence += "`"
        return [indent + fence] + [indent + ln for ln in text.split("\n")] + [indent + fence]

    def to_json(self) -> str:
        return json.dumps({
            "fence": self.fence, "indent": self.indent, "held": self.held,
            "carry": self.carry, "other_fence": self.other_fence, "released": self.released,
            "continued": self.continued,
        })

    def load(self, data: str) -> None:
        saved = json.loads(data)
        if not isinstance(saved, dict):
            raise ValueError("saved state is not a JSON object")
        held = saved.get("held", [])
        texts = [saved.get(key, "") for key in ("fence", "indent", "carry", "other_fence")]
        if not isinstance(held, list) or not all(isinstance(text, str) for text in texts + held):
            raise ValueError("saved state has the wrong shape")
        self.fence = saved.get("fence", "")
        self.indent = saved.get("indent", "")
        self.held = list(saved.get("held", []))
        self.held_size = sum(len(line) + 1 for line in self.held)
        self.carry = saved.get("carry", "")
        self.other_fence = saved.get("other_fence", "")
        self.released = saved.get("released") is True
        self.continued = saved.get("continued") is True


def _is_mermaid(match: re.Match) -> bool:
    words = match.group("info").split()
    return bool(words) and words[0].lower() == "mermaid"


def _state_dir() -> str | None:
    """Return the folder that holds hook state, or None when it is not private.

    The temp folder is shared between users on Linux, and anyone can create a
    folder there first, then read the state or swap a file for a symlink. So
    on POSIX the folder must be a real directory that this user owns and that
    no one else can open. Windows gives each user their own temp folder.
    """
    getuid = getattr(os, "getuid", None)
    try:
        base = tempfile.gettempdir()
        if getuid is None:
            folder = os.path.join(base, "termaid-claude-hook")
            os.makedirs(folder, exist_ok=True)
            return folder
        folder = os.path.join(base, f"termaid-claude-hook-{getuid()}")
        os.makedirs(folder, mode=0o700, exist_ok=True)
        info = os.lstat(folder)
    except OSError:
        return None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != getuid() or info.st_mode & 0o077:
        return None
    return folder


def _state_path(folder: str, message_id: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", message_id)[:80]
    return os.path.join(folder, safe + ".json")


def _remove_stale_state(folder: str) -> None:
    cutoff = time.time() - _STALE_STATE_SECONDS
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if not entry.name.endswith((".json", ".tmp")) or not entry.is_file(follow_symlinks=False):
                    continue
                try:
                    if entry.stat(follow_symlinks=False).st_mtime < cutoff:
                        os.remove(entry.path)
                except OSError:
                    pass
    except OSError:
        pass


def _batch_index(event: dict) -> int | None:
    index = event.get("index")
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        return None
    return index


def _saved_index(data: str) -> int | None:
    try:
        saved = json.loads(data)
    except ValueError:
        return None
    index = saved.get("next_index") if isinstance(saved, dict) else None
    return index if isinstance(index, int) and not isinstance(index, bool) else None


def _read_state_after(path: str, index: int | None) -> str | None:
    """Return the saved state once the batch before ``index`` has written it.

    After the wait, return whatever is saved. Stop waiting early when a
    later batch has saved, since the state this batch needed is gone.
    """
    deadline = time.monotonic() + _WAIT_SECONDS
    while True:
        try:
            with open(path, encoding="utf-8") as f:
                data = f.read()
        except OSError:
            data = None
        saved_index = _saved_index(data) if data is not None else None
        if index is None or (saved_index is not None and saved_index >= index) or time.monotonic() >= deadline:
            return data
        time.sleep(0.005)


def _write_state(path: str, data: str) -> None:
    """Write through a temp file, so a later call never reads half a file."""
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write(data)
        # Windows will not replace a file that a waiting batch has open for
        # a moment to read it.
        for _ in range(9):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                time.sleep(0.005)
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def run_claude_hook(stdin=None, stdout=None, *, width: int | None = None, use_ascii: bool = False) -> int:
    """Handle one MessageDisplay call: read the batch, print the replacement.

    State is kept per ``message_id`` in a private folder under the temp
    directory so a fence that spans several batches is still drawn. A batch
    that holds lines back returns an empty ``displayContent``; the drawing
    comes with the batch that closes the fence. Any failure prints nothing,
    and Claude Code then shows the original text. That includes a state
    folder that another user could read or write. When the state can't be
    saved, the lines held so far are shown as written.
    """
    # Claude Code sends UTF-8, but sys.stdin decodes with the locale
    # encoding, so read the bytes and let json detect the encoding.
    stdin = stdin or getattr(sys.stdin, "buffer", sys.stdin)
    stdout = stdout or sys.stdout
    try:
        event = json.load(stdin)
    except (ValueError, OSError, RecursionError):
        return 0
    if not isinstance(event, dict) or event.get("hook_event_name") not in (None, "MessageDisplay"):
        return 0
    delta = event.get("delta") or ""
    if not isinstance(delta, str):
        return 0
    message_id = str(event.get("message_id") or "")
    index = _batch_index(event)
    # Without a message_id there is nowhere to keep held lines for the next batch.
    final = bool(event.get("final", True)) or not message_id

    renderer = StreamRenderer(width=width, use_ascii=use_ascii)
    path = None
    if message_id:
        folder = _state_dir()
        if folder is None:
            return 0
        path = _state_path(folder, message_id)
    # A first batch starts afresh: a file already there belongs to an earlier
    # run of the same message id, after an interrupt or a resume.
    saved = _read_state_after(path, index) if path and index != 0 else None
    first_found = _read(path) if path and index == 0 else None
    saved_index = _saved_index(saved) if saved is not None else None
    given_up = _given_up(saved)
    if index == 0 and _given_up(first_found) is not None and _is_recent(path):
        # The first batch itself ran late, after the batches behind it gave up.
        _show(stdout, delta)
        return 0
    # The batch before this one never saved, even after the wait.
    missed = bool(path) and index not in (None, 0) and (saved_index is None or saved_index < index)
    # A later batch stopped waiting for this one and saved its own state.
    overtaken = saved_index is not None and index is not None and saved_index > index

    if missed or given_up is not None:
        # Some batch of this message went on without the state it needed, so
        # from there no batch knows which fences are open. Drawing on would
        # leave the fences of the reply off by one, with code and prose
        # swapped. Every batch from then on shows its text as written.
        left_behind = _left_behind(saved, given_up)
        shown = delta
        if overtaken and _saved_index(left_behind or "") == index:
            # This is the late batch: the state it should have started
            # from was kept for it. It shows what that state held, then
            # its own text, drawing only a block that it closes itself.
            try:
                renderer.load(left_behind)
                shown = renderer.draw(renderer.scan(delta, final=True))
            except ValueError:
                pass
        # The file stays after the final batch: a batch that runs later
        # still has to learn that the message was given up, and to find the
        # state left behind for it. It is removed with the stale ones.
        if not overtaken:
            try:
                _write_state(path, json.dumps({
                    "given_up": True, "next_index": index + 1, "left_behind": left_behind,
                }))
            except OSError:
                pass
        if final:
            _remove_stale_state(folder)
        _show(stdout, shown)
        return 0

    if saved is not None and not overtaken:
        try:
            renderer.load(saved)
        except ValueError:
            pass

    # The state is saved before any diagram is drawn, so the next batch
    # never waits for a drawing.
    parts = renderer.scan(delta, final=final)

    if path:
        holding = renderer.fence or renderer.other_fence or renderer.carry
        # The next batch waits for this one's state, so it is saved even when nothing is held.
        if final or (index is None and not holding):
            try:
                os.remove(path)
            except OSError:
                pass
            if final:
                _remove_stale_state(folder)
        elif overtaken:
            # No batch will resume from this one, so show what it holds as written.
            parts += renderer.scan("", final=True)
        else:
            try:
                state = json.loads(renderer.to_json())
                if index is not None:
                    state["next_index"] = index + 1
                now = _read(path) if index == 0 else None
                if now is not None and now != first_found and (_saved_index(now) or 0) > 0:
                    # A first batch that ran late: the batches after it have
                    # saved since it started. Their state stays, and what
                    # this one holds is shown as written.
                    parts += renderer.scan("", final=True)
                else:
                    _write_state(path, json.dumps(state))
            except OSError:
                # The next batch would resume from an older saved state, so
                # show what is held as written and drop that state.
                parts += renderer.scan("", final=True)
                try:
                    os.remove(path)
                except OSError:
                    pass

    _show(stdout, renderer.draw(parts))
    return 0


def _show(stdout, shown: str) -> None:
    json.dump({"hookSpecificOutput": {"hookEventName": "MessageDisplay", "displayContent": shown}}, stdout)
    stdout.write("\n")


def _read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def _is_recent(path: str) -> bool:
    """Whether the state file was written by this run of the message, not one before an interrupt or a resume."""
    try:
        return time.time() - os.stat(path).st_mtime < 60
    except OSError:
        return False


def _given_up(saved: str | None) -> dict | None:
    """The saved state when it says a batch gave up on drawing this message."""
    try:
        state = json.loads(saved) if saved else None
    except ValueError:
        return None
    return state if isinstance(state, dict) and state.get("given_up") is True else None


def _left_behind(saved: str | None, given_up: dict | None) -> str | None:
    """The last state a batch saved before one gave up, kept for the late batch that should have read it."""
    if given_up is not None:
        kept = given_up.get("left_behind")
        return kept if isinstance(kept, str) else None
    return saved
