"""Pack the kernel and DTB into out/<profile>/boot.img (Android header v2)."""
import gzip
import sys
import tempfile
from pathlib import Path

from .config import ConfigError, Profile
from .ui import Runner


def _empty_cpio() -> bytes:
    """A newc archive with nothing in it: the kernel mounts the root partition itself."""
    name = b"TRAILER!!!\0"
    fields = [0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, len(name), 0]
    header = b"070701" + b"".join(b"%08X" % f for f in fields) + name
    return header + b"\0" * (-len(header) % 4)


# run mkbootimg.py with only its own folder added to sys.path (for its gki module)
_RUN = ("import sys,runpy,os; s=sys.argv.pop(1); sys.path.insert(0,os.path.dirname(s)); "
        "sys.argv[0]=s; runpy.run_path(s,run_name='__main__')")


def build(profile: Profile, runner: Runner) -> Path:
    boot = profile.out / "kbuild" / "arch" / "arm64" / "boot"
    kernel, dtb = boot / "Image.gz", boot / "dts" / f"{profile.kernel.dtb}.dtb"
    if not kernel.is_file() or not dtb.is_file():
        raise ConfigError(f"no built kernel; run `courbet build kernel {profile.name}`")
    script = profile.resolve(profile.boot["mkbootimg"])[0]
    image = profile.out / "boot.img"
    with tempfile.TemporaryDirectory(dir=profile.out) as tmp:
        ramdisk = Path(tmp) / "ramdisk.gz"
        ramdisk.write_bytes(gzip.compress(_empty_cpio(), mtime=0))
        runner.step("pack boot.img", [
            sys.executable, "-I", "-c", _RUN, script,
            "--header_version", "2", "--kernel", kernel, "--ramdisk", ramdisk, "--dtb", dtb,
            "--pagesize", "4096", "--base", "0", "--kernel_offset", "0x8000",
            "--ramdisk_offset", "0x01000000", "--tags_offset", "0x100", "--dtb_offset", "0x01f00000",
            "--os_version", "13.0.0", "--os_patch_level", "2023-10",
            "--cmdline", profile.boot["cmdline"], "-o", image])
    return image
