"""故障注入基准引擎自测（规格书 F2 §2.7 + 三道护栏 + 运行器）。只用 demo555。"""
import hashlib
import json
import os
import shutil
import sys

import pytest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from bench import run_bench as rb                                   # noqa: E402
from bench.fault_injector import InjectError, Session, _split       # noqa: E402
from lceda_preflight import esch2                                   # noqa: E402
from lceda_preflight.cli_bridge import tree_hashes                  # noqa: E402
from lceda_preflight.rules import RULES, run_rules                  # noqa: E402

DEMO = os.path.join(REPO, "fixtures", "demo555", "demo555.eprj3")
ROOT = os.path.dirname(DEMO)
BENCH = os.path.join(REPO, "bench")
DEMO_SHA = "5a4feca2ab291813247963fd799d3b921459885610f294b1fcd7c99b835d9576"


@pytest.fixture(scope="module")
def sess():
    return Session(DEMO)


@pytest.fixture(scope="module")
def page(sess):
    return next(iter(sess.files))


@pytest.fixture(autouse=True)
def fixture_tree_never_changes():
    """每条测试前后都核一遍原工程指纹：任何一条测试弄脏原工程都会当场失败。"""
    before = tree_hashes(ROOT)
    yield
    assert tree_hashes(ROOT) == before


# ------------------------------------------------------------------ 注入引擎（§2.7）
def test_roundtrip_text_is_byte_identical(sess):
    for fname, lines in sess.files.items():
        with open(os.path.join(ROOT, fname), "rb") as f:
            assert "\n".join(lines).encode("utf-8") == f.read()


def test_split_agrees_with_real_parser(sess):
    """引擎自己的行解析必须和被测解析器逐条对得上（DOCHEAD 行开新文档，其余行进 recs）。"""
    for lines in sess.files.values():
        docs = esch2.parse_text("\n".join(lines))
        mine = [_split(l) for l in lines if l.strip()]
        theirs = []
        for d in docs:
            theirs.append(("DOCHEAD", d.head))           # 解析器把 DOCHEAD 行的体存成 Doc.head
            theirs += list(d.recs)
        assert len(mine) == len(theirs) == sum(len(d.recs) for d in docs) + len(docs)
        for (h, b), (th, tb) in zip(mine, theirs):
            if th == "DOCHEAD":
                assert h.get("type") == "DOCHEAD" and b == tb
            else:
                assert (h, b) == (th, tb)


def test_empty_mutation_equals_clean(sess):
    m = sess.fork("noop")
    assert m.build().net_pin_sets() == sess.clean_ir.net_pin_sets() and m.diff_is_empty()
    assert m.changed_files() == []


def test_netset_moves_exactly_one_pin(sess):
    m = sess.fork("t1")
    m.netset("R2.2", "VBUS")
    assert {k: tuple(v) for k, v in m.diff()["pins_changed"].items()} == {"R2.2": ("GND", "VBUS")}
    assert m.build().comp("R2").pin("2").net == "VBUS"


def test_cut_floats_exactly_one_pin(sess):
    m = sess.fork("t2")
    m.cut("R1.2")
    assert list(m.diff()["pins_changed"]) == ["R1.2"] and not m.build().comp("R1").pin("2").net


def test_val_changes_value_only(sess):
    m = sess.fork("t3")
    m.attr("R1", "Value", "10kΩ")
    d = m.diff()
    assert d["props_changed"] == {"R1": ["Value"]} and not d["pins_changed"]
    assert not d["comps_added"] and not d["comps_removed"]


def test_del_removes_component(sess):
    m = sess.fork("t4")
    m.delete("R2", with_stubs=True)
    assert m.build().comp("R2") is None and len(m.build().components) == len(sess.clean_ir.components) - 1
    assert m.diff()["comps_removed"] == ["R2"]


def test_clone_adds_component_on_named_nets(sess):
    m = sess.fork("t5")
    m.clone("R1", "R99", 600, 600, {"1": "VBUS", "2": "GND"})
    c = m.build().comp("R99")
    assert c and {p.net for p in c.pins} == {"VBUS", "GND"} and m.diff()["comps_added"] == ["R99"]
    assert not m.diff()["comps_removed"]


def test_alias_creates_power_ground_conflict(sess):
    m = sess.fork("t6")
    m.alias("R2.2", "VBUS")
    f, _ = run_rules(m.build(), {"R09"})
    assert any(x.severity == "ERROR" for x in f)


