"""The `courbet` command."""
import getpass
import os
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.table import Table

from . import __version__, boot, config, flash as flashing, kernel, phone, sources, userspace
from .ui import Runner, StepFailed, console

CONTEXT = {"help_option_names": ["-h", "--help"]}


def group(help: str) -> typer.Typer:
    return typer.Typer(help=help, no_args_is_help=True, context_settings=CONTEXT)


app = typer.Typer(help="Build Linux for the Xiaomi Mi 11 Lite 4G (courbet) and look after the phone.",
                  no_args_is_help=True, context_settings=CONTEXT, rich_markup_mode="rich",
                  pretty_exceptions_enable=False)
profile_app = group("Profiles: what gets built and from which sources.")
build_app = group("Build the kernel, boot image and root filesystem.")

BUILD, PHONE, SETUP = "Build and flash", "Running phone", "Project"


class State:
    profile = "debian"
    verbose = False

    @property
    def root(self) -> Path:
        return config.find_root(Path(os.environ.get("COURBET_HOME", ".")))

    def load(self) -> config.Profile:
        return config.load_profile(self.root, self.profile)

    def runner(self, profile: config.Profile) -> Runner:
        return Runner(self.verbose, profile.out / "logs")


state = State()

Verbose = Annotated[bool, typer.Option("--verbose", "-V", help="Show the full output of every step.")]
ProfileName = Annotated[Optional[str], typer.Option("--profile", "-p", help="Profile from profiles/.")]


def apply(profile: str | None = None, verbose: bool = False) -> None:
    """Global options work both before the command and after it."""
    if profile:
        state.profile = profile
    state.verbose |= verbose


def show_version(value: bool) -> None:
    if value:
        console.print(f"courbet {__version__}")
        raise typer.Exit()


@app.callback()
def common(profile: ProfileName = None, verbose: Verbose = False,
           version: Annotated[bool, typer.Option("--version", "-v", callback=show_version, is_eager=True,
                                                 help="Show the version.")] = False):
    apply(profile, verbose)


# ---- build and flash ---------------------------------------------------------

@app.command(rich_help_panel=BUILD)
def fetch(reset: Annotated[bool, typer.Option(help="Discard changes in fetched sources.")] = False,
          profile: ProfileName = None, verbose: Verbose = False):
    """Download the sources of a profile and patch the kernel."""
    apply(profile, verbose)
    p = state.load()
    if reset and not typer.confirm("Discard all changes in the fetched sources under src/?"):
        raise typer.Abort()
    sources.fetch_all(p, state.runner(p), reset)


@build_app.command("kernel")
def build_kernel(source: Annotated[Optional[Path], typer.Option(help="Build this local kernel tree instead.")] = None,
                 jobs: Annotated[Optional[int], typer.Option("--jobs", "-j")] = None,
                 profile: ProfileName = None, verbose: Verbose = False):
    """Kernel, device tree and modules."""
    apply(profile, verbose)
    p = state.load()
    if source:
        p.override_kernel(source)
    kernel.build(p, state.runner(p), jobs)


@build_app.command("boot")
def build_boot(profile: ProfileName = None, verbose: Verbose = False):
    """boot.img from the built kernel."""
    apply(profile, verbose)
    p = state.load()
    console.print(f"[bold]{boot.build(p, state.runner(p))}[/]")


def ask_provision(user, ssh_key, wifi, interactive) -> userspace.Provision:
    """Flags first, then local.yaml, then questions."""
    local = config.load_local(state.root)
    user = user or local.user or (typer.prompt("User name on the phone", default=getpass.getuser())
                                  if interactive else getpass.getuser())
    if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", user) or user == "root":
        raise config.ConfigError(f"bad user name: {user!r}")

    keys = list(ssh_key or [Path(k) for k in local.ssh_keys])
    if not keys and interactive:
        found = sorted((Path.home() / ".ssh").glob("*.pub"))
        for i, k in enumerate(found, 1):
            console.print(f"  [cyan]{i}[/] {k}")
        answer = typer.prompt("SSH public key to authorise (number or path, empty for none)",
                              default="1" if found else "", show_default=bool(found)).strip()
        if answer.isdigit() and 0 < int(answer) <= len(found):
            keys = [found[int(answer) - 1]]
        elif answer:
            keys = [Path(answer)]
    for k in keys:
        userspace.read_public_key(k)  # fail now, not after ten minutes of building
    if not keys:
        console.print("[yellow]! no SSH key: password login over SSH will be enabled[/]")

    ssid = wifi if wifi is not None else local.wifi_ssid
    if ssid is None and interactive:
        ssid = typer.prompt("Wi-Fi network name (empty to skip)", default="", show_default=False)
    wifi_password = os.environ.get("COURBET_WIFI_PASSWORD", "")
    if ssid and not wifi_password:
        if not interactive:
            raise config.ConfigError("set COURBET_WIFI_PASSWORD or drop --wifi")
        wifi_password = typer.prompt(f"Password for {ssid}", hide_input=True)

    password = os.environ.get("COURBET_USER_PASSWORD", "")
    if not password:
        if not interactive:
            raise config.ConfigError("set COURBET_USER_PASSWORD")
        password = typer.prompt(f"Password for {user} on the phone (sudo)", hide_input=True,
                                confirmation_prompt=True)
    return userspace.Provision(user, password, keys, ssid or None, wifi_password)


