"""R05 LED 限流 / R06 I²C 上拉 / R07 MCU 复位与启动脚 / R08 悬空与单端网络 / R11 晶振负载电容。"""
import re
from fractions import Fraction

from .. import units
from . import ERROR, WARN, Finding, rule
from .helpers import (caps_to_ground, is_connector, is_floating, is_ground_net, is_ic, is_power_net, net_voltage,
                      other_pin, parse_range, peers, resistors_on_net, text_blob)


# ---------------------------------------------------------------- R05
def _is_led(c):
    if c.prefix not in ("D", "LED"):
        return False
    blob = text_blob(c)
    if any(k in blob for k in ("ESD", "TVS", "ZENER", "SCHOTTKY", "稳压", "肖特基")):
        return False
    return "Illumination Color" in c.props or "LED" in blob or "发光" in blob or c.prefix == "LED"


@rule("R05", "LED 必须串联限流电阻，且电流不超过额定", ERROR,
      "LED 数据手册 Absolute Maximum Ratings（If 通常 20mA）；I=(Vrail−Vf)/R。"
      "没有限流电阻直接接电源，电流只由 LED 内阻决定，会瞬间烧毁。")
def r05_led_resistor(ir):
    out = []
    for c in ir.components.values():
        if not _is_led(c) or len(c.pins) != 2:
            continue
        sides = []
        for p in c.pins:
            is_rail = bool(p.net) and (is_ground_net(p.net) or is_power_net(p.net))
            rs = resistors_on_net(ir, p.net) if (p.net and not is_rail) else []   # 电源/地网上的电阻不算串联
            has_active = any(oc.prefix in ("U", "IC", "Q") for oc, _ in peers(ir, c, p))
            sides.append({"pin": p, "rail": is_rail, "res": rs, "active": has_active})
        if any(s["pin"].net is None for s in sides):
            continue                  # 悬空归 R08
        if all(s["rail"] for s in sides):
            out.append(Finding("R05", ERROR, "%s 没有限流电阻" % c.ref,
                               "%s 两端直接接在 %s 和 %s 上，中间没有电阻，电流不受限制，会烧毁。"
                               % (c.ref, sides[0]["pin"].net, sides[1]["pin"].net), refs=[c.ref],
                               nets=[s["pin"].net for s in sides],
                               suggestion="串一个电阻：R=(电源电压−LED 压降)/目标电流，例如 5V、红灯、5mA → 约 680Ω。"))
            continue
        res_sides = [s for s in sides if s["res"]]
        if not res_sides:
            why = "由芯片/三极管脚直接驱动" if any(s["active"] for s in sides) else "两侧网络上都没有电阻"
            out.append(Finding("R05", WARN, "%s 没有串联限流电阻" % c.ref,
                               "%s %s。除非驱动端本身是恒流 LED 驱动器，否则应串限流电阻。" % (c.ref, why),
                               refs=[c.ref], nets=[s["pin"].net for s in sides]))
            continue
        vf = parse_range(c.props.get("Voltage - Forward(Vf)")) or (2.0, 2.0)
        ifmax = units.parse_value(c.props.get("Forward Current"))[0] or 0.020
        for s in res_sides:
            for r, rp, op in s["res"]:
                rv = units.ohms(r.value)
                nv = net_voltage(op.net) if op.net else None
                if rv and nv and nv[0] > vf[0]:
                    cur = (nv[0] - vf[0]) / rv
                    if cur > ifmax * 1.0:
                        out.append(Finding("R05", WARN, "%s 限流电阻偏小" % c.ref,
                                           "%s 经 %s(%s) 接 %s%g V，按 Vf=%gV 估算电流约 %.1f mA，超过额定 %.0f mA。"
                                           % (c.ref, r.ref, r.value, "" if nv[1] else "约 ", nv[0], vf[0],
                                              cur * 1e3, ifmax * 1e3),
                                           refs=[c.ref, r.ref], nets=[op.net],
                                           suggestion="把 %s 加大到 ≥ %.0fΩ。" % (r.ref, (nv[0] - vf[0]) / ifmax)))
    return out


# ---------------------------------------------------------------- R06
_I2C_PIN_RE = re.compile(r"^(?:I2C\d?[_\-]?)?(SDA|SCL)\d*$", re.I)
_I2C_NET_RE = re.compile(r"^(?:.*[_\-])?(SDA|SCL)\d*$", re.I)


@rule("R06", "I²C 的 SDA/SCL 必须有上拉电阻", ERROR,
      "NXP UM10204《I²C-bus specification》§7.1：开漏总线必须上拉，Rp 典型 1k–10kΩ（Fast-mode 最小约 (Vdd−0.4V)/3mA）。")