@pytest.mark.parametrize("bad", [
    lambda m: m.cut("R404.1"),
    lambda m: m.netset("R1.9", "X"),
    lambda m: m.clone("R1", "R2", 600, 600, {}),
    lambda m: m.clone("R1", "R98", 0, 0, {}),
    lambda m: m.apply({"op": "NOPE"}),
    lambda m: m.apply({"op": "CUT", "pin": "R1.2", "typo": 1}),
    lambda m: m.apply({"op": "CUT"}),
    lambda m: m.attr("R1", "Designator", "R77"),
    lambda m: m.attr("R1", "Value", 10),
    lambda m: m.apply({"op": "DEL", "ref": {"select": "no_such_selector"}}),
    lambda m: m.apply({"op": "DEL", "ref": {"select": "series_resistor_of_led", "led": "R1"}}),
])
def test_bad_ops_fail_loudly(sess, bad):
    with pytest.raises(InjectError):
        bad(sess.fork("bad"))


def test_forks_do_not_leak_into_each_other(sess):
    a = sess.fork("a")
    a.cut("R1.2")
    assert sess.fork("b").diff_is_empty() and sess.clean_ir.comp("R1").pin("2").net == "GND"


def test_ids_are_deterministic(sess, page):
    def run(salt):
        m = sess.fork(salt)
        m.clone("R1", "R99", 600, 600, {"1": "VBUS", "2": "GND"})
        return m.text(page)
    assert run("same") == run("same") and run("same") != run("other")


def test_mutation_only_appends_lines(sess, page):
    """注入只在文件里追加行，原有的每一行原样保留、顺序不变。"""
    m = sess.fork("append")
    m.netset("R2.2", "VBUS")
    m.delete("R1", with_stubs=True)
    old, new = sess.files[page], m.text(page).split("\n")
    assert len(new) > len(old)
    it = iter(new)
    assert all(any(line == x for x in it) for line in old)


def test_fixture_tree_untouched_by_everything_above():
    before = tree_hashes(ROOT)
    s = Session(DEMO)
    for op in ({"op": "CUT", "pin": "R1.2"}, {"op": "NETSET", "pin": "R2.2", "net": "VBUS"}, {"op": "DEL", "ref": "R2"}):
        m = s.fork("sha")
        m.apply(op)
        m.build()
    assert tree_hashes(ROOT) == before
    import hashlib
    with open(DEMO, "rb") as f:
        assert hashlib.sha256(f.read()).hexdigest() == DEMO_SHA


def test_injector_source_has_no_write_calls():
    with open(os.path.join(BENCH, "fault_injector.py"), encoding="utf-8") as f:
        src = f.read()
    for bad in ('"w"', "'w'", '"a"', '"r+"', "os.remove", "os.replace", "shutil.", "unlink", "write("):
        assert bad not in src


def test_injector_does_not_import_rule_helpers():
    """引擎不许借用被测规则的辅助函数（否则规则错了引擎跟着错）。"""
    with open(os.path.join(BENCH, "fault_injector.py"), encoding="utf-8") as f:
        src = f.read()
    assert "lceda_preflight.rules" not in src and "import rules" not in src


# ------------------------------------------------------------------ 护栏②：改动范围声明
def test_touch_accepts_declared_change(sess):
    m = sess.fork("touch-ok")
    m.netset("R2.2", "VBUS")
    assert m.check_touch(["R2.2"])["pins_changed"]


def test_touch_rejects_undeclared_change(sess):
    m = sess.fork("touch-bad")
    m.netset("R2.2", "VBUS")
    m.attr("R1", "Value", "10kΩ")
    with pytest.raises(InjectError):
        m.check_touch(["R2.2"])


def test_touch_rejects_noop_injection(sess):
    m = sess.fork("touch-noop")
    m.attr("R3", "Supplier Part", "C22765")          # 原值就是它：等于没改
    assert m.diff_is_empty()
    with pytest.raises(InjectError):
        m.check_touch(["R3#Supplier Part"])


def test_touch_rejects_collateral_pin_change(sess):
    """声明只删 R2，实际还顺手把 J1.B5 改接了别的网 → 必须被拦。"""
    m = sess.fork("touch-del")
    m.delete("R2", with_stubs=True)
    m.netset("J1.B5", "CC_B")
    with pytest.raises(InjectError) as exc:
        m.check_touch(["-R2"])
    assert "J1.B5" in str(exc.value)
    assert m.check_touch(["-R2", "J1.B5"])["comps_removed"] == ["R2"]


