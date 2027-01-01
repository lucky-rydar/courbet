"""Run long commands behind a spinner and a small scrolling log window."""
import re
import subprocess
import time
from collections import deque
from pathlib import Path

from rich.console import Console, Group
from rich.live import Live
from rich.spinner import Spinner
from rich.text import Text

console = Console(highlight=False)
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[@-_]")
INDENT = "    "


class StepFailed(Exception):
    pass


def clean(line: str) -> str:
    line = ANSI.sub("", line).replace("\t", "    ")
    return "".join(c for c in line if c.isprintable())


def lines(stream):
    """Split on newlines and carriage returns, so progress output shows up live."""
    buf = b""
    while chunk := stream.read1(4096):
        *done, buf = re.split(rb"[\r\n]", buf + chunk)
        yield from (d.decode(errors="replace") for d in done if d)
    if buf:
        yield buf.decode(errors="replace")


def _elapsed(since: float) -> str:
    s = time.monotonic() - since
    return f"{s:.1f}s" if s < 60 else f"{int(s // 60)}m {int(s % 60):02d}s"


class _Window:
    def __init__(self, title: str, height: int):
        self.title, self.start = title, time.monotonic()
        self.tail = deque(maxlen=height)
        self.spinner = Spinner("dots", style="cyan")

    def __rich__(self):
        self.spinner.update(text=Text.assemble((self.title, "bold"), "  ", (_elapsed(self.start), "dim")))
        rows = [Text(INDENT + l, style="dim", no_wrap=True, overflow="ellipsis") for l in list(self.tail)]
        return Group(self.spinner, *rows)


class Runner:
    def __init__(self, verbose: bool = False, log_dir: Path | None = None, height: int = 8):
        self.verbose, self.log_dir, self.height = verbose, log_dir, height

    def step(self, title: str, cmd: list, *, cwd=None, env=None, input: str | None = None) -> None:
        """`input` is written to the command's stdin and never shown or logged."""
        cmd = [str(c) for c in cmd]
        log = None
        if self.log_dir:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            log = self.log_dir / (re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") + ".log")
        window = _Window(title, self.height)
        everything = deque(maxlen=40)
        out = log.open("w") if log else None
        try:
            proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL if input is None else subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if input is not None:
                try:
                    proc.stdin.write(input.encode())
                    proc.stdin.close()
                except BrokenPipeError:
                    pass
        except OSError as e:
            raise StepFailed(f"{title}: cannot run {cmd[0]}: {e.strerror}")
        live = None
        if self.verbose:
            console.print(Text.assemble(("● ", "cyan"), (title, "bold")))
        else:
            live = Live(window, console=console, refresh_per_second=12, transient=True)
            live.start()
        try:
            for raw in lines(proc.stdout):
                line = clean(raw)
                if out:
                    out.write(line + "\n")
                window.tail.append(line)
                everything.append(line)
                if self.verbose:
                    console.print(Text(INDENT + line), soft_wrap=True)
            code = proc.wait()
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait()
            if live:
                live.stop()
            if out:
                out.close()
        took = (_elapsed(window.start), "dim")
        if code == 0:
            console.print(Text.assemble(("✓ ", "green"), title, "  ", took))
            return
        console.print(Text.assemble(("✗ ", "red"), (title, "bold"), "  ", took))
        if not self.verbose:
            for line in everything:
                console.print(Text(INDENT + line, style="red"), soft_wrap=True)
        if log:
            console.print(Text(f"{INDENT}full log: {log}", style="dim"))
        raise StepFailed(f"{title} failed (exit code {code})")
