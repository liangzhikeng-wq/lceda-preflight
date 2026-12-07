"""确定性语义计算规则（source='calc'，零 LLM 依赖，覆盖 TC-03/TC-04 等可精确验算项）。

原则：只在物理公式确凿无疑时触发；5 套干净参考工程必须保持 0 ERROR。
"""
import re

from .. import units
from ..rules import ERROR, WARN, Finding
from ..rules.helpers import is_ground_net, is_ic, net_voltage, other_pin, peers, text_blob
from . import calc

# 常见高压差线性稳压器（典型 dropout >= 0.9V）与低压差 LDO 典型压差查找表
_HIGH_DROPOUT_LDOS = (
    ("AMS1117", 1.1),
    ("LM1117", 1.1),
    ("LD1117", 1.1),
    ("AZ1117", 1.1),
    ("NCP1117", 1.0),
    ("LM78", 2.0),
    ("78L0", 1.7),
    ("LM317", 1.5),
)
_LOW_DROPOUT_LDOS = (
    ("AP2112", 0.25),
    ("ME6211", 0.12),
    ("XC6206", 0.25),
    ("RT9013", 0.25),
    ("SPX3819", 0.34),
    ("HT7333", 0.09),
)
_IN_PIN_RE = re.compile(r"^(?:VIN|IN|VI|VCCIN|INPUT)$", re.I)
_OUT_PIN_RE = re.compile(r"^(?:VOUT|OUT|VO|OUTPUT)$", re.I)
_DROPOUT_PROP_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(m?V)", re.I)
_CHG_MAX_RE = re.compile(r"(?:充电电流|ichg|charge\s*current)[^\d<=≤≥>]{0,12}(?:<=|≤|不超过|小于等于|最多|上限)\s*(\d+(?:\.\d+)?)\s*(m?A)", re.I)
_CHG_MIN_RE = re.compile(r"(?:充电电流|ichg|charge\s*current|快充)[^\d<=≤≥>]{0,12}(?:>=|≥|不少于|大于等于|至少|不低于)\s*(\d+(?:\.\d+)?)\s*(m?A)", re.I)


def _dropout_volts(comp):
    """提取 LDO 压差 (V)：先读属性 Voltage Dropout，再按型号表查；未知返回 None。"""
    raw = comp.props.get("Voltage Dropout") or comp.props.get("Dropout Voltage")
    if raw:
        m = _DROPOUT_PROP_RE.search(str(raw))
        if m:
            v = float(m.group(1))
            return v / 1000.0 if m.group(2).lower() == "mv" else v
    blob = text_blob(comp)
    for key, vdo in _HIGH_DROPOUT_LDOS:
        if key in blob:
            return vdo
    for key, vdo in _LOW_DROPOUT_LDOS:
        if key in blob:
            return vdo
    return None


def _ldo_vout(comp, out_net):
    raw = comp.props.get("Output Voltage")
    if raw:
        v = units.volts(raw)
        if v is not None:
            return v
    nv = net_voltage(out_net) if out_net else None
    if nv:
        return nv[0]
    m = re.search(r"[-_](3\.3|3V3|5\.0|5V|1\.8|1V8|2\.5|2V5)(?:\b|_)", text_blob(comp))
    if m:
        return float(m.group(1).replace("V", "."))
    return None


def _parse_current_mA(val_str, unit_str):
    v = float(val_str)
    return v if unit_str.lower() == "ma" else v * 1000.0


def run_calc_rules(ir, req=None):
    """运行确定性语义计算规则，返回 Finding 列表（evidence 带 source='calc'）。"""
    out = []
    out.extend(_check_ldo_dropout(ir))
    if req:
        out.extend(_check_tp4056_charge_current(ir, req))
    return out


def _check_ldo_dropout(ir):
    """TC-04：单节锂电池（VBAT 3.0–4.2V）直接给高压差 LDO 供电导致压差不足。"""
    out = []
    for c in ir.components.values():
        if not is_ic(c):
            continue
        vdo = _dropout_volts(c)
        if vdo is None:
            continue
        ins = [p for p in c.pins if _IN_PIN_RE.match(p.name or "") and p.net]
        outs = [p for p in c.pins if _OUT_PIN_RE.match(p.name or "") and p.net]
        if not ins or not outs:
            continue
        in_net = ins[0].net
        out_net = outs[0].net
        if not in_net.upper().startswith("VBAT"):
            continue
        vout = _ldo_vout(c, out_net)
        if vout is None:
            continue
        # 单节锂电池标称工作区间 3.0V~4.2V，满电 4.2V 尚能工作但放电中段（3.7V）甚至 3.0V 会严重掉压
        # 低压差 LDO（如 ME6211 0.12V / AP2112 0.25V）在 3.7V 标称电压下有余量，只在 dropout >= 0.6V 或标称 3.7V 都不足时判 ERROR
        headroom_min = calc.ldo_headroom_V(3.0, vout, vdo)
        headroom_nom = calc.ldo_headroom_V(3.7, vout, vdo)
        if headroom_nom < 0.0 and vdo >= 0.5:
            out.append(Finding(
                "SEM-LDO-DROPOUT", ERROR,
                "%s 由锂电池 %s 供电压差不足" % (c.ref, in_net),
                "LDO %s（压差约 %.2fV，输出 %.2fV）直接由单节锂电池 %s（3.0–4.2V，标称 3.7V）供电，"
                "需输入 ≥%.2fV；在电池 3.0–4.2V 区间内压差不够（标称余量 %.2fV、低端余量 %.2fV），电量稍降即掉电。"
                % (c.ref, vdo, vout, in_net, vout + vdo, headroom_nom, headroom_min),
                refs=[c.ref], nets=[in_net, out_net],
                suggestion="更换低压差 LDO（如 ME6211 / AP2112K，压差 ≤250mV）或改用升降压（Buck-Boost）芯片。",
                evidence={
                    "source": "calc",
                    "fn": "ldo_headroom_V",
                    "args": {"vin_min": 3.0, "vout": vout, "dropout": vdo},
                    "result": round(headroom_min, 3),
                    "headroom_nom_3v7": round(headroom_nom, 3),
                },
            ))
    return out