def test_touch_sees_extra_net_label_even_if_no_pin_moves(sess):
    """给地线多贴一个电源名字：没有任何引脚换网名，但规则会报「电源与地连在一起」，改动范围必须看得见。"""
    m = sess.fork("touch-alias")
    m.attr("R1", "Value", "10kΩ")
    m.alias("R2.2", "VDD_TEST")
    d = m.diff()
    assert not d["pins_changed"] and d["aliases_changed"] == [["GND", "VDD_TEST"]]
    with pytest.raises(InjectError):
        m.check_touch(["R1#Value"])
    assert m.check_touch(["R1#Value", "*net:GND"])
    only = sess.fork("touch-alias2")
    only.alias("R2.2", "VDD_TEST")
    assert not only.diff_is_empty()


def test_touch_placeholder_follows_selector(sess):
    m = sess.fork("touch-sel")
    m.apply({"op": "DEL", "ref": {"select": "cap_on_pin", "pin": "U1.4"}, "with_stubs": True})
    assert m.check_touch(["-C?"])["comps_removed"] == ["C5"]


# ------------------------------------------------------------------ 运行器
@pytest.fixture(autouse=True)
def _temp_banks_count_as_frozen_before_patch(request, monkeypatch):
    """本文件的临时题库一律按「补丁前冻结」对待，和仓库里那把真锁的状态一致（真锁是 12 条规则时冻的）。

    v0.2 C 包加了 R13，规则数 12→13，run_bench 的护栏从此要求冻结必须带 --force 并留痕
    （bench/run_bench.py 的 BASE_RULES 和 freeze() 一个字没动）。下面几十条引擎自测要在临时目录里
    反复冻结题库，它们测的是注入/判定/报告，不是这道护栏，所以这里只在测试进程里把基准规则数对齐到当前值。
    护栏本身由 test_freeze_after_patch_needs_force_and_is_recorded 和
    test_real_guard_refuses_plain_freeze_now_that_rules_are_patched 用真实的 BASE_RULES 测，不走这个夹具。
    """
    if request.node.name in _REAL_GUARD_TESTS:
        return
    monkeypatch.setattr(rb, "BASE_RULES", len(RULES))


_REAL_GUARD_TESTS = {"test_freeze_after_patch_needs_force_and_is_recorded",
                     "test_real_guard_refuses_plain_freeze_now_that_rules_are_patched"}


def _bench(tmp_path, edit=None, edit_neutral=None, freeze=True, keep_lock=False):
    """在临时目录里摆一份题库（fixture 仍指向仓库里的原工程），返回 (items 路径, out 目录)。"""
    d = tmp_path / "bench"
    d.mkdir()
    for name in ("items.json", "neutral.json") + (("items.lock",) if keep_lock else ()):
        shutil.copy(os.path.join(BENCH, name), d / name)
    for name, fn in (("items.json", edit), ("neutral.json", edit_neutral)):
        if fn:
            spec = json.loads((d / name).read_text(encoding="utf-8"))
            fn(spec)
            (d / name).write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    if freeze:
        assert rb.main(["--items", str(d / "items.json"), "--freeze"]) == 0
    return str(d / "items.json"), str(tmp_path / "out")


def _run(items, out, *extra):
    rc = rb.main(["--items", items, "--out", out] + list(extra))
    return rc


def _report(out, stem="g1"):
    with open(os.path.join(out, stem + ".json"), encoding="utf-8") as f:
        return json.load(f)


def _item(spec, iid):
    return next(i for i in spec["items"] if i["id"] == iid)


def test_repo_item_bank_is_valid_and_frozen():
    spec = rb.load_items(os.path.join(BENCH, "items.json"))
    want_ids = (["D%02d" % k for k in range(1, 15)] + ["T%02d" % k for k in range(1, 12)]
                + ["C%02d" % k for k in range(1, 15)] + ["E%02d" % k for k in range(1, 16)]
                + ["S%02d" % k for k in range(1, 17)])
    assert [i["id"] for i in spec["items"]] == want_ids
    assert spec["scope"] == "g1" and set(i["id"] for i in spec["items"] if i.get("star")) == rb.G1["stars"]
    _n, nsha = rb.load_neutral(os.path.join(BENCH, "neutral.json"), spec)
    fz = rb.check_frozen(spec, nsha, os.path.join(BENCH, "items.lock"))
    assert fz["frozen"] and fz["match"], fz["why"]


