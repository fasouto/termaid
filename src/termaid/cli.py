"""CLI entry point for termaid."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from typing import NoReturn

from .utils import display_width, fit_to_width, max_line_width


def _get_version() -> str:
    """Get version from package metadata, falling back to the source version."""
    try:
        from importlib.metadata import version
        return version("termaid")
    except Exception:
        from termaid import __version__
        return __version__


class _VersionAction(argparse._VersionAction):
    """``--version`` that looks the version up only when asked.

    importlib.metadata takes longer to import than the rest of the Claude
    hook's start-up, which runs for every batch of every reply.
    """

    def __call__(self, parser, namespace, values, option_string=None):
        self.version = f"%(prog)s {_get_version()}"
        super().__call__(parser, namespace, values, option_string)


class _ArgumentParser(argparse.ArgumentParser):
    diagnostics_format = "text"

    def error(self, message: str) -> NoReturn:
        if self.diagnostics_format == "json":
            from .diagnostics import Diagnostic
            Diagnostic("invalid_arguments", message, exit_code=2).emit("json")
            self.exit(2)
        super().error(message)


def _report(
    args: argparse.Namespace,
    code: str,
    message: str,
    *,
    exit_code: int = 1,
    severity: str = "error",
    **details: str | int,
) -> int:
    """Print a diagnostic in the format chosen by --diagnostics-format."""
    from .diagnostics import Diagnostic

    diagnostic = Diagnostic(code, message, exit_code=exit_code, severity=severity, details=details)
    return diagnostic.emit(args.diagnostics_format)


def _plain(result) -> str:
    """Plain-text view of a render result (str, rich.text.Text or StyledDocument)."""
    if isinstance(result, dict):
        return "\n".join("".join(chunk["text"] for chunk in line) for line in result["lines"])
    return getattr(result, "plain", result)


def _auto_fit(
    result,
    source: str,
    args: argparse.Namespace,
    render_fn,
    target_width: int | None = None,
):
    """Fit the diagram to the target width, warning when it still does not fit.

    target_width: explicit width limit (from --width), or None to use
    terminal width.  Disabled when --no-auto-fit is set or output is
    not a terminal (unless --width is explicitly given).
    """
    if target_width is None:
        if args.no_auto_fit or not sys.stdout.isatty():
            return result
        target_width = shutil.get_terminal_size().columns

    def render(**overrides):
        return render_fn(
            source,
            use_ascii=args.ascii,
            padding_y=args.padding_y,
            rounded_edges=not args.sharp_edges,
            inline_edge_labels=args.inline_edge_labels,
            arrow_style=args.arrow_style,
            **overrides,
        )

    from . import _layout_width

    def measure(**overrides):
        return _layout_width(
            source, padding_y=args.padding_y, inline_edge_labels=args.inline_edge_labels, **overrides,
        )

    result = fit_to_width(
        render, result, target_width, gap=args.gap, padding_x=args.padding_x, plain=_plain, measure=measure,
    )

    actual_width = max_line_width(_plain(result))
    if actual_width > target_width and not args.strict_width:
        _report(
            args,
            "width_exceeded",
            f"diagram is {actual_width} cols wide but target is {target_width}. "
            f"Try: less -S, or use 'graph TD' for vertical layout.",
            exit_code=0,
            severity="warning",
            actual_width=actual_width,
            max_width=target_width,
        )

    return result


def _read_source(args: argparse.Namespace) -> str | None:
    """Read diagram source from file or stdin. Returns None on error."""
    if args.file and args.file != "-":
        try:
            with open(args.file, encoding="utf-8") as f:
                return f.read()
        except FileNotFoundError:
            _report(args, "input_missing", f"File not found: {args.file}", path=args.file)
            return None
        except (OSError, UnicodeDecodeError) as e:
            _report(args, "input_missing", f"Error reading file: {e}", path=args.file)
            return None
    elif args.file == "-" or not sys.stdin.isatty():
        try:
            return sys.stdin.read()
        except UnicodeDecodeError as e:
            _report(args, "input_missing", f"Error reading input: {e}")
            return None
    else:
        _report(
            args,
            "input_missing",
            "No input provided. Pass a file or pipe input.\n"
            "Usage: termaid diagram.mmd\n"
            "       echo 'graph LR; A-->B' | termaid",
        )
        return None


def _why_empty(source: str) -> str:
    from . import type_problem

    problem = type_problem(source)
    return "nothing to draw" if problem is None else problem[0].lower() + problem[1:].rstrip(".")


def _use_color(args: argparse.Namespace) -> bool:
    """Determine whether to use color output, respecting NO_COLOR."""
    if args.theme is None:
        return False
    if os.environ.get("NO_COLOR") is not None:
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    """Main CLI entry point."""
    try:
        status = _main(argv)
        sys.stdout.flush()
    except BrokenPipeError:
        # The reader left, as `head` does. Without this, Python reports the
        # unwritten output again when it flushes stdout at exit.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 1
    return status


def _main(argv: list[str] | None) -> int:
    # Pipes and redirects use the locale encoding, which on Windows is a
    # code page that cannot encode box-drawing characters.
    # A stream that is not a text file, or was already read, keeps its own.
    for stream in (sys.stdin, sys.stdout):
        try:
            stream.reconfigure(encoding="utf-8", errors=stream.errors)
        except (AttributeError, OSError, ValueError):
            pass

    # Read --diagnostics-format first, so argument errors honour it too.
    pre_parser = argparse.ArgumentParser(add_help=False)
    pre_parser.add_argument("--diagnostics-format", default="text")
    diagnostics_format = pre_parser.parse_known_args(argv)[0].diagnostics_format

    parser = _ArgumentParser(
        prog="termaid",
        description="Render Mermaid diagrams as Unicode art in the terminal",
    )
    parser.diagnostics_format = diagnostics_format
    parser.add_argument(
        "file",
        nargs="?",
        help="Mermaid diagram file (.mmd). Reads from stdin if not provided.",
    )
    parser.add_argument(
        "--ascii",
        action="store_true",
        help="Use ASCII characters instead of Unicode box-drawing",
    )
    parser.add_argument(
        "--padding-x",
        type=int,
        default=4,
        help="Horizontal padding inside node boxes (default: 4)",
    )
    parser.add_argument(
        "--padding-y",
        type=int,
        default=0,
        help="Vertical padding inside node boxes (default: 0). Use 2 for taller boxes.",
    )
    parser.add_argument(
        "--arrow-style",
        choices=("pointer", "triangle", "outline"),
        default="pointer",
        help="Arrowheads: pointer (default, ► ◄ ▼ ▲), triangle (▶ ◀ ▼ ▲) or outline (▷ ◁ ▽ △). See --arrow-styles",
    )
    parser.add_argument(
        "--gap",
        type=int,
        default=4,
        help="Space between nodes (default: 4). Use 1 or 2 for compact diagrams.",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=None,
        help="Max output width. Re-renders with smaller gap/padding, then wraps labels, if exceeded.",
    )
    parser.add_argument(
        "--strict-width",
        action="store_true",
        help="Exit with status 2 instead of a warning when the output is still wider than --width.",
    )
    parser.add_argument(
        "--max-height",
        type=int,
        default=None,
        metavar="ROWS",
        help="Exit with status 2 when the output has more than ROWS lines. "
             "A check on the final output, not a fitting target.",
    )
    parser.add_argument(
        "--sharp-edges",
        action="store_true",
        help="Use sharp corners on edge turns instead of rounded",
    )
    parser.add_argument(
        "--theme",
        default=None,
        choices=["default", "terra", "neon", "mono", "amber", "phosphor",
                 "gruvbox", "monokai", "dracula", "nord", "solarized"],
        help="Color theme. Requires 'rich' package (pip install termaid[rich]).",
    )
    parser.add_argument(
        "--tui",
        action="store_true",
        help="Launch interactive TUI viewer. Requires 'textual' (pip install termaid[tui]).",
    )
    parser.add_argument(
        "--no-auto-fit",
        action="store_true",
        help="Disable automatic compaction when diagram exceeds terminal width",
    )
    parser.add_argument(
        "--inline-edge-labels",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Write each flowchart edge label into a gap of its own line, as in ──yes──► "
             "(default). --no-inline-edge-labels puts labels beside their lines instead.",
    )
    parser.add_argument(
        "--format",
        dest="output_format",
        default="text",
        choices=["text", "styled-json"],
        help="Output format. styled-json prints one JSON document of text "
             "chunks tagged with style keys, for editors and other tools.",
    )
    parser.add_argument(
        "--diagnostics-format",
        default="text",
        choices=["text", "json"],
        help="Print errors and warnings on stderr as text or as JSON lines.",
    )
    parser.add_argument(
        "-o", "--output",
        default=None,
        metavar="FILE",
        help="Write output to file instead of stdout",
    )
    parser.add_argument(
        "--show-ids",
        action="store_true",
        help="Show node IDs alongside labels (e.g. 'A: Start') for debugging.",
    )
    parser.add_argument(
        "--json",
        default=None,
        metavar="TYPE",
        choices=["treemap", "pie", "mindmap", "flowchart", "xychart"],
        help="Read JSON/tabular data from stdin and render as TYPE (treemap, pie, mindmap, flowchart).",
    )
    parser.add_argument(
        "--markdown",
        action="store_true",
        help="Read a Markdown document and render each ```mermaid block in place.",
    )
    parser.add_argument(
        "--claude-hook",
        action="store_true",
        help="Run as a Claude Code MessageDisplay hook: read one batch of the "
             "response as JSON on stdin and draw its Mermaid blocks in place.",
    )
    parser.add_argument(
        "--arrow-styles",
        action="store_true",
        help="List available arrowhead styles and exit.",
    )
    parser.add_argument(
        "--themes",
        action="store_true",
        help="List available color themes and exit.",
    )
    parser.add_argument(
        "--demo",
        nargs="?",
        const="all",
        default=None,
        metavar="TYPE",
        help="Render sample diagrams. Use 'all' or a type name (flowchart, sequence, etc.).",
    )
    parser.add_argument("--version", action=_VersionAction)

    args = parser.parse_args(argv)
    styled = args.output_format == "styled-json"

    if styled and (args.claude_hook or args.tui or args.markdown):
        return _report(
            args,
            "invalid_arguments",
            "--format styled-json cannot be combined with --claude-hook, --tui or --markdown.",
            exit_code=2,
        )

    if args.claude_hook:
        from .claude_hook import run_claude_hook
        return run_claude_hook(width=args.width, use_ascii=args.ascii)

    if args.themes:
        return _list_themes()

    if args.arrow_styles:
        return _list_arrow_styles()

    for flag, value in (("--padding-x", args.padding_x), ("--padding-y", args.padding_y), ("--gap", args.gap)):
        if value < 0:
            return _report(args, "invalid_arguments", f"{flag} must not be negative.", exit_code=2)

    if args.width is not None and args.width < 1:
        return _report(args, "invalid_arguments", "--width must be positive.", exit_code=2)

    if args.demo is not None:
        return _run_demo(args)

    if args.markdown and (args.json or args.tui):
        return _report(args, "invalid_arguments", "--markdown cannot be combined with --json or --tui.", exit_code=2)
    if args.strict_width and args.width is None:
        return _report(args, "invalid_arguments", "--strict-width requires --width.", exit_code=2)
    if args.max_height is not None and args.max_height < 1:
        return _report(args, "invalid_arguments", "--max-height must be positive.", exit_code=2)

    # Read input
    source = _read_source(args)
    if source is None:
        return 1

    # Markdown keeps its leading lines, so warnings report true line numbers.
    source = source.rstrip() if args.markdown else source.strip()
    if not source.strip():
        return _report(args, "input_empty", "Empty input.")

    # JSON ingest: convert structured data to Mermaid syntax
    if args.json:
        try:
            from .ingest import json_to_mermaid
            source = json_to_mermaid(source, args.json)
        except Exception as e:
            return _report(args, "input_conversion_failed", f"Error converting JSON to {args.json}: {e}")

    # TUI mode
    if args.tui:
        return _run_tui(source, args)

    # Render
    from termaid import render, render_rich, render_styled

    use_color = not styled and _use_color(args)
    if use_color:
        try:
            import rich  # noqa: F401
        except ImportError:
            return _report(
                args,
                "dependency_missing",
                "'rich' package required for --theme. Install with: pip install termaid[rich]",
                dependency="rich",
            )

    if styled:
        render_fn = render_styled
    elif use_color:
        def render_fn(src: str, **kwargs):
            return render_rich(src, theme=args.theme or "default", **kwargs)
    else:
        render_fn = render

    try:
        if args.markdown:
            result = _render_markdown(source, args, render_fn, use_color)
        else:
            result = _render_one(source, args, render_fn, target_width=args.width)
            if not _plain(result).strip():
                from . import type_problem
                return _report(args, "render_empty", type_problem(source) or "Input produced no renderable diagram.")

        failed = _check_output(_plain(result), args)
        if failed is not None:
            return failed

        if use_color:
            if args.output:
                try:
                    with open(args.output, "w", encoding="utf-8") as f:
                        _print_rich(result, f)
                except OSError as e:
                    return _report(args, "output_write_failed", f"Error writing to {args.output}: {e}", path=args.output)
            else:
                _print_rich(result)
        else:
            if styled:
                result = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
            if args.output:
                try:
                    with open(args.output, "w", encoding="utf-8") as f:
                        f.write(result + "\n")
                except OSError as e:
                    return _report(args, "output_write_failed", f"Error writing to {args.output}: {e}", path=args.output)
            else:
                print(result)
    except BrokenPipeError:
        raise
    except Exception as e:
        return _report(args, "render_failed", f"Error rendering diagram: {e}")

    return 0


def _print_rich(result, file=None) -> None:
    """Print a coloured drawing. A drawing is never wrapped, whatever the console width."""
    from rich.console import Console

    Console(file=file, force_terminal=True if file else None, soft_wrap=True).print(result)


def _check_output(text: str, args: argparse.Namespace) -> int | None:
    """Apply --strict-width and --max-height to the final output; 2 when violated."""
    width = max_line_width(text)
    height = len(text.split("\n"))
    if args.strict_width and width > args.width:
        # In a Markdown document the widest line may be prose, so name it.
        what = "diagram"
        if args.markdown:
            line = next(i for i, row in enumerate(text.split("\n"), 1) if max_line_width(row) == width)
            what = f"line {line} of the output"
        return _report(
            args, "width_exceeded",
            f"{what} is {width} cols wide but target is {args.width}.",
            exit_code=2, actual_width=width, max_width=args.width,
        )
    if args.max_height is not None and height > args.max_height:
        return _report(
            args, "height_exceeded",
            f"diagram exceeds {args.max_height} output rows.",
            exit_code=2, actual_height=height, max_height=args.max_height,
        )
    return None


def _render_one(
    source: str, args: argparse.Namespace, render_fn, target_width: int | None, line: int | None = None,
):
    """Render one diagram with the CLI's options, fitted to target_width.

    What the parser left out or changed is reported as warnings; *line* is
    where the diagram starts in a Markdown document.
    """
    from . import _warnings

    for warning in _warnings(source):
        if line is None:
            _report(args, "diagram_warning", warning, exit_code=0, severity="warning")
        else:
            _report(
                args, "diagram_warning", f"diagram at line {line}: {warning}",
                exit_code=0, severity="warning", line=line,
            )
    if args.show_ids:
        source = _apply_show_ids(source)
    result = render_fn(
        source,
        use_ascii=args.ascii,
        padding_x=args.padding_x,
        padding_y=args.padding_y,
        rounded_edges=not args.sharp_edges,
        gap=args.gap,
        inline_edge_labels=args.inline_edge_labels,
        arrow_style=args.arrow_style,
    )
    return _auto_fit(result, source, args, render_fn=render_fn, target_width=target_width)


def _render_markdown(text: str, args: argparse.Namespace, render_fn, use_color: bool):
    """Render every Mermaid block in a Markdown document, in place.

    Text outside the blocks is passed through unchanged. A diagram nested in
    a list item keeps the item's indentation. A block that fails to render is
    shown as its original source, with a warning on stderr, so one bad
    diagram does not lose the rest of the document. That includes a block
    that renders to nothing, which is what unrecognised input produces.
    """
    from .markdown import split_markdown

    if args.width is not None:
        width = args.width
    elif args.no_auto_fit or not sys.stdout.isatty():
        width = None
    else:
        width = shutil.get_terminal_size().columns

    pieces = []
    for seg in split_markdown(text):
        if not seg.is_mermaid:
            pieces.append(seg.text)
            continue
        target = None if width is None else max(width - display_width(seg.indent), 1)
        try:
            drawn = _render_one(seg.text, args, render_fn, target, seg.line)
        except Exception as e:
            failure = ("render_failed", str(e))
        else:
            failure = None if _plain(drawn).strip() else ("render_empty", _why_empty(seg.text))
        if failure is None:
            pieces.append(_indent(drawn, seg.indent))
            continue
        code, reason = failure
        _report(
            args,
            code,
            f"could not render the diagram at line {seg.line}: {reason}",
            exit_code=0,
            severity="warning",
            line=seg.line,
        )
        pieces.append(seg.raw)

    if not use_color:
        return "\n".join(pieces)

    from rich.text import Text
    return Text("\n").join(p if isinstance(p, Text) else Text(p) for p in pieces)


def _indent(result, indent: str):
    """Prefix every line of a render result (str or rich.text.Text)."""
    if not indent:
        return result
    if isinstance(result, str):
        return "\n".join(indent + line for line in result.split("\n"))
    from rich.text import Text
    return Text("\n").join(Text(indent) + line for line in result.split("\n", allow_blank=True))


def _run_tui(source: str, args: argparse.Namespace) -> int:
    """Launch the TUI viewer."""
    try:
        from rich.text import Text
        from textual.app import App, ComposeResult
        from textual.widgets import Static
        from termaid import render as _render
    except ImportError:
        return _report(
            args,
            "dependency_missing",
            "'textual' package required for --tui. Install with: pip install termaid[tui]",
            dependency="textual",
        )

    class DiagramApp(App):
        CSS = "Static { width: auto; height: auto; }"

        def compose(self) -> ComposeResult:
            # Text, not str: Static reads a str as markup.
            yield Static(Text(_render(
                source,
                use_ascii=args.ascii,
                padding_x=args.padding_x,
                padding_y=args.padding_y,
                rounded_edges=not args.sharp_edges,
                gap=args.gap,
                arrow_style=args.arrow_style,
            )))

    DiagramApp().run()
    return 0


def _apply_show_ids(source: str) -> str:
    """Rewrite flowchart source so node labels include their IDs.

    For each node where label != id, appends a node definition line
    ``ID["ID: Label"]`` to the source so the parser picks up the new label.
    Non-flowchart diagrams are returned unchanged.
    """
    from termaid import _prepare_source, _skip_directives, _typed

    text = _typed(_skip_directives(_prepare_source(source)))
    if not text or text.split(None, 1)[0].split("-", 1)[0].rstrip(":;").lower() not in ("graph", "flowchart"):
        return source
    try:
        from termaid.parser.flowchart import parse_flowchart
        graph = parse_flowchart(text)
    except Exception:
        return source

    # Build rewrite lines for nodes where label differs from ID
    extra_lines: list[str] = []
    for nid, node in graph.nodes.items():
        if node.label != nid:
            # Escape quotes in the combined label
            safe_label = f"{nid}: {node.label}".replace('"', "'")
            extra_lines.append(f'  {nid}["{safe_label}"]')

    if not extra_lines:
        return source

    # Insert the redefinitions right after the graph/flowchart header line.
    lines = text.split("\n")
    return lines[0] + "\n" + "\n".join(extra_lines) + "\n" + "\n".join(lines[1:])



def _list_themes() -> int:
    """List available color themes."""
    themes = [
        ("default",   "text",  "Cyan nodes, yellow arrows, white labels"),
        ("terra",     "text",  "Warm earth tones (browns, oranges)"),
        ("neon",      "text",  "Magenta nodes, green arrows, cyan edges"),
        ("mono",      "text",  "White/gray monochrome"),
        ("amber",     "text",  "Amber/gold CRT-style"),
        ("phosphor",  "text",  "Green phosphor terminal"),
        ("gruvbox",   "solid", "Gruvbox dark palette"),
        ("monokai",   "solid", "Monokai dark with pink/green accents"),
        ("dracula",   "solid", "Dracula purple/pink/green palette"),
        ("nord",      "solid", "Nord muted blue/cyan arctic palette"),
        ("solarized", "solid", "Solarized dark blue/yellow/cyan"),
    ]
    for name, kind, desc in themes:
        tag = f"[{kind}]"
        print(f"  {name:12s} {tag:8s} {desc}")
    return 0



def _list_arrow_styles() -> int:
    """List available arrowhead styles."""
    from .renderer.charset import ARROW_STYLES

    descriptions = {
        "pointer": "Pointers (default)",
        "triangle": "Solid triangles, matching the up and down arrows",
        "outline": "Open triangles",
    }
    for name, (right, left, down, up) in ARROW_STYLES.items():
        print(f"  {name:10s} {right} {left} {down} {up}   {descriptions.get(name, '')}")
    return 0

_DEMO_SOURCES = {
    "flowchart": ("Flowchart", "graph TD\n  A[Start] --> B{Decision}\n  B -->|Yes| C[Process]\n  B -->|No| D[End]\n  C --> D"),
    "sequence": ("Sequence diagram", "sequenceDiagram\n  Client->>Server: GET /api\n  Server->>DB: SELECT\n  DB-->>Server: rows\n  Server-->>Client: 200 JSON"),
    "class": ("Class diagram", "classDiagram\n  class Animal {\n    +String name\n    +makeSound()\n  }\n  class Dog {\n    +fetch()\n  }\n  Animal <|-- Dog"),
    "er": ("ER diagram", "erDiagram\n  CUSTOMER ||--o{ ORDER : places\n  ORDER ||--|{ ITEM : contains"),
    "state": ("State diagram", "stateDiagram-v2\n  [*] --> Idle\n  Idle --> Running : start\n  Running --> Done : complete\n  Done --> [*]"),
    "block": ("Block diagram", "block-beta\n  columns 3\n  Frontend API Database"),
    "git": ("Git graph", "gitGraph\n  commit\n  branch develop\n  commit\n  commit\n  checkout main\n  merge develop\n  commit"),
    "pie": ("Pie chart", 'pie title Languages\n  "Python" : 45\n  "Go" : 30\n  "Rust" : 25'),
    "treemap": ("Treemap", 'treemap-beta\n  "Backend"\n    "API": 35\n    "Auth": 15\n  "Frontend"\n    "React": 30\n    "CSS": 10'),
    "treeview": ("Tree view", "treeView-beta\n  src/\n    cli.py ## the command line\n    parser/\n      flowchart.py\n  README.md"),
    "mindmap": ("Mindmap", "mindmap\n  Project\n    Design\n      Wireframes\n      Mockups\n    Development\n      Frontend\n      Backend\n    Testing"),
    "timeline": ("Timeline", "timeline\n    title Roadmap\n    section Q1\n        Research : Analysis\n        Design : Wireframes\n    section Q2\n        Build : Frontend, Backend\n        Launch : Beta"),
    "kanban": ("Kanban", "kanban\n    Todo\n        Design homepage\n        Fix login bug\n    In Progress\n        API integration\n    Done\n        Project setup"),
    "journey": ("User journey", "journey\n    title My working day\n    section Go to work\n        Make tea: 5: Me\n        Go upstairs: 3: Me\n        Do work: 1: Me, Cat\n    section Go home\n        Go downstairs: 5: Me\n        Sit down: 5: Me"),
    "xychart": ("XY chart", 'xychart-beta\n    title "Monthly Revenue"\n    x-axis [Jan, Feb, Mar, Apr, May, Jun]\n    y-axis "Revenue (k)"\n    bar [12, 18, 25, 20, 30, 35]'),
    "quadrant": ("Quadrant chart", 'quadrantChart\n    title Priority Matrix\n    x-axis Low Effort --> High Effort\n    y-axis Low Impact --> High Impact\n    quadrant-1 Do First\n    quadrant-2 Schedule\n    quadrant-3 Delegate\n    quadrant-4 Eliminate\n    Task A: [0.3, 0.8]\n    Task B: [0.8, 0.9]\n    Task C: [0.2, 0.2]'),
}


def _run_demo(args: argparse.Namespace) -> int:
    """Render sample diagrams."""
    demo_type = args.demo.lower()
    if demo_type == "all":
        keys = list(_DEMO_SOURCES.keys())
    elif demo_type in _DEMO_SOURCES:
        keys = [demo_type]
    else:
        return _report(
            args,
            "invalid_arguments",
            f"Unknown demo type: {demo_type}\nAvailable: all, {', '.join(_DEMO_SOURCES.keys())}",
            exit_code=2,
        )

    from termaid import render, render_rich

    use_color = _use_color(args)
    if use_color:
        try:
            import rich  # noqa: F401
        except ImportError:
            use_color = False

    def render_fn(src: str, **kwargs):
        if use_color:
            return render_rich(src, theme=args.theme, **kwargs)
        return render(src, **kwargs)

    for key in keys:
        title, source = _DEMO_SOURCES[key]
        print(f"=== {title} ===")
        drawn = _render_one(source, args, render_fn, target_width=args.width)
        if use_color:
            _print_rich(drawn)
        else:
            print(drawn)
        print()

    return 0


if __name__ == "__main__":
    sys.exit(main())
