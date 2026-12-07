"""R13 成对信号线短路（SDA/SCL、TXD/RXD）。D+/D− 的短路与极性归 R02，不在这里重复报。"""
import re

from . import ERROR, WARN, Finding, rule
from .helpers import is_ground_net, is_power_net

# (说法, A 脚名, B 脚名, 级别, 跨器件也算吗)
# 串口两条正则各有两个编号分组（UART1_TX 的 1 / TXD0 的 0），用来区分同一芯片上的不同串口。
_PAIRS = (
    ("I²C 的 SDA 与 SCL",
     re.compile(r"^(?:I2C\d?[_\-]?)?SDA\d*$", re.I), re.compile(r"^(?:I2C\d?[_\-]?)?SCL\d*$", re.I), ERROR, True),
    ("串口的 TXD 与 RXD",
     re.compile(r"^(?:U?S?ART(\d*)[_\-]?)?TXD?(\d*)$", re.I), re.compile(r"^(?:U?S?ART(\d*)[_\-]?)?RXD?(\d*)$", re.I),
     WARN, False),
)


def _ends(members, rx, by_channel):
    """网络上名字匹配 rx 的脚 → {(位号, 通道号)}。不按通道分时通道号恒为 ''。"""
    out = set()
    for c, p in members:
        m = rx.match(p.name or "")
        if m:
            out.add((c.ref, (m.group(1) or m.group(2) or "") if by_channel else ""))
    return out


# 通用 GPIO 复用 I²C 时引脚名是 IO4/IO5 等，只能靠网络别名（SDA 与 SCL 落在同一根线上）判短路
_I2C_NET_SDA_RE = re.compile(r"^(?:(.*?)[_\-])?SDA(\d*)$", re.I)
_I2C_NET_SCL_RE = re.compile(r"^(?:(.*?)[_\-])?SCL(\d*)$", re.I)


def _i2c_alias_key(name, rx):
    m = rx.match(name or "")
    if not m:
        return None
    return (m.group(1) or "").upper(), (m.group(2) or "")


@rule("R13", "成对信号线不能互相短路", ERROR,
      "NXP UM10204《I²C-bus specification》§3.1：SDA 与 SCL 是两根独立的线；"
      "串口 TXD/RXD 同器件自环只在半双工单线方案里成立。")
def r13_pair_short(ir):
    out = []
    seen_i2c_nets = set()
    for name in sorted(ir.nets):
        if is_ground_net(name) or is_power_net(name) or len(ir.nets[name].pins) < 2:
            continue                                   # 没用到的脚一起接到电源/地：不管
        members = ir.net_pins(name)
        for label, ra, rb, sev, cross in _PAIRS:
            a = _ends(members, ra, not cross)
            b = _ends(members, rb, not cross)
            if not a or not b:
                continue
            same = sorted({ref for ref, _ch in a & b})   # 同器件且同通道（UART1_TX↔UART1_RX、TXD↔RXD）
            if not same and not cross:
                continue                               # 跨器件 TX→RX、同芯片 UART1_TX→UART2_RX 都是正常连接，不报
            refs = same or sorted({ref for ref, _ch in a | b})
            if cross:
                seen_i2c_nets.add(name)
            out.append(Finding("R13", sev, "%s 短路" % label,
                               "网络 %s 上同时接了 %s 的 %s 脚，两根线被连在了一起。" % (name, "、".join(refs), label),
                               refs=refs, nets=[name],
                               suggestion="两根线各自成网；检查是不是网络标签写错了名字。"))
    # (2) 同一条网络同时贴了同总线 SDA 与 SCL 网络标签（适配 ESP32/STM32 等通用 GPIO 复用 I²C）
    for alias in ir.alias_conflicts:
        names = [n for n in alias.get("names", []) if n]
        if len(names) < 2 or any(is_ground_net(n) or is_power_net(n) for n in names):
            continue
        if any(n in seen_i2c_nets for n in names):
            continue
        sda_keys = {_i2c_alias_key(n, _I2C_NET_SDA_RE): n for n in names if _i2c_alias_key(n, _I2C_NET_SDA_RE) is not None}
        scl_keys = {_i2c_alias_key(n, _I2C_NET_SCL_RE): n for n in names if _i2c_alias_key(n, _I2C_NET_SCL_RE) is not None}
        shared = sorted(set(sda_keys) & set(scl_keys))
        if shared:
            pair_nets = sorted({sda_keys[k] for k in shared} | {scl_keys[k] for k in shared})
            refs = sorted({p.split("-")[0] for p in alias.get("pins", []) if "-" in p})
            out.append(Finding("R13", ERROR, "I²C 的 SDA 与 SCL 短路",
                               "网络别名 %s 实际是同一根线，I²C 的 SDA 与 SCL 被短接在一起。" % "、".join(pair_nets),
                               refs=refs, nets=pair_nets,
                               suggestion="SDA 与 SCL 各自成网；检查是否误贴了同名网络标签或导线误连。"))
    return out
