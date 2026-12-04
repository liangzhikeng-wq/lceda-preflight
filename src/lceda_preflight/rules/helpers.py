"""规则共用的小工具：网络/引脚/器件分类。

原则：只用**名字与数值**做判断（工程里引脚类型多是 Undefined，不可靠）；拿不准就返回 None/False，
让规则层降级成"不报"，而不是瞎猜（demo555 干净工程 ERROR 误报必须为 0）。
"""
import re

from .. import units

_GND_RE = re.compile(r"^(?:[ADPSC]?GND\w*|GROUND|VSS\w*|0V)$", re.I)
_PWR_RE = re.compile(
    r"^[+\-]?(?:\d+V\d*|\d+\.\d+V|VCC\w*|VDD\w*|AVDD\w*|DVDD\w*|VBUS\w*|VBAT\w*|VIN\w*|VOUT\w*|VSYS\w*|"
    r"VREF\w*|V\+|VS|VP|HV\w*)$", re.I)
_PWR_PIN_RE = re.compile(
    r"^(?:VCC\d*|VDD\d*|VDDA|VDDIO\d*|VDDD|AVDD\d*|DVDD\d*|VCCA|VCCIO\d*|VIN|VBAT|VBUS|VS|V\+|VDDQ|VCORE|3V3|5V)$", re.I)
_GND_PIN_RE = re.compile(r"^(?:[ADPS]?GND\d*|VSS\w*)$", re.I)
_VPIN_RE = re.compile(r"^[+\-]?(\d+)V(\d+)\w*$", re.I)        # 3V3 / 1V8 / 5V0
_VNUM_RE = re.compile(r"^[+\-]?(\d+(?:\.\d+)?)V\w*$", re.I)    # 5V / +12V / 3.3V

CONNECTOR_PREFIXES = ("J", "P", "CN", "CON", "USB", "H", "JP", "XS", "XP")


def is_ground_net(name):
    return bool(name) and bool(_GND_RE.match(name.strip()))


def is_power_net(name):
    return bool(name) and not is_ground_net(name) and bool(_PWR_RE.match(name.strip()))


def is_ground_pin_name(name):
    return bool(name) and bool(_GND_PIN_RE.match(name.strip()))


def is_power_pin_name(name):
    return bool(name) and bool(_PWR_PIN_RE.match(name.strip()))


def net_voltage(name):
    """网络名 → (电压, 是否明确)。明确 = 名字里写了数字（3V3 / 5V / +12V）；
    VBUS≈5V、VBAT≈4.2V 只是经验估计（explicit=False），规则层对它们只给 WARN。无法判断返回 None。"""
    if not name:
        return None
    n = name.strip()
    m = _VPIN_RE.match(n)
    if m:
        return float("%s.%s" % (m.group(1), m.group(2))), True
    m = _VNUM_RE.match(n)
    if m:
        return float(m.group(1)), True
    up = n.upper()
    if up.startswith("VBUS"):
        return 5.0, False
    if up.startswith("VBAT"):
        return 4.2, False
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


def parse_range(text):
    """'4.5V~16V' → (4.5, 16.0)；单值 → (v, v)；解析失败 None。"""
    if not text:
        return None
    parts = re.split(r"\s*[~～\-–]\s*", str(text).strip(), maxsplit=1)
    a = units.volts(parts[0]) if units.volts(parts[0]) is not None else _bare_volts(parts[0])
    if a is None:
        return None
    if len(parts) == 1:
        return a, a
    b = units.volts(parts[1])
    return (a, b) if b is not None else None


def _bare_volts(s):
    v, u = units.parse_value(s)
    return v if (v is not None and u in ("V", "")) else None
