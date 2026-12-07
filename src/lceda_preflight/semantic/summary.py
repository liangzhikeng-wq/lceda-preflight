"""构建给 L2 大模型阅读的紧凑 Circuit IR 摘要（并暴露白名单供 grounder 防幻觉）。"""
from dataclasses import dataclass, field
import json

from ..rules.helpers import is_ground_net, is_power_net, net_voltage

_KEY_PROPS = (
    "Value", "Manufacturer Part", "Supplier Part", "Footprint",
    "Voltage - Supply", "Voltage Dropout", "Output Voltage", "Output Current",
    "Voltage Rating", "Load Capacitance", "Description",
)


@dataclass
class Summary:
    project: str
    data: dict
    text: str
    refs: frozenset = field(default_factory=frozenset)
    nets: frozenset = field(default_factory=frozenset)
    truncated: bool = False


def _priority(comp, req_words):
    score = 0
    if comp.prefix in ("U", "IC", "Y", "J", "D", "LED", "Q"):
        score += 10
    blob = " ".join(str(x) for x in (comp.ref, comp.title, comp.value, comp.props.get("Description", "")) if x).upper()
    for w in req_words:
        if w in blob:
            score += 20
    for p in comp.pins:
        if p.net and (is_power_net(p.net) or is_ground_net(p.net)):
            score += 1
    return score


def build_summary(ir, req=None, max_chars=24000):
    """将 CircuitIR 压缩为紧凑 JSON 摘要，超限时按相关度裁剪并标记 truncated=True。"""
    req_str = (req or "").strip()
    req_words = [w.upper() for w in req_str.replace("，", " ").replace(",", " ").split() if len(w) >= 2]

    rails = []
    for name in sorted(ir.nets):
        if is_power_net(name):
            nv = net_voltage(name)
            rails.append({
                "net": name,
                "voltage_V": nv[0] if nv else None,
                "explicit": nv[1] if nv else False,
            })
        elif is_ground_net(name):
            rails.append({"net": name, "voltage_V": 0.0, "explicit": True})

    ordered_comps = sorted(ir.components.values(), key=lambda c: (-_priority(c, req_words), c.ref))

    def pack(limit):
        comps_out = []
        for c in ordered_comps[:limit]:
            props = {k: str(c.props[k])[:120] for k in _KEY_PROPS if c.props.get(k)}
            conn_pins = [{"n": p.number, "name": p.name, "net": p.net} for p in c.pins if p.net]
            comps_out.append({
                "ref": c.ref,
                "title": c.title,
                "value": c.value,
                "lcsc": c.props.get("Supplier Part", ""),
                "props": props,
                "pins": conn_pins,
            })
        nets_out = [{"name": n.name, "members": ["%s.%s" % (r, pn) for r, pn in n.pins]} for n in ir.nets.values()]
        payload = {
            "project": ir.name,
            "requirement": req_str or None,
            "rails": rails,
            "components": comps_out,
            "nets": nets_out,
            "truncated": limit < len(ordered_comps),
        }
        return payload, json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

    limit = len(ordered_comps)
    payload, text = pack(limit)
    while len(text) > max_chars and limit > 10:
        limit = max(10, int(limit * 0.75))
        payload, text = pack(limit)

    return Summary(
        project=ir.name,
        data=payload,
        text=text,
        refs=frozenset(ir.components.keys()),
        nets=frozenset(ir.nets.keys()),
        truncated=bool(payload["truncated"]),
    )
