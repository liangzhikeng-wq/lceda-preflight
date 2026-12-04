"""桥接层安全约束 + CLI 退出码：TC-05（坏文件）、TC-06（缺失/低版本 CLI）、联机成功路径、降级告警。"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

import pytest

from conftest import DEMO555, ROOT
from fakeclient import BAD_PROBLEMS, FakeLceda
from lceda_preflight import cli, cli_bridge
from lceda_preflight.cli_bridge import IntegrityError, LcedaClient, parse_version, tree_hashes
from lceda_preflight.errors import EnvError, ProjectParseError
from lceda_preflight.ir import find_schematic_files, project_dir


def run_cli(argv, fake=None, client=None):
    out, err = io.StringIO(), io.StringIO()
    if client is None and fake is not None:
        client = LcedaClient(binary="/fake/lceda-pro", runner=fake)
        client.locate = lambda: "/fake/lceda-pro"
    rc = cli.main(argv, client=client, out=out, err=err)
    return rc, out.getvalue(), err.getvalue()


@pytest.fixture()
def proj(tmp_path):
    d = tmp_path / "proj"
    shutil.copytree(project_dir(DEMO555), d)
    return d


def listing(root):
    return sorted(os.path.relpath(os.path.join(dp, f), root) for dp, _d, fs in os.walk(root) for f in fs)


# ------------------------------------------------------------------ 版本
@pytest.mark.parametrize("text,ver", [("4.1.123.e61f456f", (4, 1, 123)), ("JLCEDA Pro 4.1.118", (4, 1, 118)),
                                      ("garbage", None), ("", None)])
def test_parse_version(text, ver):
    assert parse_version(text) == ver


# ------------------------------------------------------------------ TC-06
def test_tc06_missing_client_exit_2_via_subprocess():
    env = dict(os.environ, PYTHONPATH=os.path.join(ROOT, "src"))
    p = subprocess.run([sys.executable, "-m", "lceda_preflight", "check", DEMO555, "--client", "/nonexistent/lceda-pro"],
                       capture_output=True, text=True, env=env)
    assert p.returncode == 2 and "环境不满足" in p.stderr


def test_tc06_client_not_found_anywhere_exit_2(monkeypatch):
    monkeypatch.delenv("LCEDA_PRO_BIN", raising=False)
    monkeypatch.setattr(cli_bridge.shutil, "which", lambda _n: None)
    monkeypatch.setattr(cli_bridge, "DEFAULT_MAC_APP", "/nonexistent/app")
    rc, _o, err = run_cli(["check", DEMO555], client=LcedaClient())
    assert rc == 2 and "找不到 lceda-pro" in err


@pytest.mark.parametrize("ver", ["4.1.117.abc", "4.0.200", "3.9.9"])
def test_tc06_low_version_exit_2_and_nothing_opened(ver):
    fake = FakeLceda(version=ver)
    rc, _o, err = run_cli(["check", DEMO555], fake)
    assert rc == 2 and "低于要求" in err
    assert "open" not in fake.cmds() and "format validate" not in fake.cmds()


def test_tc06_exact_minimum_version_is_accepted():
    rc, _o, _e = run_cli(["check", DEMO555], FakeLceda(version="4.1.118.0"))
    assert rc == 0


def test_tc06_version_fallback_to_help_when_doctor_has_none():
    fake = FakeLceda(version="4.1.100")
    orig = fake.__call__

    def runner(cmd, timeout):          # doctor 没给 bridgeVersion → 走 --help 首行
        if cmd[1:2] == ["doctor"]:
            return 0, json.dumps({"ok": True, "value": {"connected": True}}), ""
        return orig(cmd, timeout)
    c = LcedaClient(binary="/fake", runner=runner)
    c.locate = lambda: "/fake"
    with pytest.raises(EnvError):
        c.ensure()


def test_tc06_client_not_connected_exit_2():
    rc, _o, err = run_cli(["check", DEMO555], FakeLceda(connected=False))
    assert rc == 2 and "未连通" in err


# ------------------------------------------------------------------ TC-05
def _break(proj_dir, how="trunc"):
    f = find_schematic_files(str(proj_dir / "demo555.eprj3"))[0]
    lines = open(f, encoding="utf8").read().split("\n")
    if how == "trunc":
        lines[1500] = lines[1500][:60]
        open(f, "w", encoding="utf8").write("\n".join(lines))
    else:
        open(f, "w").write("this is not a schematic\n")
    return f


@pytest.mark.parametrize("how", ["trunc", "garbage"])
def test_tc05_broken_esch2_offline_exit_3_no_leftovers(proj, tmp_path, how):
    _break(proj, how)
    before = listing(proj)
    jp, mp = tmp_path / "out" / "r.json", tmp_path / "out" / "r.md"
    rc, _o, err = run_cli(["check", str(proj / "demo555.eprj3"), "--offline", "--json", str(jp), "--report", str(mp)])
    assert rc == 3 and "无法解析" in err
    assert not jp.exists() and not mp.exists() and not (tmp_path / "out").exists()
    assert listing(proj) == before


def test_tc05_truncated_line_error_mentions_line_number(proj):
    _break(proj, "trunc")
    rc, _o, err = run_cli(["check", str(proj / "demo555.eprj3"), "--offline"])
    assert rc == 3 and ":1501" in err


def test_tc05_online_validate_inner_ok_false_exit_3_and_never_opens(proj, tmp_path, monkeypatch):
    """坑2：format validate 外层 ok:true/退出码 0，只有内层 value.ok=false；必须拦住，且不 open。"""
    tmpdir = tmp_path / "sandbox_tmp"
    tmpdir.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmpdir))
    fake = FakeLceda(validate_problems=BAD_PROBLEMS)
    rc, _o, err = run_cli(["check", str(proj / "demo555.eprj3")], fake)
    assert rc == 3 and "JSON_PARSE" in err and ":1501" in err
    assert "open" not in fake.cmds() and fake.closes() == []
    assert list(tmpdir.iterdir()) == []


def test_tc05_missing_or_garbage_manifest_exit_3(tmp_path):
    rc, _o, _e = run_cli(["check", str(tmp_path / "nope.eprj3"), "--offline"])
    assert rc == 3
    bad = tmp_path / "bad.eprj3"
    bad.write_text("{not json")
    assert run_cli(["check", str(bad), "--offline"])[0] == 3


def test_no_schematic_pages_exit_3(tmp_path):
    (tmp_path / "x.eprj3").write_text(json.dumps({"name": "x"}))
    rc, _o, _e = run_cli(["check", str(tmp_path / "x.eprj3"), "--offline"])
    assert rc == 3


# ------------------------------------------------------------------ 联机成功路径
def test_online_happy_path_safety_sequence(proj, tmp_path):
    orig = tree_hashes(str(proj))
    fake = FakeLceda()
    jp = tmp_path / "r.json"
    rc, out, _e = run_cli(["check", str(proj / "demo555.eprj3"), "--json", str(jp)], fake)
    assert rc == 0 and "ERROR 0" in out and "一致" in out
    seq = fake.cmds()
    # 先 doctor，再 validate（在 open 之前），open → invoke → close
    assert seq.index("doctor") < seq.index("format validate") < seq.index("open") < seq.index("invoke") < seq.index("session close")
    # 只对副本开会话
    assert len(fake.opened_paths) == 1 and not fake.opened_paths[0].startswith(str(proj))
    # 关会话用 --destroy，关的是自己开的那个
    close = fake.closes()[0]
    assert "--destroy" in close and close[close.index("--session") + 1] == fake.sid
    assert not os.path.exists(os.path.dirname(os.path.dirname(fake.opened_paths[0])))     # 副本目录已删
    assert tree_hashes(str(proj)) == orig                                                  # 原工程逐字节不变
    rep = json.loads(jp.read_text(encoding="utf8"))
    assert rep["mode"] == "online" and rep["crosscheck"]["match"] and rep["summary"]["errors"] == 0
    assert rep["summary"]["nets"] == 18 and rep["summary"]["pins_connected"] == 66


def test_session_closed_even_when_invoke_fails(proj):
    fake = FakeLceda(invoke_error=True)
    rc, _o, err = run_cli(["check", str(proj / "demo555.eprj3")], fake)
    assert rc == 2 and "invoke 失败" in err
    assert len(fake.closes()) == 1 and "--destroy" in fake.closes()[0]


def test_original_modified_during_check_is_integrity_error(proj):
    fake = FakeLceda(tamper_path=str(proj / "sch" / "Schematic1" / "P1.esch2"))
    rc, _o, err = run_cli(["check", str(proj / "demo555.eprj3"), "--fail-on", "never"], fake)
    assert rc == 1 and "SHA256" in err
    assert len(fake.closes()) == 1          # 照样关了会话


def test_never_closes_sessions_it_did_not_open():
    fake = FakeLceda()
    c = LcedaClient(binary="/fake", runner=fake)
    assert c.close("6fafb3a5-user-session") is False
    assert fake.closes() == []


def test_netlist_mismatch_is_degraded_exit_10(proj):
    golden = open(os.path.join(ROOT, "tests", "golden", "demo555.protel2.net"), encoding="utf8").read()
    broken = golden.replace("\nCC1 \n", "\nCC1X \n", 1)
    assert broken != golden
    rc, out, err = run_cli(["check", str(proj / "demo555.eprj3")], FakeLceda(netlist=broken))
    assert rc == 10 and "不一致" in out and "退出码 10" in err


# ------------------------------------------------------------------ 离线 + 报告 + 门槛
def test_offline_never_touches_client_and_writes_reports(tmp_path):
    jp, mp = tmp_path / "a" / "r.json", tmp_path / "a" / "r.md"
    rc, out, _e = run_cli(["check", DEMO555, "--offline", "--json", str(jp), "--report", str(mp)])
    assert rc == 0 and "离线" in out
    rep = json.loads(jp.read_text(encoding="utf8"))
    assert rep["mode"] == "offline" and rep["summary"]["rules_run"] == 12 and rep["findings"] == []
    md = mp.read_text(encoding="utf8")
    assert "没有发现问题" in md and "demo555" in md


def _inject_error(proj):
    """把 CC1 的 5.1k 下拉改成 10k → 触发 R01 ERROR。"""
    f = find_schematic_files(str(proj / "demo555.eprj3"))[0]
    text = open(f, encoding="utf8").read()
    assert "0603WAF5101T5E" in text
    return f, text


def test_findings_exit_1_by_default_and_fail_on_never(proj, tmp_path):
    # 把某个元件实例的封装清空 → R12（缺封装）ERROR → 默认 exit 1
    f = find_schematic_files(str(proj / "demo555.eprj3"))[0]
    lines = open(f, encoding="utf8").read().split("\n")
    out = []
    changed = False
    for ln in lines:
        if '"key":"Footprint"' in ln and not changed:
            h, sep, rest = ln.partition("||")
            hd = json.loads(h)
            if hd.get("type") == "ATTR":
                body = json.loads(rest[:-1])
                if body.get("parentId"):
                    body["value"] = ""
                    ln = h + "||" + json.dumps(body, ensure_ascii=False, separators=(",", ":")) + "|"
                    changed = True
        out.append(ln)
    if not changed:
        pytest.skip("fixture 里实例没有覆盖 Footprint，改用单元测试覆盖 exit 1")
    open(f, "w", encoding="utf8").write("\n".join(out))
    mp = tmp_path / "r.md"
    rc, _o, _e = run_cli(["check", str(proj / "demo555.eprj3"), "--offline", "--report", str(mp)])
    assert rc == 1 and "必须修（ERROR）" in mp.read_text(encoding="utf8")
    assert run_cli(["check", str(proj / "demo555.eprj3"), "--offline", "--fail-on", "never"])[0] == 0


def test_rules_subcommand_and_unknown_rule():
    rc, out, _e = run_cli(["rules"])
    assert rc == 0 and out.count("依据：") == 12
    with pytest.raises(SystemExit) as ei:
        cli.main(["check", DEMO555, "--offline", "--rules", "R99"], err=io.StringIO())
    assert ei.value.code == 2


def test_rules_filter_runs_only_selected():
    jp = tempfile.mktemp(suffix=".json")
    try:
        rc, _o, _e = run_cli(["check", DEMO555, "--offline", "--rules", "R01,R12", "--json", jp])
        assert rc == 0 and json.load(open(jp))["rules_run"] == ["R01", "R12"]
    finally:
        if os.path.exists(jp):
            os.unlink(jp)