def test_full_run_is_sound(tmp_path):
    """全量跑一遍：没有 INVALID、干净工程 0 ERROR、近邻/中性 0 误报、原工程指纹不变。"""
    items, out = _bench(tmp_path)
    rc = _run(items, out)
    rep = _report(out)
    t = rep["totals"]
    assert rc in (0, 1) and rep["exit_code"] == rc
    assert t["total"] == 70 and t["invalid"] == 0 and t["skipped"] == 0
    assert t["detected"] + t["missed"] == 70
    assert t["clean_errors"] == 0 and set(rep["clean"]) == {"demo555", "tp4056", "ch340", "esp32c3", "stm32"}
    assert all(rep["clean"][n]["rules_run"] == len(RULES) for n in rep["clean"])
    assert t["neighbor_false_positives"] == 0 and t["neighbors_run"] == 70
    assert t["neutral_false_positives"] == 0 and t["neutral_run"] == 20
    assert rep["sha_guard"]["ok"] and rep["sha_guard"]["hashes"]["demo555"]["demo555.eprj3"] == DEMO_SHA
    assert all(n["status"] == "OK" for n in rep["neutral"])
    md = open(os.path.join(out, "g1.md"), encoding="utf-8").read()
    assert "结论：达标" in md and "本轮成绩无效" not in md
    assert rc == (0 if t["detected"] >= 63 else 1)


def test_detection_needs_same_rule_and_location(tmp_path):
    """换成别的规则 / 别的位号 / 对不上的标题，都不算检出。"""
    def edit(spec):
        spec["scope"] = "partial"
        base = _item(spec, "D01")
        spec["items"] = [base]
        for iid, patch in (("D02", {"rule": "R09"}), ("D03", {"refs_any": ["R2"]}), ("D04", {"title_contains": "没这个词"})):
            it = json.loads(json.dumps(base))
            it["id"] = iid
            it["expect"].update(patch)
            spec["items"].append(it)
    items, out = _bench(tmp_path, edit)
    _run(items, out)
    st = {r["id"]: r["status"] for r in _report(out)["results"]}
    assert st == {"D01": "DETECTED", "D02": "MISSED", "D03": "MISSED", "D04": "MISSED"}


def test_wrong_touch_makes_item_invalid_and_run_void(tmp_path):
    items, out = _bench(tmp_path, lambda s: _item(s, "D01").update(touch=["R2#Value"]))
    assert _run(items, out) == 2
    rep = _report(out)
    assert _item({"items": rep["results"]}, "D01")["status"] == "INVALID"
    assert "本轮成绩无效" in open(os.path.join(out, "g1.md"), encoding="utf-8").read()


def test_bad_op_makes_item_invalid(tmp_path):
    items, out = _bench(tmp_path, lambda s: _item(s, "D02").update(ops=[{"op": "CUT", "pin": "R404.1"}]))
    assert _run(items, out) == 2
    assert _item({"items": _report(out)["results"]}, "D02")["status"] == "INVALID"


def test_invalid_neighbor_voids_run(tmp_path):
    def edit(spec):
        _item(spec, "D01")["neighbor"] = {"title": "等于没改", "ops": [{"op": "VAL", "ref": "R1", "value": "5.1kΩ"}],
                                          "touch": ["R1#Value"]}
    items, out = _bench(tmp_path, edit)
    assert _run(items, out) == 2
    assert _item({"items": _report(out)["results"]}, "D01")["neighbor"]["status"] == "INVALID"


def test_neighbor_error_counts_as_false_positive(tmp_path):
    def edit(spec):
        it = _item(spec, "D12")
        it["neighbor"] = {"title": "其实是个真故障", "ops": _item(spec, "D01")["ops"], "touch": ["R1#Value"]}
    items, out = _bench(tmp_path, edit)
    assert _run(items, out) == 1
    rep = _report(out)
    assert rep["totals"]["neighbor_false_positives"] == 1
    assert _item({"items": rep["results"]}, "D12")["neighbor"]["new_errors"][0]["rule"] == "R01"


def test_wrong_pin_on_same_part_is_not_a_detection(tmp_path):
    """题目造的是 U2 的 6 脚悬空；规则要是报成别的脚，不能算检出。"""
    assert _item(rb.load_items(os.path.join(BENCH, "items.json")), "D11")["expect"]["title_contains"] == "引脚 6"
    f = {"rule": "R08", "severity": "WARN", "title": "U2 的 引脚 5 悬空", "refs": ["U2"], "nets": []}
    e = _item(rb.load_items(os.path.join(BENCH, "items.json")), "D11")["expect"]
    assert not rb._matches(f, e) and rb._matches(dict(f, title="U2 的 引脚 6 悬空"), e)
    items, out = _bench(tmp_path, lambda s: _item(s, "D11")["expect"].update(title_contains="引脚 5"))
    _run(items, out, "--only", "D11")
    assert _report(out, "g1.memory.partial")["results"][0]["status"] == "MISSED"


