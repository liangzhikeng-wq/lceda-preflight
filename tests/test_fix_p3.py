"""P3 L3 自动修复闭环单测：离线规划器/裁判/路径保护/回滚 + 联机 TC-02/TC-03。"""
import copy
import io
import json
import os
import shutil
import pytest

from lceda_preflight import EXIT_ENV, EXIT_FIX_FAIL, EXIT_OK
from lceda_preflight.cli import main as cli_main
from lceda_preflight.cli_bridge import LcedaClient, tree_hashes
from lceda_preflight.errors import EnvError
from lceda_preflight.fix.judge import count_drc_errors, evaluate_fix
from lceda_preflight.fix.planner import build_fix_plan
from lceda_preflight.fix.runner import default_fixed_dir, run_autofix
from lceda_preflight.ir import load_project
from lceda_preflight.rules import ERROR, WARN, Finding, run_rules
from lceda_preflight.semantic.calc_rules import run_calc_rules
from lceda_preflight.semantic.schema import validate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = {n: os.path.join(ROOT, "fixtures", n) for n in ("demo555", "tp4056", "ch340", "esp32c3", "stm32")}
FIXPLAN_SCHEMA = json.load(open(os.path.join(ROOT, "schemas", "fixplan.schema.json"), encoding="utf-8"))


def test_planner_f1_missing_cc_pulldown():
    ir = copy.deepcopy(load_project(FIXTURES["tp4056"]))
    ir.components.pop("R1")
    for n in ir.nets.values():
        n.pins = [(r, pn) for r, pn in n.pins if r != "R1"]
    findings, _ = run_rules(ir)
    plan = build_fix_plan(ir, findings)
    assert validate(plan, FIXPLAN_SCHEMA) == []
    assert len(plan["actions"]) == 1
    act = plan["actions"][0]
    assert act["fix_class"] == "F1" and act["op"] == "add_part_and_wire"
    assert act["lcsc"] == "C23186" and act["pin_nets"]["1"] == "CC1" and act["pin_nets"]["2"] == "GND"


def test_planner_f2_wrong_cc_value():
    ir = copy.deepcopy(load_project(FIXTURES["tp4056"]))
    ir.comp("R1").props["Value"] = "10kΩ"
    findings, _ = run_rules(ir)
    plan = build_fix_plan(ir, findings)
    assert validate(plan, FIXPLAN_SCHEMA) == []
    assert len(plan["actions"]) == 1
    assert plan["actions"][0]["fix_class"] == "F2"
    assert plan["actions"][0]["ref"] == "R1" and plan["actions"][0]["new_value"] == "5.1kΩ"


def test_planner_f3_led_resistor_too_small():
    ir = copy.deepcopy(load_project(FIXTURES["tp4056"]))
    ir.comp("R4").props["Value"] = "50Ω"
    findings, _ = run_rules(ir)
    plan = build_fix_plan(ir, findings)
    assert validate(plan, FIXPLAN_SCHEMA) == []
    f3 = [a for a in plan["actions"] if a["fix_class"] == "F3"]
    assert len(f3) == 1 and f3[0]["ref"] == "R4"


def test_planner_f4_tp4056_charge_current_tc03():
    ir = load_project(FIXTURES["tp4056"])
    fs = run_calc_rules(ir, req="充电电流≤500mA")
    plan = build_fix_plan(ir, fs)
    assert validate(plan, FIXPLAN_SCHEMA) == []
    assert len(plan["actions"]) == 1
    assert plan["actions"][0]["fix_class"] == "F4"
    assert plan["actions"][0]["ref"] == "R3" and plan["actions"][0]["new_value"] == "2.4kΩ"


def test_planner_f5_crystal_load_caps():
    ir = copy.deepcopy(load_project(FIXTURES["stm32"]))
    ir.comp("C9").props["Value"] = "100pF"
    ir.comp("C10").props["Value"] = "100pF"
    findings, _ = run_rules(ir)
    plan = build_fix_plan(ir, findings)
    assert validate(plan, FIXPLAN_SCHEMA) == []
    f5 = [a for a in plan["actions"] if a["fix_class"] == "F5"]
    assert {a["ref"] for a in f5} == {"C9", "C10"}
    assert all(a["new_value"] == "33pF" for a in f5)