def r06_i2c_pullup(ir):
    out, seen = [], set()
    cands = {}
    for n in ir.nets.values():
        if _I2C_NET_RE.match(n.name):
            cands.setdefault(n.name, "net")
    for c in ir.components.values():
        for p in c.pins:
            if p.net and _I2C_PIN_RE.match(p.name) and (is_ic(c) or is_connector(c)):
                cands.setdefault(p.net, "pin")
    for name in sorted(cands):
        net = ir.nets.get(name)
        if not net or len(net.pins) < 2 or name in seen:
            continue
        seen.add(name)
        pins = ir.net_pins(name)
        if any(is_connector(c) for c, _ in pins):
            continue              # 接到外部连接器：上拉可能在对端板上
        ups = []
        for r, rp, op in resistors_on_net(ir, name):
            if op is not None and op.net and is_power_net(op.net):
                ups.append(r)
        if not ups:
            out.append(Finding("R06", ERROR, "I²C 网络 %s 没有上拉电阻" % name,
                               "%s 上没有接到电源轨的电阻，开漏总线无法拉高，I²C 通信不会工作。" % name,
                               refs=sorted({c.ref for c, _ in pins}), nets=[name],
                               suggestion="SDA、SCL 各加一个 4.7kΩ 上拉到 3V3（或模块自带上拉时确认只有一处）。"))
            continue
        for r in ups:
            v = units.ohms(r.value)
            if v is not None and not (1e3 <= v <= 47e3):
                out.append(Finding("R06", WARN, "%s 上拉阻值不常见" % r.ref,
                                   "%s 是 %s 的上拉，阻值 %s，常用范围 1kΩ–47kΩ（典型 4.7k）。" % (r.ref, name, r.value),
                                   refs=[r.ref], nets=[name]))
    return out


# ---------------------------------------------------------------- R07
_MCU_KEYS = ("ESP32", "ESP8266", "ESP-", "STM32", "STM8", "GD32", "CH32", "CH55", "CH57", "CH58", "CH59",
             "ATMEGA", "ATTINY", "ATSAM", "RP2040", "RP2350", "NRF5", "NRF9", "PIC1", "PIC3", "MSP430",
             "N32", "HC32", "AT32", "CW32", "MM32", "APM32", "FM33", "W806", "BL602", "BL616", "AIR32", "单片机", "MCU")
_RST_RE = re.compile(r"^(?:EN|CHIP_PU|CHIP_EN|RST|NRST|RESET|NRESET|XRST|RSTN|RST_N|RESETN)$", re.I)
_BOOT0_RE = re.compile(r"^BOOT0$", re.I)
_IO0_RE = re.compile(r"^(?:IO0|GPIO0|GPIO_0)$", re.I)
_GPIO_RE = re.compile(r"^(?:P[A-K]\d+|GPIO\d+|IO\d+|PB?\d+_\d+)$", re.I)
# v0.2 补丁⑦：「接死」检查。纯 RST/RESET 不在低有效名单里（51 内核高有效复位的标准接法就是 10k 下拉）
_RST_ACTIVE_LOW_RE = re.compile(r"^(?:EN|CHIP_PU|CHIP_EN|NRST|NRESET|XRST|RSTN|RST_N|RESETN)$", re.I)
_IO9_RE = re.compile(r"^(?:IO9|GPIO9|GPIO_9)$", re.I)
_ESP_KEYS = ("ESP32", "ESP8266", "ESP-")
_ESP_NO_IO0_KEYS = ("ESP32-C", "ESP32C", "ESP32-H", "ESP32H", "ESP-C")     # 这些系列 GPIO0 不是启动脚
_ESP_C3_KEYS = ("ESP32-C3", "ESP32C3", "ESP-C3", "ESP8685")
_SWITCH_PREFIXES = ("SW", "S", "K", "KEY", "BTN", "PB")
PULL_MAX_OHMS = 100_000
# 「永久拉低」ERROR 只认强下拉（并联后 ≤10kΩ）或直接接地。理由：很多 MCU 的 NRST 自带内部上拉
# （STM32F103 手册 §5.3.14：R_PU 30–50kΩ，V_IH(NRST) 最低 2V）。外部 ≤10k 时，就算内部上拉取最强的 30k，
# 脚上也只有 VDD×10/(10+30)≈0.83V@3.3V，远低于 2V，确实起不来；外部 100k 时是 2.2–2.54V，已高于 2V，
# 芯片能跑，不能说「永久拉低」。10k–100k 之间取决于具体芯片，只给 WARN。
STRONG_PULLDOWN_MAX_OHMS = 10_000


