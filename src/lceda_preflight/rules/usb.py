"""R01 USB-C CC 下拉 / R02 USB 差分线 D+/D−。"""
import re

from .. import units
from . import ERROR, WARN, Finding, rule
from .helpers import is_connector, is_ground_net, is_ic, is_power_net, other_pin, peers, text_blob

_CC_RE = re.compile(r"^CC\d?$", re.I)
_P_RE = re.compile(r"^(?:USB[_\-]?)?(?:D\+|DP\d*|D_P\d*|DPLUS)$", re.I)
_N_RE = re.compile(r"^(?:USB[_\-]?)?(?:D\-|DN\d*|DM\d*|D_N\d*|D_M\d*|DMINUS)$", re.I)
RD_OHMS = 5100.0


def _is_usbc_receptacle(c):
    if is_ic(c):                     # PD / CC 控制芯片也有 CC 脚，不归这条规则
        return False
    names = {p.name.upper() for p in c.pins}
    blob = text_blob(c)
    has_cc = any(_CC_RE.match(n) for n in names)
    if not has_cc:
        return False
    return ({"CC1", "CC2"} <= names) or any(k in blob for k in ("TYPE-C", "TYPE C", "USB-C", "USB TYPE-C", "USB4"))


@rule("R01", "USB-C CC1/CC2 必须各接 5.1kΩ 下拉到地", ERROR,
      "USB Type-C Cable and Connector Specification 2.x：UFP(Sink) 在 CC 上放 Rd=5.1kΩ±20%；"
      "没有 Rd 则 C-to-C 供电口不会给 VBUS。")
def r01_usbc_cc(ir):
    out = []
    for c in ir.components.values():
        if not _is_usbc_receptacle(c):
            continue
        cc_pins = [p for p in c.pins if _CC_RE.match(p.name)]
        nets = [p.net for p in cc_pins if p.net]
        if len(cc_pins) >= 2 and len(set(nets)) < len(nets):
            out.append(Finding("R01", ERROR, "CC1 与 CC2 接到了同一网络",
                               "%s 的 CC1/CC2 在同一网络（%s），主机无法判断插入方向，且只能放一个 Rd。" % (c.ref, nets[0]),
                               refs=[c.ref], nets=[nets[0]],
                               suggestion="CC1、CC2 必须分开，各自单独接一个 5.1kΩ 电阻到 GND。"))
            continue
        for p in cc_pins:
            others = peers(ir, c, p)
            if not p.net or not others:
                out.append(Finding("R01", ERROR, "%s %s 脚悬空" % (c.ref, p.name),
                                   "%s 的 %s 脚没有连到任何东西，缺 5.1kΩ 下拉。" % (c.ref, p.name),
                                   refs=[c.ref],
                                   suggestion="在 %s 与 GND 之间加一个 5.1kΩ 电阻。" % p.name))
                continue
            if any(is_ic(oc) for oc, _op in others):
                continue          # 接了 PD/CC 控制芯片：不是纯 Sink，规则不适用
            pulldowns, pullups = [], []
            for oc, op in others:
                if oc.prefix == "R" and len(oc.pins) == 2:
                    far = other_pin(oc, op)
                    if far is not None and is_ground_net(far.net):
                        pulldowns.append(oc)
                    elif far is not None and is_power_net(far.net):
                        pullups.append(oc)
            if pullups and not pulldowns:
                continue          # 上拉 = Source 角色，另当别论
            if not pulldowns:
                out.append(Finding("R01", ERROR, "%s %s 缺 5.1kΩ 下拉" % (c.ref, p.name),
                                   "%s 的 %s（网络 %s）没有任何电阻接到 GND，作为 USB 受电端时对方不会输出 5V。"
                                   % (c.ref, p.name, p.net),
                                   refs=[c.ref], nets=[p.net],
                                   suggestion="在 %s 网络与 GND 之间加 5.1kΩ(±1%%) 电阻，CC1/CC2 各一个。" % p.net))
                continue
            for r in pulldowns:
                v = units.ohms(r.value)
                if v is None:
                    out.append(Finding("R01", WARN, "%s 阻值无法解析" % r.ref,
                                       "%s 接在 %s 的 CC 下拉位置，但阻值 “%s” 解析不出来，无法确认是 5.1kΩ。"
                                       % (r.ref, p.net, r.value), refs=[r.ref, c.ref], nets=[p.net]))
                elif not units.close(v, RD_OHMS, 0.20):
                    out.append(Finding("R01", ERROR, "%s 不是 5.1kΩ" % r.ref,
                                       "%s 是 CC 下拉电阻，阻值 %s，规范要求 5.1kΩ±20%%（4.08k–6.12k）。"
                                       % (r.ref, r.value), refs=[r.ref, c.ref], nets=[p.net],
                                       suggestion="改成 5.1kΩ。1.5A/3A 供电能力由对方上拉决定，Sink 端仍是 5.1kΩ。"))
    return out


