"""Configure and build the kernel, DTB and modules into out/<profile>/."""
import os
import shutil

from .config import ConfigError, Profile
from .ui import Runner


def build(profile: Profile, runner: Runner, jobs: int | None = None) -> None:
    tree = profile.source(profile.kernel.source).directory(profile.root)
    if not (tree / "Makefile").exists():
        raise ConfigError(f"no kernel tree at {tree}; run `courbet fetch -p {profile.name}`")
    out = profile.out / "kbuild"
    out.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "ARCH": "arm64", "CROSS_COMPILE": "aarch64-linux-gnu-"}
    make = ["make", "-C", tree, f"O={out}"]

    configs = [p for ref in profile.kernel.config for p in profile.resolve(ref)]
    for c in configs:
        if not c.is_file():
            raise ConfigError(f"no such config file: {c}")
    shutil.copy(configs[0], out / ".config")
    runner.step("merge kernel config",
                [tree / "scripts/kconfig/merge_config.sh", "-m", "-O", out, out / ".config", *configs[1:]],
                cwd=tree, env=env)
    runner.step("configure kernel", [*make, "olddefconfig"], env=env)
    runner.step("compile kernel",
                [*make, f"-j{jobs or os.cpu_count()}", "Image.gz", f"{profile.kernel.dtb}.dtb", "modules"], env=env)
    modroot = profile.out / "modroot"
    shutil.rmtree(modroot, ignore_errors=True)
    runner.step("install modules",
                [*make, f"INSTALL_MOD_PATH={modroot}", "INSTALL_MOD_STRIP=1", "modules_install"], env=env)
