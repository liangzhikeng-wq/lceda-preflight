"""P1 语义审查层（L2）完整单元测试：计算核、确定性计算规则、Schema、摘要、Prompt、Grounder、Providers 与 CLI 集成。"""
import copy
import http.server
import io
import json
import os
import socketserver
import threading
import pytest

from lceda_preflight import EXIT_ENV, EXIT_OK, EXIT_WARN
from lceda_preflight.cli import main
from lceda_preflight.ir import load_project
from lceda_preflight.semantic import calc
from lceda_preflight.semantic.calc_rules import run_calc_rules
from lceda_preflight.semantic.grounder import ground
from lceda_preflight.semantic.prompt import extract_json, render_prompt, template_sha256
from lceda_preflight.semantic.providers import resolve_provider
from lceda_preflight.semantic.providers.base import Provider, RawResult, clean_cli_env
from lceda_preflight.semantic.providers.mock import MockBadProvider, MockFabProvider, MockGoodProvider
from lceda_preflight.semantic.providers.openai_compat import OpenAICompatProvider
from lceda_preflight.semantic.runner import _load_schema, run_l2
from lceda_preflight.semantic.schema import validate
from lceda_preflight.semantic.summary import build_summary

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = {
    "demo555": os.path.join(ROOT, "fixtures", "demo555"),
    "tp4056": os.path.join(ROOT, "fixtures", "tp4056"),
    "ch340": os.path.join(ROOT, "fixtures", "ch340"),
    "esp32c3": os.path.join(ROOT, "fixtures", "esp32c3"),
    "stm32": os.path.join(ROOT, "fixtures", "stm32"),
}


# ---------------------------------------------------------------------------
# 1. calc.py 纯计算核测试
# ---------------------------------------------------------------------------

def test_calc_tp4056_ichg():
    assert pytest.approx(calc.tp4056_ichg_mA(1200.0), rel=1e-6) == 1000.0
    assert pytest.approx(calc.tp4056_ichg_mA(2400.0), rel=1e-6) == 500.0
    with pytest.raises(ValueError):
        calc.tp4056_ichg_mA(0)


def test_calc_ldo_headroom():
    assert pytest.approx(calc.ldo_headroom_V(3.0, 3.3, 1.1), abs=1e-6) == -1.4
    assert pytest.approx(calc.ldo_headroom_V(5.0, 3.3, 1.1), abs=1e-6) == 0.6
    assert pytest.approx(calc.ldo_headroom_V(3.7, 3.3, 0.25), abs=1e-6) == 0.15


def test_calc_led_current():
    assert pytest.approx(calc.led_current_mA(5.0, 2.0, 330.0), rel=1e-3) == 9.0909
    assert calc.led_current_mA(1.8, 2.0, 100.0) == 0.0
    with pytest.raises(ValueError):
        calc.led_current_mA(5.0, 2.0, -10)


def test_calc_divider_vout():
    assert pytest.approx(calc.divider_vout(5.0, 10000.0, 10000.0), rel=1e-6) == 2.5
    assert pytest.approx(calc.divider_vout(12.0, 30000.0, 10000.0), rel=1e-6) == 3.0
    with pytest.raises(ValueError):
        calc.divider_vout(5.0, 0, 0)


def test_calc_crystal_cl():
    assert pytest.approx(calc.crystal_cl_pF(20.0, 20.0, 3.0), rel=1e-6) == 13.0
    assert pytest.approx(calc.crystal_cl_pF(18.0, 18.0, 3.0), rel=1e-6) == 12.0
    with pytest.raises(ValueError):
        calc.crystal_cl_pF(0, 18.0)


def test_calc_astable555_hz():
    # R1=10k, R2=47k, C=10uF -> 1.44 / (104000 * 1e-5) = 1.3846 Hz
    assert pytest.approx(calc.astable555_hz(10000.0, 47000.0, 10e-6), rel=1e-3) == 1.3846
    with pytest.raises(ValueError):
        calc.astable555_hz(1000.0, 0.0, 1e-6)