def _parallel_ohms(resistors):
    """几颗下拉并联后的阻值（精确分数 Fraction，避免浮点误差把正好 10k/100k 的并联值算偏）；有 0Ω 就是 0。"""
    vals = [units.ohms_exact(r.value) for r in resistors]   # 从字符串直接解析成分数，全程不经过 float
    if not vals or any(v is None for v in vals):
        return None
    if any(v <= 0 for v in vals):
        return Fraction(0)
    return 1 / sum(1 / v for v in vals)


def _pull_state(ir, comp, pin):
    """引脚所在网的上下拉情况。passive_only=False 表示网上有「可能驱动它」或「拿不准」的东西，调用方应不报。"""
    s = {"gnd": is_ground_net(pin.net), "pwr": is_power_net(pin.net),
         "downs": [], "ups": [], "switch": False, "passive_only": True}
    for oc, op in peers(ir, comp, pin):
        if oc.prefix == "R" and len(oc.pins) == 2:
            far = other_pin(oc, op)
            if far is None or not far.net:
                continue                                   # 电阻另一头悬空：等于没接
            if far.net == pin.net:
                continue                                   # 电阻两脚同网（被短路）：不起作用，R09 另报
            v = units.ohms_exact(oc.value)
            if is_ground_net(far.net):
                if v is not None and v >= 0:
                    s["downs"].append(oc)                  # 读得出阻值的都算进并联（含 >100k）；强弱由调用方按并联值判
                # 阻值读不出（NC/未装）：最多提供 0 电导，不可能把已有下拉抬高，直接忽略；
                # 全都读不出时 downs 为空，调用方自然不报
            elif is_power_net(far.net):
                s["ups"].append(oc)
            else:
                s["passive_only"] = False                  # 电阻通向别的信号网：可能被驱动
        elif oc.prefix == "C":
            continue
        elif oc.prefix in _SWITCH_PREFIXES:
            s["switch"] = True
        else:
            s["passive_only"] = False                      # 芯片/三极管/连接器/跳线：可能有人驱动
    return s


def _is_mcu(c):
    if not is_ic(c):
        return False
    blob = text_blob(c)
    if any(k in blob for k in _MCU_KEYS):
        return True
    return sum(1 for p in c.pins if _GPIO_RE.match(p.name)) >= 8


@rule("R07", "MCU 的复位/使能/启动配置脚不能悬空", ERROR,
      "STM32 AN4488 / 参考手册 Boot configuration（BOOT0 不可悬空）；ESP32 Hardware Design Guidelines（EN 需 10kΩ 上拉 + 1µF，"
      "GPIO0 为启动配置脚）；各 MCU 数据手册 NRST 章节。")
