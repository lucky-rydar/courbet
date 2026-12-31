# Design

One `courbet` command (Python, Typer, installed with uv) replaces the loose shell scripts.

- **Profiles** (`profiles/*.yaml`) name the code sources (pinned git or local path), kernel
  patches and config, and the userspace. They can extend one another. `local.yaml` holds
  what is personal to one machine.
- **Userspace** is one `name` (`debian-trixie`) plus extra `packages`. The tool decides the
  rest. A new distribution is a builder script and an entry in `courbet/userspace`; a
  hand-made userspace can become another kind of builder. Neither is designed yet.
- **Local sources are never modified.** Fetched ones are patched, repeatably.
- **Output**: a spinner with a short indented log window; `-V` for everything; full logs on disk.
- Not done on purpose: other distributions, a graphical installer, storing secrets.
