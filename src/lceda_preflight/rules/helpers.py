"""规则共用的小工具：网络/引脚/器件分类。

原则：只用**名字与数值**做判断（工程里引脚类型多是 Undefined，不可靠）；拿不准就返回 None/False，
让规则层降级成"不报"，而不是瞎猜（demo555 干净工程 ERROR 误报必须为 0）。
"""
import re

from .. import units

_GND_RE = re.compile(r"^(?:[ADPSC]?GND\w*|GROUND|VSS\w*|0V)$", re.I)
# 电源轨的前后缀只认白名单（v0.2 补丁⑧）：用 \w+ 会把 5V_EN / EN_5V 这类使能信号当成电源
_RAIL_TAG = (r"(?:A|D|MCU|SYS|USB|IO|RF|AUX|STB|STBY|SB|LDO|DCDC|MAIN|BAT|EXT|ISO|PWR|PERI|SENSOR"
             r"|IN|OUT|SW|RAW|RTC|CORE|ANA|DIG|PLL|AON|\d+)")
_VOLT_TOKEN = r"(?:\d+V\d*|\d+\.\d+V)"                       # 3V3 / 5V / 3.3V
_PWR_RE = re.compile(
    r"^[+\-]?(?:"
    + _VOLT_TOKEN + r"(?:_" + _RAIL_TAG + r")?"               # 3V3 / 3V3_A / 3.3V_MCU / 12V_IN
    + r"|" + _RAIL_TAG + r"_[+\-]?" + _VOLT_TOKEN              # USB_5V / SYS_3V3 / SYS_-5V
    + r"|VCC\w*|VDD\w*|AVDD\w*|DVDD\w*|VBUS\w*|VBAT\w*|VIN\w*|VOUT\w*|VSYS\w*|VREF\w*"
    + r"|VPULL\w*|VIO\w*"
    + r"|V\+|VS|VP|HV\w*"
    + r")$", re.I)
# 信号词（v0.2 复核必改④）：名字按 _ - . / 空格 切段，任何一段是下面的词，这个网就是「跟电源有关的信号」
# （使能、电源好、故障、采样、反馈、检测……），不是电源轨本身。is_power_net 与 net_voltage 共用这一份，
# 所以 VCC_12V_EN 既不算电源网，也读不出 12V；3V3_EN / EN_3V3 同理。
_SIGNAL_WORDS = frozenset((
    "EN", "ENA", "ENABLE", "PG", "PGOOD", "PWRGD", "GOOD", "OK", "FLT", "FAULT", "SNS", "SENSE", "ISNS", "VSNS",
    "ISENSE", "VSENSE", "FB", "DET", "DETECT", "MON", "CTRL", "CTL", "RST", "NRST", "RESET", "SEL", "PWM",
    "INT", "IRQ", "ALERT", "STAT", "STATUS"))
_SEG_SPLIT_RE = re.compile(r"[_\-./\s]+")
# 负压：名字以 - 开头，或某一段以 - 开头后面跟数字（SYS_-5V）
_NEG_RE = re.compile(r"(?:^|[_/\s])-\s*\d")
# 电源脚名（v0.2 补丁③ + 真机收口）：补 BAT（TP4056）、V3（CH340）、VDD3P3*/VDD_*（ESP32/STM32）、VDDA1、VBAT1、VSYS
_PWR_PIN_RE = re.compile(
    r"^(?:VCC\d*|VDD\d*|VDDA\d*|VDDIO\d*|VDDD|AVDD\d*|DVDD\d*|VCCA|VCCIO\d*|VIN|VBAT\d*|VBUS|VSYS\d*|VS|V\+|VDDQ|VCORE|3V3|5V"
    r"|BAT|V3|VDD3P3\w*|VDD\d+P\d+|VDD_\w+)$", re.I)
