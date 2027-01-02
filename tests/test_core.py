import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from courbet import apps, ask, config, flash, sources, ui, userspace
from courbet.cli import app


def workspace(tmp_path, **profiles):
    for name, text in profiles.items():
        (tmp_path / "profiles" / name).mkdir(parents=True)
        (tmp_path / "profiles" / name / "profile.yaml").write_text(text)
    return tmp_path


def test_builtin_profile_works_in_an_empty_directory(tmp_path):
    p = config.load_profile(tmp_path, "debian")
    assert p.userspace.name == "debian-trixie"
    assert p.out == tmp_path / "out" / "debian"
    assert p.source("linux").directory(p.root) == tmp_path / "out" / "src" / "linux"
    for ref in (*p.kernel.config, *p.kernel.patches):
        if ":" not in ref:
            assert p.resolve(ref)[0].is_file()


def test_paths_belong_to_the_profile_that_wrote_them(tmp_path):
    root = workspace(tmp_path, mine="extends: debian\nuserspace: {packages: [yy]}\n",
                     own="extends: debian\nkernel: {patches: ['patches/a.patch']}\n")
    mine = config.load_profile(root, "mine")
    assert mine.userspace.packages == ["yy"]
    assert mine.userspace.name == "debian-trixie"
    assert str(config.BUILTIN / "debian/config/debian.fragment") in mine.kernel.config
    own = config.load_profile(root, "own")
    assert own.kernel.patches == [str(root / "profiles/own/patches/a.patch")]


def test_unknown_profile_names_the_available_ones(tmp_path):
    with pytest.raises(config.ConfigError, match="debian"):
        config.load_profile(tmp_path, "nope")


@pytest.mark.parametrize("userspace_block", [
    "{name: arch}", "{name: debian-trixie, release: x}", "{name: debian-trixie, packages: ['a b']}",
])
def test_bad_userspace_is_rejected(tmp_path, userspace_block):
    root = workspace(tmp_path, p=f"sources: {{}}\nkernel: {{source: l, dtb: d, config: [c]}}\nuserspace: {userspace_block}\n")
    with pytest.raises(config.ConfigError):
        config.load_profile(root, "p")


def test_source_references_resolve(tmp_path):
    p = config.load_profile(tmp_path, "debian")
    assert p.resolve("linux:arch/x") == [tmp_path / "out" / "src" / "linux" / "arch/x"]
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


def test_wifi_list_puts_the_connected_network_first():
    text = " :90:other\n*:40:home\\:net\n :95:\n :50:other\n"
    assert ask.parse_wifi(text) == ["home:net", "other"]


def test_selection_by_number_or_path():
    assert ask.pick("2, /tmp/k.pub", ["a", "b"]) == ["b", "/tmp/k.pub"]


def test_default_ssh_key_comes_first(tmp_path):
    (tmp_path / ".ssh").mkdir()
    for name in ("a.pub", "id_ed25519.pub", "id_ed25519"):
        (tmp_path / ".ssh" / name).write_text("x")
    assert [k.name for k in ask.host_keys(tmp_path)] == ["id_ed25519.pub", "a.pub"]


def test_sources_live_under_out_and_src_is_not_a_profile(tmp_path):
    p = config.load_profile(tmp_path, "debian")
    assert p.source("linux").directory(p.root) == tmp_path / "out" / "src" / "linux"
    with pytest.raises(config.ConfigError):
        config.load_profile(tmp_path, "src")


def test_local_settings_file_round_trips(tmp_path):
    config.save_local(tmp_path, config.Local(user="u", ssh_keys=[], wifi_ssid="a: b"))
    assert config.load_local(tmp_path) == config.Local(user="u", ssh_keys=[], wifi_ssid="a: b")


@pytest.mark.parametrize("command", ["fetch", "build", "flash"])
def test_profile_is_a_required_flag_and_there_are_no_targets(command):
    assert "--profile" in CliRunner().invoke(app, [command]).output
    result = CliRunner().invoke(app, [command, "-p", "debian", "all"])
    assert result.exit_code == 2 and "unexpected extra argument" in result.output


def test_a_profile_can_swap_in_a_local_kernel(tmp_path):
    root = workspace(tmp_path, mine="extends: debian\nsources: {linux: {path: tree}}\n")
    p = config.load_profile(root, "mine")
    assert p.source("linux").directory(root) == root / "profiles/mine/tree"


def test_build_has_no_flags_that_override_the_profile():
    result = CliRunner().invoke(app, ["build", "-p", "debian", "--source", "x"])
    assert result.exit_code == 2 and "No such option" in result.output


def test_sudo_password_is_read_as_plain_text(tmp_path, monkeypatch):
    monkeypatch.delenv("SUDO_PASSWORD", raising=False)
    assert apps.sudo_password(tmp_path) is None
    (tmp_path / ".env").write_text("# c\nSUDO_PASSWORD=a b$(x)='#\n")
    assert apps.sudo_password(tmp_path) == "a b$(x)='#"


def test_password_never_appears_on_a_command_line(tmp_path, monkeypatch):
    commands, inputs = [], []

    def run(cmd, **kwargs):
        commands.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="/tmp/w\n", stderr="")

    class FakeRunner:
        def step(self, title, cmd, input=None):
            commands.append(cmd)
            inputs.append(input)

    monkeypatch.setattr(apps.subprocess, "run", run)
    apps.install([tmp_path / "a.deb"], FakeRunner(), "u@h", "hunter2secret")
    assert "hunter2secret" not in str(commands)
    assert inputs == [None, "hunter2secret\n"]
    assert commands[-1][-1] == "rm -rf -- /tmp/w"