def test_calc_rc_tau_and_pullup():
    assert pytest.approx(calc.rc_tau_s(10000.0, 100e-9), rel=1e-6) == 0.001
    assert pytest.approx(calc.pullup_current_mA(3.3, 4700.0), rel=1e-3) == 0.7021
    with pytest.raises(ValueError):
        calc.rc_tau_s(-1, 1e-6)
    with pytest.raises(ValueError):
        calc.pullup_current_mA(3.3, 0)


@pytest.mark.parametrize("target,expected", [
    (2400.0, 2400.0),
    (2401.0, 2700.0),
    (4999.0, 5100.0),
    (5100.0, 5100.0),
    (950.0, 1000.0),
    (125.0, 130.0),
])
def test_calc_ceil_series_e24(target, expected):
    assert calc.ceil_series(target, calc.E24) == pytest.approx(expected, rel=1e-6)


@pytest.mark.parametrize("target,expected", [
    (17.5, 18.0),
    (20.0, 22.0),
    (10.1, 10.0),
    (31.0, 33.0),
])
def test_calc_nearest_series_e12(target, expected):
    assert calc.nearest_series(target, calc.E12) == pytest.approx(expected, rel=1e-6)


def test_calc_formatters():
    assert calc.format_ohms(2400) == "2.4kΩ"
    assert calc.format_ohms(5100) == "5.1kΩ"
    assert calc.format_ohms(680) == "680Ω"
    assert calc.format_ohms(1_000_000) == "1MΩ"
    assert calc.format_farads_pF(18) == "18pF"
    assert calc.format_farads_pF(100_000) == "100nF"
    assert calc.format_farads_pF(10_000_000) == "10uF"


# ---------------------------------------------------------------------------
# 2. calc_rules.py（TC-03 / TC-04 & 5 套干净参考工程 0 ERROR）
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_clean_fixtures_zero_calc_errors(name):
    ir = load_project(FIXTURES[name])
    fs = run_calc_rules(ir)
    assert [f for f in fs if f.severity == "ERROR"] == []


def test_tc04_ldo_dropout_vbat_ams1117_triggers():
    ir = load_project(FIXTURES["stm32"])
    u2 = copy.deepcopy(ir)
    # 将 stm32 中 AMS1117 (U2) 的 VIN 改接到 VBAT
    comp = u2.comp("U2")
    assert comp is not None and "1117" in (comp.title + comp.value).upper()
    for p in comp.pins:
        if (p.name or "").upper() in ("VIN", "IN"):
            p.net = "VBAT"
    fs = run_calc_rules(u2)
    hits = [f for f in fs if f.rule == "SEM-LDO-DROPOUT"]
    assert len(hits) == 1
    assert hits[0].severity == "ERROR"
    assert "U2" in hits[0].refs
    assert hits[0].evidence["source"] == "calc"
    assert hits[0].evidence["fn"] == "ldo_headroom_V"
    assert hits[0].evidence["result"] < 0


def test_tc04_ldo_dropout_low_dropout_ap2112_clean():
    ir = load_project(FIXTURES["esp32c3"])
    u_ldo = copy.deepcopy(ir)
    # 将 AP2112K (低压差 ~0.25V) 接到 VBAT，标称 3.7V 下有余量，不应误报高压差 ERROR
    ldo = next(c for c in u_ldo.components.values() if "AP2112" in (c.title + c.value).upper())
    for p in ldo.pins:
        if (p.name or "").upper() in ("VIN", "IN"):
            p.net = "VBAT"
    fs = run_calc_rules(u_ldo)
    assert [f for f in fs if f.rule == "SEM-LDO-DROPOUT"] == []


def test_tc03_tp4056_charge_current_over_limit():
    ir = load_project(FIXTURES["tp4056"])
    # tp4056 参考工程 RPROG 默认 1.2kΩ → ~1000mA，需求要求 ≤500mA → 必报 ERROR 且建议 2.4kΩ
    fs = run_calc_rules(ir, req="充电电流≤500mA")
    hits = [f for f in fs if f.rule == "SEM-CHG-CURRENT"]
    assert len(hits) == 1
    assert hits[0].severity == "ERROR"
    assert hits[0].evidence["source"] == "calc"
    assert hits[0].evidence["fix"]["new"] == "2.4kΩ"