def test_neighbor_reporting_the_expected_warn_is_a_false_positive(tmp_path):
    """期望级别是 WARN 的题：近邻要是也报出同一种 WARN，说明规则分不清好坏 → 算误报。"""
    def edit(spec):
        it = _item(spec, "D10")
        it["neighbor"] = {"title": "耐压改成 4V（仍低于 5V 母线）",
                          "ops": [{"op": "ATTR", "ref": "C5", "key": "Voltage Rating", "value": "4V"}],
                          "touch": ["C5#Voltage Rating"]}
    items, out = _bench(tmp_path, edit)
    assert _run(items, out) == 1
    nb = _item({"items": _report(out)["results"]}, "D10")["neighbor"]
    assert nb["status"] == "FALSE_POSITIVE" and not nb["new_errors"] and nb["same_as_expected"][0]["rule"] == "R10"


def test_neutral_error_counts_as_false_positive(tmp_path):
    def edit(neu):
        neu["items"][0]["ops"] = [{"op": "VAL", "ref": "R1", "value": "10kΩ"}]
    items, out = _bench(tmp_path, edit_neutral=edit)
    assert _run(items, out) == 1
    assert _report(out)["totals"]["neutral_false_positives"] == 1


@pytest.mark.parametrize("edit", [
    lambda s: s.update(typo=1),
    lambda s: s["items"][0].update(typo=1),
    lambda s: s["items"][0]["expect"].update(typo=1),
    lambda s: s["items"][0]["neighbor"].update(typo=1),
    lambda s: s["items"][0].pop("neighbor"),
    lambda s: s["items"][0].update(touch=[]),
    lambda s: s["items"][0]["expect"].pop("refs_any"),
    lambda s: s["items"][0]["expect"].update(min_severity="INFO"),
    lambda s: s["items"][1].update(id="D01"),
    lambda s: s["items"][0].update(id="X01"),
    lambda s: s["items"][0].update(fixture="nope"),
    lambda s: s["items"][0].update(star=True),            # D01 不是蓝图的 ★ 题
    lambda s: _item(s, "D05").pop("star"),                # D05 必须标 ★
    lambda s: s["items"].pop(),                           # 69 题冒充完整 70 题库
    lambda s: s.update(scope="whatever"),
    lambda s: s["items"].append(dict(s["items"][0], id="D15")),   # D 组超过 14 题
])
def test_malformed_item_bank_refuses_to_run(tmp_path, edit):
    items, out = _bench(tmp_path, edit, freeze=False)
    assert _run(items, out, "--allow-unfrozen") == 2
    assert not os.path.exists(out)


def test_unfrozen_bank_refuses_to_run(tmp_path):
    items, out = _bench(tmp_path, freeze=False)
    assert _run(items, out) == 2
    assert "题库还没冻结" in open(os.path.join(out, "g1.md"), encoding="utf-8").read()


def test_edited_bank_no_longer_matches_lock(tmp_path):
    """题库被改过（哪怕只是放松一题的预期）就对不上锁 → 成绩无效。"""
    def edit(spec):
        _item(spec, "D05")["expect"]["min_severity"] = "WARN"
    items, out = _bench(tmp_path, edit, freeze=False, keep_lock=True)
    assert _run(items, out) == 2
    rep = _report(out)
    assert rep["frozen"]["frozen"] and not rep["frozen"]["match"]
    assert _run(items, out, "--allow-unfrozen") == 1          # 放行也到不了 0
    assert any("未冻结" in f for f in _report(out)["fails"])


def test_edited_neutral_no_longer_matches_lock(tmp_path):
    items, out = _bench(tmp_path, edit_neutral=lambda n: n["items"].pop(), freeze=False, keep_lock=True)
    assert _run(items, out) == 2


def test_refreeze_needs_force_and_keeps_history(tmp_path):
    items, _out = _bench(tmp_path)
    lock_path = os.path.join(os.path.dirname(items), "items.lock")
    first = json.load(open(lock_path, encoding="utf-8"))
    assert rb.main(["--items", items, "--freeze"]) == 0                   # 没变：原样
    assert json.load(open(lock_path, encoding="utf-8")) == first
    spec = json.load(open(items, encoding="utf-8"))
    spec["items"][0]["title"] += "（改）"
    with open(items, "w", encoding="utf-8") as f:
        json.dump(spec, f, ensure_ascii=False)
    assert rb.main(["--items", items, "--freeze"]) == 2
    assert json.load(open(lock_path, encoding="utf-8")) == first
    assert rb.main(["--items", items, "--freeze", "--force"]) == 0
    second = json.load(open(lock_path, encoding="utf-8"))
    assert second["history"] == [first["current"]]
    assert second["current"]["items_sha256"] != first["current"]["items_sha256"]


