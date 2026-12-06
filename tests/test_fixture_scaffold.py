"""B 包脚手架离线测试：4 个真机建图脚本 + dump_pins_batch.js + verify_fixture.py。

全部离线：建图脚本靠静态解析 CONFIG + 假 eda（tests/js/run_probe_mock.js）执行；
验收流水线靠 demo555 真工程 + 假 lceda-pro（tests/fakeclient.py）。
注意：假 eda 只能证明脚本自身逻辑，不能证明真机行为——四套新工程至今没上过真机。
"""
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

from conftest import DEMO555, GOLDEN_NET, ROOT
from fakeclient import BAD_PROBLEMS, FakeLceda
from lceda_preflight.cli_bridge import LcedaClient, parse_protel2
from lceda_preflight.ir import load_project, project_dir
from lceda_preflight.rules import Finding

PROBE = os.path.join(ROOT, "scripts", "probe")
FIXTURES = ["tp4056", "ch340", "esp32c3", "stm32"]
POWER_ALLOWED = ["VBUS", "VBAT", "3V3", "5V", "GND"]
# 测试自己的一套"像电源网"的判定（故意不和 JS 引擎共用），外加蓝图点名的误报命名
POWER_LIKE = re.compile(r"\d+V\d*|\d+\.\d+V|^\+|^V(CC|DD|SS|EE|IN|OUT|BUS|BAT|SYS|PULL|REF|3)|GND|PWR", re.I)
BANNED = ["VPULL", "3V3_A", "3V3_MCU", "+3.3V_MCU", "USB_5V", "VCC", "VDD", "+5V", "+3V3", "AGND"]
# 蓝图 §2.2–§2.5 每套工程必须有的网络
REQUIRED_NETS = {
    "tp4056": {"VBUS", "VBAT", "GND", "CC1", "CC2", "PROG", "CHRG", "STDBY"},
    "ch340": {"VBUS", "GND", "3V3", "USB_DP", "USB_DN", "TXD", "RXD", "CC1", "CC2"},
    "esp32c3": {"VBUS", "3V3", "GND", "CC1", "CC2", "EN", "IO9", "IO2", "IO8", "SDA", "SCL"},
    "stm32": {"VBUS", "3V3", "GND", "CC1", "CC2", "NRST", "BOOT0", "OSC_IN", "OSC_OUT", "SWDIO", "SWCLK"},
}
BLUEPRINT_CANDIDATES = {"C84681", "C14267", "C51118", "C2838502", "C8734", "C6186"}
NODE = shutil.which("node")
MOCK = os.path.join(ROOT, "tests", "js", "run_probe_mock.js")
needs_node = pytest.mark.skipif(not NODE, reason="本机没有 node，跳过假 eda 执行类测试")


# ------------------------------------------------------------------ 工具
def script(name):
    return os.path.join(PROBE, name)


def read(path):
    with open(path, encoding="utf8") as f:
        return f.read()


def config_of(path):
    m = re.search(r"// ==== CONFIG_BEGIN[^\n]*\nconst CONFIG = (\{.*?\});\n// ==== CONFIG_END ====", read(path), re.S)
    assert m, "%s 缺 CONFIG_BEGIN/CONFIG_END 区" % path
    return json.loads(m.group(1))            # 严格 JSON：有注释/尾逗号会在这里炸


def engine_of(path):
    m = re.search(r"// ==== ENGINE_BEGIN.*?// ==== ENGINE_END ====", read(path), re.S)
    assert m, "%s 缺 ENGINE 区" % path
    return m.group(0)


@pytest.fixture(scope="module")
def demo_pins():
    """demo555 真工程里每个料号的真实引脚 {料号: [(引脚号, 引脚名)]}——"已验证"的唯一依据。"""
    ir = load_project(DEMO555)
    comps = ir.components.values() if isinstance(ir.components, dict) else ir.components
    return {c.props["Supplier Part"]: [(str(p.number), str(p.name)) for p in c.pins] for c in comps}


def py_hits(m, number, name):
    if m[0] == "num":
        return number == m[1]
    if m[0] == "name":
        return name.upper() == m[1].upper()
    return re.search(m[1], name, re.I) is not None


def pinlib_for(cfg, demo_pins):
    """假 eda 用的引脚库：已验证料号用 demo555 真引脚；TODO 料号按 CONFIG 里的猜测合成（仅供跑通脚本逻辑）。"""
    lib = {}
    for p in cfg["parts"]:
        if p["lcsc"] in lib:
            continue
        if p["lcsc"] in demo_pins:
            lib[p["lcsc"]] = [{"pinNumber": n, "pinName": nm} for n, nm in demo_pins[p["lcsc"]]]
            continue
        pins, n = [], 0
        for m in p["pins"]:
            if m[0] == "num":
                pins.append({"pinNumber": m[1], "pinName": m[1]})
            else:
                for nm in (m[3] if m[0] == "name~" else [m[1]]):
                    n += 1
                    pins.append({"pinNumber": "S%d" % n, "pinName": nm})
        pins.append({"pinNumber": "S99", "pinName": "NC_SPARE"})     # 一根不接的脚
        lib[p["lcsc"]] = pins
    return lib


def expected_nets(cfg, lib):
    nets = {}
    for p in cfg["parts"]:
        for pin in lib[p["lcsc"]]:
            for m in p["pins"]:
                if py_hits(m, pin["pinNumber"], pin["pinName"]):
                    nets.setdefault(m[2], set()).add("%s-%s" % (p["ref"], pin["pinNumber"]))
    return nets