def test_tc03_tp4056_charge_current_within_limit_clean():
    ir = load_project(FIXTURES["tp4056"])
    # 1.2kΩ → 1000mA，满足 ≤1000mA / ≤1A，不报
    assert run_calc_rules(ir, req="充电电流≤1000mA") == []
    assert run_calc_rules(ir, req="charge current <= 1A") == []


def test_tc03_tp4056_charge_current_below_min():
    ir = copy.deepcopy(load_project(FIXTURES["tp4056"]))
    # 把 PROG 电阻改为 10kΩ → 120mA，要求 ≥500mA → 报低于下限
    u1 = next(c for c in ir.components.values() if "TP4056" in (c.title + c.value).upper())
    prog = next(p for p in u1.pins if (p.name or "").upper() == "PROG")
    for ref, _pn in ir.nets[prog.net].pins:
        c = ir.comp(ref)
        if c.prefix == "R":
            c.props["Value"] = "10kΩ"
    fs = run_calc_rules(ir, req="充电电流≥500mA")
    hits = [f for f in fs if f.rule == "SEM-CHG-CURRENT"]
    assert len(hits) == 1
    assert "低于需求下限" in hits[0].title


# ---------------------------------------------------------------------------
# 3. schema.py 校验器测试
# ---------------------------------------------------------------------------

def test_schema_valid_payload():
    schema_obj, _sha = _load_schema()
    good = {
        "findings": [{
            "rule_id": "SEM-CHG-CURRENT",
            "severity": "ERROR",
            "refs": ["U1", "R3"],
            "nets": ["PROG"],
            "claim": "TP4056 的 R3=1.2kΩ 使充电电流达 1000mA，超过 500mA 上限。",
            "suggestion": "把 R3 改为 2.4kΩ。",
            "evidence": [{"ref": "R3", "field": "value", "quoted": "1.2kΩ"}],
            "calc": {"fn": "tp4056_ichg_mA", "args": {"rprog_ohm": 1200}, "claimed_result": 1000.0},
            "fix": {"ref": "R3", "field": "value", "new": "2.4kΩ"},
        }],
        "summary": "发现 1 处充电电流超限。",
    }
    assert validate(good, schema_obj) == []


@pytest.mark.parametrize("bad_obj,needle", [
    ({"findings": []}, "missing required property 'summary'"),
    ({"findings": [], "summary": "", "extra": 1}, "unexpected additional property 'extra'"),
    ({"findings": [{"rule_id": "UNKNOWN", "severity": "ERROR", "refs": ["U1"], "nets": [],
                    "claim": "这是一条超过八个字的测试描述", "suggestion": "修改"}], "summary": "ok"}, "not in enum"),
    ({"findings": [{"rule_id": "SEM-OTHER", "severity": "CRITICAL", "refs": ["U1"], "nets": [],
                    "claim": "这是一条超过八个字的测试描述", "suggestion": "修改"}], "summary": "ok"}, "not in enum"),
    ({"findings": [{"rule_id": "SEM-OTHER", "severity": "ERROR", "refs": [""], "nets": [],
                    "claim": "这是一条超过八个字的测试描述", "suggestion": "修改"}], "summary": "ok"}, "minLength"),
    ({"findings": [{"rule_id": "SEM-OTHER", "severity": "ERROR", "refs": ["U1"], "nets": [],
                    "claim": "太短", "suggestion": "修改"}], "summary": "ok"}, "minLength"),
])
def test_schema_rejects_invalid_payloads(bad_obj, needle):
    schema_obj, _sha = _load_schema()
    errs = validate(bad_obj, schema_obj)
    assert errs and any(needle in e for e in errs)


# ---------------------------------------------------------------------------
# 4. summary.py & prompt.py 测试
# ---------------------------------------------------------------------------

def test_summary_whitelists_and_truncation():
    ir = load_project(FIXTURES["stm32"])
    s_full = build_summary(ir, req="检查晶振和供电")
    assert not s_full.truncated
    assert s_full.refs == frozenset(ir.components.keys())
    assert s_full.nets == frozenset(ir.nets.keys())
    assert s_full.data["requirement"] == "检查晶振和供电"

    s_small = build_summary(ir, req="检查供电", max_chars=500)
    assert s_small.truncated
    assert s_small.refs == frozenset(ir.components.keys())