def test_freeze_after_patch_needs_force_and_is_recorded(tmp_path, monkeypatch):
    items, _out = _bench(tmp_path, freeze=False)
    monkeypatch.setattr(rb, "RULES", dict(RULES, R13=object()))
    assert rb.main(["--items", items, "--freeze"]) == 2
    assert rb.main(["--items", items, "--freeze", "--force"]) == 0
    lock = json.load(open(os.path.join(os.path.dirname(items), "items.lock"), encoding="utf-8"))
    assert lock["current"]["frozen_after_patch"] is True and lock["current"]["rules_count"] == 13


def test_real_guard_refuses_plain_freeze_now_that_rules_are_patched(tmp_path):
    """不 mock：规则真的是 13 条了，BASE_RULES 真的还是 12 → 不带 --force 冻结必须被拒，带了要留痕。"""
    assert rb.BASE_RULES == 12 and len(RULES) == 13
    items, _out = _bench(tmp_path, freeze=False)
    lock_path = os.path.join(os.path.dirname(items), "items.lock")
    assert rb.main(["--items", items, "--freeze"]) == 2 and not os.path.exists(lock_path)
    assert rb.main(["--items", items, "--freeze", "--force"]) == 0
    cur = json.load(open(lock_path, encoding="utf-8"))["current"]
    assert cur["frozen_after_patch"] is True and cur["rules_count"] == 13


def test_repo_lock_was_frozen_before_patch_and_still_matches():
    """仓库里的真锁：完整 70 题如实记 frozen_after_patch=True，历史里保留补丁前（12 规则）的首次冻结，且指纹对得上。"""
    lock = json.load(open(os.path.join(BENCH, "items.lock"), encoding="utf-8"))
    cur = lock["current"]
    assert cur["scope"] == "g1" and cur["items_total"] == 70 and cur["rules_count"] == 13
    assert cur["frozen_after_patch"] is True
    assert any(h["rules_count"] == 12 and h["frozen_after_patch"] is False for h in lock["history"])
    for name, key in (("items.json", "items_sha256"), ("neutral.json", "neutral_sha256")):
        with open(os.path.join(BENCH, name), "rb") as f:
            assert hashlib.sha256(f.read()).hexdigest() == cur[key]


def test_only_filter_writes_partial_report_and_never_baseline(tmp_path):
    items, out = _bench(tmp_path)
    assert _run(items, out, "--only", "D01") == 0
    assert not os.path.exists(os.path.join(out, "g1.json"))
    rep = _report(out, "g1.memory.partial")
    assert rep["totals"]["total"] == 1 and any("不是完整成绩" in c for c in rep["caveats"])
    assert _run(items, out, "--only", "D01", "--save-baseline") == 2
    assert _run(items, out, "--only", "D99") == 2
    assert not os.path.exists(os.path.join(out, "baseline.json"))


def test_baseline_is_saved_and_shown(tmp_path):
    items, out = _bench(tmp_path)
    _run(items, out)
    assert "未记录" in open(os.path.join(out, "g1.md"), encoding="utf-8").read()
    _run(items, out, "--save-baseline")
    base = json.load(open(os.path.join(out, "baseline.json"), encoding="utf-8"))
    assert base["total"] == 70 and base["rules_count"] == len(RULES) and len(base["items"]) == 70
    _run(items, out)
    rep = _report(out)
    assert rep["baseline"]["detected"] == base["detected"] and rep["baseline"]["same_items"]
    assert "%d/70" % base["detected"] in open(os.path.join(out, "g1.md"), encoding="utf-8").read()


def test_tempcopy_agrees_with_memory(tmp_path):
    """真落盘再走完整命令行，5 套工程抽检的 16 题逐题结论必须和内存模式完全一致。"""
    items, out = _bench(tmp_path)
    assert _run(items, out) == 0
    mem = {r["id"]: (r["status"], r.get("matched")) for r in _report(out)["results"]}
    assert _run(items, out, "--mode", "tempcopy") == 0
    tc_rep = _report(out, "g1.tempcopy.partial")
    tc = {r["id"]: (r["status"], r.get("matched")) for r in tc_rep["results"]}
    assert len(tc) == 16 and tc == {k: mem[k] for k in tc}