def test_count_drc_errors_distinguishes_warn_and_error():
    real_drc_warns = [
        {"type": "warn", "rule": "ATTRMATCHCODE", "primitives": [{"name": "R3"}]},
        {"type": "warn", "rule": "CHECKFLOATPIN", "primitives": [{"name": "J1"}, {"name": "J2"}]},
    ]
    assert count_drc_errors(real_drc_warns) == 0
    with_err = real_drc_warns + [{"type": "error", "rule": "SHORT", "primitives": [{"name": "N1"}]}]
    assert count_drc_errors(with_err) == 1
    assert count_drc_errors({"ok": True, "errors": []}) == 0
    assert count_drc_errors({"ok": False}) == 1


def test_judge_pass_and_fail_conditions():
    plan = {"version": "1.0", "actions": [{"fix_class": "F4", "rule": "SEM-CHG-CURRENT", "op": "set_value",
                                           "ref": "R3", "target_refs": ["U1", "R3"], "target_nets": ["PROG"], "reason": "x"}]}
    before = [Finding("SEM-CHG-CURRENT", ERROR, "过流", "msg", refs=["U1", "R3"], nets=["PROG"])]
    j_ok = evaluate_fix(plan, before, [], orig_unchanged=True, validate_ok=True, crosscheck_ok=True,
                        drc_before=[], drc_after=[{"type": "warn", "rule": "ATTRMATCHCODE", "primitives": [{"name": "R3"}]}])
    assert j_ok.passed is True and j_ok.new_drc_errors == 0

    j_drc = evaluate_fix(plan, before, [], orig_unchanged=True, validate_ok=True, crosscheck_ok=True,
                         drc_before=[], drc_after=[{"type": "error", "rule": "SHORT", "primitives": [{"name": "A"}]}])
    assert j_drc.passed is False and j_drc.new_drc_errors == 1

    j_still = evaluate_fix(plan, before, before, orig_unchanged=True, validate_ok=True, crosscheck_ok=True,
                           drc_before=[], drc_after=[])
    assert j_still.passed is False and j_still.targets_resolved is False

    j_new_err = evaluate_fix(plan, before, [Finding("R09", ERROR, "短路", "msg", refs=["U1"], nets=["GND"])],
                             orig_unchanged=True, validate_ok=True, crosscheck_ok=True,
                             drc_before=[], drc_after=[])
    assert j_new_err.passed is False and j_new_err.new_l1_errors == 1

    # BLOCKER #3: fatalError 必须计错；旧错消失+新错出现（总数相同）也必须判新增错误；None 不能当 0
    assert count_drc_errors([{"type": "fatalError", "rule": "FATAL1", "primitives": [{"name": "U1"}]}]) == 1
    j_fatal = evaluate_fix(plan, before, [], orig_unchanged=True, validate_ok=True, crosscheck_ok=True,
                           drc_before=[], drc_after=[{"type": "fatalError", "rule": "FATAL1", "primitives": [{"name": "U1"}]}])
    assert j_fatal.passed is False and j_fatal.new_drc_errors == 1
    j_swap = evaluate_fix(
        plan, before, [], orig_unchanged=True, validate_ok=True, crosscheck_ok=True,
        drc_before=[{"type": "error", "rule": "OLD", "primitives": [{"name": "A"}]}],
        drc_after=[{"type": "error", "rule": "NEW", "primitives": [{"name": "B"}]}],
    )
    assert j_swap.passed is False and j_swap.new_drc_errors == 1
    j_none = evaluate_fix(plan, before, [], orig_unchanged=True, validate_ok=True, crosscheck_ok=True,
                          drc_before=None, drc_after=None, require_drc=True)
    assert j_none.passed is False

    # BLOCKER #4: R11 finding 的 nets 为空时，只要 ref 仍在，targets_resolved 必为 False
    plan_f5 = {"version": "1.0", "actions": [{"fix_class": "F5", "rule": "R11", "op": "set_value",
                                              "ref": "C9", "target_refs": ["Y1", "C9"], "target_nets": ["OSC_IN"], "reason": "x"}]}
    r11_after = [Finding("R11", WARN, "Y1 负载电容与 CL 不匹配", "msg", refs=["Y1", "C9"], nets=[])]
    j_r11 = evaluate_fix(plan_f5, [Finding("R01", ERROR, "x", "x"), *r11_after], r11_after,
                         orig_unchanged=True, validate_ok=True, crosscheck_ok=True,
                         drc_before=[], drc_after=[])
    assert j_r11.passed is False and j_r11.targets_resolved is False


