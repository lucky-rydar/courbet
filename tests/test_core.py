import shutil
import subprocess
from pathlib import Path

import pytest

from courbet import config, sources, ui, userspace

ROOT = Path(__file__).resolve().parents[1]


def project(tmp_path, **profiles):
    (tmp_path / ".courbet").touch()
    (tmp_path / "profiles").mkdir()
    for name, text in profiles.items():
        (tmp_path / "profiles" / f"{name}.yaml").write_text(text)
    return tmp_path


def test_default_profile_loads():
    p = config.load_profile(ROOT, "debian")
    assert p.userspace.name == "debian-trixie"
    assert p.kernel.source == "linux"
    assert p.out == ROOT / "out" / "debian"


def test_find_root_walks_up(tmp_path):
    project(tmp_path)
    (tmp_path / "a" / "b").mkdir(parents=True)
    assert config.find_root(tmp_path / "a" / "b") == tmp_path


def test_extends_merges_and_replaces_lists(tmp_path):
    root = project(
        tmp_path,
        base="sources: {linux: {git: u, ref: r}}\nkernel: {source: linux, dtb: d, config: [c], patches: [a]}\n"
             "userspace: {name: debian-trixie, packages: [xx]}\n",
        child="extends: base\nuserspace: {packages: [yy]}\n",
    )
    p = config.load_profile(root, "child")
    assert p.userspace.packages == ["yy"]
    assert p.userspace.name == "debian-trixie"
    assert p.kernel.patches == ["a"]


@pytest.mark.parametrize("userspace_block", [
    "{name: arch}", "{name: debian-trixie, release: x}", "{name: debian-trixie, packages: ['a b']}",
])
def test_bad_userspace_is_rejected(tmp_path, userspace_block):
    root = project(tmp_path, p=f"sources: {{}}\nkernel: {{source: l, dtb: d, config: [c]}}\nuserspace: {userspace_block}\n")
    with pytest.raises(config.ConfigError):
        config.load_profile(root, "p")


def test_references_resolve_to_sources_and_project(tmp_path):
    p = config.load_profile(ROOT, "debian")
    assert p.resolve("linux:arch/x") == [ROOT / "src" / "linux" / "arch/x"]
    assert p.resolve("config/debian.fragment") == [ROOT / "config/debian.fragment"]
    with pytest.raises(config.ConfigError):
        p.resolve("nope:x")


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True,
                   capture_output=True)


def test_patching_twice_is_harmless(tmp_path):
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "f").write_text("one\n")
    git(tree, "init", "-q")
    git(tree, "add", "f")
    git(tree, "commit", "-qm", "i")
    patch = tmp_path / "p.patch"
    patch.write_text("--- a/f\n+++ b/f\n@@ -1 +1 @@\n-one\n+two\n")
    extra = tmp_path / "x.dtsi"
    extra.write_text("tail\n")
    appends = [(tree / "f", extra)]
    assert sources.patch_tree(tree, [patch], appends) == 2
    assert sources.patch_tree(tree, [patch], appends) == 0
    assert (tree / "f").read_text() == "two\ntail\n"


def test_keyfile_values_are_escaped():
    assert userspace.keyfile_value(" a\\b\n") == "\\sa\\\\b\\n"


def test_log_lines_are_cleaned():
    assert ui.clean("\x1b[31mred\x1b[0m\ttab\x07") == "red    tab"


def test_runner_keeps_full_log_and_reports_failure(tmp_path):
    r = ui.Runner(verbose=False, log_dir=tmp_path)
    with pytest.raises(ui.StepFailed):
        r.step("boom", ["sh", "-c", "seq 1 50; printf 'a\\rb\\n'; exit 3"])
    log = (tmp_path / "boom.log").read_text()
    assert "1\n2\n" in log and "50\na\nb\n" in log


def test_status_is_parsed():
    s = __import__("courbet.phone").phone.parse(
        "h", "8100.5 1.0\n---\nwlan0 UP 192.0.2.5/24 \n---\nPOWER_SUPPLY_CAPACITY=76\n"
             "POWER_SUPPLY_CURRENT_AVG=-74615\nPOWER_SUPPLY_TEMP=276\n")
    assert (s.uptime, s.wifi_ip, s.percent, s.current_ma, s.temp) == (8100, "192.0.2.5", 76, -74, 27.6)


def test_stage_holds_no_plain_password_and_allows_password_login_without_keys(tmp_path):
    if not shutil.which("openssl"):
        pytest.skip("no openssl")
    userspace.write_stage(tmp_path, userspace.Provision("u", "hunter2secret"))
    assert "hunter2secret" not in "".join(p.read_text() for p in tmp_path.rglob("*") if p.is_file())
    assert "PasswordAuthentication yes" in (tmp_path / "root/etc/ssh/sshd_config.d/10-courbet.conf").read_text()


def test_wrong_product_is_not_flashed():
    from courbet import flash
    flash.check_product("product: courbet\nFinished.", False)
    with pytest.raises(config.ConfigError):
        flash.check_product("product: sweet\n", False)