def test_runner_passes_input_without_logging_it(tmp_path):
    ui.Runner(log_dir=tmp_path).step("read", ["sh", "-c", "read x; echo got ${#x}"], input="secret\n")
    assert (tmp_path / "read.log").read_text() == "got 6\n"


def test_update_of_a_running_phone_keeps_a_backup_and_checks_the_device(tmp_path, monkeypatch):
    profile = config.load_profile(workspace(tmp_path), "debian")
    (profile.out / "modroot" / "lib" / "modules" / "6.1").mkdir(parents=True)
    (profile.out / "boot.img").write_bytes(b"ANDROID!")
    commands, inputs, scripts = [], [], []

    def run(cmd, **kwargs):
        commands.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="/tmp/w\n", stderr="")

    class FakeRunner:
        def step(self, title, cmd, input=None):
            commands.append([str(c) for c in cmd])
            inputs.append(input)
            scripts.extend(Path(c).read_text() for c in map(str, cmd) if c.endswith("update.sh") and Path(c).is_file())

    monkeypatch.setattr(flash.subprocess, "run", run)
    flash.update(profile, FakeRunner(), "u@h", "hunter2secret")

    assert "hunter2secret" not in str(commands) and "hunter2secret\n" in inputs
    script, = scripts
    backup = script.index("of=/var/backups/courbet-boot.img")
    write = script.index('of="$boot"')
    assert script.index("xiaomi,courbet") < backup < write < script.index("cmp ")
    assert "userdata" not in script
    assert commands[-1][-1] == "rm -rf -- /tmp/w"


POLICY_TEST = r"""
#include <assert.h>
#include "policy.h"

int main(void)
{
    /* temperature in 0.1 C, battery voltage in uV, current chosen last time in mA */
    assert(pm6150_fcc_ma(250, 3900000, 0) == 3000);
    assert(pm6150_fcc_ma(-1, 3900000, 3000) == 0);      /* freezing: no charging */
    assert(pm6150_fcc_ma(450, 3900000, 3000) == 0);     /* too hot: no charging */
    assert(pm6150_fcc_ma(100, 3900000, 3000) == 1000);  /* cool */
    assert(pm6150_fcc_ma(400, 3900000, 3000) == 1000);  /* warm */
    assert(pm6150_fcc_ma(250, 4260000, 3000) == 2000);  /* nearly full */
    assert(pm6150_fcc_ma(250, 4220000, 2000) == 2000);  /* no flapping on the voltage */
    assert(pm6150_fcc_ma(250, 4190000, 2000) == 3000);
    /* going back up needs 2 C of margin */
    assert(pm6150_fcc_ma(395, 3900000, 1000) == 1000);
    assert(pm6150_fcc_ma(379, 3900000, 1000) == 3000);
    assert(pm6150_fcc_ma(440, 3900000, 0) == 0);
    assert(pm6150_fcc_ma(429, 3900000, 0) == 1000);
    assert(pm6150_fcc_ma(10, 3900000, 0) == 0);
    assert(pm6150_fcc_ma(21, 3900000, 0) == 1000);

    /* online, negotiated mV, negotiated or advertised mA, wall charger,
     * dedicated charger (data pins shorted: neither a computer nor a hub) */
    assert(pm6150_icl_ma(0, 0, 0, 0, 0) == 500);
    assert(pm6150_icl_ma(1, 5000, 0, 0, 0) == 500);     /* a computer */
    assert(pm6150_icl_ma(1, 5000, 500, 1, 0) == 1500);  /* a charging port of a computer */
    assert(pm6150_icl_ma(1, 5000, 0, 1, 1) == 3000);    /* a wall charger: 15 W at 5 V */
    assert(pm6150_icl_ma(1, 5000, 1500, 1, 1) == 1500); /* Type-C said 1.5 A: keep to it */
    assert(pm6150_icl_ma(1, 5000, 3000, 0, 0) == 3000);
    assert(pm6150_icl_ma(1, 9000, 1700, 1, 1) == 1650); /* 15 W, not more */
    assert(pm6150_icl_ma(1, 9000, 3000, 1, 0) == 1650);
    assert(pm6150_icl_ma(1, 9000, 1000, 1, 0) == 1000); /* a weak 9 V supply */
    assert(pm6150_icl_ma(1, 12000, 3000, 1, 0) == 500); /* never asked for */

    /* battery uV, float uV of the limit, battery uA (positive = charging) */
    assert(!pm6150_limit_reached(4221000, 4200000, 1700000)); /* only the charge current lifts it */
    assert(!pm6150_limit_reached(4200000, 4200000, 400000));  /* still filling */
    assert(pm6150_limit_reached(4200000, 4200000, 90000));    /* tapered off: full to the limit */
    assert(pm6150_limit_reached(4300000, 4200000, -200000));  /* already above, limit lowered */
    assert(pm6150_limit_reached(4230000, 4200000, 0));
    assert(!pm6150_limit_reached(4190000, 4200000, -200000)); /* below and feeding the phone */
    assert(!pm6150_limit_reached(4100000, 4200000, 0));
    return 0;
}
"""


@pytest.mark.skipif(not shutil.which("gcc"), reason="needs gcc")
def test_charging_limits_follow_temperature_and_charger(tmp_path):
    patch = (Path(__file__).parents[1] / "profiles/debian/patches/courbet-charger.patch").read_text()
    body = patch.split("+++ b/drivers/power/supply/qcom_pm6150_policy.h\n", 1)[1].split("\n--- ", 1)[0]
    (tmp_path / "policy.h").write_text("".join(l[1:] + "\n" for l in body.splitlines() if l.startswith("+")))
    (tmp_path / "t.c").write_text(POLICY_TEST)
    subprocess.run(["gcc", "-Wall", "-Werror", "-o", tmp_path / "t", tmp_path / "t.c"], check=True)
    subprocess.run([tmp_path / "t"], check=True)