SshKey = Annotated[Optional[list[Path]], typer.Option("--ssh-key", help="Public key to authorise (repeatable).")]
Wifi = Annotated[Optional[str], typer.Option("--wifi", help="Wi-Fi network; the password is asked for.")]
User = Annotated[Optional[str], typer.Option("--user", help="Login to create.")]
NoInput = Annotated[bool, typer.Option("--no-input", help="Never ask questions.")]


@build_app.command("rootfs")
def build_rootfs(user: User = None, ssh_key: SshKey = None, wifi: Wifi = None, no_input: NoInput = False,
                 profile: ProfileName = None, verbose: Verbose = False):
    """Root filesystem image (needs sudo)."""
    apply(profile, verbose)
    p = state.load()
    settings = ask_provision(user, ssh_key, wifi, sys.stdin.isatty() and not no_input)
    p.out.mkdir(parents=True, exist_ok=True)
    console.print(f"[bold]{userspace.build(p, state.runner(p), settings)}[/]")


@build_app.command("all")
def build_all(user: User = None, ssh_key: SshKey = None, wifi: Wifi = None, no_input: NoInput = False,
              profile: ProfileName = None, verbose: Verbose = False):
    """Fetch, then build everything."""
    apply(profile, verbose)
    p = state.load()
    settings = ask_provision(user, ssh_key, wifi, sys.stdin.isatty() and not no_input)
    run = state.runner(p)
    sources.fetch_all(p, run)
    kernel.build(p, run)
    boot.build(p, run)
    userspace.build(p, run, settings)
    console.print(f"[bold]Images are in {p.out}[/]")


@app.command(rich_help_panel=BUILD)
def flash(via: Annotated[Optional[str], typer.Option(help="Flash from another machine: user@host.")] = None,
          local: Annotated[bool, typer.Option("--local", help="Ignore flash_via from local.yaml.")] = False,
          yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not ask for confirmation.")] = False,
          force: Annotated[bool, typer.Option(help="Do not check that the device is a courbet.")] = False,
          profile: ProfileName = None, verbose: Verbose = False):
    """Write the images to a phone in fastboot mode. [red]Erases its data.[/]"""
    apply(profile, verbose)
    p = state.load()
    via = None if local else via or config.load_local(state.root).flash_via
    for name, path in flashing.images(p).items():
        console.print(f"  {name:7} {path}  [dim]{datetime.fromtimestamp(path.stat().st_mtime):%F %R}[/]")
    console.print(f"  through {via or 'this machine'}")
    if not yes and not typer.confirm("This ERASES all data on the phone. Continue?"):
        raise typer.Abort()
    flashing.flash(p, state.runner(p), via, force)


# ---- running phone -----------------------------------------------------------

def get_status() -> phone.Status:
    s = phone.status(config.load_local(state.root).hosts)
    if not s:
        console.print("[red]●[/] no answer: the phone is off or not reachable")
        raise typer.Exit(1)
    return s


def direction(ma: int) -> str:
    return "[green]charging[/]" if ma > 10 else "[yellow]discharging[/]" if ma < -10 else "idle"


@app.command(rich_help_panel=PHONE)
def status():
    """Is the phone on? Battery, temperature, address."""
    s = get_status()
    table = Table.grid(padding=(0, 2))
    table.add_row("[green]●[/] on", f"via {s.host}, up {s.uptime // 3600}h {s.uptime % 3600 // 60:02d}m")
    table.add_row("  wi-fi", s.wifi_ip or "not connected")
    if s.percent is not None:
        table.add_row("  battery", f"{s.percent}%  {s.current_ma:+d} mA  {direction(s.current_ma)}")
        table.add_row("  temperature", f"{s.temp:.1f} °C" + ("  [red]hot![/]" if s.temp >= 45 else ""))
    console.print(table)