def test_codex_hardening_guards(tmp_path):
    from lceda_preflight.fix.runner import _atomic_publish_dir, _same_or_inside
    # BLOCKER #1: macOS 大小写变体必须识别为同一目录
    orig = tmp_path / "tp4056"
    shutil.copytree(FIXTURES["tp4056"], orig)
    upper_variant = str(tmp_path / "TP4056")
    assert _same_or_inside(upper_variant, str(orig)) is True

    # BLOCKER #2: 原子发布在移走旧目标后、替换新目标失败时，必须恢复旧目标且不留半成品
    old_dst = tmp_path / "fixed_dst"
    old_dst.mkdir()
    (old_dst / "keep.txt").write_text("old-data", encoding="utf-8")
    good_stage = tmp_path / "good_stage"
    good_stage.mkdir()
    (good_stage / "new.txt").write_text("new-data", encoding="utf-8")
    real_rename = os.rename
    rename_calls = {"n": 0}
    def flaky_rename(src, dst):
        rename_calls["n"] += 1
        if rename_calls["n"] == 2:   # 第 1 次把 old_dst 移到 backup 成功，第 2 次把 stage 移到 target 失败
            raise OSError("simulated rename failure")
        return real_rename(src, dst)
    import unittest.mock as mock
    with mock.patch("os.rename", side_effect=flaky_rename):
        with pytest.raises(OSError):
            _atomic_publish_dir(str(good_stage), str(old_dst), overwrite=True)
    assert (old_dst / "keep.txt").read_text(encoding="utf-8") == "old-data"
    assert not (old_dst / "new.txt").exists()

    # BLOCKER #5: --json 指向 --fixed-out 内部（含尚不存在目录的大小写变体）必须返回 EXIT_ENV 且不写文件
    fx_out = tmp_path / "Review-Nonexistent-Fixed"
    jp = tmp_path / "review-nonexistent-fixed" / "report.json"
    out, err = io.StringIO(), io.StringIO()
    rc = cli_main(["check", str(orig), "--fix", "--fixed-out", str(fx_out), "--json", str(jp)], out=out, err=err)
    assert rc == EXIT_ENV and not jp.exists()

    # MUST-FIX #6: 分别独立验证「非 calc 来源（合法阻值）」与「calc 来源（越界 120Ω）」均被 F4 拒绝
    ir = load_project(str(orig))
    llm_only_f4 = [Finding("SEM-CHG-CURRENT", ERROR, "llm", "msg", refs=["U1", "R3"], nets=["PROG"],
                           evidence={"source": "llm", "fix": {"ref": "R3", "field": "value", "new": "2.4kΩ"}})]
    assert build_fix_plan(ir, llm_only_f4)["actions"] == []
    calc_oob_f4 = [Finding("SEM-CHG-CURRENT", ERROR, "calc", "msg", refs=["U1", "R3"], nets=["PROG"],
                           evidence={"source": "calc", "fix": {"ref": "R3", "field": "value", "new": "120Ω"}})]
    assert build_fix_plan(ir, calc_oob_f4)["actions"] == []

    # MUST-FIX #7: LcedaClient.close 仅在 JSON ok:true 时移除 sid（空响应/非 JSON 即使 rc==0 也失败并保留待重试）
    calls = []
    def fake_runner(cmd, timeout):
        calls.append(cmd)
        if len(calls) == 1:
            return 0, "", ""
        if len(calls) == 2:
            return 0, "not-json", ""
        return 0, '{"ok": true}', ""
    c = LcedaClient(binary="/bin/true", runner=fake_runner)
    c._opened.append("sid-1")
    assert c.close("sid-1") is False and "sid-1" in c._opened
    c.close_all_mine()
    assert "sid-1" not in c._opened and len(calls) == 3

    # MUST-FIX #9: F5 单侧多颗并联电容时保守跳过
    ir_stm = copy.deepcopy(load_project(FIXTURES["stm32"]))
    c9 = ir_stm.comp("C9")
    c9.props["Value"] = "100pF"
    c9_dup = copy.deepcopy(c9)
    c9_dup.ref = "C99"
    ir_stm.components["C99"] = c9_dup
    ir_stm.nets["OSC_IN"].pins.append(("C99", "1"))
    ir_stm.nets["GND"].pins.append(("C99", "2"))
    r11_f = [Finding("R11", WARN, "Y1 负载电容与 CL 不匹配", "msg", refs=["Y1", "C9"], nets=[])]
    assert build_fix_plan(ir_stm, r11_f)["actions"] == []


