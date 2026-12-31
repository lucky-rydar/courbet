"""Talk to the running phone over SSH."""
import subprocess
from dataclasses import dataclass

SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5"]
QUERY = ("cat /proc/uptime; echo ---; ip -4 -br addr show wlan0; echo ---; "
         "cat /sys/class/power_supply/qcom_qg/uevent")


@dataclass
class Status:
    host: str
    uptime: int = 0
    wifi_ip: str | None = None
    percent: int | None = None
    current_ma: int | None = None
    voltage: float | None = None
    temp: float | None = None


def parse(host: str, text: str) -> Status:
    up, wifi, battery = (text + "\n").split("---\n")
    values = dict(l.split("=", 1) for l in battery.splitlines() if "=" in l)

    def number(key, scale):
        v = values.get("POWER_SUPPLY_" + key)
        return None if v is None else int(v) / scale

    status = Status(host, uptime=int(float(up.split()[0])) if up.split() else 0)
    status.wifi_ip = next((w.split("/")[0] for w in wifi.split() if "/" in w), None)
    percent, current = number("CAPACITY", 1), number("CURRENT_AVG", 1000)
    status.percent = None if percent is None else int(percent)
    status.current_ma = None if current is None else int(current)
    status.voltage, status.temp = number("VOLTAGE_NOW", 1e6), number("TEMP", 10)
    return status


def find(hosts: list[str]) -> str | None:
    for host in hosts:
        if subprocess.run([*SSH, host, "true"], capture_output=True).returncode == 0:
            return host
    return None


def status(hosts: list[str]) -> Status | None:
    for host in hosts:
        try:
            p = subprocess.run([*SSH, host, QUERY], capture_output=True, text=True, timeout=20)
        except subprocess.TimeoutExpired:
            continue
        if p.returncode == 0:
            return parse(host, p.stdout)
    return None
