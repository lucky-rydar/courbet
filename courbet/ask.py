"""Questions about the person's own settings, with defaults taken from this machine."""
import getpass
import subprocess
from pathlib import Path

import typer

from .ui import console


def host_user() -> str:
    return getpass.getuser()


def host_keys(home: Path | None = None) -> list[Path]:
    """Public keys on this machine, the usual default first."""
    found = ((home or Path.home()) / ".ssh").glob("*.pub")
    return sorted(found, key=lambda k: (k.name != "id_ed25519.pub", k.name))


def pick(answer: str, options: list) -> list:
    """'1,3' selects options; anything that is not a number is taken literally."""
    chosen = []
    for part in (p.strip() for p in answer.split(",")):
        if part.isdigit() and 0 < int(part) <= len(options):
            chosen.append(options[int(part) - 1])
        elif part:
            chosen.append(part)
    return chosen


def parse_wifi(text: str) -> list[str]:
    """Network names from `nmcli -t -f IN-USE,SIGNAL,SSID`: the connected one, then by signal."""
    seen = []
    for line in text.splitlines():
        in_use, signal, ssid = (line.split(":", 2) + ["", ""])[:3]
        ssid = ssid.replace("\\:", ":").replace("\\\\", "\\")
        if ssid and signal.isdigit():
            seen.append((in_use != "*", -int(signal), ssid))
    return list(dict.fromkeys(ssid for *_, ssid in sorted(seen)))


def wifi_networks() -> list[str]:
    try:
        p = subprocess.run(["nmcli", "-t", "-f", "IN-USE,SIGNAL,SSID", "device", "wifi", "list"],
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return parse_wifi(p.stdout) if p.returncode == 0 else []


def _numbered(options: list) -> None:
    for i, option in enumerate(options, 1):
        console.print(f"  {i}  {option}", markup=False)


def user() -> str:
    return typer.prompt("User name on the phone", default=host_user()).strip()


def ssh_keys() -> list[Path]:
    found = host_keys()
    _numbered(found)
    answer = typer.prompt("SSH public keys to authorise (numbers or paths, '-' for none)",
                          default="1" if found else "-").strip()
    return [] if answer == "-" else [Path(k) for k in pick(answer, found)]


def wifi_ssid() -> str:
    found = wifi_networks()
    _numbered(found)
    answer = typer.prompt("Wi-Fi network for the phone (number or name, '-' to skip)",
                          default="1" if found else "-").strip()
    if answer == "-":
        return ""
    # a name may contain commas, so only a plain number selects from the list
    return found[int(answer) - 1] if answer.isdigit() and 0 < int(answer) <= len(found) else answer