def test_cli_fix_rejects_offline_with_exit_2(tmp_path):
    out, err = io.StringIO(), io.StringIO()
    rc = cli_main(["check", FIXTURES["tp4056"], "--offline", "--fix"], out=out, err=err)
    assert rc == EXIT_ENV
    assert "--offline" in err.getvalue()


def test_runner_refuses_overlap_and_existing_without_overwrite(tmp_path):
    orig = tmp_path / "proj"
    shutil.copytree(FIXTURES["tp4056"], orig)
    ir = load_project(str(orig))
    fs = run_calc_rules(ir, req="充电电流≤500mA")
    with pytest.raises(EnvError):
        run_autofix(str(orig), before_ir=ir, before_findings=fs, fixed_out=str(orig))
    existing = tmp_path / "already"
    existing.mkdir()
    with pytest.raises(EnvError):
        run_autofix(str(orig), before_ir=ir, before_findings=fs, fixed_out=str(existing), overwrite=False)
    assert default_fixed_dir(str(orig)).endswith(".preflight-fixed")


def _live_client_or_skip():
    c = LcedaClient()
    try:
        c.ensure()
    except EnvError:
        pytest.skip("本机未连接嘉立创EDA专业版客户端")
    return c


@pytest.mark.live
def test_live_tc03_autofix_and_sabotage_rollback(tmp_path):
    cli = _live_client_or_skip()
    orig = tmp_path / "tp4056_orig"
    shutil.copytree(FIXTURES["tp4056"], orig)
    h0 = tree_hashes(str(orig))
    fixed = tmp_path / "tp4056_fixed"
    jp = tmp_path / "tc03.json"
    out, err = io.StringIO(), io.StringIO()
    rc = cli_main(["check", str(orig), "--req", "充电电流≤500mA", "--fix", "--fixed-out", str(fixed), "--json", str(jp)],
                  client=cli, out=out, err=err)
    assert rc == EXIT_OK
    assert tree_hashes(str(orig)) == h0
    assert (fixed / ".preflight-fixed.json").is_file()

    # Sabotage rollback -> exit 4, zero leftover dir
    sab_dir = tmp_path / "tp4056_sab"
    os.environ["PREFLIGHT_FIX_SABOTAGE"] = "1"
    try:
        rc2 = cli_main(["check", str(orig), "--req", "充电电流≤500mA", "--fix", "--fixed-out", str(sab_dir)],
                       client=cli, out=io.StringIO(), err=io.StringIO())
    finally:
        os.environ.pop("PREFLIGHT_FIX_SABOTAGE", None)
    assert rc2 == EXIT_FIX_FAIL
    assert not sab_dir.exists()
    assert tree_hashes(str(orig)) == h0