_GND_PIN_RE = re.compile(r"^(?:[ADPS]?GND\d*|VSS\w*)$", re.I)
_VPIN_RE = re.compile(r"^[+\-]?(\d+)V(\d+)$", re.I)           # 3V3 / 1V8 / 5V0
_VNUM_RE = re.compile(r"^[+\-]?(\d+(?:\.\d+)?)V$", re.I)       # 5V / +12V / 3.3V
_VSUF_RE = re.compile(r"^([+\-]?" + _VOLT_TOKEN + r")_" + _RAIL_TAG + r"$", re.I)           # 12V_IN / 3V3_A
_VPRE_RE = re.compile(r"^" + _RAIL_TAG + r"_([+\-]?" + _VOLT_TOKEN + r")$", re.I)          # USB_5V
_VEMB_RE = re.compile(r"^(?:VCC|VDD|AVDD|DVDD|VIN|VOUT|VSYS)[_\-]?(\d+)(?:V|P)(\d+)?(?:_\w+)?$", re.I)  # VDD3P3 / VCC_3V3 / VCC5V

CONNECTOR_PREFIXES = ("J", "P", "CN", "CON", "USB", "H", "JP", "XS", "XP")


def is_ground_net(name):
    return bool(name) and bool(_GND_RE.match(name.strip()))


def is_signal_like_net(name):
    """名字里带信号词（EN / PG / FB / SENSE …）的网：是控制或检测信号，不是电源轨。"""
    return bool(name) and any(seg in _SIGNAL_WORDS for seg in _SEG_SPLIT_RE.split(name.strip().upper()))


def is_power_net(name):
    if not name or is_ground_net(name) or is_signal_like_net(name):
        return False
    return bool(_PWR_RE.match(name.strip()))


def is_negative_net(name):
    """负压网络（-5V / -12V / SYS_-5V）。net_voltage 只给幅值不带符号，要比高低的规则先用这个排除。"""
    return bool(name) and bool(_NEG_RE.search(name.strip()))


def is_ground_pin_name(name):
    return bool(name) and bool(_GND_PIN_RE.match(name.strip()))


def is_power_pin_name(name):
    return bool(name) and bool(_PWR_PIN_RE.match(name.strip()))


def net_voltage(name):
    """网络名 → (电压, 是否明确)。明确 = 名字里写了数字（3V3 / 5V / +12V / USB_5V / VCC_3V3 / VDD3P3）；
    VBUS≈5V、VBAT≈4.2V 只是经验估计（explicit=False），规则层对它们只给 WARN。无法判断返回 None。

    只对 is_power_net 认可的名字给电压：带信号词的（VCC_12V_EN / 3V3_EN）和白名单外的（5V_TX）一律 None，
    下游规则拿不到电压就不会绕过白名单去报。负压只返回幅值（-12V → 12.0），符号用 is_negative_net 判。"""
    if not is_power_net(name):
        return None
    n = name.strip()
    v = _token_voltage(n)
    if v:
        return v
    m = _VPRE_RE.match(n)                       # USB_5V → 按 "5V" 解析
    if m:
        return _token_voltage(m.group(1))
    m = _VSUF_RE.match(n)                       # 12V_IN / 3V3_A → 按 "12V" / "3V3" 解析
    if m:
        return _token_voltage(m.group(1))
    m = _VEMB_RE.match(n)                       # VDD3P3 → 3.3；VCC_5V → 5.0
    if m:
        return float("%s.%s" % (m.group(1), m.group(2) or "0")), True
    up = n.upper()
    if up.startswith("VBUS"):
        return 5.0, False
    if up.startswith("VBAT"):
        return 4.2, False
    return None


def _token_voltage(tok):
    """单个电压记号 '3V3' / '+12V' / '3.3V' → (电压, True)；不是就 None。"""
    m = _VPIN_RE.match(tok)
    if m:
        return float("%s.%s" % (m.group(1), m.group(2))), True
    m = _VNUM_RE.match(tok)
    if m:
        return float(m.group(1)), True
    return None


