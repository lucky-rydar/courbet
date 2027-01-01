"""The `courbet` command."""
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.table import Table
from rich.text import Text

from . import __version__, apps, ask, boot, config, flash as flashing, kernel, sources, userspace
from .ui import Runner, StepFailed, console

CONTEXT = {"help_option_names": ["-h", "--help"]}


def group(help: str) -> typer.Typer:
    return typer.Typer(help=help, no_args_is_help=True, context_settings=CONTEXT)


app = typer.Typer(help="Build Linux for the Xiaomi Mi 11 Lite 4G (courbet) and flash it.",
                  no_args_is_help=True, context_settings=CONTEXT, rich_markup_mode="rich",
                  pretty_exceptions_enable=False)
profile_app = group("Profiles: what gets built and from which sources.")
apps_app = group("The apps in ./apps that run on the phone.")

BUILD, PHONE, SETUP = "Build and flash", "Running phone", "Setup"


class State:
    directory: Path | None = None
    verbose = False

    @property
    def root(self) -> Path:
        return (self.directory or Path(os.environ.get("COURBET_HOME", "."))).expanduser().resolve()

    def load(self, profile: str) -> config.Profile:
        p = config.load_profile(self.root, profile)
        console.print(Text(f"profile {p.name}, workspace {self.root}", style="dim"))
        return p

    def runner(self, profile: config.Profile) -> Runner:
        return Runner(self.verbose, profile.out / "logs")


state = State()

ProfileArg = Annotated[str, typer.Argument(metavar="PROFILE", show_default=False,
                                           help="See `courbet profile list`.")]
ProfileOpt = Annotated[str, typer.Option("--profile", "-p", show_default=False,
                                         help="What to build; see `courbet profile list`.")]
Verbose = Annotated[bool, typer.Option("--verbose", "-V", help="Show the full output of every step.")]
Directory = Annotated[Optional[Path], typer.Option("--dir", "-C", help="Workspace for out/ and local.yaml (default: here).")]


def apply(verbose: bool = False, directory: Path | None = None) -> None:
    """Global options work both before the command and after it."""
    state.verbose |= verbose
    state.directory = directory or state.directory


def show_version(value: bool) -> None:
    if value:
        console.print(f"courbet {__version__}")
        raise typer.Exit()


@app.callback()
def common(verbose: Verbose = False, directory: Directory = None,
           version: Annotated[bool, typer.Option("--version", "-v", callback=show_version, is_eager=True,
                                                 help="Show the version.")] = False):
    apply(verbose, directory)


# ---- build and flash ---------------------------------------------------------

@app.command(rich_help_panel=BUILD)
def fetch(profile: ProfileOpt,
          reset: Annotated[bool, typer.Option(help="Discard changes in fetched sources.")] = False,
          verbose: Verbose = False, directory: Directory = None):
    """Download the sources of a profile and patch the kernel."""
    apply(verbose, directory)
    p = state.load(profile)
    if reset and not typer.confirm(f"Discard all changes in the fetched sources under {state.root}/out/src?"):
        raise typer.Abort()
    sources.fetch_all(p, state.runner(p), reset)


def ask_provision(user, ssh_key, wifi, interactive) -> userspace.Provision:
    """Flags first, then local.yaml, then questions with defaults from this machine."""
    local = config.load_local(state.root)
    user = user or local.user or (ask.user() if interactive else ask.host_user())
    if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", user) or user == "root":
        raise config.ConfigError(f"bad user name: {user!r}")

    if ssh_key:
        keys = list(ssh_key)
    elif local.ssh_keys is not None:
        keys = [Path(k) for k in local.ssh_keys]
    else:
        keys = ask.ssh_keys() if interactive else []
    for k in keys:
        userspace.read_public_key(k)  # fail now, not after ten minutes of building
    if not keys:
        console.print("[yellow]! no SSH key: password login over SSH will be enabled[/]")

    ssid = wifi if wifi is not None else local.wifi_ssid
    if ssid is None and interactive:
        ssid = ask.wifi_ssid()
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


@app.command(rich_help_panel=BUILD)
def build(profile: ProfileOpt,
          user: User = None, ssh_key: SshKey = None, wifi: Wifi = None, no_input: NoInput = False,
          jobs: Annotated[Optional[int], typer.Option("--jobs", "-j", help="Parallel compile jobs.")] = None,
          kernel_only: Annotated[bool, typer.Option("--kernel-only", help="Stop after boot.img; no rootfs.")] = False,
          verbose: Verbose = False, directory: Directory = None):
    """Build the images: sources, kernel, boot.img, rootfs.img (needs sudo)."""
    apply(verbose, directory)
    p = state.load(profile)
    settings = None if kernel_only else ask_provision(user, ssh_key, wifi, sys.stdin.isatty() and not no_input)
    run = state.runner(p)
    sources.fetch_all(p, run)
    kernel.build(p, run, jobs)
    boot.build(p, run)
    if not kernel_only:
        userspace.build(p, run, settings)
    console.print(f"[bold]Images are in {p.out}[/]")


