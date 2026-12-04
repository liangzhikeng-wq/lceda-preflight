"""归一化电路中间表示（CircuitIR）+ 纯离线 `.esch2` 抽取。

关键点（均来自 docs/PROBE_REPORT.md 的实测）：
- 器件实例上的 Value / Supplier Part 等属性多为 null，库默认值在文件内嵌的 DEVICE 文档
  `META.attributes` 里；实例上只存"覆盖值"。IR 把两层合并（实例非 null 优先）。
- 网络 = 导线（WIRE/LINE，一条 WIRE 内所有线段互通）+ 导线上的 `NET` 属性命名；
  引脚坐标 = 器件(x, y) + 旋转/镜像后的符号内引脚外端点（符号 PIN 的 x,y 即连接点）。
- 同一 (type,id) 后写覆盖，空体 = 墓碑。
"""
import collections
import hashlib
import json
import math
import os
import re
from dataclasses import dataclass, field

from . import esch2
from .errors import ProjectParseError

_NDIG = 2  # 坐标取整位数（0.01 个画布单位）


@dataclass
class Pin:
    number: str
    name: str = ""
    ptype: str = ""
    x: float = 0.0
    y: float = 0.0
    net: str = None      # None = 悬空


@dataclass
class Component:
    ref: str
    uuid: str
    part_id: str = ""
    title: str = ""                      # DEVICE 的 title（型号/料号名）
    props: dict = field(default_factory=dict)   # 合并后的属性
    pins: list = field(default_factory=list)
    sheet: str = ""

    @property
    def prefix(self):
        m = re.match(r"([A-Za-z]+)", self.ref)
        return m.group(1).upper() if m else ""

    @property
    def value(self):
        return (self.props.get("Value") or "").strip()

    def pin(self, number):
        for p in self.pins:
            if p.number == str(number):
                return p
        return None

    def to_dict(self):
        return {
            "ref": self.ref, "title": self.title, "part_id": self.part_id,
            "value": self.value, "sheet": self.sheet,
            "footprint": self.props.get("Footprint") or "",
            "supplier_part": self.props.get("Supplier Part") or "",
            "pins": [{"number": p.number, "name": p.name, "net": p.net} for p in self.pins],
        }


@dataclass
class Net:
    name: str
    pins: list = field(default_factory=list)   # [(ref, pin_number)]


class CircuitIR:
    def __init__(self, name=""):
        self.name = name
        self.components = collections.OrderedDict()   # ref -> Component
        self.nets = collections.OrderedDict()         # name -> Net
        self.sources = []                              # [(相对路径, sha256)]
        self.notes = []                                # 抽取时的非致命提示
        self.alias_conflicts = []                      # 同一网络被贴了多个不同名字（R09 用）

    # ---------- 查询 ----------
    def comp(self, ref):
        return self.components.get(ref)

    def by_prefix(self, *prefixes):
        ps = tuple(p.upper() for p in prefixes)
        return [c for c in self.components.values() if c.prefix in ps]

    def net_pins(self, net_name):
        """某网络上的 [(Component, Pin)]。"""
        n = self.nets.get(net_name)
        if not n:
            return []
        out = []
        for ref, num in n.pins:
            c = self.components.get(ref)
            if c and c.pin(num):
                out.append((c, c.pin(num)))
        return out

    def nets_of(self, comp):
        return {p.net for p in comp.pins if p.net}

    def summary(self):
        npins = sum(1 for c in self.components.values() for p in c.pins)
        conn = sum(1 for c in self.components.values() for p in c.pins if p.net)
        return {"components": len(self.components), "nets": len(self.nets),
                "pins_total": npins, "pins_connected": conn}

    def to_dict(self):
        return {
            "name": self.name, "summary": self.summary(), "sources": self.sources,
            "components": [c.to_dict() for c in self.components.values()],
            "nets": {n.name: sorted("%s-%s" % rp for rp in n.pins) for n in self.nets.values()},
        }

    def net_pin_sets(self):
        """{net: {'REF-PIN', ...}}，用来和客户端网表逐项比对。"""
        return {n.name: {"%s-%s" % rp for rp in n.pins} for n in self.nets.values()}


# ------------------------------------------------------------------ 抽取
def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def project_dir(eprj3_path):
    """`.eprj3` 是 manifest JSON 文件时，工程目录 = 其所在目录；传目录则原样返回。"""
    p = os.path.abspath(str(eprj3_path))
    return p if os.path.isdir(p) else os.path.dirname(p)


def find_schematic_files(eprj3_path):
    d = project_dir(eprj3_path)
    found = []
    for root, _dirs, files in os.walk(os.path.join(d, "sch")):
        for fn in files:
            if fn.endswith(".esch2"):
                found.append(os.path.join(root, fn))
    return sorted(found)