def test_tempcopy_default_samples_star_items(tmp_path):
    items, out = _bench(tmp_path)
    assert _run(items, out, "--mode", "tempcopy") == 0
    rep = _report(out, "g1.tempcopy.partial")
    got = [r["id"] for r in rep["results"]]
    assert got == ["D01", "D05", "T01", "T06", "C01", "C03", "C06", "C09", "E01", "E02", "E03", "E07", "E10", "S01", "S03", "S04"]
    t = rep["totals"]
    assert t["detected"] == 16 and t["invalid"] == 0 and t["clean_errors"] == 0 and t["neighbor_false_positives"] == 0


def test_missing_fixture(tmp_path):
    def edit(spec):
        spec["scope"] = "partial"
        spec["fixtures"]["ghost"] = "fixtures/ghost/ghost.eprj3"
        spec["items"] = spec["items"][:14] + [dict(json.loads(json.dumps(spec["items"][0])), id="T02", fixture="ghost")]
    items, out = _bench(tmp_path, edit)
    assert _run(items, out) == 2
    assert _run(items, out, "--allow-missing-fixtures") == 1
    rep = _report(out)
    assert _item({"items": rep["results"]}, "T02")["status"] == "SKIPPED" and rep["totals"]["total"] == 15


def test_dump_writes_copy_elsewhere(tmp_path, page):
    items, _out = _bench(tmp_path)
    to = str(tmp_path / "dump")
    assert rb.main(["--items", items, "--dump", "D05", "--to", to]) == 0
    dumped = os.path.join(to, "D05", page)
    with open(dumped, encoding="utf-8", newline="") as f:
        text = f.read()
    with open(os.path.join(ROOT, page), encoding="utf-8", newline="") as f:
        orig = f.read()
    assert text.startswith(orig) and len(text) > len(orig)
    from lceda_preflight.ir import load_project
    assert load_project(os.path.join(to, "D05", "demo555.eprj3")).comp("R2").pin("2").net == "VBUS"
    assert rb.main(["--items", items, "--dump", "D05", "--to", to]) == 2       # 不覆盖
    assert rb.main(["--items", items, "--dump", "D05"]) == 2


# ------------------------------------------------------------------ 护栏①：原工程指纹
def _private_fixture(tmp_path):
    """把 demo555 拷一份到临时目录当「原工程」，这样测试可以故意弄脏它。"""
    fx = tmp_path / "fx"
    shutil.copytree(ROOT, fx)
    return fx


def test_sha_guard_reports_change_add_delete(tmp_path):
    fx = _private_fixture(tmp_path)
    proj = str(fx / "demo555.eprj3")
    before = rb._hash_all({"demo": proj})
    assert rb._sha_report(before, rb._hash_all({"demo": proj}))["ok"]
    with open(proj, "ab") as f:
        f.write(b" ")
    (fx / "extra.txt").write_text("x")
    victim = next(p for p in sorted(before["demo"]) if p.endswith(".esch2"))
    os.remove(fx / victim)
    rep = rb._sha_report(before, rb._hash_all({"demo": proj}))
    assert not rep["ok"] and len(rep["changes"]) == 3
    assert any("内容变了" in c for c in rep["changes"]) and any("被删" in c for c in rep["changes"]) \
        and any("多出来" in c for c in rep["changes"])


def test_run_is_void_when_fixture_changes_mid_run(tmp_path, monkeypatch):
    """模拟「引擎有 bug，跑题时把原工程改了」：整轮必须判废（退出码 2），哪怕题都检出了。"""
    fx = _private_fixture(tmp_path)
    items, out = _bench(tmp_path, lambda s: s["fixtures"].update(demo555=str(fx / "demo555.eprj3")))
    real = rb.run_item

    def dirty(sess, item, clean_keys, mode="memory"):
        with open(fx / "demo555.eprj3", "ab") as f:
            f.write(b"\n")
        return real(sess, item, clean_keys, mode)
    monkeypatch.setattr(rb, "run_item", dirty)
    assert _run(items, out, "--save-baseline") == 2
    rep = _report(out)
    assert not rep["sha_guard"]["ok"] and "demo555.eprj3 内容变了" in rep["sha_guard"]["changes"][0]
    assert "本轮成绩无效" in open(os.path.join(out, "g1.md"), encoding="utf-8").read()
    assert not os.path.exists(os.path.join(out, "baseline.json"))          # 无效成绩不许存成基线


