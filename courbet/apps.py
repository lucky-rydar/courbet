"""Build the apps in ./apps as Debian packages and install them on the running phone."""
import os
import shlex
import shutil
import subprocess
from pathlib import Path

from .config import ConfigError
from .ui import Runner

SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
PASSWORD_KEY = "SUDO_PASSWORD"


def build(root: Path, runner: Runner) -> list[Path]:
    if not (root / "apps" / "Makefile").is_file():
        raise ConfigError(f"no apps in {root / 'apps'}; run from a checkout of the repository or use -C")
    for tool, how in (("cargo", "install Rust"), ("cargo-deb", "cargo install cargo-deb")):
        if not shutil.which(tool):
            raise ConfigError(f"{tool} not found: {how}")
    out = root / "out" / "apps" / "debian"
    shutil.rmtree(out, ignore_errors=True)  # never install a stale package
    runner.step("build apps", ["make", "-C", root / "apps", "debs"])
    return sorted(out.glob("*.deb"))


def sudo_password(root: Path) -> str | None:
    """From the environment or ./.env. The file is read as text, not run by a shell."""
    if value := os.environ.get(PASSWORD_KEY):
        return value
    try:
        text = (root / ".env").read_text()
    except FileNotFoundError:
        return None
    for line in text.splitlines():
        key, separator, value = line.partition("=")
        if separator and key.strip() == PASSWORD_KEY and value:
            return value
    return None


def install(packages: list[Path], runner: Runner, host: str, password: str) -> None:
    ssh = ["ssh", *SSH_OPTIONS, host]
    made = subprocess.run([*ssh, "mktemp -d /tmp/courbet-apps.XXXXXX"], capture_output=True, text=True)
    if made.returncode != 0:
        raise ConfigError(f"cannot log in to {host} with an SSH key: {made.stderr.strip()}")
    work = made.stdout.strip()
    try:
        runner.step("copy packages", ["scp", *SSH_OPTIONS, *packages, f"{host}:{work}/"])
        files = " ".join(shlex.quote(f"{work}/{p.name}") for p in packages)
        # --reinstall: a rebuilt package keeps its version number
        command = (f"chmod 755 {shlex.quote(work)} && sudo -S -p '' env DEBIAN_FRONTEND=noninteractive "
                   f"apt-get install -y --reinstall {files}")
        # the password goes through stdin only: not on a command line, not in a log
        runner.step("install packages", [*ssh, command], input=password + "\n")
    finally:
        subprocess.run([*ssh, f"rm -rf -- {shlex.quote(work)}"], capture_output=True)
