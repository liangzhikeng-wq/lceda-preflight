"""R03 IC 去耦 / R04 稳压器输入输出电容与方向 / R09 电源短路 / R10 耐压余量。"""
import re

from .. import units
from . import ERROR, WARN, Finding, rule
from .helpers import (caps_to_ground, is_connector, is_ground_net, is_ground_pin_name, is_ic, is_negative_net,
                      is_power_net, is_power_pin_name, net_voltage, other_pin, parse_range, text_blob)

# ---------------------------------------------------------------- R03
@rule("R03", "每个 IC 的电源网络上要有去耦电容", WARN,
      "各芯片数据手册 'Decoupling/Bypass' 章节通用要求：每个电源脚就近放 0.1µF（TP4056/NE555 等另加 ≥1µF 储能）；"
      "TI SLVA462《Decoupling Capacitor Guidelines》。")
def r03_decoupling(ir):
    out = []
    by_net = {}
    for c in ir.components.values():
        if not is_ic(c) or len(c.pins) < 3:
            continue
        for p in c.pins:
            if p.net and is_power_pin_name(p.name) and not is_ground_net(p.net):
                by_net.setdefault(p.net, []).append((c, p))
    for net, users in sorted(by_net.items()):
        caps = [(c, f) for c, f in caps_to_ground(ir, net) if f is not None and 1e-9 <= f <= 100e-6]
        if caps:
            continue
        refs = sorted({c.ref for c, _ in users})
        out.append(Finding("R03", WARN, "电源网络 %s 没有去耦电容" % net,
                           "%s 的电源脚（%s）接在 %s 上，但这个网络上没有一端接地的 1nF–100µF 电容。"
                           % ("、".join(refs), "、".join(sorted({p.name for _, p in users})), net),
                           refs=refs, nets=[net],
                           suggestion="在每个电源脚旁放 100nF 陶瓷电容到 GND，电源入口再并一个 ≥1µF。"))
    return out


# ---------------------------------------------------------------- R04
_REG_KEYS = ("LDO", "AMS1117", "LM1117", "LM317", "LM78", "78L0", "AP2112", "ME6211", "XC6206", "XC6204",
             "RT9013", "SPX3819", "HT73", "662K", "AP7", "TLV7", "TPS7", "MIC5", "LD1117", "稳压", "线性稳压")
_IN_RE = re.compile(r"^(?:VIN|IN|VI|VCCIN|INPUT|\+?VIN)$", re.I)
_OUT_RE = re.compile(r"^(?:VOUT|OUT|VO|OUTPUT|\+?VOUT)$", re.I)
_SW_RE = re.compile(r"^(?:SW|LX|PH|SWITCH)\d*$", re.I)
# 电荷泵（TPS60150 / ICL7660 / MAX1044 …）没有 SW/LX 脚，外形和 LDO 一样是 IN/OUT/GND，但它能升压、能出负压，
# 不归这条规则。认飞跨电容脚：CP+ CP- / C+ C- / C1+ C1- / CAP+ CAP- / FLY+ / CFLY1 / CPP CPN（减号兼容 − U+2212）。
_FLY_PIN_RE = re.compile(r"^(?:C(?:P|AP|F|FLY)?\d*[+\-−]|C?FLY\d*[+\-−PN]?|CP[PN]\d*|C\d+[PN])$", re.I)
_NOT_LINEAR_KEYS = ("CHARGE PUMP", "CHARGE-PUMP", "CHARGEPUMP", "SWITCHED CAP", "SWITCHED-CAP", "电荷泵", "充电泵",
                    "倍压", "TPS601", "TPS602", "TPS603", "TPS604", "ICL7660", "MAX1044", "LTC1044", "TC7660",
                    "LM2662", "LM2663", "LM2776", "BOOST", "STEP-UP", "STEP UP", "升压")