@rule("R02", "USB D+/D− 成对连接且不短路", ERROR,
      "USB 2.0 规范 §7.1：D+ / D− 是一对差分线，必须成对走线，且 D+ 与 D− 之间不能直连；"
      "Type-C 的 DP1/DP2、DN1/DN2 是正反插两组，需分别并联。")
def r02_usb_data(ir):
    out = []
    for c in ir.components.values():
        ps = [p for p in c.pins if _P_RE.match(p.name)]
        ns = [p for p in c.pins if _N_RE.match(p.name)]
        if not ps or not ns:
            continue
        p_conn = [p for p in ps if p.net]
        n_conn = [p for p in ns if p.net]
        if not p_conn and not n_conn:
            continue              # 纯电源口，没接数据线：不是错误
        if bool(p_conn) != bool(n_conn):
            miss = "D−" if p_conn else "D+"
            out.append(Finding("R02", ERROR, "%s 只接了差分线的一根" % c.ref,
                               "%s 接了 %s，却没接 %s，USB 数据线必须成对。"
                               % (c.ref, "D+" if p_conn else "D−", miss), refs=[c.ref],
                               suggestion="补上 %s，或把另一根也去掉（纯供电口不接数据线）。" % miss))
            continue
        shared = {p.net for p in p_conn} & {n.net for n in n_conn}
        for net in sorted(shared):
            out.append(Finding("R02", ERROR, "D+ 与 D− 短路",
                               "%s 的 D+ 和 D− 接到了同一网络 %s。" % (c.ref, net), refs=[c.ref], nets=[net],
                               suggestion="D+、D− 各自成网，不要接在一起。"))
        if len(ps) >= 2 and len(p_conn) != len(ps):
            out.append(Finding("R02", WARN, "%s 的 D+ 只接了一面" % c.ref,
                               "%s 有 %d 个 D+ 脚（Type-C 正反插两组），只接了 %d 个，反插时数据线会断。"
                               % (c.ref, len(ps), len(p_conn)), refs=[c.ref]))
        if len(ns) >= 2 and len(n_conn) != len(ns):
            out.append(Finding("R02", WARN, "%s 的 D− 只接了一面" % c.ref,
                               "%s 有 %d 个 D− 脚，只接了 %d 个，反插时数据线会断。" % (c.ref, len(ns), len(n_conn)),
                               refs=[c.ref]))
        # 远端必须成对：D+ 网络上出现的主芯片，D− 网络上也应出现
        def far_ics(pins):
            s = set()
            for p in pins:
                for oc, _ in peers(ir, c, p):
                    if oc.prefix in ("U", "IC", "J", "P", "USB") and oc is not c:
                        s.add(oc.ref)
            return s
        fp, fn = far_ics(p_conn), far_ics(n_conn)
        if fp != fn:
            out.append(Finding("R02", ERROR, "D+/D− 去向不一致",
                               "%s 的 D+ 连到 %s，D− 连到 %s，两根线没有去同一个器件，可能漏接或接错脚。"
                               % (c.ref, sorted(fp) or "无", sorted(fn) or "无"), refs=[c.ref] + sorted(fp | fn)))
    return out