def test_prompt_render_and_extract_variants():
    ir = load_project(FIXTURES["demo555"])
    s = build_summary(ir)
    p1, sha1 = render_prompt(s)
    p2, sha2 = render_prompt(s, retry_error="missing summary")
    assert sha1 == template_sha256() == sha2
    assert "上一次输出未通过" not in p1
    assert "missing summary" in p2

    # 1. Sentinel + <think> stripping
    raw = '<think>let me think {"ignored": 1}</think>\n<<<JSON\n{"findings": [], "summary": "ok"}\nJSON>>>'
    assert extract_json(raw) == {"findings": [], "summary": "ok"}
    # 2. Markdown json fence fallback
    raw2 = '分析如下：\n```json\n{"findings": [], "summary": "fence"}\n```'
    assert extract_json(raw2)["summary"] == "fence"
    # 3. Balanced brace fallback
    raw3 = '结论：{"findings": [], "summary": "plain"} 结束。'
    assert extract_json(raw3)["summary"] == "plain"
    # 4. Garbage raises ValueError
    with pytest.raises(ValueError):
        extract_json("not json at all")


# ---------------------------------------------------------------------------
# 5. grounder.py 零编造护栏测试
# ---------------------------------------------------------------------------

def test_grounder_drops_fabricated_refs_and_nets():
    ir = load_project(FIXTURES["demo555"])
    raw = [
        {"rule_id": "SEM-OTHER", "severity": "ERROR", "refs": ["U999"], "nets": ["GND"],
         "claim": "编造的元件 U999 存在风险", "suggestion": "删除"},
        {"rule_id": "SEM-OTHER", "severity": "WARN", "refs": ["U1"], "nets": ["FAKE_NET_42"],
         "claim": "编造的网络 FAKE_NET_42 存在风险", "suggestion": "修正"},
    ]
    gr = ground(raw, ir)
    assert gr.findings_raw == 2
    assert gr.findings_kept == 0
    assert gr.fabricated_raw_refs == 1
    assert gr.fabricated_raw_nets == 1
    assert gr.fabricated_reported == 0
    assert gr.dropped["fabricated_ref"] == 1
    assert gr.dropped["fabricated_net"] == 1


