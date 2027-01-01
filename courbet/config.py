"""Profiles and local settings.

A profile is a directory with profile.yaml and the files it needs. Built-in ones ship
with the tool; ./profiles/<name>/ in the workspace adds more or replaces them.
The workspace is where out/ and local.yaml live.
"""
import glob
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

# an installed package carries a copy of profiles/; a checkout uses the directory itself
_PACKAGED = Path(__file__).parent / "_profiles"
BUILTIN = _PACKAGED if _PACKAGED.is_dir() else Path(__file__).parents[1] / "profiles"
USERSPACES = ("debian-trixie",)


class ConfigError(Exception):
    pass


def _read(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text()) or {}
    except FileNotFoundError:
        raise ConfigError(f"no such file: {path}")
    except yaml.YAMLError as e:
        raise ConfigError(f"{path}: {e}")
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: expected a mapping")
    return data


def _merge(base: dict, over: dict) -> dict:
    """Mappings are merged key by key; everything else, lists included, is replaced."""
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def profiles(root: Path) -> dict[str, Path]:
    """Name to directory; the workspace wins over the built-in profiles."""
    found = {}
    for base in (BUILTIN, root / "profiles"):
        found.update({f.parent.name: f.parent for f in sorted(base.glob("*/profile.yaml"))})
    return found


def _local_path(directory: Path, ref: str) -> str:
    """Make a profile-relative path absolute; leave 'source:path' references alone."""
    return ref if ":" in ref else str(directory / Path(ref).expanduser())


def _anchor(data: dict, directory: Path) -> dict:
    """Resolve paths against the directory of the profile that wrote them, before merging."""
    for source in (data.get("sources") or {}).values():
        if isinstance(source, dict) and source.get("path"):
            source["path"] = _local_path(directory, source["path"])
    kernel = data.get("kernel") or {}
    for key in ("config", "patches"):
        if key in kernel:
            kernel[key] = [_local_path(directory, r) for r in kernel[key]]
    for target, refs in (kernel.get("append") or {}).items():
        kernel["append"][target] = [_local_path(directory, r) for r in refs]
    if data.get("firmware"):
        data["firmware"] = _local_path(directory, data["firmware"])
    if (data.get("boot") or {}).get("mkbootimg"):
        data["boot"]["mkbootimg"] = _local_path(directory, data["boot"]["mkbootimg"])
    return data


def profile_data(root: Path, name: str, seen: tuple = ()) -> dict:
    if name in seen:
        raise ConfigError(f"profiles extend each other in a loop: {' -> '.join((*seen, name))}")
    known = profiles(root)
    if name not in known:
        raise ConfigError(f"no profile '{name}' (available: {', '.join(known)})")
    data = _read(known[name] / "profile.yaml")
    parent = data.pop("extends", None)
    data = _anchor(data, known[name])
    return _merge(profile_data(root, parent, (*seen, name)), data) if parent else data


@dataclass
class Source:
    name: str
    git: str | None = None
    ref: str | None = None
    path: Path | None = None  # a local directory: never modified

    def directory(self, root: Path) -> Path:
        return self.path or root / "out" / "src" / self.name


@dataclass
class Kernel:
    source: str
    dtb: str
    config: list[str]
    patches: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    append: dict = field(default_factory=dict)


@dataclass
class Userspace:
    name: str
    packages: list[str] = field(default_factory=list)


@dataclass
class Profile:
    name: str
    root: Path
    sources: dict[str, Source]
    kernel: Kernel
    userspace: Userspace
    firmware: str | None = None
    boot: dict = field(default_factory=dict)

    @property
    def out(self) -> Path:
        return self.root / "out" / self.name

    def source(self, name: str) -> Source:
        if name not in self.sources:
            raise ConfigError(f"profile {self.name}: unknown source '{name}'")
        return self.sources[name]

    def resolve(self, ref: str) -> list[Path]:
        """'source:path' or an absolute path; a '*' expands to the files that match."""
        if ":" in ref:
            name, rel = ref.split(":", 1)
            path = self.source(name).directory(self.root) / rel
        else:
            path = Path(ref)
        if "*" not in ref:
            return [path]
        found = sorted(Path(p) for p in glob.glob(str(path)))
        if not found:
            raise ConfigError(f"nothing matches {ref} (run `courbet fetch -p {self.name}`?)")
        return found

    def override_kernel(self, directory: Path) -> None:
        self.sources[self.kernel.source] = Source(self.kernel.source, path=directory.expanduser().resolve())


def load_profile(root: Path, name: str) -> Profile:
    if name == "src":
        raise ConfigError("'src' is reserved: out/src holds the fetched sources")
    d = profile_data(root, name)
    try:
        sources = {}
        for n, s in (d.get("sources") or {}).items():
            path = s.get("path")
            if not path and not (s.get("git") and s.get("ref")):
                raise ConfigError(f"source '{n}' needs either 'path' or both 'git' and 'ref'")
            sources[n] = Source(n, s.get("git"), str(s.get("ref") or ""),
                                Path(path).resolve() if path else None)
        profile = Profile(name, root, sources, Kernel(**d["kernel"]), Userspace(**d["userspace"]),
                          d.get("firmware"), d.get("boot") or {})
    except (KeyError, TypeError, AttributeError) as e:
        raise ConfigError(f"profile {name}: missing or unknown field: {e}")
    if profile.userspace.name not in USERSPACES:
        raise ConfigError(f"profile {name}: unknown userspace '{profile.userspace.name}' "
                          f"(available: {', '.join(USERSPACES)})")
    for pkg in profile.userspace.packages:
        if not re.fullmatch(r"[a-z0-9][a-z0-9+.-]+", str(pkg)):
            raise ConfigError(f"profile {name}: bad package name: {pkg!r}")
    return profile


@dataclass
class Local:
    user: str | None = None
    ssh_keys: list[str] | None = None  # None: not decided yet; []: no key
    wifi_ssid: str | None = None  # "": no Wi-Fi


def load_local(root: Path) -> Local:
    path = root / "local.yaml"
    if not path.exists():
        return Local()
    try:
        return Local(**_read(path))
    except TypeError as e:
        raise ConfigError(f"{path}: {e}")


def save_local(root: Path, local: Local) -> Path:
    path = root / "local.yaml"
    data = {k: v for k, v in vars(local).items() if v is not None}
    path.write_text("# personal settings for courbet; do not commit\n"
                    + yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
    return path
