# termaid for Claude Code

This plugin draws the Mermaid diagrams in Claude's replies as text diagrams, in place. They are fitted to the width of your terminal. Only the display changes. The transcript keeps the Mermaid source.

## Install

Run this in Claude Code 2.1.275 or later:

```
/plugin install termaid --marketplace fasouto/termaid
```

On older versions, run `/plugin marketplace add fasouto/termaid` first, then `/plugin install termaid@termaid`.

## Skill

The `/termaid:mermaid` skill draws diagrams that live in files, Markdown documents and PR descriptions.

## What it runs

The plugin has two hooks. A SessionStart hook prints a short note at the start of each session that tells Claude to write diagrams as `mermaid` blocks, which types termaid draws, and to keep them narrow. It only reads a text file bundled with the plugin; set `TERMAID_SESSION_HINT=off` to turn it off. A MessageDisplay hook draws the blocks. That hook runs `python3`, or `python` when `python3` fails, on the copy of termaid bundled in `lib/`. It runs locally and uses no network access.

The hook keeps a small state file for each message in a private folder under the system temp directory. This lets it draw a diagram that is split across several streamed batches.

## Requirements

You need Python 3.9 or later, available as `python3` or `python`. macOS and most Linux systems include it. Without it the plugin does nothing, and replies show as written. On Windows the hook also needs Git Bash, which Claude Code then uses to run hooks. Windows support is untested.

## Source

The `lib/` folder is generated from https://github.com/fasouto/termaid by each release. Send changes there, not to this branch.

## License

MIT
