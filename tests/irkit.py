"""测试用的"手搓电路"小工具：不经过 .esch2，直接拼 CircuitIR，让每条规则的正反例一眼看得懂。

    ir = make_ir(
        [part("U1", ["1:VCC", "2:GND", "3:OUT"], title="NE555"), cap("C1", "100nF")],
        {"VCC": ["U1.1", "C1.1"], "GND": ["U1.2", "C1.2"]},
    )
引脚写成 "编号:名字"；网络写成 {网络名: ["位号.引脚编号", ...]}；没写进任何网络的引脚 = 悬空。
"""
from lceda_preflight.ir import CircuitIR, Component, Net, Pin

_DEFAULT_PROPS = {"Footprint": "fp0123456789abcd", "Supplier Part": "C1000",
                  "Add into BOM": "yes", "Convert to PCB": "yes"}


def part(ref, pins, title="", value="", **props):
    p = dict(_DEFAULT_PROPS)
    p.update(props)
    if value:
        p["Value"] = value
    return {"ref": ref, "title": title, "pins": pins, "props": p}


def res(ref, value="10k", **kw):
    return part(ref, ["1:1", "2:2"], title="RES", value=value, **kw)


def cap(ref, value="100nF", **kw):
    return part(ref, ["1:1", "2:2"], title="CAP", value=value, **kw)


def make_ir(parts, nets, name="test"):
    ir = CircuitIR(name)
    for spec in parts:
        comp = Component(ref=spec["ref"], uuid="u-" + spec["ref"], title=spec.get("title", ""),
                         props={k: ("" if v is None else v) for k, v in spec["props"].items()})
        for s in spec["pins"]:
            num, _, nm = s.partition(":")
            comp.pins.append(Pin(number=num, name=nm))
        ir.components[comp.ref] = comp
    for nname, members in nets.items():
        net = Net(nname)
        for m in members:
            ref, _, num = m.partition(".")
            comp = ir.components[ref]
            pin = comp.pin(num)
            assert pin is not None, "没有这个引脚：%s" % m
            pin.net = nname
            net.pins.append((ref, num))
        ir.nets[nname] = net
    return ir