def test_grounder_evidence_and_calc_verification():
    ir = load_project(FIXTURES["tp4056"])
    u1 = next(c for c in ir.components.values() if "TP4056" in (c.title + c.value).upper())
    prog_pin = next(p for p in u1.pins if (p.name or "").upper() == "PROG")
    rprog = next(ir.comp(r) for r, _ in ir.nets[prog_pin.net].pins if ir.comp(r).prefix == "R")

    # 正确 evidence + 正确 calc + 正确 fix → 保留
    ok_item = {
        "rule_id": "SEM-CHG-CURRENT", "severity": "ERROR",
        "refs": [u1.ref, rprog.ref], "nets": [prog_pin.net],
        "claim": "充电电流 1000mA 超过 500mA 限制", "suggestion": "改用 2.4kΩ",
        "evidence": [{"ref": rprog.ref, "field": "value", "quoted": rprog.value}],
        "calc": {"fn": "tp4056_ichg_mA", "args": {"rprog_ohm": 1200}, "claimed_result": 1000.0},
        "fix": {"ref": rprog.ref, "field": "value", "new": "2.4kΩ"},
    }
    # 错误 evidence → 丢弃
    bad_ev = copy.deepcopy(ok_item)
    bad_ev["evidence"] = [{"ref": rprog.ref, "field": "value", "quoted": "999kΩ"}]
    # 错误 calc（误差 >5%）→ 丢弃
    bad_calc = copy.deepcopy(ok_item)
    bad_calc["calc"]["claimed_result"] = 500.0
    # 非法 fix 值 → 丢弃
    bad_fix = copy.deepcopy(ok_item)
    bad_fix["fix"]["new"] = "not-a-resistance"

    gr = ground([ok_item, bad_ev, bad_calc, bad_fix], ir)
    assert gr.findings_raw == 4
    assert gr.findings_kept == 1
    assert gr.dropped["evidence_mismatch"] == 1
    assert gr.dropped["calc_mismatch"] == 1
    assert gr.dropped["invalid_fix"] == 1
    assert gr.fabricated_reported == 0
    assert gr.findings[0].evidence["arithmetic_consistent"] is True

    # 小量程 rc_tau_s 严禁绝对容差放行（1ms 声称 40ms 偏差 40 倍必须丢弃）
    bad_small = copy.deepcopy(ok_item)
    bad_small["calc"] = {"fn": "rc_tau_s", "args": {"r_ohm": 10000, "c_F": 1e-7}, "claimed_result": 0.04}
    # 自由文本 claim 中编造位号 U99 必须丢弃并计入 raw 编造
    bad_text = copy.deepcopy(ok_item)
    bad_text["claim"] = "芯片 U99 与 R3 共同导致充电电流超限"
    # 空 refs + 空 nets 必须丢弃
    bad_empty = {
        "rule_id": "SEM-OTHER", "severity": "ERROR",
        "refs": [], "nets": [],
        "claim": "无任何锚定位号和网络的空洞结论", "suggestion": "检查",
    }
    # 单字符 quoted="V" 不能通过子串兜底
    bad_short_ev = copy.deepcopy(ok_item)
    bad_short_ev["evidence"] = [{"ref": rprog.ref, "field": "value", "quoted": "k"}]
    gr_strict = ground([bad_small, bad_text, bad_empty, bad_short_ev], ir)
    assert gr_strict.findings_kept == 0
    assert gr_strict.dropped["calc_mismatch"] == 1
    assert gr_strict.dropped["fabricated_text_ref"] == 1
    assert gr_strict.dropped["ungrounded_empty"] == 1
    assert gr_strict.dropped["evidence_mismatch"] == 1
    assert gr_strict.fabricated_text_refs >= 1
    assert gr_strict.fabricated_reported == 0

    # 复合 net/pin 证据（真连接放行，假网络仍拒绝）
    ok_compound = copy.deepcopy(ok_item)
    ok_compound["evidence"] = [
        {"ref": u1.ref, "field": "net", "quoted": "PROG=PROG, GND=GND"},
        {"ref": u1.ref, "field": "pin", "quoted": "2:PROG=PROG"},
    ]
    bad_compound = copy.deepcopy(ok_item)
    bad_compound["evidence"] = [
        {"ref": u1.ref, "field": "net", "quoted": "PROG=PROG, FAKE=NOT_EXIST"},
    ]
    gr2 = ground([ok_compound, bad_compound], ir)
    assert gr2.findings_kept == 1
    assert gr2.dropped["evidence_mismatch"] == 1


def test_grounder_preserves_info_severity():
    ir = load_project(FIXTURES["demo555"])
    raw = [{
        "rule_id": "SEM-OTHER", "severity": "INFO",
        "refs": ["U1"], "nets": [],
        "claim": "仅供提示的电路结构观察说明", "suggestion": "无需改动",
    }]
    gr = ground(raw, ir)
    assert len(gr.findings) == 1
    assert gr.findings[0].severity == "INFO"


# ---------------------------------------------------------------------------
# 6. Providers & Runner & Clean Env 安全隔离测试
# ---------------------------------------------------------------------------

def test_clean_env_strips_paid_api_keys(monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
              "OPENAI_API_KEY", "OPENAI_BASE_URL", "CODEX_API_KEY",
              "GEMINI_API_KEY", "GOOGLE_API_KEY", "XAI_API_KEY", "GROK_API_KEY"):
        monkeypatch.setenv(k, "secret-val")
    monkeypatch.setenv("KEEP_ME_VAR", "ok")
    env = clean_cli_env()
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
              "OPENAI_API_KEY", "OPENAI_BASE_URL", "CODEX_API_KEY",
              "GEMINI_API_KEY", "GOOGLE_API_KEY", "XAI_API_KEY", "GROK_API_KEY"):
        assert k not in env
    assert env["KEEP_ME_VAR"] == "ok"