def _is_charge_pump_or_boost(c):
    if any(_FLY_PIN_RE.match(p.name or "") for p in c.pins):
        return True
    blob = text_blob(c)
    return any(k in blob for k in _NOT_LINEAR_KEYS)


def _is_linear_regulator(c):
    if not is_ic(c) or any(_SW_RE.match(p.name) for p in c.pins) or _is_charge_pump_or_boost(c):
        return False
    names = [p.name for p in c.pins]
    keyed = any(k in text_blob(c) for k in _REG_KEYS)
    has_out = any(_OUT_RE.match(n) for n in names)
    has_in = any(_IN_RE.match(n) for n in names)
    has_gnd = any(is_ground_pin_name(n) or n.upper() == "ADJ" for n in names)
    if keyed and has_out:                       # 型号/描述点名是 LDO，且有输出脚
        return True
    return has_in and has_out and has_gnd and len(c.pins) <= 6   # 否则只认典型 3–6 脚 IN/OUT/GND 形状


def _reg_direction(c):
    """LDO 输出网电压高于输入网 → [Finding]。只在两边电压都能从网名读出来时判。
    ERROR 只给型号/描述点名是 LDO 的；只凭 IN/OUT/GND 外形认出来的（可能是没写描述的电荷泵/升压模块）降为 WARN。"""
    out = []
    keyed = any(k in text_blob(c) for k in _REG_KEYS)
    ins = [p for p in c.pins if _IN_RE.match(p.name) and p.net]
    outs = [p for p in c.pins if _OUT_RE.match(p.name) and p.net]
    for pi in ins:
        for po in outs:
            if pi.net == po.net or is_negative_net(pi.net) or is_negative_net(po.net):
                continue                               # 负压（-5V / SYS_-5V）：net_voltage 只有幅值，比不了高低，不判
            vi, vo = net_voltage(pi.net), net_voltage(po.net)
            if not vi or not vo or vo[0] <= vi[0] + 0.05:
                continue
            sev = ERROR if (keyed and vi[1] and vo[1]) else WARN  # 含 VBUS/VBAT 估值、或型号认不出，只给 WARN
            out.append(Finding("R04", sev, "稳压器 %s 输入输出可能接反" % c.ref,
                               "%s 的输入脚 %s 在 %s（%s%gV），输出脚 %s 在 %s（%s%gV）。线性稳压器只能降压，输出不可能高于输入。"
                               % (c.ref, pi.name, pi.net, "" if vi[1] else "约 ", vi[0],
                                  po.name, po.net, "" if vo[1] else "约 ", vo[0]),
                               refs=[c.ref], nets=[pi.net, po.net],
                               suggestion="核对 %s 的 VIN/VOUT 引脚，把两根线对调。" % c.ref))
    return out


@rule("R04", "线性稳压器输入、输出各需一颗对地电容", ERROR,
      "AMS1117/LM1117/AP2112/ME6211 等 LDO 数据手册 'Application' 章节：输出电容缺失或过小会振荡；"
      "输入电容用来抵消电源线电感（典型 ≥1µF–10µF）。")
def r04_regulator_caps(ir):
    out = []
    for c in ir.components.values():
        if not _is_linear_regulator(c):
            continue
        for label, rx, must in (("输出", _OUT_RE, True), ("输入", _IN_RE, False)):
            pins = [p for p in c.pins if rx.match(p.name)]
            if not pins:
                continue
            for p in pins:
                if not p.net:
                    out.append(Finding("R04", ERROR if must else WARN, "%s %s 脚悬空" % (c.ref, p.name),
                                       "稳压器 %s 的%s脚 %s 没有接到任何网络。" % (c.ref, label, p.name),
                                       refs=[c.ref]))
                    continue
                caps = [(cc, f) for cc, f in caps_to_ground(ir, p.net)]
                parsed = [f for _, f in caps if f is not None]
                if not caps:
                    out.append(Finding("R04", ERROR if must else WARN, "稳压器%s侧缺电容" % label,
                                       "%s 的%s脚（网络 %s）上没有对地电容。%s"
                                       % (c.ref, label, p.net, "输出无电容 LDO 可能振荡。" if must else ""),
                                       refs=[c.ref], nets=[p.net],
                                       suggestion="在 %s 网络与 GND 之间加至少 1µF（多数 LDO 手册推荐 10µF 或 22µF）。" % p.net))
                elif parsed and max(parsed) < 0.9e-6:
                    out.append(Finding("R04", WARN, "稳压器%s侧电容偏小" % label,
                                       "%s 的%s网络 %s 最大对地电容只有 %s，低于 1µF 的常见下限。"
                                       % (c.ref, label, p.net, "%.3gµF" % (max(parsed) * 1e6)),
                                       refs=[c.ref] + [cc.ref for cc, _ in caps], nets=[p.net]))
        out.extend(_reg_direction(c))
    return out