def check_manifest(eprj3_path):
    """manifest 必须存在且是 JSON 对象（坏文件 → ProjectParseError）。"""
    p = str(eprj3_path)
    if os.path.isdir(p):
        cands = [f for f in os.listdir(p) if f.endswith(".eprj3")]
        if not cands:
            raise ProjectParseError("%s: 目录里没有 .eprj3 清单文件" % p)
        p = os.path.join(p, cands[0])
    if not os.path.isfile(p):
        raise ProjectParseError("%s: 工程文件不存在" % p)
    try:
        with open(p, encoding="utf8") as f:
            m = json.load(f)
    except (OSError, ValueError) as exc:
        raise ProjectParseError("%s: 工程清单不是有效 JSON（%s）" % (p, exc))
    if not isinstance(m, dict):
        raise ProjectParseError("%s: 工程清单格式不对" % p)
    return m


def _rot(x, y, deg):
    r = math.radians(deg % 360)
    c, s = round(math.cos(r), 12), round(math.sin(r), 12)
    return x * c - y * s, x * s + y * c


def pin_world(comp_rec, px, py):
    """符号内点 → 页面坐标（先镜像 x → -x，再逆时针旋转，最后平移）。"""
    if comp_rec.get("isMirror"):
        px = -px
    rx, ry = _rot(px, py, comp_rec.get("rotation") or 0)
    return round(comp_rec.get("x", 0) + rx, _NDIG), round(comp_rec.get("y", 0) + ry, _NDIG)


class _UF:
    def __init__(self):
        self.p = {}

    def find(self, a):
        self.p.setdefault(a, a)
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[ra] = rb


def _on_segment(pt, a, b, tol=0.011):
    (px, py), (ax, ay), (bx, by) = pt, a, b
    cross = (bx - ax) * (py - ay) - (by - ay) * (px - ax)
    if abs(cross) > tol * max(1.0, math.hypot(bx - ax, by - ay)):
        return False
    return (min(ax, bx) - tol <= px <= max(ax, bx) + tol and
            min(ay, by) - tol <= py <= max(ay, by) + tol)