def test_guarded_write_refuses_fixture_and_outside_paths(tmp_path, monkeypatch):
    fx = _private_fixture(tmp_path)
    monkeypatch.setattr(rb, "_PROTECTED", {os.path.realpath(str(fx))})
    work = tmp_path / "work"
    work.mkdir()
    rb._guarded_write(str(work / "ok.txt"), "x", str(work))
    with pytest.raises(rb.BenchConfigError):
        rb._guarded_write(str(tmp_path / "outside.txt"), "x", str(work))
    with pytest.raises(rb.BenchConfigError):
        rb._guarded_write(str(fx / "demo555.eprj3"), "x", str(tmp_path))       # 允许目录包住了原工程也不行
    with pytest.raises(rb.BenchConfigError):
        rb._guarded_write(str(work / ".." / "fx" / "evil.txt"), "x", str(work))
    assert not (fx / "evil.txt").exists() and not (tmp_path / "outside.txt").exists()


def test_out_dir_inside_fixture_is_refused(tmp_path):
    fx = _private_fixture(tmp_path)
    items, _out = _bench(tmp_path, lambda s: s["fixtures"].update(demo555=str(fx / "demo555.eprj3")))
    before = tree_hashes(str(fx))
    assert rb.main(["--items", items, "--out", str(fx / "out")]) == 2
    assert tree_hashes(str(fx)) == before


def test_dump_into_fixture_is_refused_before_anything_is_created(tmp_path):
    fx = _private_fixture(tmp_path)
    items, _out = _bench(tmp_path, lambda s: s["fixtures"].update(demo555=str(fx / "demo555.eprj3")))
    before = tree_hashes(str(fx))
    assert rb.main(["--items", items, "--dump", "D05", "--to", str(fx / "newdir")]) == 2
    assert not (fx / "newdir").exists() and tree_hashes(str(fx)) == before


def test_item_bank_inside_fixture_cannot_freeze_or_run(tmp_path):
    """题库放在原工程目录里的话，指纹锁就得写进原工程 → 直接拒绝，什么都不写。"""
    fx = _private_fixture(tmp_path)
    spec = json.load(open(os.path.join(BENCH, "items.json"), encoding="utf-8"))
    spec["fixtures"]["demo555"] = str(fx / "demo555.eprj3")
    (fx / "items.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    before = tree_hashes(str(fx))
    assert rb.main(["--items", str(fx / "items.json"), "--freeze"]) == 2
    assert rb.main(["--items", str(fx / "items.json"), "--out", str(tmp_path / "o"), "--allow-unfrozen"]) == 2
    assert tree_hashes(str(fx)) == before and not (fx / "items.lock").exists()


def test_dump_needs_frozen_bank(tmp_path):
    items, _out = _bench(tmp_path, freeze=False)
    assert rb.main(["--items", items, "--dump", "D05", "--to", str(tmp_path / "d")]) == 2
    assert not (tmp_path / "d").exists()
    assert rb.main(["--items", items, "--dump", "D05", "--to", str(tmp_path / "d"), "--allow-unfrozen"]) == 1


def test_dump_with_mismatched_lock(tmp_path, capsys):
    """有锁但题库被改过：不放行 → 2 且不导出；放行 → 导出但退出码 1 并提示不能当正式证据。"""
    def edit(spec):
        _item(spec, "D05")["expect"]["min_severity"] = "WARN"
    items, _out = _bench(tmp_path, edit, freeze=False, keep_lock=True)
    assert rb.main(["--items", items, "--dump", "D05", "--to", str(tmp_path / "d")]) == 2
    assert not (tmp_path / "d").exists()
    capsys.readouterr()
    assert rb.main(["--items", items, "--dump", "D05", "--to", str(tmp_path / "d"), "--allow-unfrozen"]) == 1
    assert "不能当正式题目的证据" in capsys.readouterr().err and (tmp_path / "d" / "D05").is_dir()


# ------------------------------------------------------------------ ★ 题端到端
def test_d05_end_to_end_is_missed_before_patch_and_caught_after():
    """补丁前（Pack A，12 条规则）这条是 xfail(strict)：R01 查不出「下拉电阻远端接到电源」，基线 13/14 就漏在它。
    v0.2 补丁①落地后按原标记的约定去掉 xfail，断言本身一个字没改；补丁前的漏检记录留在 bench/out/baseline.json。"""
    s = Session(DEMO)
    m = s.fork("D05")
    m.netset("R2.2", "VBUS")
    f, _ = run_rules(m.build(), {"R01"})
    assert any(x.severity == "ERROR" and "R2" in x.refs for x in f)


def test_d05_is_silent_without_the_fault():
    """对照：不注入故障时 R01 一条都不报（证明上面的检出来自注入，而不是规则变得见谁都报）。"""
    f, _ = run_rules(Session(DEMO).fork("D05-clean").build(), {"R01"})
    assert f == []