def test_calc_floor_series_and_tp4056_over_1000ma():
    assert calc.floor_series(2450.0, calc.E24) == pytest.approx(2400.0, rel=1e-6)
    assert calc.floor_series(2399.0, calc.E24) == pytest.approx(2200.0, rel=1e-6)
    ir = load_project(FIXTURES["tp4056"])
    fs = run_calc_rules(ir, req="充电电流≥1500mA")
    hits = [f for f in fs if f.rule == "SEM-CHG-CURRENT"]
    assert len(hits) == 1
    assert "上限 1000mA" in hits[0].title
    assert "fix" not in hits[0].evidence


def test_req_without_model_does_not_call_llm():
    ir = load_project(FIXTURES["tp4056"])
    res = run_l2(ir, req="充电电流≤500mA", model_spec=None, offline=False)
    assert res.llm_enabled is False
    assert res.status == "skipped"
    assert any(f.rule == "SEM-CHG-CURRENT" for f in res.findings)


def test_runner_catches_provider_oserror_gracefully():
    class _BoomProvider(Provider):
        name = "boom"
        family = "test"
        def available(self):
            return True, "ok"
        def complete(self, prompt, timeout=90):
            raise PermissionError("binary not executable")

    ir = load_project(FIXTURES["demo555"])
    res = run_l2(ir, model_spec="boom", retries=0, provider_obj=_BoomProvider())
    assert res.degraded is True
    assert res.status == "degraded"
    assert "not executable" in res.reason


def test_packaged_schema_matches_repo_schema():
    repo_p = os.path.join(ROOT, "schemas", "llm_findings.schema.json")
    pkg_p = os.path.join(ROOT, "src", "lceda_preflight", "semantic", "llm_findings.schema.json")
    assert open(repo_p, "rb").read() == open(pkg_p, "rb").read()


def test_offline_provider_resolution_blocks_cloud():
    with pytest.raises(ValueError):
        resolve_provider("claude", offline=True)
    with pytest.raises(ValueError):
        resolve_provider("grok", offline=True)
    with pytest.raises(ValueError):
        resolve_provider("openai_compat:gpt-4o", offline=True)
    assert isinstance(resolve_provider("local-qwen", offline=True), OpenAICompatProvider)
    assert isinstance(resolve_provider("mock-bad", offline=True), MockBadProvider)


def test_local_provider_rejects_non_loopback():
    prov = OpenAICompatProvider(model="fast", base_url="http://192.168.1.99:18090/v1", local=True, offline_guard=True)
    ok, why = prov.available()
    assert not ok and "非回环" in why
    raw = prov.complete("hi")
    assert raw.rc == 2


class _FlakyProvider(Provider):
    name = "flaky"
    family = "test"

    def __init__(self, responses):
        super().__init__("flaky-1")
        self._resps = list(responses)
        self.calls = 0

    def available(self):
        return True, "ok"

    def complete(self, prompt, timeout=90):
        idx = min(self.calls, len(self._resps) - 1)
        self.calls += 1
        return RawResult(text=self._resps[idx], rc=0, latency_s=0.01, model_reported="flaky-1")


def test_runner_retries_then_succeeds():
    ir = load_project(FIXTURES["demo555"])
    prov = _FlakyProvider([
        "broken json",
        '<<<JSON\n{"findings": []}\nJSON>>>',  # missing summary
        '<<<JSON\n{"findings": [], "summary": "第三次通过"}\nJSON>>>',
    ])
    res = run_l2(ir, model_spec="flaky", retries=2, provider_obj=prov)
    assert not res.degraded
    assert res.status == "ok"
    assert res.attempts == 3
    assert res.summary_text == "第三次通过"


def test_runner_degrades_after_max_retries():
    ir = load_project(FIXTURES["demo555"])
    res = run_l2(ir, model_spec="mock-bad", retries=2)
    assert res.degraded
    assert res.status == "degraded"
    assert res.attempts == 3


def test_runner_mock_fab_zero_reported_fabrication():
    ir = load_project(FIXTURES["demo555"])
    res = run_l2(ir, model_spec="mock-fab", retries=1)
    assert not res.degraded
    assert res.ground.findings_raw == 2
    assert res.ground.findings_kept == 1
    assert res.ground.dropped["fabricated_ref"] == 1
    assert res.ground.fabricated_raw_refs >= 1
    assert res.ground.fabricated_reported == 0


