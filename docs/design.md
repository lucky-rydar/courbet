# Design

A `courbet` command (Python, Typer, installed with uv) that builds and flashes. It does not
manage the running phone.

- **Profiles** are directories with `profile.yaml` plus their patches and config fragments.
  Built-in ones ship in the package, so installing from git is enough; `./profiles/` in the
  workspace adds more. A profile can extend another. It is always named on the command line.
- **Workspace** is the current directory: `src/`, `out/`, `local.yaml`, own `profiles/`.
- **Userspace** is one `name` (`debian-trixie`) plus extra `packages`. A new distribution is
  a builder script and an entry in `courbet/userspace`. Not designed further yet.
- **Local sources are never modified.** Fetched ones are patched, repeatably.
- **Output**: a spinner with a short indented log window; `-V` for everything.
