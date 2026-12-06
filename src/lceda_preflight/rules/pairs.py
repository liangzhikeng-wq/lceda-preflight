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


@rule("R13", "成对信号线不能互相短路", ERROR,
      "NXP UM10204《I²C-bus specification》§3.1：SDA 与 SCL 是两根独立的线；"
      "串口 TXD/RXD 同器件自环只在半双工单线方案里成立。")
def r13_pair_short(ir):
    out = []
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
            out.append(Finding("R13", sev, "%s 短路" % label,
                               "网络 %s 上同时接了 %s 的 %s 脚，两根线被连在了一起。" % (name, "、".join(refs), label),
                               refs=refs, nets=[name],
                               suggestion="两根线各自成网；检查是不是网络标签写错了名字。"))
    return out