def r07_mcu_control(ir):
    out = []
    for c in ir.components.values():
        if not _is_mcu(c):
            continue
        blob = text_blob(c)
        esp_io0 = any(k in blob for k in _ESP_KEYS) and not any(k in blob for k in _ESP_NO_IO0_KEYS)
        is_c3 = any(k in blob for k in _ESP_C3_KEYS)
        for p in c.pins:
            kind = ("rst" if _RST_RE.match(p.name) else "boot0" if _BOOT0_RE.match(p.name)
                    else "io0" if _IO0_RE.match(p.name) and esp_io0
                    else "io9" if _IO9_RE.match(p.name) and is_c3 else None)
            if not kind:
                continue
            if is_floating(ir, p):
                if kind == "io9":
                    continue              # C3 的 IO9 悬空不报（芯片内部有弱上拉）
                sev = WARN if kind == "io0" else ERROR
                what = {"rst": "复位/使能", "boot0": "BOOT0 启动选择", "io0": "GPIO0 启动配置"}[kind]
                out.append(Finding("R07", sev, "%s %s 脚悬空" % (c.ref, p.name),
                                   "MCU %s 的%s脚 %s 没有接到任何器件，电平不确定，可能随机复位或进错启动模式。"
                                   % (c.ref, what, p.name), refs=[c.ref],
                                   suggestion={"rst": "EN/RST 加 10kΩ 上拉到电源，并按需并 100nF–1µF 电容到地和复位按键。",
                                               "boot0": "BOOT0 通过 10kΩ 下拉到 GND（正常从 Flash 启动），需要下载时再拉高。",
                                               "io0": "GPIO0 上拉到 3V3 并留下载按键接地。"}[kind]))
                continue
            st = _pull_state(ir, c, p)
            # 先把所有已知下拉并联，再看强弱：并联后 >100kΩ 的不算「拉低」（保持静默）；
            # 不能让一颗额外的大电阻（如 10k || 1M）把确定的强下拉屏蔽掉。
            rdown = None if st["gnd"] else _parallel_ohms(st["downs"])
            stuck_low = st["gnd"] or bool(st["downs"] and not st["ups"] and st["passive_only"]
                                          and rdown is not None and rdown <= PULL_MAX_OHMS)
            if kind == "rst" and _RST_ACTIVE_LOW_RE.match(p.name) and stuck_low:
                if st["gnd"] or (rdown is not None and rdown <= STRONG_PULLDOWN_MAX_OHMS):
                    via = "直接接地" if st["gnd"] else "只经 %s 强下拉到地、没有上拉" % "、".join(r.ref for r in st["downs"])
                    out.append(Finding("R07", ERROR, "%s %s 脚被永久拉低" % (c.ref, p.name),
                                       "MCU %s 的 %s 脚%s，芯片会一直处于复位/未使能状态，永远不启动。" % (c.ref, p.name, via),
                                       refs=[c.ref] + [r.ref for r in st["downs"]], nets=[p.net],
                                       suggestion="%s 应经 10kΩ 上拉到电源；到地的只能是电容或复位按键。" % p.name))
                else:                     # 10k–100k 弱下拉：有内部上拉的芯片照样能启动，只提醒
                    out.append(Finding("R07", WARN, "%s %s 脚只有弱下拉、没有上拉" % (c.ref, p.name),
                                       "MCU %s 的 %s 脚只经 %s 下拉到地、没有外部上拉。能不能启动全看芯片内部上拉强弱"
                                       "（有的芯片没有内部上拉），电平余量很小。"
                                       % (c.ref, p.name, "、".join(r.ref for r in st["downs"])),
                                       refs=[c.ref] + [r.ref for r in st["downs"]], nets=[p.net],
                                       suggestion="%s 加 10kΩ 上拉到电源；不需要的下拉去掉。" % p.name))
                continue
            if kind == "boot0" and (st["pwr"] or (st["ups"] and not st["downs"] and st["passive_only"]
                                                  and not st["switch"])):
                out.append(Finding("R07", WARN, "%s BOOT0 被固定拉高" % c.ref,
                                   "MCU %s 的 BOOT0 固定为高电平，且没有下拉、跳线或按键，每次上电都会进系统 Bootloader 而不运行用户程序。" % c.ref,
                                   refs=[c.ref] + [r.ref for r in st["ups"]], nets=[p.net],
                                   suggestion="BOOT0 默认经 10kΩ 下拉到 GND，需要下载时再用跳线/按键拉高。"))
                continue
            if kind == "io9" and stuck_low:
                out.append(Finding("R07", WARN, "%s %s 上电为低" % (c.ref, p.name),
                                   "ESP32-C3 %s 的 %s 是启动配置脚，上电时为低会进下载模式而不是正常启动。" % (c.ref, p.name),
                                   refs=[c.ref] + [r.ref for r in st["downs"]], nets=[p.net],
                                   suggestion="%s 上拉到 3V3，另接下载按键到 GND。" % p.name))
                continue
            if kind == "rst":
                others = peers(ir, c, p)
                if others and all(o.prefix == "C" for o, _ in others):
                    out.append(Finding("R07", WARN, "%s %s 脚没有上拉" % (c.ref, p.name),
                                       "%s 的 %s 脚只接了电容，没有上拉电阻，上电后可能一直处于复位/未使能。" % (c.ref, p.name),
                                       refs=[c.ref], nets=[p.net],
                                       suggestion="加 10kΩ 上拉到电源。"))
    return out


# ---------------------------------------------------------------- R08
_NC_RE = re.compile(r"^(?:NC\d*|N\.C\.?|DNC|NU|EP|PAD|TAB|EH|SH|SHIELD|SHELL|MP\d*)$", re.I)


@rule("R08", "不能有悬空引脚或只有一个端点的网络", WARN,
      "通用 ERC：引脚未连接多半是漏接导线；只有一个引脚的网络不构成回路。NC/散热焊盘/连接器外壳脚除外。")
