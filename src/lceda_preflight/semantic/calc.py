"""纯函数电子工程计算核（零 IO，所有公式注明数据手册/教科书出处）。"""
import math

E12 = (1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2)
E24 = (1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0,
       3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1)


def tp4056_ichg_mA(rprog_ohm):
    """TP4056 充电电流 (mA)。出处：TP4056 Datasheet I_BAT = (V_PROG / R_PROG) * 1200, V_PROG=1.0V → 1200 / R(kΩ) * 1000mA = 1.2e6 / R_ohm。"""
    r = float(rprog_ohm)
    if r <= 0:
        raise ValueError("rprog_ohm must be > 0")
    return 1_200_000.0 / r


def ldo_headroom_V(vin_min, vout, dropout):
    """LDO 最低输入压差余量 (V)：vin_min - vout - dropout。< 0 表示输入低端会掉压失稳。"""
    return float(vin_min) - float(vout) - float(dropout)


def led_current_mA(vsrc, vf, r_ohm):
    """LED 串联限流回路电流 (mA)：max(0, (vsrc - vf) / r_ohm * 1000)。"""
    r = float(r_ohm)
    if r <= 0:
        raise ValueError("r_ohm must be > 0")
    dv = float(vsrc) - float(vf)
    return 0.0 if dv <= 0 else (dv / r) * 1000.0


def divider_vout(vin, r1, r2):
    """电阻分压输出电压 (V)：vin * r2 / (r1 + r2)，其中 r1 为上拉臂、r2 为下拉臂。"""
    a, b = float(r1), float(r2)
    if a < 0 or b < 0 or (a + b) <= 0:
        raise ValueError("r1 and r2 must be non-negative with r1 + r2 > 0")
    return float(vin) * b / (a + b)


def crystal_cl_pF(c1_pF, c2_pF, cstray_pF=3.0):
    """无源晶振等效负载电容 (pF)：C1*C2/(C1+C2) + Cstray。出处：ST AN2867 §3.2。"""
    c1, c2, cs = float(c1_pF), float(c2_pF), float(cstray_pF)
    if c1 <= 0 or c2 <= 0 or cs < 0:
        raise ValueError("c1_pF and c2_pF must be > 0, cstray_pF >= 0")
    return (c1 * c2) / (c1 + c2) + cs


def astable555_hz(r1_ohm, r2_ohm, c_F):
    """NE555 无稳态振荡频率 (Hz)：1.44 / ((R1 + 2*R2) * C)。出处：TI NE555 Datasheet。"""
    r1, r2, c = float(r1_ohm), float(r2_ohm), float(c_F)
    if r1 < 0 or r2 <= 0 or c <= 0 or (r1 + 2.0 * r2) <= 0:
        raise ValueError("invalid R1/R2/C for NE555")
    return 1.44 / ((r1 + 2.0 * r2) * c)


def rc_tau_s(r_ohm, c_F):
    """一阶 RC 时间常数 (s)：R * C。"""
    r, c = float(r_ohm), float(c_F)
    if r < 0 or c < 0:
        raise ValueError("r_ohm and c_F must be >= 0")
    return r * c


def pullup_current_mA(vcc, r_ohm):
    """开漏总线（如 I²C）低电平时上拉灌电流 (mA)：vcc / r_ohm * 1000。"""
    r = float(r_ohm)
    if r <= 0:
        raise ValueError("r_ohm must be > 0")
    return max(0.0, float(vcc)) / r * 1000.0


def ceil_series(target, series=E24):
    """返回标准系列（默认 E24）中 ≥ target 的最小值（保留 3 位有效数字防浮点尾数）。"""
    val = float(target)
    if val <= 0:
        raise ValueError("target must be > 0")
    exp = math.floor(math.log10(val))
    scale = 10.0 ** exp
    for mult in (scale, scale * 10.0):
        for s in series:
            cand = round(s * mult, 10)
            if cand >= val * (1.0 - 1e-9):
                return cand
    return round(series[0] * scale * 10.0, 10)


def floor_series(target, series=E24):
    """返回标准系列（默认 E24）中 ≤ target 的最大值（用于确保电阻不偏大、电流不低于下限）。"""
    val = float(target)
    if val <= 0:
        raise ValueError("target must be > 0")
    exp = math.floor(math.log10(val))
    cands = []
    for e in (exp - 1, exp):
        scale = 10.0 ** e
        for s in series:
            cand = round(s * scale, 10)
            if cand <= val * (1.0 + 1e-9):
                cands.append(cand)
    return max(cands) if cands else round(series[0] * (10.0 ** (exp - 1)), 10)


def nearest_series(target, series=E12):
    """返回标准系列（默认 E12）中对数距离最接近 target 的标准值。"""
    val = float(target)
    if val <= 0:
        raise ValueError("target must be > 0")
    exp = math.floor(math.log10(val))
    cands = []
    for e in (exp - 1, exp, exp + 1):
        scale = 10.0 ** e
        for s in series:
            cands.append(round(s * scale, 10))
    return min(cands, key=lambda c: abs(math.log(c / val)))


def format_ohms(ohms):
    """将欧姆数格式化为嘉立创常用阻值字符串（如 2400 → '2.4kΩ'，5100 → '5.1kΩ'，680 → '680Ω'）。"""
    v = float(ohms)
    if v >= 1e6:
        return "%gMΩ" % round(v / 1e6, 4)
    if v >= 1e3:
        return "%gkΩ" % round(v / 1e3, 4)
    return "%gΩ" % round(v, 4)


def format_farads_pF(pf):
    """将皮法数格式化为电容字符串（如 18 → '18pF'，100000 → '100nF'）。"""
    v = float(pf)
    if v >= 1e6:
        return "%guF" % round(v / 1e6, 4)
    if v >= 1e3:
        return "%gnF" % round(v / 1e3, 4)
    return "%gpF" % round(v, 4)


CALC_REGISTRY = {
    "tp4056_ichg_mA": tp4056_ichg_mA,
    "ldo_headroom_V": ldo_headroom_V,
    "led_current_mA": led_current_mA,
    "divider_vout": divider_vout,
    "crystal_cl_pF": crystal_cl_pF,
    "astable555_hz": astable555_hz,
    "rc_tau_s": rc_tau_s,
    "pullup_current_mA": pullup_current_mA,
}