# ---------------------------------------------------------------- R09
@rule("R09", "电源与地、不同电压轨之间不能短路", ERROR,
      "电气常识 + 各芯片手册 Absolute Maximum Ratings：电源脚直连地会烧毁电源或限流失效；"
      "同一导线上出现两个不同的网络名意味着原理图把它们连在了一起。")
def r09_rail_short(ir):
    out = []
    # (1) 同一网络被贴上多个不同名字
    for a in ir.alias_conflicts:
        names = a["names"]
        gnd = [n for n in names if is_ground_net(n)]
        pwr = [n for n in names if is_power_net(n)]
        if gnd and pwr:
            out.append(Finding("R09", ERROR, "电源与地被连在一起",
                               "网络名 %s 实际是同一根线：电源轨 %s 和地 %s 短路了。" % ("、".join(names), pwr, gnd),
                               nets=names, refs=sorted({p.split("-")[0] for p in a["pins"]}),
                               suggestion="检查这些网络名之间是否有多余的连线。"))
        elif len(pwr) > 1:
            vs = {net_voltage(n)[0] for n in pwr if net_voltage(n) and net_voltage(n)[1]}
            if len(vs) > 1:
                out.append(Finding("R09", ERROR, "不同电压的电源轨被连在一起",
                                   "网络名 %s 实际是同一根线，但标称电压不同（%s V）。"
                                   % ("、".join(names), "/".join("%g" % v for v in sorted(vs))),
                                   nets=names, refs=sorted({p.split("-")[0] for p in a["pins"]}),
                                   suggestion="确认是否误把两个电源轨连在一起，或网络名写错。"))
            else:
                out.append(Finding("R09", WARN, "同一网络有多个电源名",
                                   "网络名 %s 实际是同一根线。若是有意合并可忽略。" % "、".join(names), nets=names))
        elif len(names) > 1:
            out.append(Finding("R09", WARN, "同一网络有多个名字",
                               "网络名 %s 实际是同一根线，后续 BOM/PCB 只会保留其一。" % "、".join(names), nets=names))
    # (2) 同一网络上既有"电源脚名"又有"地脚名"
    for net in ir.nets.values():
        pw, gd = set(), set()
        for ref, num in net.pins:
            c = ir.comp(ref)
            p = c.pin(num) if c else None
            if p is None:
                continue
            if is_ground_pin_name(p.name):
                gd.add((ref, p.name))
            elif is_power_pin_name(p.name) and not is_connector(c) and re.match(r"^(VCC|VDD|AVDD|DVDD|VBAT|VIN|VBUS|VSYS|3V3|5V)", p.name, re.I):
                pw.add((ref, p.name))
        if pw and gd:
            out.append(Finding("R09", ERROR, "网络 %s 上同时有电源脚和地脚" % net.name,
                               "电源脚 %s 与地脚 %s 在同一网络，等于直接短路。"
                               % (sorted(pw), sorted(gd)), nets=[net.name],
                               refs=sorted({r for r, _ in pw | gd})))
    # (3) 二端无源器件两脚在同一网络（被短路）
    for c in ir.components.values():
        if c.prefix in ("R", "C", "L") and len(c.pins) == 2 and c.pins[0].net and c.pins[0].net == c.pins[1].net:
            out.append(Finding("R09", WARN, "%s 两端接在同一网络" % c.ref,
                               "%s 的两个引脚都在网络 %s 上，被短路了，不起作用。" % (c.ref, c.pins[0].net),
                               refs=[c.ref], nets=[c.pins[0].net]))
    return out