def build_ir(docs_by_file, name=""):
    """docs_by_file: {相对路径: [Doc,...]} → CircuitIR。"""
    ir = CircuitIR(name)
    symbols, devices = {}, {}
    pages = []
    for fname, docs in docs_by_file.items():
        for d in docs:
            if d.doc_type == "SYMBOL":
                symbols[d.uuid] = d
            elif d.doc_type == "DEVICE":
                devices[d.uuid] = d
            elif d.doc_type == "SCH_PAGE":
                pages.append((fname, d))
    if not pages:
        raise ProjectParseError("工程里没有原理图页（SCH_PAGE）；打开损坏的工程客户端也不会报错，所以这里必须拦住",
                                [{"file": "", "line": 0, "problem": "no SCH_PAGE"}])

    uf = _UF()
    pin_nodes = []        # (comp, pin, point)
    seg_list = []         # (a, b, wire_node)
    wire_name = {}        # wire_node -> 网络名
    node_of_pt = {}

    def pt_node(pt):
        return ("pt", pt)

    for fname, page in pages:
        st = page.latest()
        sheet = page.recs[0][1].get("title", "") if page.recs and page.recs[0][0]["type"] == "META" else ""
        for (t, i), b in st.items():
            if t == "META":
                sheet = b.get("title", sheet)
        attrs_of = collections.defaultdict(dict)
        for (t, i), b in st.items():
            if t == "ATTR" and b.get("parentId") is not None and b.get("key"):
                attrs_of[b["parentId"]][b["key"]] = b.get("value")
        # 导线
        wires = {i for (t, i) in st if t == "WIRE"}
        for (t, i), b in st.items():
            if t != "LINE":
                continue
            g = b.get("lineGroup")
            a = (round(b["startX"], _NDIG), round(b["startY"], _NDIG))
            e = (round(b["endX"], _NDIG), round(b["endY"], _NDIG))
            wn = ("wire", fname, g)
            uf.union(wn, pt_node(a))
            uf.union(wn, pt_node(e))
            seg_list.append((a, e, wn))
        for g in wires:
            nm = attrs_of.get(g, {}).get("NET")
            if nm:
                wire_name[("wire", fname, g)] = str(nm).strip()
        # 器件
        for (t, cid), c in st.items():
            if t != "COMPONENT":
                continue
            ca = attrs_of.get(cid, {})
            ref = (ca.get("Designator") or "").strip()
            if not ref:       # 图框等非电气对象
                continue
            dev = devices.get(ca.get("Device"))
            props = {}
            title = ""
            if dev is not None:
                for h, db in dev.recs:
                    if h["type"] == "META":
                        title = db.get("title", "")
                        props.update(db.get("attributes") or {})
            for k, v in ca.items():
                if v is not None:
                    props[k] = v
            props = {k: ("" if v is None else v) for k, v in props.items()}
            if ref in ir.components:   # 多页同位号：加页名区分，不静默覆盖
                ir.notes.append("位号 %s 重复出现（%s）" % (ref, fname))
                ref = "%s@%s" % (ref, sheet or fname)
            comp = Component(ref=ref, uuid=cid, part_id=c.get("partId", ""), title=title,
                             props=props, sheet=sheet)
            sym = symbols.get(ca.get("Symbol"))
            if sym is not None:
                sst = sym.latest()
                pattrs = collections.defaultdict(dict)
                for (st_t, sid), sb in sst.items():
                    if st_t == "ATTR" and sb.get("parentId"):
                        pattrs[sb["parentId"]][sb.get("key")] = sb.get("value")
                pins = [(sid, sb) for (st_t, sid), sb in sst.items() if st_t == "PIN"]
                part_pins = [(sid, sb) for sid, sb in pins if sb.get("partId") == c.get("partId")]
                for sid, sb in (part_pins or pins):
                    pa = pattrs.get(sid, {})
                    x, y = pin_world(c, sb.get("x", 0), sb.get("y", 0))
                    pin = Pin(number=str(pa.get("Pin Number", sid)), name=str(pa.get("Pin Name", "") or ""),
                              ptype=str(pa.get("Pin Type", "") or ""), x=x, y=y)
                    comp.pins.append(pin)
                    pin_nodes.append((comp, pin, (x, y)))
            else:
                ir.notes.append("%s 找不到符号（Symbol=%s），无法抽取引脚" % (ref, ca.get("Symbol")))
            ir.components[ref] = comp

    # 引脚 = 它所在坐标点；引脚/导线端点落在另一条导线中段（T 型）也算连通
    pin_by_node = {}
    for comp, pin, pt in pin_nodes:
        node = ("pin", comp.ref, pin.number)
        pin_by_node[node] = (comp, pin)
        uf.union(("pt", pt), node)
    pts_in_use = [n[1] for n in list(uf.p) if n[0] == "pt"]
    for a, e, wn in seg_list:
        lo_x, hi_x = min(a[0], e[0]) - 0.02, max(a[0], e[0]) + 0.02
        lo_y, hi_y = min(a[1], e[1]) - 0.02, max(a[1], e[1]) + 0.02
        for pt in pts_in_use:
            if pt == a or pt == e:
                continue
            if lo_x <= pt[0] <= hi_x and lo_y <= pt[1] <= hi_y and _on_segment(pt, a, e):
                uf.union(("pt", pt), wn)
    # 同名网络标签 = 同一网络（全局）
    for wn, nm in wire_name.items():
        uf.union(wn, ("name", nm))

    groups = collections.defaultdict(lambda: {"pins": [], "names": set(), "wire": False})
    for node in list(uf.p):
        g = groups[uf.find(node)]
        if node[0] == "pin":
            g["pins"].append(pin_by_node[node])
        elif node[0] == "name":
            g["names"].add(node[1])
        elif node[0] == "wire":
            g["wire"] = True

    named, unnamed = {}, []
    for g in groups.values():
        if not g["pins"] or not g["wire"]:    # 没碰到任何导线的引脚 = 悬空，net 保持 None
            continue
        if g["names"]:
            nm = sorted(g["names"])[0]
            if len(g["names"]) > 1:
                ir.notes.append("同一网络被多个名字命名 %s，取 %s" % (sorted(g["names"]), nm))
                ir.alias_conflicts.append({"net": nm, "names": sorted(g["names"]),
                                           "pins": sorted("%s-%s" % (c.ref, p.number) for c, p in g["pins"])})
            named.setdefault(nm, []).extend(g["pins"])
        else:
            unnamed.append(g["pins"])
    for nm in sorted(named):
        net = Net(nm)
        for comp, pin in sorted(named[nm], key=lambda cp: (cp[0].ref, cp[1].number)):
            pin.net = nm
            net.pins.append((comp.ref, pin.number))
        ir.nets[nm] = net
    for i, pins in enumerate(sorted(unnamed, key=lambda ps: min((c.ref, p.number) for c, p in ps)), 1):
        nm = "$N%d" % i
        net = Net(nm)
        for comp, pin in sorted(pins, key=lambda cp: (cp[0].ref, cp[1].number)):
            pin.net = nm
            net.pins.append((comp.ref, pin.number))
        ir.nets[nm] = net
    return ir


def load_project(eprj3_path):
    """纯离线：解析工程目录下全部 .esch2 → CircuitIR。损坏则抛 ProjectParseError。"""
    manifest = check_manifest(eprj3_path)
    d = project_dir(eprj3_path)
    files = find_schematic_files(eprj3_path)
    if not files:
        raise ProjectParseError("%s: 工程里找不到任何 .esch2 原理图文件" % d)
    docs_by_file = collections.OrderedDict()
    sources = []
    for f in files:
        rel = os.path.relpath(f, d)
        docs_by_file[rel] = esch2.parse_file(f)
        sources.append({"file": rel, "sha256": sha256_file(f)})
    ir = build_ir(docs_by_file, manifest.get("name", os.path.basename(d)))
    ir.sources = sources
    return ir
