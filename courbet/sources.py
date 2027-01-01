"""Fetch pinned git sources and patch the kernel tree. Safe to run repeatedly."""
import subprocess
from pathlib import Path

from .config import ConfigError, Profile, Source
from .ui import Runner, console


def _git(tree: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(tree), *args], capture_output=True, text=True)


def fetch(profile: Profile, source: Source, runner: Runner, reset: bool = False) -> None:
    tree = source.directory(profile.root)
    if source.path:
        if not tree.is_dir():
            raise ConfigError(f"source '{source.name}': no such directory: {tree}")
        console.print(f"[green]✓[/] {source.name}  [dim]local: {tree}[/]")
        return
    if not (tree / ".git").exists():
        tree.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", str(tree)], check=True)
        _git(tree, "remote", "add", "origin", source.git)
    head = _git(tree, "rev-parse", "HEAD").stdout.strip()
    wanted = _git(tree, "rev-parse", "--verify", "-q", f"{source.ref}^{{commit}}").stdout.strip()
    if reset and head:
        runner.step(f"reset {source.name}", ["git", "-C", tree, "reset", "--hard"])
        runner.step(f"clean {source.name}", ["git", "-C", tree, "clean", "-fd"])
    if head and head == wanted:
        console.print(f"[green]✓[/] {source.name}  [dim]{head[:9]}[/]")
        return
    if head and _git(tree, "status", "--porcelain", "--untracked-files=no").stdout:
        raise ConfigError(f"{tree} has local changes and is not at {source.ref[:9]}; "
                          "`courbet fetch -p <profile> --reset` discards them")
    runner.step(f"download {source.name}",
                ["git", "-C", tree, "fetch", "--progress", "--depth", "1", source.git, source.ref])
    runner.step(f"check out {source.name}", ["git", "-C", tree, "checkout", "--detach", "FETCH_HEAD"])


def apply_patch(tree: Path, patch: Path) -> bool:
    """Apply a patch; return False if it is already there."""
    if _git(tree, "apply", "--reverse", "--check", str(patch)).returncode == 0:
        return False
    done = _git(tree, "apply", str(patch))
    if done.returncode != 0:
        raise ConfigError(f"{patch.name} does not apply:\n{done.stderr.strip()}\n"
                          "`courbet fetch -p <profile> --reset` restores a clean tree")
    return True


def patch_tree(tree: Path, patches: list[Path], appends: list[tuple[Path, Path]]) -> int:
    """Apply patches, then append files; return how many changes were new.

    Appended text is taken off first: a patch touching the end of such a file
    would otherwise no longer be recognised as applied.
    """
    present = 0
    for target, extra in appends:
        body, addition = target.read_text(), extra.read_text()
        if addition in body:
            present += 1
            target.write_text(body.replace(addition, ""))
    applied = sum(apply_patch(tree, p) for p in patches)
    for target, extra in appends:
        target.write_text(target.read_text() + extra.read_text())
    return applied + len(appends) - present


def patch_kernel(profile: Profile) -> None:
    kernel = profile.kernel
    source = profile.source(kernel.source)
    if source.path:
        console.print("[yellow]![/] local kernel tree: patches are not applied")
        return
    tree = source.directory(profile.root)
    patches = [p for ref in kernel.patches for p in profile.resolve(ref) if p.name not in kernel.exclude]
    appends = [(tree / target, extra)
               for target, refs in kernel.append.items() for ref in refs for extra in profile.resolve(ref)]
    applied = patch_tree(tree, patches, appends)
    console.print(f"[green]✓[/] patches  [dim]{applied} applied, "
                  f"{len(patches) + len(appends) - applied} already there[/]")


def fetch_all(profile: Profile, runner: Runner, reset: bool = False) -> None:
    for source in profile.sources.values():
        fetch(profile, source, runner, reset)
    patch_kernel(profile)
