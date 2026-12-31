"""Write the images to a phone in fastboot mode, here or on another machine over SSH."""
import shlex
import shutil
import subprocess
from pathlib import Path

from .config import ConfigError, Profile
from .ui import Runner, console

# (title, fastboot arguments); {boot} and {rootfs} are the image paths
STEPS = [
    ("flash userdata", ["flash", "userdata", "{rootfs}"]),
    ("flash boot", ["flash", "boot", "{boot}"]),
    ("erase dtbo", ["erase", "dtbo"]),
    ("reboot", ["reboot"]),
]


def images(profile: Profile) -> dict[str, Path]:
    found = {"boot": profile.out / "boot.img", "rootfs": profile.out / "rootfs.img"}
    for name, path in found.items():
        if not path.is_file():
            raise ConfigError(f"no {path}; run `courbet build {name} {profile.name}`")
    return found


def local_fastboot(root: Path) -> str:
    bundled = root / "tools/platform-tools/fastboot"
    found = str(bundled) if bundled.exists() else shutil.which("fastboot")
    if not found:
        raise ConfigError("fastboot not found (Android platform-tools)")
    return found


def check_product(output: str, force: bool) -> None:
    products = [l.split(":", 1)[1].strip() for l in output.splitlines() if l.startswith("product:")]
    if not force and products != ["courbet"]:
        raise ConfigError(f"expected a courbet in fastboot mode, got: {products or output.strip() or 'no device'}"
                          " (--force skips this check)")


def _probe(cmd: list[str]) -> str:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        raise ConfigError("the phone does not answer; is it in fastboot mode?")
    return p.stdout + p.stderr


def flash(profile: Profile, runner: Runner, via: str | None, force: bool = False) -> None:
    files = images(profile)
    fastboot = local_fastboot(profile.root)
    if not via:
        check_product(_probe([fastboot, "getvar", "product"]), force)
        for title, args in STEPS:
            runner.step(title, [fastboot, *(a.format(**files) for a in args)])
        return

    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", via]
    made = subprocess.run([*ssh, "mktemp -d /tmp/courbet-flash.XXXXXX"], capture_output=True, text=True)
    if made.returncode != 0:
        raise ConfigError(f"cannot log in to {via} with an SSH key: {made.stderr.strip()}")
    work = made.stdout.strip()
    try:
        remote = "fastboot"
        if subprocess.run([*ssh, "command -v fastboot"], capture_output=True).returncode != 0:
            runner.step("copy fastboot", ["scp", "-p", "-o", "BatchMode=yes", fastboot, f"{via}:{work}/fastboot"])
            remote = f"{work}/fastboot"
        check_product(_probe([*ssh, f"{shlex.quote(remote)} getvar product"]), force)
        runner.step("copy images", ["scp", "-o", "BatchMode=yes", *files.values(), f"{via}:{work}/"])
        there = {k: f"{work}/{p.name}" for k, p in files.items()}
        for title, args in STEPS:
            runner.step(title, [*ssh, shlex.join([remote, *(a.format(**there) for a in args)])])
    finally:
        subprocess.run([*ssh, f"rm -rf -- {shlex.quote(work)}"], capture_output=True)
        console.print(f"[dim]removed {work} on {via}[/]")