def r08_floating(ir):
    out = []
    for c in ir.components.values():
        if is_connector(c) or (len(c.pins) <= 1 and c.prefix in ("TP", "FD", "MK", "H")):
            continue
        for p in c.pins:
            if p.net or _NC_RE.match(p.name or ""):
                continue
            kind = "引脚" if is_ic(c) else "端子"
            out.append(Finding("R08", WARN, "%s 的 %s %s 悬空" % (c.ref, kind, p.number),
                               "%s 的%s %s（%s）没有连到任何导线。若是故意不接，请标上 NC 或放弃该器件。"
                               % (c.ref, kind, p.number, p.name or "无名"), refs=[c.ref]))
    for n in ir.nets.values():
        if len(n.pins) == 1:
            c = ir.comp(n.pins[0][0])
            if c is not None and is_connector(c):
                continue
            out.append(Finding("R08", WARN, "网络 %s 只有一个端点" % n.name,
                               "网络 %s 上只接了 %s-%s 一个引脚，另一端没人接。" % (n.name, n.pins[0][0], n.pins[0][1]),
                               refs=[n.pins[0][0]], nets=[n.name]))
    return out


# ---------------------------------------------------------------- R11
_XTAL_BLOB = ("CRYSTAL", "晶振", "晶体", "谐振器", "RESONATOR")
_ACTIVE_BLOB = ("OSCILLATOR", "有源", "TCXO", "VCXO", "MEMS")
_CL_DESC_RE = re.compile(r"负载电容[:：]\s*([0-9.]+\s*[pnuµμ]?F)", re.I)


def _is_crystal(c):
    if c.prefix not in ("Y", "X", "XTAL"):
        return False
    blob = text_blob(c)
    if any(k in blob for k in _ACTIVE_BLOB):
        return False
    return c.prefix in ("Y", "XTAL") or any(k in blob for k in _XTAL_BLOB)


def _load_cap(c):
    v = units.farads(c.props.get("Load Capacitance"))
    if v is not None:
        return v
    m = _CL_DESC_RE.search(str(c.props.get("Description") or ""))
    return units.farads(m.group(1)) if m else None


@rule("R11", "无源晶振两端要有负载电容", ERROR,
      "晶振数据手册 CL（负载电容）；每颗外接电容 C1=C2=2×(CL−Cstray)，Cstray 取 ~3pF（ST AN2867 §3.2）。"
      "无负载电容晶振可能不起振或频偏。")
def r11_crystal_load(ir):
    out = []
    for c in ir.components.values():
        if not _is_crystal(c):
            continue
        sig = [p for p in c.pins if p.net and not is_ground_net(p.net)]
        if len(sig) < 2:
            continue                  # 悬空/未接线归 R08
        sig = sig[:2]
        cl = _load_cap(c)
        caps = []
        for p in sig:
            cs = [(cc, f) for cc, f in caps_to_ground(ir, p.net)]
            caps.append(cs)
        missing = [p for p, cs in zip(sig, caps) if not cs]
        if len(missing) == 2:
            out.append(Finding("R11", ERROR, "%s 两端都没有负载电容" % c.ref,
                               "晶振 %s 的两个脚（%s、%s）都没有对地电容，可能不起振。" % (c.ref, sig[0].net, sig[1].net),
                               refs=[c.ref], nets=[sig[0].net, sig[1].net],
                               suggestion=("按 CL=%s 估算，两端各放约 %s 的电容到 GND。"
                                           % ("%.3g pF" % (cl * 1e12), "%.3g pF" % (2 * (cl - 3e-12) * 1e12))
                                           if cl else "查晶振手册 CL，两端各放 2×(CL−3pF) 的电容到 GND（常见 12–22pF）。")))
            continue
        if missing:
            out.append(Finding("R11", WARN, "%s 一端缺负载电容" % c.ref,
                               "晶振 %s 的 %s 一侧没有对地电容，两端不对称。" % (c.ref, missing[0].net),
                               refs=[c.ref], nets=[missing[0].net]))
            continue
        vals = [max((f for _, f in cs if f is not None), default=None) for cs in caps]
        if None not in vals and not units.close(vals[0], vals[1], 0.2):
            out.append(Finding("R11", WARN, "%s 两端负载电容不一致" % c.ref,
                               "晶振 %s 两端电容分别为 %.3g pF 和 %.3g pF，应基本相等。"
                               % (c.ref, vals[0] * 1e12, vals[1] * 1e12),
                               refs=[c.ref] + [cs[0][0].ref for cs in caps]))
        if cl and None not in vals:
            expect = 2 * (cl - 3e-12)
            for v, cs in zip(vals, caps):
                if expect > 0 and not (0.5 * expect <= v <= 1.6 * expect):
                    out.append(Finding("R11", WARN, "%s 负载电容与 CL 不匹配" % c.ref,
                                       "晶振 CL=%.3g pF，按公式每端约 %.3g pF，实际 %s 为 %.3g pF。"
                                       % (cl * 1e12, expect * 1e12, cs[0][0].ref, v * 1e12),
                                       refs=[c.ref, cs[0][0].ref]))
                    break
    return out
