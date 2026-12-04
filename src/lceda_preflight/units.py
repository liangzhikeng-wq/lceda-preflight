"""元件值解析：'5.1kΩ' / '4K7' / '100nF' / '10uF' / '3.3V' → 浮点数（SI 基本单位）。

解析不了就返回 None，规则层据此降级成"无法判断"而不是瞎猜。
"""
import re

_PREFIX = {
    "p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "m": 1e-3,
    "": 1.0, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "R": 1.0,
}
# 5.1k / 5k1 / 4R7 / 100n / 0.1u / 1M
_RE_NUM = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([pnuµμmkKMGR]?)\s*(\d*)\s*([A-Za-zΩ]*)\s*$")


def parse_value(text):
    """返回 (数值, 单位字符串)；解析失败返回 (None, '')。单位例如 'Ω'/'F'/'V'/''。"""
    if text is None:
        return None, ""
    s = str(text).strip()
    if not s:
        return None, ""
    # 去掉容差/括号等修饰： "10uF ±10%"、"100nF(0603)"
    s = re.split(r"[±(（/]", s, 1)[0].strip()
    s = s.replace("Ω", "Ω").replace("ohm", "Ω").replace("OHM", "Ω")
    m = _RE_NUM.match(s)
    if not m:
        return None, ""
    whole, prefix, frac, unit = m.groups()
    if frac:  # 4K7 记法：整数 + 前缀 + 小数部分
        if "." in whole:
            return None, ""
        val = float("%s.%s" % (whole, frac))
    else:
        val = float(whole)
    mult = _PREFIX.get(prefix)
    if mult is None:
        return None, ""
    unit = unit.strip()
    if unit.upper() in ("F", "FARAD"):
        unit = "F"
    elif unit in ("Ω", "R", "OHM", "ohm") or unit.upper() == "OHM":
        unit = "Ω"
    elif unit.upper() == "V":
        unit = "V"
    elif unit.upper() == "H":
        unit = "H"
    elif unit == "":
        pass
    else:
        # 未知单位（例如 'K' 被当作前缀之后剩 'Ω'）
        if unit.upper() not in ("W", "A", "HZ"):
            return None, ""
    return val * mult, unit


def ohms(text):
    """阻值（Ω）；不是电阻值返回 None。"""
    v, u = parse_value(text)
    if v is None or u not in ("Ω", ""):
        return None
    return v


def farads(text):
    """容值（F）；必须带 F 或能由前缀推断（p/n/u）。"""
    v, u = parse_value(text)
    if v is None:
        return None
    if u == "F":
        return v
    if u == "" and re.search(r"[pnuµμ]", str(text)):
        return v
    return None


def volts(text):
    v, u = parse_value(text)
    if v is None or u != "V":
        return None
    return v


def close(a, b, rel=0.05):
    """a、b 是否在相对容差内相等。"""
    if a is None or b is None:
        return False
    return abs(a - b) <= rel * max(abs(a), abs(b))