def _check_tp4056_charge_current(ir, req):
    """TC-03：TP4056 充电电流与用户自然语言需求冲突（I_chg = 1200V / R_prog）。"""
    out = []
    req_text = str(req)
    max_m = _CHG_MAX_RE.search(req_text)
    min_m = _CHG_MIN_RE.search(req_text)
    if not max_m and not min_m:
        return out
    max_ma = _parse_current_mA(max_m.group(1), max_m.group(2)) if max_m else None
    min_ma = _parse_current_mA(min_m.group(1), min_m.group(2)) if min_m else None

    for c in ir.components.values():
        if not is_ic(c) or "TP4056" not in text_blob(c):
            continue
        prog_pins = [p for p in c.pins if (p.name or "").strip().upper() == "PROG" and p.net]
        if not prog_pins:
            continue
        prog_pin = prog_pins[0]
        for oc, op in peers(ir, c, prog_pin):
            if oc.prefix != "R" or len(oc.pins) != 2:
                continue
            far = other_pin(oc, op)
            if far is None or not far.net or not is_ground_net(far.net):
                continue
            r_ohm = units.ohms(oc.value)
            if not r_ohm or r_ohm <= 0:
                continue
            ichg = calc.tp4056_ichg_mA(r_ohm)
            if max_ma is not None and ichg > max_ma * 1.05:
                target_r = calc.ceil_series(1_200_000.0 / max_ma, calc.E24)
                target_str = calc.format_ohms(target_r)
                out.append(Finding(
                    "SEM-CHG-CURRENT", ERROR,
                    "%s 充电电流约 %.0fmA 超过需求上限 %.0fmA" % (c.ref, ichg, max_ma),
                    "%s 的 PROG 电阻 %s 当前为 %s，按 TP4056 手册公式 I=1200/R 计算充电电流约 %.0fmA，"
                    "超过需求规定的上限 %.0fmA。" % (c.ref, oc.ref, oc.value, ichg, max_ma),
                    refs=[c.ref, oc.ref], nets=[prog_pin.net],
                    suggestion="把 %s 从 %s 改为 %s（对应约 %.0fmA）。" % (oc.ref, oc.value, target_str, calc.tp4056_ichg_mA(target_r)),
                    evidence={
                        "source": "calc",
                        "fn": "tp4056_ichg_mA",
                        "args": {"rprog_ohm": r_ohm},
                        "result": round(ichg, 1),
                        "req_max_mA": max_ma,
                        "fix": {"ref": oc.ref, "field": "value", "old": oc.value, "new": target_str},
                    },
                ))
            elif min_ma is not None and min_ma > 1000.0:
                out.append(Finding(
                    "SEM-CHG-CURRENT", ERROR,
                    "%s 无法满足 ≥%.0fmA 充电电流需求（TP4056 上限 1000mA）" % (c.ref, min_ma),
                    "TP4056 芯片物理最大充电电流为 1000mA（R_PROG=1.2kΩ），无法通过减小 %s 满足 ≥%.0fmA 的快充需求。"
                    % (oc.ref, min_ma),
                    refs=[c.ref, oc.ref], nets=[prog_pin.net],
                    suggestion="更换支持 ≥%.0fmA 充电电流的开关充电芯片（如 IP2312 / BQ25601 / ETA9740），不能仅调小 %s。" % (min_ma, oc.ref),
                    evidence={
                        "source": "calc",
                        "fn": "tp4056_ichg_mA",
                        "args": {"rprog_ohm": r_ohm},
                        "result": round(ichg, 1),
                        "req_min_mA": min_ma,
                        "chip_max_mA": 1000.0,
                    },
                ))
            elif min_ma is not None and ichg < min_ma * 0.95:
                target_r = max(1200.0, calc.floor_series(1_200_000.0 / min_ma, calc.E24))
                target_str = calc.format_ohms(target_r)
                out.append(Finding(
                    "SEM-CHG-CURRENT", ERROR,
                    "%s 充电电流约 %.0fmA 低于需求下限 %.0fmA" % (c.ref, ichg, min_ma),
                    "%s 的 PROG 电阻 %s 当前为 %s，按 TP4056 手册公式计算充电电流仅约 %.0fmA，"
                    "达不到需求规定的 ≥%.0fmA。" % (c.ref, oc.ref, oc.value, ichg, min_ma),
                    refs=[c.ref, oc.ref], nets=[prog_pin.net],
                    suggestion="把 %s 从 %s 调小到 %s（对应约 %.0fmA，且不超过 TP4056 上限 1000mA）。"
                               % (oc.ref, oc.value, target_str, calc.tp4056_ichg_mA(target_r)),
                    evidence={
                        "source": "calc",
                        "fn": "tp4056_ichg_mA",
                        "args": {"rprog_ohm": r_ohm},
                        "result": round(ichg, 1),
                        "req_min_mA": min_ma,
                        "fix": {"ref": oc.ref, "field": "value", "old": oc.value, "new": target_str},
                    },
                ))
    return out
