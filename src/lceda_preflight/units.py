"""元件值解析：'5.1kΩ' / '4K7' / '100nF' / '10uF' / '3.3V' → 浮点数（SI 基本单位）。

解析不了就返回 None，规则层据此降级成"无法判断"而不是瞎猜。
"""
import re
from fractions import Fraction

_PREFIX = {
    "p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "m": 1e-3,
    "": 1.0, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "R": 1.0,
}
# 与 _PREFIX 一一对应的精确倍率（ohms_exact 用，避免 16.1 * 1e6 这类浮点尾数）
_PREFIX_EXACT = {
    "p": Fraction(1, 10**12), "n": Fraction(1, 10**9), "u": Fraction(1, 10**6), "µ": Fraction(1, 10**6),
    "μ": Fraction(1, 10**6), "m": Fraction(1, 10**3),
    "": Fraction(1), "k": Fraction(10**3), "K": Fraction(10**3), "M": Fraction(10**6), "G": Fraction(10**9),
    "R": Fraction(1),
}
# 5.1k / 5k1 / 4R7 / 100n / 0.1u / 1M
_RE_NUM = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([pnuµμmkKMGR]?)\s*(\d*)\s*([A-Za-zΩ]*)\s*$")


def _split(text):
    """把元件值拆成 (数字字符串, 前缀, 归一后的单位)；解析失败返回 None。
    parse_value（浮点）和 ohms_exact（精确分数）共用这一份语法，保证两边认的写法完全一致。"""
    if text is None:
        return None
    s = str(text).strip()
    if not s:
        return None
    # 去掉容差/括号等修饰： "10uF ±10%"、"100nF(0603)"
    s = re.split(r"[±(（/]", s, 1)[0].strip()
    s = s.replace("\u2126", "\u03a9").replace("ohm", "Ω").replace("OHM", "Ω")
    m = _RE_NUM.match(s)
    if not m:
        return None
    whole, prefix, frac, unit = m.groups()
    if frac:  # 4K7 记法：整数 + 前缀 + 小数部分
        if "." in whole:
            return None
        num = "%s.%s" % (whole, frac)
    else:
        num = whole
    if prefix not in _PREFIX:
        return None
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
            return None
    return num, prefix, unit


def parse_value(text):
    """返回 (数值, 单位字符串)；解析失败返回 (None, '')。单位例如 'Ω'/'F'/'V'/''。"""
    parts = _split(text)
    if parts is None:
        return None, ""
    num, prefix, unit = parts
    return float(num) * _PREFIX[prefix], unit


def ohms(text):
    """阻值（Ω）；不是电阻值返回 None。"""
    v, u = parse_value(text)
    if v is None or u not in ("Ω", ""):
        return None
    return v


def ohms_exact(text):
    """阻值（Ω）的精确分数 Fraction；不是电阻值返回 None。认的写法与 ohms() 完全一致，
    但从数字字符串到倍率全程不经过 float：'16.1MΩ' 就是 16100000，不是 16100000.000000002。
    需要和阈值做「正好等于」比较（如并联下拉）时用它。"""
    parts = _split(text)
    if parts is None:
        return None
    num, prefix, unit = parts
    if unit not in ("Ω", ""):
        return None
    return Fraction(num) * _PREFIX_EXACT[prefix]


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
