"""从 CircuitIR 与检查结果生成确定性 FixPlan（覆盖 5 类可修复缺陷 F1–F5）。

  - F1 (add_part_and_wire, TC-02): R01 USB-C CC1/CC2 缺 5.1kΩ 下拉 → 自动放置 C23186 5.1kΩ 电阻并连短线与网络标签
  - F2 (set_value): R01 USB-C CC 下拉阻值错误 → 改为 5.1kΩ
  - F3 (set_value): R05 LED 串联限流电阻偏小 → 按目标 ~8mA 向上取 E24 标准阻值
  - F4 (set_value, TC-03): SEM-CHG-CURRENT TP4056 充电电流不符需求 → 改 PROG 电阻到目标 E24 阻值（如 2.4kΩ）
  - F5 (set_value): R11 晶振负载电容与标称 CL 失配或两端不对称 → 改为 2*(CL-3pF) 最近 E12 容值
"""
import re

from .. import units
from ..rules.helpers import caps_to_ground, is_ground_net, net_voltage, parse_range
from ..rules.signals import _load_cap
from ..semantic import calc

LCSC_RES_5K1 = "C23186"   # 已在 5 套真参考工程实测验证的 0603 5.1kΩ ±1% 贴片电阻


def _next_designator(ir, prefix, used):
    """分配下一个未占用的位号，如 R9、R10。"""
    nums = set()
    rx = re.compile(r"^" + re.escape(prefix) + r"(\d+)$")
    for ref in list(ir.components.keys()) + list(used):
        m = rx.match(ref)
        if m:
            nums.add(int(m.group(1)))
    n = 1
    while n in nums:
        n += 1
    ref = "%s%d" % (prefix, n)
    used.add(ref)
    return ref


def _choose_ground_net(ir):
    for name in ("GND", "DGND", "AGND", "VSS"):
        if name in ir.nets:
            return name
    for name in sorted(ir.nets):
        if is_ground_net(name):
            return name
    return "GND"