# ---------------------------------------------------------------------------
# 7. CLI 端到端集成测试（TC-03 / TC-07 / TC-08）
# ---------------------------------------------------------------------------

def _run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    rc = main(argv, out=out, err=err)
    return rc, out.getvalue(), err.getvalue()


def test_cli_tc07_mock_bad_degrades_with_exit_10(tmp_path):
    jp = tmp_path / "r.json"
    mp = tmp_path / "audit.md"
    rp = tmp_path / "legacy.md"
    rc, out, err = _run_cli([
        "check", FIXTURES["demo555"], "--offline",
        "--model", "mock-bad",
        "--json", str(jp), "--markdown-out", str(mp), "--report", str(rp),
    ])
    assert rc == EXIT_WARN
    rep = json.loads(jp.read_text(encoding="utf-8"))
    assert rep["llm"]["enabled"] is True
    assert rep["llm"]["degraded"] is True
    assert rep["llm"]["attempts"] == 3
    assert "LLM 降级" in err
    assert "LLM 降级" in mp.read_text(encoding="utf-8")
    assert "LLM 降级" in rp.read_text(encoding="utf-8")


def test_cli_mock_good_clean_exit_0(tmp_path):
    jp = tmp_path / "r.json"
    rc, out, err = _run_cli([
        "check", FIXTURES["demo555"], "--offline", "--model", "mock-good", "--json", str(jp),
    ])
    assert rc == EXIT_OK
    rep = json.loads(jp.read_text(encoding="utf-8"))
    assert rep["llm"]["status"] == "ok"
    assert rep["llm"]["fabricated_reported"] == 0


def test_cli_tc03_req_and_no_llm_exits_1_with_fix(tmp_path):
    jp = tmp_path / "r.json"
    rc, out, err = _run_cli([
        "check", FIXTURES["tp4056"], "--offline",
        "--req", "充电电流≤500mA", "--no-llm", "--json", str(jp),
    ])
    assert rc == 1
    rep = json.loads(jp.read_text(encoding="utf-8"))
    sem = [f for f in rep["findings"] if f["rule"] == "SEM-CHG-CURRENT"]
    assert len(sem) == 1
    assert sem[0]["evidence"]["fix"]["new"] == "2.4kΩ"


def test_cli_req_file_missing_returns_exit_2(tmp_path):
    jp = tmp_path / "r.json"
    rc, out, err = _run_cli([
        "check", FIXTURES["demo555"], "--offline",
        "--req-file", str(tmp_path / "nope.txt"), "--json", str(jp),
    ])
    assert rc == EXIT_ENV
    assert not jp.exists()


def test_cli_tc08_offline_local_qwen_with_loopback_stub(tmp_path, monkeypatch):
    """验证 --offline --model local-qwen 全链路（用本地回环 HTTP stub 确定性测试，不依赖外网）。"""
    class _Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def do_GET(self):
            if self.path.endswith("/models"):
                body = json.dumps({"data": [{"id": "fast"}]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self):
            ln = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(ln)
            reply = '<think>思考过程</think><<<JSON\n{"findings": [], "summary": "离线本地模型检查通过"}\nJSON>>>'
            body = json.dumps({
                "model": "Qwen3.6-35B-A3B-local-stub",
                "choices": [{"message": {"role": "assistant", "content": reply}}],
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = socketserver.TCPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        monkeypatch.setenv("PREFLIGHT_LOCAL_BASE_URL", "http://127.0.0.1:%d/v1" % port)
        jp = tmp_path / "r.json"
        rc, out, err = _run_cli([
            "check", FIXTURES["demo555"], "--offline",
            "--model", "local-qwen", "--json", str(jp),
        ])
        assert rc == EXIT_OK
        rep = json.loads(jp.read_text(encoding="utf-8"))
        assert rep["llm"]["provider"] == "local"
        assert rep["llm"]["family"] == "alibaba"
        assert rep["llm"]["status"] == "ok"
        assert rep["llm"]["summary"] == "离线本地模型检查通过"
    finally:
        srv.shutdown()
        srv.server_close()