@app.command(rich_help_panel=PHONE)
def battery(watch: Annotated[bool, typer.Option("--watch", "-w", help="Keep recording to a CSV file.")] = False,
            interval: Annotated[int, typer.Option(help="Seconds between readings.", min=5)] = 60):
    """Battery readings, once or continuously."""
    def line(s):
        console.print(f"{datetime.now():%T}  {s.percent}%  {s.voltage or 0:.3f} V  "
                      f"{s.current_ma:+5d} mA  {s.temp:.1f} °C  {direction(s.current_ma)}")

    first = get_status()
    line(first)
    if not watch:
        return
    log = state.root / "out" / f"battery-{datetime.now():%Y%m%d-%H%M%S}.csv"
    log.parent.mkdir(exist_ok=True)
    console.print(f"[dim]recording to {log}, Ctrl-C to stop[/]")
    hosts = config.load_local(state.root).hosts
    with log.open("w") as f:
        f.write("time,percent,volts,milliamps,celsius\n")
        s = first
        try:
            while True:
                if s:
                    f.write(f"{datetime.now():%FT%T},{s.percent},{s.voltage or ''},{s.current_ma},{s.temp}\n")
                    f.flush()
                time.sleep(interval)
                s = phone.status(hosts)
                if s:
                    line(s)
                else:
                    console.print(f"{datetime.now():%T}  [red]no answer[/]")
        except KeyboardInterrupt:
            console.print(f"\nsaved {log}")


def remote(*args: str, tty: bool = True) -> None:
    host = phone.find(config.load_local(state.root).hosts)
    if not host:
        console.print("[red]●[/] no answer: the phone is off or not reachable")
        raise typer.Exit(1)
    os.execvp("ssh", ["ssh", *(["-t"] if tty else []), host, *args])


@app.command(rich_help_panel=PHONE, context_settings={"allow_extra_args": True, "ignore_unknown_options": True})
def ssh(ctx: typer.Context):
    """Open a shell on the phone, or run a command there."""
    remote(*ctx.args, tty=not ctx.args)


@app.command(rich_help_panel=PHONE)
def reboot():
    """Reboot the phone (asks for the sudo password there)."""
    remote("sudo", "systemctl", "reboot")


@app.command(rich_help_panel=PHONE)
def poweroff():
    """Switch the phone off. With a USB cable attached it may start again."""
    remote("sudo", "systemctl", "poweroff")


# ---- project -----------------------------------------------------------------

@profile_app.command("list")
def profile_list():
    """All profiles."""
    root = state.root
    table = Table("name", "userspace", "kernel", box=None)
    for name in config.profile_names(root):
        p = config.load_profile(root, name)
        src = p.source(p.kernel.source)
        table.add_row(name, p.userspace.name, str(src.path) if src.path else f"{src.git}@{src.ref[:9]}")
    console.print(table)


@profile_app.command("show")
def profile_show(name: Annotated[Optional[str], typer.Argument()] = None):
    """A profile with everything it inherits filled in."""
    import yaml
    print(yaml.safe_dump(config.profile_data(state.root, name or state.profile), sort_keys=False), end="")


@profile_app.command("new")
def profile_new(name: str, base: Annotated[str, typer.Option("--from", help="Profile to extend.")] = "debian"):
    """Create a profile that extends another one."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise config.ConfigError("use letters, digits, - and _ in a profile name")
    path = state.root / "profiles" / f"{name}.yaml"
    if path.exists():
        raise config.ConfigError(f"{path} already exists")
    config.load_profile(state.root, base)
    path.write_text(f"extends: {base}\n\n# Override only what differs, for example:\n"
                    "# sources:\n#   linux: {path: ~/dev/linux}\n# userspace:\n#   packages: [tmux]\n")
    console.print(f"created {path}")


@app.command(rich_help_panel=SETUP)
def doctor():
    """Check that this machine has the tools needed."""
    tools = {
        "git": "git", "make": "make", "aarch64-linux-gnu-gcc": "gcc-aarch64-linux-gnu", "flex": "flex",
        "bison": "bison", "bc": "bc", "debootstrap": "debootstrap", "qemu-aarch64-static": "qemu-user-static",
        "img2simg": "android-sdk-libsparse-utils", "openssl": "openssl", "fastboot": "Android platform-tools",
        "ssh": "openssh-client",
    }
    path = os.environ.get("PATH", "") + ":/usr/sbin:/sbin"
    missing = []
    for tool, package in tools.items():
        if shutil.which(tool, path=path):
            console.print(f"[green]✓[/] {tool}")
        else:
            missing.append(package)
            console.print(f"[red]✗[/] {tool}  [dim]install {package}[/]")
    if missing:
        raise typer.Exit(1)


app.add_typer(build_app, name="build", rich_help_panel=BUILD)
app.add_typer(profile_app, name="profile", rich_help_panel=SETUP)


def main() -> None:
    try:
        app()
    except (config.ConfigError, StepFailed) as e:
        console.print(f"[red]error:[/] {e}", markup=True) if isinstance(e, StepFailed) else \
            console.print("[red]error:[/]", str(e).replace("[", "\\["))
        sys.exit(1)
    except KeyboardInterrupt:
        console.print("\ninterrupted")
        sys.exit(130)
