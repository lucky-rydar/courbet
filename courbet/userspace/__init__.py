"""Build the root filesystem image.

Each userspace name maps to a builder script. The script gets the kernel modules,
firmware, extra packages and a "stage" directory of personal files, and produces an
ext4 image. A new distribution is a new script and a new entry in BUILDERS.
"""
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from ..config import ConfigError, Profile
from ..ui import Runner, console

HERE = Path(__file__).parent
BUILDERS = {"debian-trixie": (HERE / "debian.sh", "trixie")}
WIFI_MAC = "02:c0:be:71:00:01"  # fixed, so the router keeps giving the same address


@dataclass
class Provision:
    """Personal settings baked into one image."""
    user: str
    password: str
    ssh_keys: list[Path] = field(default_factory=list)
    wifi_ssid: str | None = None
    wifi_password: str = ""


def keyfile_value(value: str) -> str:
    value = value.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return "\\s" + value[1:] if value.startswith(" ") else value


def read_public_key(path: Path) -> str:
    try:
        text = path.expanduser().read_text().strip()
    except OSError as e:
        raise ConfigError(f"cannot read SSH key {path}: {e.strerror}")
    if not text.startswith(("ssh-", "ecdsa-", "sk-")):
        raise ConfigError(f"{path} is not an SSH public key")
    return text


def _write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)


def write_stage(stage: Path, p: Provision) -> None:
    hashed = subprocess.run(["openssl", "passwd", "-6", "-stdin"], input=p.password,
                            capture_output=True, text=True, check=True).stdout.strip()
    _write(stage / "passhash", f"{p.user}:{hashed}\n", 0o600)
    keys = [read_public_key(k) for k in p.ssh_keys]
    _write(stage / "authorized_keys", "".join(k + "\n" for k in keys), 0o600)
    # without a key the only way in is a password
    auth = "no" if keys else "yes"
    _write(stage / "root/etc/ssh/sshd_config.d/10-courbet.conf",
           f"PasswordAuthentication {auth}\nPermitRootLogin no\n")
    if p.wifi_ssid:
        _write(stage / "root/etc/NetworkManager/system-connections/wifi.nmconnection",
               "[connection]\nid=wifi\ntype=wifi\nautoconnect-retries=0\n"
               f"[wifi]\nssid={keyfile_value(p.wifi_ssid)}\ncloned-mac-address={WIFI_MAC}\npowersave=2\n"
               f"[wifi-security]\nkey-mgmt=wpa-psk\npsk={keyfile_value(p.wifi_password)}\n"
               "[ipv4]\nmethod=auto\n", 0o600)


def build(profile: Profile, runner: Runner, provision: Provision) -> Path:
    script, release = BUILDERS[profile.userspace.name]
    modules = profile.out / "modroot" / "lib" / "modules"
    if not modules.is_dir():
        raise ConfigError(f"no kernel modules; run `courbet build -p {profile.name}`")
    firmware = profile.resolve(profile.firmware)[0] if profile.firmware else None
    if firmware and not firmware.is_dir():
        raise ConfigError(f"no firmware at {firmware}; run `courbet fetch -p {profile.name}`")
    image = profile.out / "rootfs.img"
    stage = Path(tempfile.mkdtemp(prefix="stage-", dir=profile.out))  # mode 0700
    try:
        write_stage(stage, provision)
        sudo = [] if os.geteuid() == 0 else ["sudo"]
        if sudo:
            console.print("[dim]building the root filesystem needs sudo[/]")
            if subprocess.run(["sudo", "-v"]).returncode != 0:
                raise ConfigError("sudo was refused")
        env = {
            "ROOTFS": profile.out / "rootfs", "IMAGE": image, "STAGE": stage,
            "OVERLAY": HERE / "overlay", "PLASMA": HERE / "plasma", "MODULES": modules, "FIRMWARE": firmware or "",
            "RELEASE": release, "USERNAME": provision.user,
            "PACKAGES": " ".join(profile.userspace.packages),
            "OWNER": f"{os.getuid()}:{os.getgid()}",
        }
        runner.step(f"build {profile.userspace.name} image",
                    [*sudo, "env", *(f"{k}={v}" for k, v in env.items()), "bash", script])
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return image
