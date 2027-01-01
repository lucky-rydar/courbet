"""Write the images to a phone in fastboot mode, here or on another machine over SSH."""
import shlex
import shutil
import subprocess
import tarfile
import tempfile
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
            raise ConfigError(f"no {path}; run `courbet build -p {profile.name}`")
    return found


def local_fastboot() -> str:
    found = shutil.which("fastboot")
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
    fastboot = local_fastboot()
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


# Runs as root on the phone, from the folder holding boot.img and modules.tar.
UPDATE = """#!/bin/sh
set -eu
cd "$(dirname "$0")"
grep -q xiaomi,courbet /proc/device-tree/compatible || {{ echo "this is not a courbet" >&2; exit 1; }}
boot=$(readlink -f /dev/disk/by-partlabel/boot)
[ -b "$boot" ] || {{ echo "no boot partition" >&2; exit 1; }}
mkdir -p /var/backups
dd if="$boot" of=/var/backups/courbet-boot.img bs=4M conv=fsync

tar -xf modules.tar
for new in modules/*; do
    old=/usr/lib/modules/$(basename "$new")
    rm -rf "$old.new" "$old.old"
    cp -r "$new" "$old.new"
    chown -R root:root "$old.new"
    [ ! -d "$old" ] || mv "$old" "$old.old"
    mv "$old.new" "$old"
    depmod "$(basename "$new")"
done

dd if=boot.img of="$boot" bs=4M conv=fsync
sync
echo 3 > /proc/sys/vm/drop_caches
cmp -n {size} boot.img "$boot"
systemctl reboot
"""


def update(profile: Profile, runner: Runner, host: str, password: str) -> None:
    """Replace the kernel and modules of a running phone; its data stays."""
    boot, modules = profile.out / "boot.img", profile.out / "modroot" / "lib" / "modules"
    if not boot.is_file() or not modules.is_dir():
        raise ConfigError(f"no built kernel; run `courbet build -p {profile.name} --kernel-only`")
    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host]
    made = subprocess.run([*ssh, "mktemp -d /var/tmp/courbet-update.XXXXXX"], capture_output=True, text=True)
    if made.returncode != 0:
        raise ConfigError(f"cannot log in to {host} with an SSH key: {made.stderr.strip()}")
    work = made.stdout.strip()
    try:
        with tempfile.TemporaryDirectory(dir=profile.out) as tmp:
            script, archive = Path(tmp) / "update.sh", Path(tmp) / "modules.tar"
            script.write_text(UPDATE.format(size=boot.stat().st_size))
            # "build" and "source" are links into the kernel tree on this machine
            with tarfile.open(archive, "w") as tar:
                tar.add(modules, "modules",
                        filter=lambda m: None if m.issym() and Path(m.name).name in ("build", "source") else m)
            runner.step("copy kernel", ["scp", "-o", "BatchMode=yes", boot, archive, script, f"{host}:{work}/"])
        # the password goes through stdin only: not on a command line, not in a log
        runner.step("write kernel and reboot", [*ssh, f"sudo -S -p '' sh {shlex.quote(work + '/update.sh')}"],
                    input=password + "\n")
    finally:
        subprocess.run([*ssh, f"rm -rf -- {shlex.quote(work)}"], capture_output=True)