@app.command(rich_help_panel=BUILD)
def flash(profile: ProfileOpt,
          via: Annotated[Optional[str], typer.Option(help="Flash from another machine: user@host.")] = None,
          yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not ask for confirmation.")] = False,
          force: Annotated[bool, typer.Option(help="Do not check that the device is a courbet.")] = False,
          ssh: Annotated[Optional[str], typer.Option(help="Only replace the kernel of a running phone, "
                                                          "user@address. Keeps its data.")] = None,
          verbose: Verbose = False, directory: Directory = None):
    """Write the images to a phone in fastboot mode. [red]Erases its data[/] (not with --ssh)."""
    apply(verbose, directory)
    p = state.load(profile)
    if ssh:
        if via or force:
            raise config.ConfigError("--ssh does not use fastboot: drop --via and --force")
        if not yes and not typer.confirm(f"Replace the kernel on {ssh} and reboot it?"):
            raise typer.Abort()
        flashing.update(p, state.runner(p), ssh, ask_sudo_password())
        return
    for name, path in flashing.images(p).items():
        console.print(f"  {name:7} {path}  [dim]{datetime.fromtimestamp(path.stat().st_mtime):%F %R}[/]")
    console.print(f"  through {via or 'this machine'}")
    if not yes and not typer.confirm("This ERASES all data on the phone. Continue?"):
        raise typer.Abort()
    flashing.flash(p, state.runner(p), via, force)


# ---- apps on the running phone ------------------------------------------------

def ask_sudo_password() -> str:
    if password := apps.sudo_password(state.root):
        return password
    if not sys.stdin.isatty():
        raise config.ConfigError("put SUDO_PASSWORD=... in .env")
    return typer.prompt("sudo password on the phone", hide_input=True)


def apps_runner() -> Runner:
    return Runner(state.verbose, state.root / "out" / "apps" / "logs")


@apps_app.command("build")
def apps_build(verbose: Verbose = False, directory: Directory = None):
    """Build the Debian packages."""
    apply(verbose, directory)
    for package in apps.build(state.root, apps_runner()):
        console.print(f"[bold]{package}[/]")


@apps_app.command("install")
def apps_install(host: Annotated[str, typer.Option(help="The phone: user@address.", show_default=False)],
                 verbose: Verbose = False, directory: Directory = None):
    """Build, copy to the phone and install. The sudo password: SUDO_PASSWORD in .env, or asked."""
    apply(verbose, directory)
    run = apps_runner()
    password = ask_sudo_password()
    packages = apps.build(state.root, run)
    apps.install(packages, run, host, password)
    console.print(f"[bold]installed on {host}[/]: {', '.join(p.name.split('_')[0] for p in packages)}")


# ---- project -----------------------------------------------------------------

@profile_app.command("list")
def profile_list():
    """All profiles."""
    root = state.root
    table = Table("name", "userspace", "kernel", "from", box=None)
    for name, where in config.profiles(root).items():
        p = config.load_profile(root, name)
        src = p.source(p.kernel.source)
        origin = str(src.path) if src.path else f"{src.git.removeprefix('https://github.com/')}@{src.ref[:9]}"
        table.add_row(name, p.userspace.name, origin,
                      "built-in" if where.parent == config.BUILTIN else str(where.relative_to(root)))
    console.print(table)


@profile_app.command("show")
def profile_show(name: ProfileArg):
    """A profile with everything it inherits filled in."""
    import yaml
    print(yaml.safe_dump(config.profile_data(state.root, name), sort_keys=False), end="")


@profile_app.command("new")
def profile_new(name: str, base: Annotated[str, typer.Option("--from", help="Profile to extend.")] = "debian"):
    """Create ./profiles/NAME/ that extends another profile."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise config.ConfigError("use letters, digits, - and _ in a profile name")
    if name in config.profiles(state.root):
        raise config.ConfigError(f"profile '{name}' already exists")
    config.load_profile(state.root, base)
    path = state.root / "profiles" / name / "profile.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"extends: {base}\n\n# Override only what differs. Plain paths are relative to this directory.\n"
                    "# sources:\n#   linux: {path: ~/dev/linux}\n# userspace:\n#   packages: [tmux]\n")
    console.print(f"created {path}")


@app.command("create-local", rich_help_panel=SETUP)
def create_local(directory: Directory = None):
    """Ask for your settings and write local.yaml."""
    apply(directory=directory)
    path = state.root / "local.yaml"
    if path.exists() and not typer.confirm(f"{path} exists. Replace it?"):
        raise typer.Abort()
    user = ask.user()
    keys = ask.ssh_keys()
    for k in keys:
        userspace.read_public_key(k)
    home = str(Path.home())
    local = config.Local(user=user, ssh_keys=[str(k).replace(home, "~", 1) for k in keys],
                         wifi_ssid=ask.wifi_ssid())
    state.root.mkdir(parents=True, exist_ok=True)
    console.print(f"written [bold]{config.save_local(state.root, local)}[/]")
    console.print("[dim]passwords are not saved; `courbet build` asks for them[/]")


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


app.add_typer(apps_app, name="apps", rich_help_panel=PHONE)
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