def text_blob(comp):
    """器件的型号/描述/名称拼成大写文本，供关键字识别。"""
    parts = [comp.title, comp.props.get("Description"), comp.props.get("Manufacturer Part"),
             comp.props.get("LCSC Part Name"), comp.props.get("Name")]
    return " ".join(str(p) for p in parts if p).upper()


def is_connector(comp):
    return comp.prefix in CONNECTOR_PREFIXES


def is_ic(comp):
    return comp.prefix in ("U", "IC")


def is_two_pin(comp):
    return len(comp.pins) == 2


def other_pin(comp, pin):
    if len(comp.pins) != 2:
        return None
    for p in comp.pins:
        if p is not pin:
            return p
    return None


def peers(ir, comp, pin):
    """与 pin 同网络的其它 (Component, Pin)。悬空返回 []。"""
    if not pin.net:
        return []
    return [(c, p) for c, p in ir.net_pins(pin.net) if not (c is comp and p is pin)]


def is_floating(ir, pin):
    """悬空 = 没碰到导线，或所在网络只有它自己。"""
    if not pin.net:
        return True
    n = ir.nets.get(pin.net)
    return n is None or len(n.pins) < 2


def caps_to_ground(ir, net_name):
    """某网络上"一脚在此、另一脚在地"的电容 → [(Component, 容值F 或 None)]。"""
    out = []
    for c, p in ir.net_pins(net_name):
        if c.prefix != "C" or len(c.pins) != 2:
            continue
        o = other_pin(c, p)
        if o is not None and is_ground_net(o.net):
            out.append((c, units.farads(c.value)))
    return out


def resistors_on_net(ir, net_name):
    """某网络上的二端电阻 → [(R, 在此网络的脚, 另一脚)]。"""
    out = []
    for c, p in ir.net_pins(net_name):
        if c.prefix == "R" and len(c.pins) == 2:
            out.append((c, p, other_pin(c, p)))
    return out


_PAREN_RE = re.compile(r"\s*[\(（][^\)）]*[\)）]")


def _parse_single_or_range(seg):
    """单个电压或区间片段（如 '3.3V' 或 '1.8V~3.3V'）→ [float, ...]；解析失败 None。"""
    seg = seg.strip()
    if not seg:
        return None
    parts = re.split(r"\s*[~～\-–]\s*", seg, maxsplit=1)
    if len(parts) == 2:
        a = units.volts(parts[0]) if units.volts(parts[0]) is not None else _bare_volts(parts[0])
        b = units.volts(parts[1])
        return [a, b] if (a is not None and b is not None) else None
    a = units.volts(seg) if units.volts(seg) is not None else _bare_volts(seg)
    return [a] if a is not None else None


def parse_range(text):
    """'4.5V~16V' → (4.5, 16.0)；离散/混合 '3.3V；5V' / '1.8V~3.3V/5V' → (1.8, 5.0)；单值（含括号备注）→ (v, v)；失败 None。"""
    if not text:
        return None
    raw = str(text).strip()
    if not raw:
        return None
    # 先去掉括号里的备注（如 "3.3V (typ, nominal)"），避免备注里的逗号被误拆成多档电压
    cleaned = _PAREN_RE.sub("", raw).strip()
    if not cleaned:
        return None
    if re.search(r"[；;,，/]", cleaned):
        items = re.split(r"\s*[；;,，/]\s*", cleaned)
        if any(not x for x in items):
            return None
        vals = []
        for x in items:
            got = _parse_single_or_range(x)
            if got is None:
                return None
            vals.extend(got)
        return (min(vals), max(vals)) if vals else None
    got = _parse_single_or_range(cleaned)
    return (min(got), max(got)) if got else None


def _bare_volts(s):
    v, u = units.parse_value(s)
    return v if (v is not None and u in ("V", "")) else None