# ---------------------------------------------------------------- R10
_RATING_KEYS = ("Voltage Rating", "Voltage-Supply(Max)")
# BAT（充电芯片的电池端）、V3（CH340 内部 3.3V 稳压输出）不是「供电输入脚」，不拿芯片供电范围去卡它们
_NOT_SUPPLY_INPUT_RE = re.compile(r"^(?:BAT|V3)$", re.I)


@rule("R10", "器件额定电压要有余量", ERROR,
      "电容厂商降额指引（陶瓷 MLCC 工作电压 ≤ 额定的 50–70%，直流偏置下容量还会再降）；"
      "芯片数据手册 Recommended Operating Conditions 的供电范围。")
def r10_voltage_margin(ir):
    out = []
    for c in ir.components.values():
        # (a) 无源/连接器的额定电压 vs 网络电压
        rating = None
        for k in _RATING_KEYS:
            rating = units.volts(c.props.get(k)) if rating is None else rating
        if rating is not None:
            volts = [(net_voltage(p.net), p.net) for p in c.pins if p.net and net_voltage(p.net)]
            if volts:
                (v, explicit), net = max(volts, key=lambda t: t[0][0])
                if rating < v:
                    out.append(Finding("R10", ERROR if explicit else WARN, "%s 额定电压低于所接网络" % c.ref,
                                       "%s 额定 %g V，却接在 %s（%s%g V）上，已经超过额定值。"
                                       % (c.ref, rating, net, "" if explicit else "约 ", v),
                                       refs=[c.ref], nets=[net],
                                       suggestion="换成额定电压 ≥ %g V 的型号（陶瓷电容建议 ≥ 2 倍）。" % (v * 2)))
                elif c.prefix == "C" and rating < 1.5 * v:
                    out.append(Finding("R10", WARN, "%s 耐压余量不足" % c.ref,
                                       "%s 额定 %g V，工作电压 %s%g V，余量不到 50%%（陶瓷电容直流偏置会再降容）。"
                                       % (c.ref, rating, "" if explicit else "约 ", v),
                                       refs=[c.ref], nets=[net],
                                       suggestion="换成额定 ≥ %g V 的型号。" % (v * 2)))
        # (b) IC 的供电范围 vs 明确写了电压的电源网络
        if is_ic(c):
            rng = parse_range(c.props.get("Voltage - Supply") or c.props.get("Voltage-Supply"))
            if rng:
                for p in c.pins:
                    if p.net and is_power_pin_name(p.name) and not _NOT_SUPPLY_INPUT_RE.match(p.name):
                        nv = net_voltage(p.net)
                        if nv and nv[1] and nv[0] > rng[1]:
                            out.append(Finding("R10", ERROR, "%s 供电电压超过上限" % c.ref,
                                               "%s 供电范围 %g–%g V，%s 接到了 %s（%g V）。"
                                               % (c.ref, rng[0], rng[1], p.name, p.net, nv[0]),
                                               refs=[c.ref], nets=[p.net],
                                               suggestion="加稳压/降压，或换耐压更高的芯片。"))
                        elif nv and nv[1] and nv[0] < rng[0]:
                            out.append(Finding("R10", WARN, "%s 供电电压低于下限" % c.ref,
                                               "%s 供电范围 %g–%g V，%s 接到了 %s（%g V），低于最低值。"
                                               % (c.ref, rng[0], rng[1], p.name, p.net, nv[0]),
                                               refs=[c.ref], nets=[p.net]))
    return out