def build_fix_plan(ir, findings):
    """返回符合 schemas/fixplan.schema.json 的 FixPlan dict。"""
    actions = []
    touched_value_refs = set()
    used_new_refs = set()
    added_cc_nets = set()
    gnd_net = _choose_ground_net(ir)

    for f in findings:
        rule = f.rule

        # ---- F1 & F2: R01 USB-C CC1/CC2 缺 5.1kΩ 下拉 或 阻值错误 ----
        if rule == "R01":
            if "不是 5.1kΩ" in f.title and f.refs:
                rref = next((r for r in f.refs if ir.comp(r) and ir.comp(r).prefix == "R"), None)
                if rref and rref not in touched_value_refs:
                    rcomp = ir.comp(rref)
                    touched_value_refs.add(rref)
                    actions.append({
                        "fix_class": "F2",
                        "rule": "R01",
                        "op": "set_value",
                        "ref": rref,
                        "old_value": rcomp.value,
                        "new_value": "5.1kΩ",
                        "target_refs": [rref],
                        "target_nets": list(f.nets),
                        "reason": "将 USB-C CC 下拉电阻 %s 从 %s 修正为标准 5.1kΩ" % (rref, rcomp.value),
                    })
            elif ("缺 5.1kΩ 下拉" in f.title or "脚悬空" in f.title) and f.refs:
                jref = f.refs[0]
                jcomp = ir.comp(jref)
                if jcomp is None:
                    continue
                m_cc = re.search(r"\b(CC\d?)\b", f.title, re.I)
                cc_pin_name = m_cc.group(1).upper() if m_cc else None
                cc_net = f.nets[0] if f.nets else None
                attach_pin = None
                if not cc_net and cc_pin_name:
                    # 引脚完全悬空：需先给 J1 的 CC 引脚挂上短线与网络标签
                    cc_net = cc_pin_name
                    attach_pin = {"ref": jref, "pin_name": cc_pin_name, "net": cc_net}
                if not cc_net or cc_net in added_cc_nets:
                    continue
                added_cc_nets.add(cc_net)
                new_ref = _next_designator(ir, "R", used_new_refs)
                actions.append({
                    "fix_class": "F1",
                    "rule": "R01",
                    "op": "add_part_and_wire",
                    "designator": new_ref,
                    "lcsc": LCSC_RES_5K1,
                    "pin_nets": {"1": cc_net, "2": gnd_net},
                    "attach_pin": attach_pin,
                    "target_refs": [jref],
                    "target_nets": [cc_net],
                    "reason": "在 %s 的 %s 网络与 %s 之间补加 5.1kΩ 下拉电阻 %s（%s）"
                              % (jref, cc_net, gnd_net, new_ref, LCSC_RES_5K1),
                })

        # ---- F3: R05 LED 串联限流电阻偏小 ----
        elif rule == "R05" and "限流电阻偏小" in f.title and len(f.refs) >= 2:
            led = next((ir.comp(r) for r in f.refs if ir.comp(r) and ir.comp(r).prefix in ("D", "LED")), None)
            res = next((ir.comp(r) for r in f.refs if ir.comp(r) and ir.comp(r).prefix == "R"), None)
            if led and res and res.ref not in touched_value_refs:
                nv = net_voltage(f.nets[0]) if f.nets else None
                vsrc = nv[0] if nv else 5.0
                vf = (parse_range(led.props.get("Voltage - Forward(Vf)")) or (2.0, 2.0))[0]
                ifmax = units.parse_value(led.props.get("Forward Current"))[0] or 0.020
                i_target = min(0.008, ifmax * 0.5)
                dv = max(0.5, vsrc - vf)
                r_target = calc.ceil_series(dv / i_target, calc.E24)
                new_str = calc.format_ohms(r_target)
                touched_value_refs.add(res.ref)
                actions.append({
                    "fix_class": "F3",
                    "rule": "R05",
                    "op": "set_value",
                    "ref": res.ref,
                    "old_value": res.value,
                    "new_value": new_str,
                    "target_refs": [led.ref, res.ref],
                    "target_nets": list(f.nets),
                    "reason": "将 LED %s 串联限流电阻 %s 从 %s 调大为 %s（约 %.1fmA）"
                              % (led.ref, res.ref, res.value, new_str, calc.led_current_mA(vsrc, vf, r_target)),
                })

        # ---- F4: SEM-CHG-CURRENT (TC-03) TP4056 充电电流调整（仅接受确定性 calc 来源且阻值在 TP4056 安全区间 [1.2kΩ, 100kΩ]）----
        elif rule == "SEM-CHG-CURRENT":
            ev = f.evidence or {}
            if ev.get("source") != "calc":
                continue
            fix_hint = ev.get("fix")
            if isinstance(fix_hint, dict) and fix_hint.get("ref") and fix_hint.get("new"):
                rref = fix_hint["ref"]
                rcomp = ir.comp(rref)
                new_ohm = units.ohms(str(fix_hint["new"]))
                if (rcomp and rcomp.prefix == "R" and new_ohm is not None
                        and 1200.0 <= new_ohm <= 100_000.0 and rref not in touched_value_refs):
                    touched_value_refs.add(rref)
                    actions.append({
                        "fix_class": "F4",
                        "rule": "SEM-CHG-CURRENT",
                        "op": "set_value",
                        "ref": rref,
                        "old_value": rcomp.value,
                        "new_value": str(fix_hint["new"]),
                        "target_refs": list(f.refs),
                        "target_nets": list(f.nets),
                        "reason": "按 TP4056 充电电流需求将 PROG 电阻 %s 从 %s 改为 %s"
                                  % (rref, rcomp.value, fix_hint["new"]),
                    })

        # ---- F5: R11 晶振负载电容与 CL 不匹配或两端不一致（每侧多颗并联电容时保守跳过，避免并联等效翻倍）----
        elif rule == "R11" and ("不匹配" in f.title or "不一致" in f.title) and f.refs:
            xtal = next((ir.comp(r) for r in f.refs if ir.comp(r) and ir.comp(r).prefix in ("Y", "X", "XTAL")), None)
            if xtal is None:
                continue
            cl_f = _load_cap(xtal)
            if cl_f is None:
                continue
            cl_pf = cl_f * 1e12
            target_pf = calc.nearest_series(max(4.7, 2.0 * (cl_pf - 3.0)), calc.E12)
            target_str = calc.format_farads_pF(target_pf)
            sig_pins = [p for p in xtal.pins if p.net and not is_ground_net(p.net)][:2]
            side_caps = [caps_to_ground(ir, sp.net) for sp in sig_pins]
            if not side_caps or any(len(cs) != 1 for cs in side_caps):
                continue
            for sp, cs in zip(sig_pins, side_caps):
                cap_comp, _val = cs[0]
                if cap_comp.ref in touched_value_refs:
                    continue
                touched_value_refs.add(cap_comp.ref)
                actions.append({
                    "fix_class": "F5",
                    "rule": "R11",
                    "op": "set_value",
                    "ref": cap_comp.ref,
                    "old_value": cap_comp.value,
                    "new_value": target_str,
                    "target_refs": [xtal.ref, cap_comp.ref],
                    "target_nets": [sp.net],
                    "reason": "按晶振 %s 标称 CL=%gpF（公式 2*(CL-3pF)）将负载电容 %s 从 %s 改为 %s"
                              % (xtal.ref, cl_pf, cap_comp.ref, cap_comp.value, target_str),
                })

    return {"version": "1.0", "actions": actions}