def run_mock(tmp_path, js, **scenario):
    sc = tmp_path / "scenario.json"
    sc.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf8")
    p = subprocess.run([NODE, MOCK, js, str(sc)], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def built_nets(res):
    """从假 eda 记录的导线/标签反推 {网络: {REF-引脚号}}，同时检查画法硬规。"""
    pin_at, side_at = {}, {}
    for c in res["remaining"]:
        for pin in c["pins"]:
            pin_at[(pin["x"], pin["y"])] = "%s-%s" % (c["designator"], pin["pinNumber"])
            side_at[(pin["x"], pin["y"])] = pin["side"]
    # 测试自己的一份"朝外方向 + 标签角度"表（照 build_demo555.js 真机验证过的约定手抄，不从被测脚本里取）
    outward = {"left": (-20, 0, 180), "right": (20, 0, 0), "top": (0, 20, 90), "bottom": (0, -20, 270)}
    wires, labels = res["calls"]["wires"], res["calls"]["labels"]
    assert len(wires) == len(labels) > 0
    nets = {}
    for w, lab in zip(wires, labels):
        (ax, ay), (bx, by) = w["line"]
        assert (ax, ay) in pin_at, "短线必须从引脚连接点出发"
        assert sorted([abs(ax - bx), abs(ay - by)]) == [0, 20], "短线必须是 20 单位的横线或竖线"
        dx, dy, rot = outward[side_at[(ax, ay)]]
        assert (bx - ax, by - ay) == (dx, dy), "短线必须朝引脚所在边的外侧引出"
        assert lab["rotation"] == rot, "标签角度必须和引出方向对应"
        assert (lab["x"], lab["y"]) == (bx, by) and lab["net"] == w["net"], "标签必须在线端且与导线同名"
        nets.setdefault(w["net"], set()).add(pin_at[(ax, ay)])
    return nets


# ------------------------------------------------------------------ A. 静态结构（不需要 node）
@pytest.mark.parametrize("name", FIXTURES)
def test_build_script_config_shape(name):
    cfg = config_of(script("build_%s.js" % name))
    assert cfg["fixture"] == name and cfg["stub"] == 20 and cfg["powerNets"] == POWER_ALLOWED
    refs = [p["ref"] for p in cfg["parts"]]
    assert len(refs) == len(set(refs)) and refs[0] == "J1"
    xy = [(p["x"], p["y"]) for p in cfg["parts"]]
    assert len(xy) == len(set(xy)), "器件坐标重复"
    for p in cfg["parts"]:
        assert re.fullmatch(r"C\d+", p["lcsc"]) and p["desc"]
        assert p["lcscStatus"] in ("VERIFIED_DEMO555", "VERIFIED_DUMP", "TODO_VERIFY")
        assert p["pinStatus"] in ("VERIFIED_DEMO555", "VERIFIED_DUMP", "TODO_VERIFY")
        for m in p["pins"]:
            assert m[0] in ("num", "name", "name~") and m[2] in cfg["nets"]
            if m[0] == "name~":
                re.compile(m[1])
                assert m[3] and all(re.search(m[1], s, re.I) for s in m[3]), "name~ 的样例脚名必须能被自己的正则匹配"


@pytest.mark.parametrize("name", FIXTURES)
def test_power_net_naming_hard_rule(name):
    cfg = config_of(script("build_%s.js" % name))
    assert REQUIRED_NETS[name] <= set(cfg["nets"])
    assert not set(cfg["nets"]) & set(BANNED)
    for n in cfg["nets"]:
        assert re.fullmatch(r"[A-Z0-9_]+", n), n
        if POWER_LIKE.search(n):
            assert n in POWER_ALLOWED, "电源网络只许 VBUS/VBAT/3V3/5V/GND，发现 %s" % n
    assert "GND" in cfg["nets"] and "VBUS" in cfg["nets"]


@pytest.mark.parametrize("name", FIXTURES)
def test_every_net_is_used_and_has_two_ends(name):
    cfg = config_of(script("build_%s.js" % name))
    count = {}
    for p in cfg["parts"]:
        for m in p["pins"]:
            count.setdefault(m[2], set()).add((p["ref"], m[1]))
    assert set(count) == set(cfg["nets"]), "CONFIG.nets 里有没人接的网络，或接了没登记的网络"
    assert not [n for n, s in count.items() if len(s) < 2], "有只接了一个引脚的网络"


@pytest.mark.parametrize("name", FIXTURES)
def test_guesses_are_never_labelled_verified(name, demo_pins):
    """核心诚实闸：不在 demo555 真工程里的料号/引脚名，只能是 TODO_VERIFY（或带 PINMAP 证据的 VERIFIED_DUMP）。"""
    path = script("build_%s.js" % name)
    cfg = config_of(path)
    head = read(path).split("// ==== CONFIG_BEGIN")[0]
    pinmap = os.path.join(ROOT, "fixtures", name, "PINMAP.md")
    todo = 0
    for p in cfg["parts"]:
        for key in ("lcscStatus", "pinStatus"):
            st = p[key]
            if st == "VERIFIED_DEMO555":
                assert p["lcsc"] in demo_pins, "%s %s 标成 demo555 已验证，但 demo555 里没有这个料号" % (p["ref"], p["lcsc"])
            elif st == "VERIFIED_DUMP":
                assert os.path.isfile(pinmap) and p["lcsc"] in read(pinmap), "%s 标成已 dump，但没有 PINMAP.md 证据" % p["ref"]
        if p["pinStatus"] == "VERIFIED_DEMO555":
            for m in p["pins"]:
                assert any(py_hits(m, n, nm) for n, nm in demo_pins[p["lcsc"]]), \
                    "%s 的匹配器 %s 在 demo555 真引脚里一个都对不上" % (p["ref"], m[:2])
        if "TODO_VERIFY" in (p["lcscStatus"], p["pinStatus"]):
            todo += 1
            assert p.get("note"), "%s 是 TODO_VERIFY 却没写待核实什么" % p["ref"]
            assert "TODO_VERIFY %s %s" % (p["ref"], p["lcsc"]) in head, "%s 没在文件顶部点名" % p["ref"]
    if todo:
        assert "TODO_VERIFY_BLOCK" in head
    else:
        assert "!!! TODO_VERIFY" not in head and "本文件没有 TODO_VERIFY" in head


def test_new_ics_are_todo_verify_until_dumped(demo_pins):
    """蓝图点名"待确认"的 5 颗新芯片：在出现 PINMAP.md 之前必须是 TODO_VERIFY。"""
    where = {"ch340": {"C84681"}, "esp32c3": {"C51118", "C2838502"}, "stm32": {"C8734", "C6186"}}
    for name, lcscs in where.items():
        if os.path.isfile(os.path.join(ROOT, "fixtures", name, "PINMAP.md")):
            continue
        parts = {p["lcsc"]: p for p in config_of(script("build_%s.js" % name))["parts"]}
        for c in lcscs:
            assert parts[c]["lcscStatus"] == parts[c]["pinStatus"] == "TODO_VERIFY"
    assert all(p["lcsc"] in demo_pins for p in config_of(script("build_tp4056.js"))["parts"])


def test_engine_block_identical_and_follows_demo555_recipe():
    engines = [engine_of(script("build_%s.js" % n)) for n in FIXTURES]
    assert len(set(engines)) == 1, "四个建图脚本的 ENGINE 段必须逐字节相同"
    e = engines[0]
    order = ["eda.lib_Device.getByLcscIds", "eda.sch_SourcePrimitiveComponent.add", "eda.sch_SourcePin.getGeometry",
             "eda.sch_SourcePrimitiveWire.add", "eda.sch_SourcePrimitiveAttribute.addNetLabel",
             "eda.sch_SourceDocument.waitForPersistReady"]
    pos = [e.index(k) for k in order]
    assert pos == sorted(pos), "调用顺序必须是 查料 → 放件 → 取引脚 → 画线 → 贴标签 → 等落盘"
    assert "const STUB = 20;" in e and "* STUB" in e
    for forbidden in ("require(", "import ", "fixtures/demo555", "sch_Netlist", "removePinWires"):
        assert forbidden not in e


def test_scaffold_did_not_touch_rules_or_demo555():
    r = subprocess.run(["git", "status", "--porcelain", "--", "src/lceda_preflight/rules", "fixtures/demo555"],
                       cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0:
        pytest.skip("不在 git 仓库里")
    assert r.stdout.strip() == "", "规则本体或 demo555 原工程被改动：\n" + r.stdout


def test_dump_default_list_covers_every_unverified_part(demo_pins):
    cfg = config_of(script("dump_pins_batch.js"))
    default = {d["lcsc"]: d for d in cfg["DEFAULT_LCSC"]}
    assert len(default) == len(cfg["DEFAULT_LCSC"])
    assert BLUEPRINT_CANDIDATES <= set(default)
    for name in FIXTURES:
        for p in config_of(script("build_%s.js" % name))["parts"]:
            if "TODO_VERIFY" in (p["lcscStatus"], p["pinStatus"]):
                assert p["lcsc"] in default, "%s 的 %s 待核实，却不在 dump 默认清单里" % (name, p["lcsc"])
    for lcsc, d in default.items():
        assert d["status"] == ("VERIFIED_DEMO555" if lcsc in demo_pins else "TODO_VERIFY")


# ------------------------------------------------------------------ B. 假 eda 执行（需要 node）
@needs_node
@pytest.mark.parametrize("js", ["build_%s.js" % n for n in FIXTURES] + ["dump_pins_batch.js"])
def test_script_syntax_and_dry_run_touches_nothing(tmp_path, js):
    res = run_mock(tmp_path, script(js), args={"dryRun": True}, pinlib={})
    assert res["ok"], res.get("error")
    assert res["value"]["dryRun"] is True and res["calls"]["edaTouched"] == 0


@needs_node
@pytest.mark.parametrize("name", FIXTURES)
def test_unverified_config_refuses_to_build(tmp_path, name, demo_pins):
    cfg = config_of(script("build_%s.js" % name))
    has_todo = any("TODO_VERIFY" in (p["lcscStatus"], p["pinStatus"]) for p in cfg["parts"])
    dry = run_mock(tmp_path, script("build_%s.js" % name), args={"dryRun": True}, pinlib={})["value"]
    assert dry["blocked"] is has_todo and bool(dry["todoVerify"]) is has_todo
    res = run_mock(tmp_path, script("build_%s.js" % name), args={}, pinlib=pinlib_for(cfg, demo_pins))
    if has_todo:
        assert not res["ok"] and res["error"]["code"] == "TODO_VERIFY_BLOCK"
        assert res["calls"]["edaTouched"] == 0, "被拦时不许碰 eda"
    else:
        assert res["ok"] and res["value"]["unverifiedUsed"] == []


@needs_node
@pytest.mark.parametrize("name", FIXTURES)
def test_build_draws_20_unit_stubs_with_same_name_labels(tmp_path, name, demo_pins):
    cfg = config_of(script("build_%s.js" % name))
    lib = pinlib_for(cfg, demo_pins)
    res = run_mock(tmp_path, script("build_%s.js" % name), args={"allowUnverified": True}, pinlib=lib)
    assert res["ok"], res.get("error")
    assert [a["designator"] for a in res["calls"]["added"]] == [p["ref"] for p in cfg["parts"]]
    assert res["calls"]["removed"] == [] and res["calls"]["persisted"] == 1
    nets = built_nets(res)
    assert nets == expected_nets(cfg, lib)
    assert set(nets) == set(cfg["nets"])
    v = res["value"]
    assert v["nextStep"].endswith("%s --update-golden --write-lock" % name)      # 首次验收没有锁，必须带建锁参数
    assert v["counts"]["wires"] == v["counts"]["labels"] == sum(len(s) for s in nets.values())
    assert bool(v["unverifiedUsed"]) is any("TODO_VERIFY" in (p["lcscStatus"], p["pinStatus"]) for p in cfg["parts"])


@needs_node
def test_tp4056_netlist_on_real_demo555_pins(tmp_path, demo_pins):
    """tp4056 全用 demo555 验证过的器件：用真实引脚号核对关键网络（含 LED 极性，demo555 当年接反过）。"""
    cfg = config_of(script("build_tp4056.js"))
    nets = built_nets(run_mock(tmp_path, script("build_tp4056.js"), args={}, pinlib=pinlib_for(cfg, demo_pins)))
    assert nets["VBUS"] == {"J1-A4B9", "J1-B4A9", "U1-4", "U1-8", "C1-1", "R4-1", "R5-1"}
    assert nets["VBAT"] == {"U1-5", "C2-1", "J2-1"}
    assert nets["CC1"] == {"J1-A5", "R1-1"} and nets["CC2"] == {"J1-B5", "R2-1"}
    assert nets["PROG"] == {"U1-2", "R3-1"}
    assert nets["LA1"] == {"R4-2", "D1-1"} and nets["CHRG"] == {"U1-7", "D1-2"}       # D1: 1=A 2=K
    assert nets["LA2"] == {"R5-2", "D2-2"} and nets["STDBY"] == {"U1-6", "D2-1"}      # D2: 2=A 1=C
    assert {"U1-1", "U1-3", "U1-9", "J1-A1B12", "J1-B1A12"} <= nets["GND"]
    # 与 demo555 真网表里同一批器件脚的接法一致（位号相同的部分）
    golden = parse_protel2(read(GOLDEN_NET))
    for net in ("CC1", "CC2", "PROG"):
        assert nets[net] == golden[net]
    assert {p for p in golden["VBUS"] if p.startswith(("J1-", "U1-"))} == {p for p in nets["VBUS"] if p.startswith(("J1-", "U1-"))}


@needs_node
def test_wrong_pin_name_guess_fails_loudly_and_rolls_back(tmp_path, demo_pins):
    cfg = config_of(script("build_ch340.js"))
    lib = pinlib_for(cfg, demo_pins)
    for pin in lib["C84681"]:
        if pin["pinName"] == "UD+":
            pin["pinName"] = "USB_P"          # 真机脚名和猜的不一样
    res = run_mock(tmp_path, script("build_ch340.js"), args={"allowUnverified": True}, pinlib=lib)
    assert not res["ok"] and res["error"]["code"] == "PIN_MATCH_FAILED"
    assert "MATCHER_MISS" in res["error"]["message"] and "USB_P" in res["error"]["message"]
    assert res["calls"]["wires"] == [] and res["calls"]["labels"] == []
    assert sorted(res["calls"]["removed"]) == sorted(a["designator"] for a in res["calls"]["added"])
    assert res["remaining"] == []


@needs_node
def test_overlapping_stubs_of_different_nets_are_rejected(tmp_path, demo_pins):
    cfg = config_of(script("build_tp4056.js"))
    lib = pinlib_for(cfg, demo_pins)
    for pin in lib["C16581"]:
        pin["side"] = "top"                    # 同一竖列、间隔 10 的引脚全朝上引线 → 20 单位短线必然重叠
    res = run_mock(tmp_path, script("build_tp4056.js"), args={}, pinlib=lib)
    assert not res["ok"] and "STUB_OVERLAP" in res["error"]["message"]
    assert res["calls"]["wires"] == [] and res["remaining"] == []


@needs_node
def test_stub_direction_and_label_rotation_on_all_four_sides(tmp_path, demo_pins):
    cfg = config_of(script("build_tp4056.js"))
    lib = pinlib_for(cfg, demo_pins)
    lib["C173752"][0]["side"], lib["C173752"][1]["side"] = "top", "bottom"      # J2 两个脚一上一下
    res = run_mock(tmp_path, script("build_tp4056.js"), args={}, pinlib=lib)
    assert res["ok"], res.get("error")
    built_nets(res)                                                            # 里面逐根核对方向和角度
    j2 = {p["pinNumber"]: (p["x"], p["y"]) for c in res["remaining"] if c["designator"] == "J2" for p in c["pins"]}
    ends = {tuple(w["line"][0]): tuple(w["line"][1]) for w in res["calls"]["wires"]}
    rots = {(lab["x"], lab["y"]): lab["rotation"] for lab in res["calls"]["labels"]}
    (x1, y1), (x2, y2) = j2[lib["C173752"][0]["pinNumber"]], j2[lib["C173752"][1]["pinNumber"]]
    assert ends[(x1, y1)] == (x1, y1 + 20) and rots[(x1, y1 + 20)] == 90
    assert ends[(x2, y2)] == (x2, y2 - 20) and rots[(x2, y2 - 20)] == 270
    sides = {p["side"] for c in res["remaining"] for p in c["pins"]}
    assert sides == {"left", "right", "top", "bottom"}


@needs_node
@pytest.mark.parametrize("scenario", [{"failGeoAt": "J1"}, {"throwGeoAt": "U1"}, {"failAddAt": "R3"}, {"failGeoAt": "J2"}])
def test_api_failure_in_phase_a_rolls_back_everything(tmp_path, demo_pins, scenario):
    cfg = config_of(script("build_tp4056.js"))
    res = run_mock(tmp_path, script("build_tp4056.js"), args={}, pinlib=pinlib_for(cfg, demo_pins), **scenario)
    assert not res["ok"] and res["error"]["code"] == "PHASE_A_FAILED"
    assert res["calls"]["added"], "场景应该在已经放了器件之后才出错"
    assert sorted(res["calls"]["removed"]) == sorted(a["designator"] for a in res["calls"]["added"])
    assert res["remaining"] == [] and res["calls"]["wires"] == [] and res["calls"]["labels"] == []
    assert '"rollbackFailed":[]' in res["error"]["message"]


@needs_node
def test_rollback_failure_is_reported_not_hidden(tmp_path, demo_pins):
    cfg = config_of(script("build_tp4056.js"))
    res = run_mock(tmp_path, script("build_tp4056.js"), args={}, pinlib=pinlib_for(cfg, demo_pins), failGeoAt="U1", failRemove=True)
    assert not res["ok"] and res["error"]["code"] == "PHASE_A_FAILED"
    assert '"rollbackFailed":["J1","U1"]' in res["error"]["message"] and res["calls"]["wires"] == []


@needs_node
def test_unconfirmed_persist_is_an_error(tmp_path, demo_pins):
    cfg = config_of(script("build_tp4056.js"))
    res = run_mock(tmp_path, script("build_tp4056.js"), args={}, pinlib=pinlib_for(cfg, demo_pins), persistFail=True)
    assert not res["ok"] and res["error"]["code"] == "PERSIST_NOT_CONFIRMED" and "PERSIST_TIMEOUT" in res["error"]["message"]


@needs_node
def test_pin_claimed_by_two_nets_is_rejected(tmp_path, demo_pins):
    cfg = config_of(script("build_esp32c3.js"))
    lib = pinlib_for(cfg, demo_pins)
    lib["C51118"] = [{"pinNumber": "1", "pinName": "VIN"}, {"pinNumber": "2", "pinName": "GND"},
                     {"pinNumber": "3", "pinName": "EN"}, {"pinNumber": "5", "pinName": "OUT"},
                     {"pinNumber": "4", "pinName": "IN"}]     # IN 与 VIN 同网没事；下面再造一个真冲突
    ok = run_mock(tmp_path, script("build_esp32c3.js"), args={"allowUnverified": True}, pinlib=lib)
    assert ok["ok"], ok.get("error")
    lib["C2838502"].append({"pinNumber": "S50", "pinName": "IO2"})
    lib["C2838502"] = [dict(p, pinName="GPIO2") if p["pinName"] == "IO2" else p for p in lib["C2838502"]]
    assert run_mock(tmp_path, script("build_esp32c3.js"), args={"allowUnverified": True}, pinlib=lib)["ok"]
    js = tmp_path / "two_nets.js"                 # 改一份副本：让同一个脚被两条规则分到不同网络
    js.write_text(read(script("build_tp4056.js")).replace('["name", "CE", "VBUS"]', '["name", "CE", "VBUS"], ["num", "8", "GND"]'), encoding="utf8")
    res = run_mock(tmp_path, str(js), args={}, pinlib=pinlib_for(config_of(str(js)), demo_pins))
    assert not res["ok"] and "PIN_TWO_NETS" in res["error"]["message"] and res["calls"]["wires"] == []


@needs_node
@pytest.mark.parametrize("scenario,code", [
    ({"existing": ["J1"]}, "NOT_EMPTY"),
    ({"existing": ["R2"]}, "NOT_EMPTY"),
    ({"existing": ["R99"]}, "NOT_EMPTY"),                                            # 位号不撞也不算空白
    ({"existingElements": [{"type": "Wire", "primitiveId": "w0", "net": "X"}]}, "NOT_EMPTY"),
    ({"existingElements": [{"type": "NetLabel", "primitiveId": "l0", "net": "X"}]}, "NOT_EMPTY"),
    ({"regionMode": "error"}, "EMPTY_CHECK_FAILED"),                                 # 查不了 = 不能当成空白
    ({"regionMode": "throw"}, "EMPTY_CHECK_FAILED"),
    ({"regionMode": "garbage"}, "EMPTY_CHECK_FAILED"),
    ({"project": {"friendlyName": "demo555", "name": "demo555"}}, "WRONG_PROJECT"),
    ({"project": None}, "NO_PROJECT"),
])
def test_project_guards_block_before_any_write(tmp_path, demo_pins, scenario, code):
    cfg = config_of(script("build_tp4056.js"))
    res = run_mock(tmp_path, script("build_tp4056.js"), args={}, pinlib=pinlib_for(cfg, demo_pins), **scenario)
    assert not res["ok"] and res["error"]["code"] == code
    assert res["calls"]["added"] == [] and res["calls"]["wires"] == [] and res["calls"]["labels"] == []


@needs_node
def test_missing_device_blocks_before_placing_anything(tmp_path, demo_pins):
    cfg = config_of(script("build_tp4056.js"))
    lib = pinlib_for(cfg, demo_pins)
    del lib["C22765"]
    res = run_mock(tmp_path, script("build_tp4056.js"), args={}, pinlib=lib)
    assert not res["ok"] and res["error"]["code"] == "DEVICE_NOT_FOUND" and "C22765" in res["error"]["message"]
    assert res["calls"]["added"] == []


@needs_node
@pytest.mark.parametrize("mutate,needle", [
    (lambda s: s.replace('"stub": 20', '"stub": 10'), "20 单位"),
    (lambda s: s.replace('"PROG"', '"VCC_PROG"'), "电源网络只许"),
    (lambda s: s.replace('"PROG"', '"3V3_A"'), "电源网络只许"),
    (lambda s: s.replace('"lcsc": "C22765"', '"lcsc": "c22765"'), "LCSC"),
    (lambda s: s.replace('"ref": "R2"', '"ref": "R1"'), "位号"),
])
def test_engine_rejects_bad_config_even_in_dry_run(tmp_path, mutate, needle):
    js = tmp_path / "bad.js"
    js.write_text(mutate(read(script("build_tp4056.js"))), encoding="utf8")
    res = run_mock(tmp_path, str(js), args={"dryRun": True}, pinlib={})
    assert not res["ok"] and res["error"]["code"] == "CONFIG_INVALID" and needle in res["error"]["message"]
    assert res["calls"]["edaTouched"] == 0


@needs_node
def test_dump_pins_batch_requires_scratch_ack(tmp_path):
    res = run_mock(tmp_path, script("dump_pins_batch.js"), args={}, pinlib={})
    assert not res["ok"] and res["error"]["code"] == "SCRATCH_REQUIRED" and res["calls"]["edaTouched"] == 0
    # 光有 scratch:true 不够：工程名必须带 scratch，且不能是任何参考工程
    for nm in ("demo555", "my_board", "scratch_demo555", "TP4056", ""):
        res = run_mock(tmp_path, script("dump_pins_batch.js"), args={"scratch": True, "lcsc": ["C16581"]},
                       pinlib={"C16581": [{"pinNumber": "1", "pinName": "TEMP"}]}, project={"friendlyName": nm, "name": nm})
        assert not res["ok"] and res["error"]["code"] == "WRONG_PROJECT", nm
        assert res["calls"]["added"] == [] and res["calls"]["removed"] == [] and res["calls"]["lookups"] == []
    for bad in (["c84681"], ["C1", "C1"], ["84681"]):
        res = run_mock(tmp_path, script("dump_pins_batch.js"), args={"scratch": True, "lcsc": bad}, pinlib={})
        assert not res["ok"] and res["error"]["code"] == "ARGS_INVALID" and res["calls"]["edaTouched"] == 0


@needs_node
def test_dump_pins_batch_outputs_pinmap_and_cleans_up(tmp_path, demo_pins):
    lib = {"C16581": [{"pinNumber": n, "pinName": nm} for n, nm in demo_pins["C16581"]],
           "C84681": [{"pinNumber": "16", "pinName": "VCC"}, {"pinNumber": "4", "pinName": "V3"}, {"pinNumber": "5", "pinName": "UD+|x"}]}
    props = {"C16581": {"Voltage - Supply": "4V~8V", "Value": "", "Secret Internal": "x"}, "C84681": {"Footprint": "SOP-16"}}
    res = run_mock(tmp_path, script("dump_pins_batch.js"), args={"scratch": True}, pinlib=lib, props=props)
    assert res["ok"], res.get("error")
    v = res["value"]
    default = [d["lcsc"] for d in config_of(script("dump_pins_batch.js"))["DEFAULT_LCSC"]]
    assert res["calls"]["lookups"] == default and v["queried"] == len(default)
    assert sorted(v["notFound"]) == sorted(set(default) - set(lib))
    assert v["parts"]["C8734"]["found"] is False
    tp = v["parts"]["C16581"]
    assert [(p["pinNumber"], p["pinName"]) for p in tp["pins"]] == demo_pins["C16581"]
    assert tp["props"]["Voltage - Supply"] == "4V~8V" and "Secret Internal" not in tp["props"]
    md = v["pinmapMarkdown"]
    assert "| 4 | VCC |" in md and "| 7 | CHRG# |" in md and "`4V~8V`" in md
    assert "UD+\\|x" in md, "表格里的竖线要转义"
    assert md.count("供电电压属性：**没有**") == 1          # 只有 C84681 找到了且没有供电属性
    assert md.count("器件库查不到这个料号") == len(v["notFound"])
    assert sorted(res["calls"]["removed"]) == sorted(a["designator"] for a in res["calls"]["added"]) == ["ZP1", "ZP14"]
    assert res["remaining"] == [] and v["leftovers"] == [] and res["calls"]["wires"] == []


@needs_node
def test_dump_pins_batch_reports_leftovers_and_explicit_list(tmp_path, demo_pins):
    lib = {"C16581": [{"pinNumber": n, "pinName": nm} for n, nm in demo_pins["C16581"]]}
    res = run_mock(tmp_path, script("dump_pins_batch.js"), args={"scratch": True, "lcsc": ["C16581"]}, pinlib=lib, failRemove=True)
    assert res["ok"] and res["value"]["leftovers"] == ["ZP1"] and res["calls"]["lookups"] == ["C16581"]
    assert res["value"]["persistOk"] is True
    nop = run_mock(tmp_path, script("dump_pins_batch.js"), args={"scratch": True, "lcsc": ["C16581"]}, pinlib=lib, persistFail=True)
    assert nop["ok"] and nop["value"]["persistOk"] is False and nop["value"]["parts"]["C16581"]["pins"]
    keep = run_mock(tmp_path, script("dump_pins_batch.js"), args={"scratch": True, "lcsc": ["C16581"], "keep": True}, pinlib=lib)
    assert keep["ok"] and keep["calls"]["removed"] == [] and len(keep["remaining"]) == 1


# ------------------------------------------------------------------ C. verify_fixture.py
def _load_vf():
    spec = importlib.util.spec_from_file_location("verify_fixture", script("verify_fixture.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


vf = _load_vf()
REPO_LOCK = os.path.join(ROOT, "tests", "golden", "demo555.tree.sha256.json")


def tree_digest(d):
    h = hashlib.sha256()
    for dp, _dn, fns in sorted(os.walk(d)):
        for fn in sorted(fns):
            h.update(os.path.relpath(os.path.join(dp, fn), d).encode())
            with open(os.path.join(dp, fn), "rb") as f:
                h.update(f.read())
    return h.hexdigest()


@pytest.fixture()
def proj(tmp_path):
    """demo555 的副本（改它不会动原工程）。返回 .eprj3 路径。"""
    d = tmp_path / "demo555"
    shutil.copytree(project_dir(DEMO555), d)
    return str(d / "demo555.eprj3")


def statuses(rep):
    return [s["status"] for s in rep["steps"]]


def run_main(argv, fake=None):
    out = io.StringIO()
    client = None
    if fake is not None:
        client = LcedaClient(binary="/fake/lceda-pro", runner=fake)
        client.locate = lambda: "/fake/lceda-pro"
    return vf.main(argv, client=client, out=out), out.getvalue()


def online(target, fake, **kw):
    client = LcedaClient(binary="/fake/lceda-pro", runner=fake)
    client.locate = lambda: "/fake/lceda-pro"
    return vf.verify(target, client=client, **kw)


def test_verify_demo555_offline_passes_with_repo_lock():
    before = tree_digest(project_dir(DEMO555))
    rep = vf.verify("demo555", offline=True)
    assert rep["verdict"] == "OFFLINE_PASS" and rep["exit_code"] == 0 and rep["mode"] == "offline"
    assert statuses(rep) == ["SKIPPED", "SKIPPED", "PASS", "PASS", "PASS"]
    assert "网络 18/18 · 引脚 66/66" in rep["steps"][2]["detail"]
    assert "ERROR 0" in rep["steps"][3]["detail"] and "规则 13 条" in rep["steps"][3]["detail"]
    assert "与锁文件一致" in rep["steps"][4]["detail"]
    assert rep["lock"] == REPO_LOCK and rep["lock_written"] is None
    assert tree_digest(project_dir(DEMO555)) == before


def test_repo_lock_matches_demo555_tree():
    locked = json.load(open(REPO_LOCK, encoding="utf8"))
    assert locked["fixture"] == "demo555" and locked["algo"] == "sha256"
    assert locked["files"] == vf.tree_lock(project_dir(DEMO555))
    assert "sch/Schematic1/P1.esch2" in locked["files"]


def test_verify_cli_entry_offline_dry_run(tmp_path):
    out_json = tmp_path / "rep.json"
    p = subprocess.run([sys.executable, script("verify_fixture.py"), "demo555", "--offline", "--json", str(out_json)],
                       capture_output=True, text=True, cwd=str(tmp_path))
    assert p.returncode == 0, p.stdout + p.stderr
    assert "OFFLINE_PASS" in p.stdout and "不等于五步验收通过" in p.stdout and "[SKIPPED] 步骤 1" in p.stdout
    assert json.loads(out_json.read_text(encoding="utf8"))["verdict"] == "OFFLINE_PASS"
    assert list(tmp_path.iterdir()) == [out_json]


def test_offline_pass_is_never_reported_as_full_pass(proj):
    rep = vf.verify(proj, offline=True, golden=GOLDEN_NET, lock=REPO_LOCK)
    assert rep["verdict"] != "PASS"


@pytest.mark.parametrize("how", ["modify_unrelated", "modify_schematic", "add_file", "delete_file"])
def test_tampered_tree_is_blocked_by_sha256_lock(proj, how):
    d = os.path.dirname(proj)
    if how == "modify_unrelated":
        with open(os.path.join(d, "panel", "Panel1.epan2"), "ab") as f:
            f.write(b" ")
    elif how == "modify_schematic":
        with open(os.path.join(d, "sch", "Schematic1", "P1.esch2"), "ab") as f:
            f.write(b"\n")
    elif how == "add_file":
        with open(os.path.join(d, "sch", "evil.txt"), "w") as f:
            f.write("x")
    else:
        os.remove(os.path.join(d, "pcb", "PCB1.epcb2"))
    rc, out = run_main([proj, "--offline", "--golden", GOLDEN_NET, "--lock", REPO_LOCK])
    assert rc == 1 and "[FAIL] 步骤 5" in out and "和锁文件不一致" in out and "结论：FAIL" in out


def test_ds_store_does_not_trip_the_lock(proj):
    with open(os.path.join(os.path.dirname(proj), ".DS_Store"), "wb") as f:
        f.write(b"finder")
    rep = vf.verify(proj, offline=True, golden=GOLDEN_NET, lock=REPO_LOCK)
    assert rep["verdict"] == "OFFLINE_PASS"


def test_unreadable_lock_file_fails_closed(proj, tmp_path):
    lock = tmp_path / "bad.json"
    lock.write_text("{not json", encoding="utf8")
    rep = vf.verify(proj, offline=True, golden=GOLDEN_NET, lock=str(lock))
    assert rep["verdict"] == "FAIL" and "锁文件读不了" in rep["steps"][4]["detail"]


@pytest.mark.parametrize("content", [
    '{"files": null}', '{"files": {}}', '[]', 'null', '{"algo": "sha256"}', '{"algo": "sha256", "files": []}',
    '{"algo": "md5", "files": __REAL__}', '{"files": __REAL__}', "__BADHASH__", "__BADPATH__",
])
def test_corrupt_lock_never_counts_as_no_lock(proj, tmp_path, content):
    real = vf.tree_lock(os.path.dirname(proj))
    first = sorted(real)[0]
    content = content.replace("__REAL__", json.dumps(real))
    if content == "__BADHASH__":
        content = json.dumps({"algo": "sha256", "files": dict(real, **{first: "abc"})})
    if content == "__BADPATH__":
        content = json.dumps({"algo": "sha256", "files": dict(real, **{"../x": real[first]})})
    lock = tmp_path / "lock.json"
    lock.write_text(content, encoding="utf8")
    rep = vf.verify(proj, offline=True, golden=GOLDEN_NET, lock=str(lock))
    assert rep["verdict"] == "FAIL" and rep["exit_code"] == 1 and rep["steps"][4]["status"] == "FAIL"
    on = online(proj, FakeLceda(), golden=GOLDEN_NET, lock=str(lock))
    assert on["verdict"] == "FAIL" and on["steps"][4]["status"] == "FAIL"
    again = vf.verify(proj, offline=True, golden=GOLDEN_NET, lock=str(lock), write_lock=True)     # 坏锁不许被悄悄覆盖
    assert again["verdict"] == "FAIL" and lock.read_text(encoding="utf8") == content


def test_missing_lock_fails_unless_initializing(proj, tmp_path):
    lock = str(tmp_path / "none.json")
    rep = vf.verify(proj, offline=True, golden=GOLDEN_NET, lock=lock)
    assert rep["verdict"] == "FAIL" and "没有锁文件" in rep["steps"][4]["detail"] and not os.path.exists(lock)
    assert online(proj, FakeLceda(), golden=GOLDEN_NET, lock=lock)["verdict"] == "FAIL"
    init = online(proj, FakeLceda(), golden=GOLDEN_NET, lock=lock, write_lock=True)
    assert init["verdict"] == "PASS" and "首次建锁" in init["steps"][4]["detail"] and os.path.isfile(lock)
    assert online(proj, FakeLceda(), golden=GOLDEN_NET, lock=lock)["verdict"] == "PASS"


def test_outputs_may_not_land_in_project_or_clobber_inputs(proj, tmp_path):
    d = os.path.dirname(proj)
    before = tree_digest(d)
    golden_copy = str(tmp_path / "g.net")
    shutil.copy(GOLDEN_NET, golden_copy)
    lock_copy = str(tmp_path / "l.json")
    shutil.copy(REPO_LOCK, lock_copy)
    for bad_json in (proj, os.path.join(d, "report.json"), os.path.join(d, "sch", "..", "x.json"), golden_copy, lock_copy):
        rc, out = run_main([proj, "--offline", "--golden", golden_copy, "--lock", lock_copy, "--json", bad_json])
        assert rc == 2 and "参数问题" in out, bad_json
    link = tmp_path / "link"
    os.symlink(d, str(link))                                   # 绕符号链接也不行
    rc, _ = run_main([proj, "--offline", "--golden", golden_copy, "--lock", lock_copy, "--json", str(link / "r.json")])
    assert rc == 2
    with pytest.raises(ValueError):
        online(proj, FakeLceda(), golden=os.path.join(d, "g.net"), lock=lock_copy, update_golden=True)
    with pytest.raises(ValueError):
        vf.verify(proj, offline=True, golden=golden_copy, lock=os.path.join(d, "lock.json"), write_lock=True)
    with pytest.raises(ValueError):
        vf.verify(proj, offline=True, golden=golden_copy, lock=golden_copy)
    # 临时文件互踩：A 的 .tmp 正好是 B 的路径（写 A 时会把 B 吃掉）
    with pytest.raises(ValueError):
        online(proj, FakeLceda(), golden=golden_copy, lock=golden_copy + ".tmp", update_golden=True)
    with pytest.raises(ValueError):
        online(proj, FakeLceda(), golden=lock_copy + ".tmp", lock=lock_copy, write_lock=True)
    with pytest.raises(ValueError):
        online(proj, FakeLceda(), golden=golden_copy, lock=lock_copy, update_golden=True, json_out=golden_copy + ".tmp")
    with pytest.raises(ValueError):
        vf.verify(proj, offline=True, golden=golden_copy, lock=lock_copy, write_lock=True, json_out=lock_copy + ".tmp")
    with pytest.raises(ValueError):
        vf.verify(proj, offline=True, golden=str(tmp_path / "r.json.tmp"), lock=lock_copy, json_out=str(tmp_path / "r.json"))
    # 只差大小写也算同一个文件（Mac/Windows 磁盘默认不分大小写）
    up = lambda p: os.path.join(os.path.dirname(p), os.path.basename(p).upper())
    with pytest.raises(ValueError):
        online(proj, FakeLceda(), golden=golden_copy, lock=up(golden_copy) + ".tmp", update_golden=True)
    with pytest.raises(ValueError):
        online(proj, FakeLceda(), golden=up(lock_copy) + ".tmp", lock=lock_copy, write_lock=True)
    with pytest.raises(ValueError):
        vf.verify(proj, offline=True, golden=str(tmp_path / "R.JSON.tmp"), lock=lock_copy, json_out=str(tmp_path / "r.json"))
    with pytest.raises(ValueError):
        vf.verify(proj, offline=True, golden=golden_copy, lock=up(golden_copy))
    with pytest.raises(ValueError):
        vf.verify(proj, offline=True, golden=golden_copy, lock=lock_copy, json_out=up(lock_copy))
    cased = os.path.join(os.path.dirname(d), os.path.basename(d).upper(), "REPORT.json")     # 工程目录换个大小写写法
    rc, _ = run_main([proj, "--offline", "--golden", golden_copy, "--lock", lock_copy, "--json", cased])
    assert rc == 2
    assert tree_digest(d) == before and read(golden_copy) == read(GOLDEN_NET) and read(lock_copy) == read(REPO_LOCK)
    assert sorted(os.listdir(str(tmp_path))) == ["demo555", "g.net", "l.json", "link"]


def test_guard_never_resolves_a_normalized_path_twice(tmp_path, monkeypatch):
    """分大小写的磁盘上：工程在 /Project，另有符号链接 /project → 别处。把小写化后的路径再 realpath 一次
    会被带到"别处"而误判成不在工程里。这里用假的 realpath 模拟这种磁盘（本机磁盘不分大小写，造不出真的）。"""
    base = str(tmp_path)
    pdir = os.path.join(base, "Project")
    outside = os.path.join(base, "outside")

    def fake_realpath(p):
        p = os.path.abspath(str(p))
        rel = p[len(base):] if p.casefold().startswith(base.casefold()) else ""     # base 自身大小写无所谓，只看其后的 /project
        if rel == os.sep + "project" or rel.startswith(os.sep + "project" + os.sep):
            return outside + rel[len(os.sep + "project"):]
        return p

    monkeypatch.setattr(vf.os.path, "realpath", fake_realpath)
    golden, lock = os.path.join(base, "g.net"), os.path.join(base, "l.json")
    for bad in (os.path.join(pdir, "demo555.eprj3"), os.path.join(pdir, "sub", "r.json")):
        with pytest.raises(ValueError):
            vf.guard_outputs(pdir, golden, lock, json_out=bad)
    with pytest.raises(ValueError):
        vf.guard_outputs(pdir, os.path.join(pdir, "g.net"), lock, update_golden=True)
    with pytest.raises(ValueError):
        vf.guard_outputs(pdir, golden, os.path.join(pdir, "l.json"), write_lock=True)
    vf.guard_outputs(pdir, golden, lock, json_out=os.path.join(base, "r.json"), update_golden=True, write_lock=True)   # 正常位置放行


def test_failed_run_never_overwrites_golden(proj, tmp_path, monkeypatch):
    golden = tmp_path / "g.net"
    golden.write_text("OLD GOLDEN", encoding="utf8")
    # ① 验收中原工程被客户端改了 → FAIL，旧 golden 原样
    fake = FakeLceda(tamper_path=os.path.join(os.path.dirname(proj), "sch", "Schematic1", "Schematic1.ecfg"))
    rep = online(proj, fake, golden=str(golden), lock=REPO_LOCK, update_golden=True)
    assert rep["verdict"] == "FAIL" and golden.read_text(encoding="utf8") == "OLD GOLDEN" and "没写" in rep["golden_written"]


def test_failed_rules_or_mismatch_never_overwrites_golden(proj, tmp_path, monkeypatch):
    golden = tmp_path / "g.net"
    golden.write_text("OLD GOLDEN", encoding="utf8")
    # ② 客户端网表和离线解析对不上 → 步骤 3 FAIL，不写
    rep = online(proj, FakeLceda(netlist=re.sub(r"(?m)^R2-1 ", "R2-9 ", read(GOLDEN_NET))), golden=str(golden), lock=REPO_LOCK, update_golden=True)
    assert rep["verdict"] == "FAIL" and rep["steps"][2]["status"] == "FAIL" and golden.read_text(encoding="utf8") == "OLD GOLDEN"
    # ③ 客户端给了空网表 → 不写
    rep = online(proj, FakeLceda(netlist="PROTEL NETLIST 2.0\n"), golden=str(golden), lock=REPO_LOCK, update_golden=True)
    assert rep["verdict"] == "FAIL" and golden.read_text(encoding="utf8") == "OLD GOLDEN"
    # ④ 规则有 ERROR → 不写
    monkeypatch.setattr(vf, "run_rules", lambda ir, *a, **k: ([Finding(rule="R01", severity="ERROR", title="e", message="m")], ["R01"]))
    rep = online(proj, FakeLceda(), golden=str(golden), lock=REPO_LOCK, update_golden=True)
    assert rep["verdict"] == "FAIL" and golden.read_text(encoding="utf8") == "OLD GOLDEN"
    # ⑤ format validate 没过 → 不写
    monkeypatch.undo()
    rep = online(proj, FakeLceda(validate_problems=BAD_PROBLEMS), golden=str(golden), lock=REPO_LOCK, update_golden=True)
    assert rep["verdict"] == "FAIL" and rep["steps"][2]["status"] == "FAIL" and golden.read_text(encoding="utf8") == "OLD GOLDEN"
    # ⑥ 缺锁（且没说要建锁）→ 不写
    rep = online(proj, FakeLceda(), golden=str(golden), lock=str(tmp_path / "none.json"), update_golden=True)
    assert rep["verdict"] == "FAIL" and golden.read_text(encoding="utf8") == "OLD GOLDEN"


def test_tree_changed_during_verification_is_blocked(proj, monkeypatch):
    real = vf.run_rules

    def sneaky(ir, *a, **k):
        with open(os.path.join(os.path.dirname(proj), "pcb", "PCB1.epcb2"), "ab") as f:
            f.write(b" ")
        return real(ir, *a, **k)

    monkeypatch.setattr(vf, "run_rules", sneaky)
    rep = vf.verify(proj, offline=True, golden=GOLDEN_NET, lock=REPO_LOCK)
    assert rep["verdict"] == "FAIL" and statuses(rep)[2:] == ["PASS", "PASS", "FAIL"]
    assert "验收过程中原工程文件变了" in rep["steps"][4]["detail"] and "PCB1.epcb2" in rep["steps"][4]["detail"]


def _golden_variant(tmp_path, fn):
    g = tmp_path / "golden.net"
    g.write_text(fn(read(GOLDEN_NET)), encoding="utf8")
    return str(g)


@pytest.mark.parametrize("fn,net", [
    (lambda t: re.sub(r"(?m)^R2-1 ", "R2-9 ", t), "CC2"),                         # 引脚号不同
    (lambda t: re.sub(r"(?m)^\(\r?\nCC1 ", "(\nCC1X ", t), "CC1"),                # 网络名不同
    (lambda t: re.sub(r"(?m)^J1-A5 [^\n]*\n", "", t), "CC1"),                     # golden 少一个引脚
    (lambda t: re.sub(r"(?m)^(R1-1 [^\n]*\n)", r"\1R99-1 X Passive \n", t), "CC1"),  # golden 多一个引脚
])
def test_netlist_mismatch_is_blocked(proj, tmp_path, fn, net):
    golden = _golden_variant(tmp_path, fn)
    assert parse_protel2(read(golden)) != parse_protel2(read(GOLDEN_NET)), "变体没生效"
    rc, out = run_main([proj, "--offline", "--golden", golden, "--lock", REPO_LOCK])
    assert rc == 1 and "[FAIL] 步骤 3" in out and "[PASS] 步骤 4" in out and "[PASS] 步骤 5" in out
    rep = vf.verify(proj, offline=True, golden=golden, lock=REPO_LOCK)
    assert any(d["net"].startswith(net) for d in rep["steps"][2]["diffs"])


@pytest.mark.parametrize("content", ["", "PROTEL NETLIST 2.0\n", None])
def test_empty_or_missing_golden_is_blocked(proj, tmp_path, content):
    g = tmp_path / "g.net"
    if content is not None:
        g.write_text(content, encoding="utf8")
    rep = vf.verify(proj, offline=True, golden=str(g), lock=REPO_LOCK)
    assert rep["verdict"] == "FAIL" and rep["steps"][2]["status"] == "FAIL" and rep["exit_code"] == 1


def test_rule_error_is_blocked(proj, monkeypatch):
    monkeypatch.setattr(vf, "run_rules", lambda ir, *a, **k: (
        [Finding(rule="R01", severity="ERROR", title="假错误", message="m"), Finding(rule="R08", severity="WARN", title="w", message="m")], ["R01", "R08"]))
    rep = vf.verify(proj, offline=True, golden=GOLDEN_NET, lock=REPO_LOCK)
    assert rep["verdict"] == "FAIL" and statuses(rep)[2:] == ["PASS", "FAIL", "PASS"]
    assert rep["steps"][3]["errors"] == [{"rule": "R01", "title": "假错误"}]
    monkeypatch.setattr(vf, "run_rules", lambda ir, *a, **k: ([], []))      # 一条规则都没跑 ≠ 0 ERROR
    assert vf.verify(proj, offline=True, golden=GOLDEN_NET, lock=REPO_LOCK)["steps"][3]["status"] == "FAIL"


def test_warn_only_still_passes_step4(proj, monkeypatch):
    monkeypatch.setattr(vf, "run_rules", lambda ir, *a, **k: ([Finding(rule="R08", severity="WARN", title="w", message="m")], ["R08"]))
    rep = vf.verify(proj, offline=True, golden=GOLDEN_NET, lock=REPO_LOCK)
    assert rep["steps"][3]["status"] == "PASS" and rep["verdict"] == "OFFLINE_PASS"


@pytest.mark.parametrize("name", FIXTURES)
def test_unbuilt_fixture_is_reported_not_faked(name):
    if os.path.isdir(os.path.join(ROOT, "fixtures", name)):
        pytest.skip("%s 已真机建好，由它自己的验收用例覆盖" % name)
    rc, out = run_main([name, "--offline"])
    assert rc == 3 and "还没建" in out and "build_%s.js" % name in out


def test_broken_or_missing_project_exit_3(proj, tmp_path):
    with open(proj, "w", encoding="utf8") as f:
        f.write("{broken")
    assert run_main([proj, "--offline", "--golden", GOLDEN_NET])[0] == 3
    assert run_main([str(tmp_path / "nope" / "x.eprj3"), "--offline"])[0] == 3
    empty = tmp_path / "empty"
    empty.mkdir()
    assert run_main([str(empty), "--offline"])[0] == 3


def test_offline_cannot_update_golden(proj):
    with pytest.raises(SystemExit) as e:
        run_main([proj, "--offline", "--update-golden"])
    assert e.value.code == 2
    with pytest.raises(ValueError):
        vf.verify(proj, offline=True, update_golden=True)


def test_write_lock_roundtrip_and_refuses_on_fail(proj, tmp_path):
    lock = str(tmp_path / "locks" / "x.json")
    rep = vf.verify(proj, offline=True, golden=GOLDEN_NET, lock=lock, write_lock=True)
    assert rep["lock_written"] == lock and json.load(open(lock, encoding="utf8"))["files"] == vf.tree_lock(os.path.dirname(proj))
    assert "与锁文件一致" in vf.verify(proj, offline=True, golden=GOLDEN_NET, lock=lock)["steps"][4]["detail"]
    lock2 = str(tmp_path / "locks" / "y.json")
    bad = vf.verify(proj, offline=True, golden=str(tmp_path / "missing.net"), lock=lock2, write_lock=True)
    assert bad["verdict"] == "FAIL" and not os.path.exists(lock2) and "没写" in bad["lock_written"]


# ---- 联机路径（假 lceda-pro）----
def test_online_all_five_steps_pass(proj):
    fake = FakeLceda()
    rep = online(proj, fake, golden=GOLDEN_NET, lock=REPO_LOCK)
    assert rep["verdict"] == "PASS" and statuses(rep) == ["PASS"] * 5 and rep["mode"] == "online"
    assert fake.cmds().index("format validate") < fake.cmds().index("open")
    assert len(fake.opened_paths) == 1 and not fake.opened_paths[0].startswith(os.path.dirname(proj)), "只许对副本开会话"
    assert len(fake.closes()) == 1


def test_online_validate_failure_never_opens_project(proj):
    fake = FakeLceda(validate_problems=BAD_PROBLEMS)
    rep = online(proj, fake, golden=GOLDEN_NET, lock=REPO_LOCK)
    assert rep["verdict"] == "FAIL" and statuses(rep)[:2] == ["FAIL", "SKIPPED"]
    assert "open" not in fake.cmds()


def test_online_client_netlist_differs_from_golden(proj):
    fake = FakeLceda(netlist=re.sub(r"(?m)^R2-1 ", "R2-9 ", read(GOLDEN_NET)))
    rep = online(proj, fake, golden=GOLDEN_NET, lock=REPO_LOCK)
    assert rep["verdict"] == "FAIL" and statuses(rep) == ["PASS", "FAIL", "PASS", "PASS", "PASS"]
    assert "CC2" in rep["steps"][1]["detail"]


def test_online_update_golden_writes_client_netlist(proj, tmp_path):
    golden = str(tmp_path / "golden" / "new.protel2.net")
    rep = online(proj, FakeLceda(), golden=golden, lock=REPO_LOCK, update_golden=True)
    assert rep["verdict"] == "PASS" and read(golden) == read(GOLDEN_NET) and rep["golden_written"] == golden
    missing = online(proj, FakeLceda(), golden=str(tmp_path / "none.net"), lock=REPO_LOCK)
    assert statuses(missing)[1:3] == ["FAIL", "FAIL"] and "--update-golden" in missing["steps"][1]["detail"]


def test_online_original_modified_by_client_is_blocked(proj):
    fake = FakeLceda(tamper_path=os.path.join(os.path.dirname(proj), "sch", "Schematic1", "Schematic1.ecfg"))
    rep = online(proj, fake, golden=GOLDEN_NET, lock=REPO_LOCK)
    assert rep["verdict"] == "FAIL" and rep["steps"][4]["status"] == "FAIL" and rep["steps"][1]["status"] == "FAIL"
    assert len(fake.closes()) == 1


def test_online_env_problem_exit_2(proj):
    rc, out = run_main([proj, "--golden", GOLDEN_NET], fake=FakeLceda(connected=False))
    assert rc == 2 and "环境问题" in out
    rc, out = run_main([proj, "--golden", GOLDEN_NET], fake=FakeLceda(version="4.1.100.x"))
    assert rc == 2
