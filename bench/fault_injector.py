"""故障注入引擎：只读原工程，在内存里的原理图文本末尾「追加几行」来造故障。

原理（规格书 F2 §2.1）：`.esch2` 是一行一条记录的流水账，同一个 (type, id) 后写的盖掉先写的，
空体行 `{头}|||` 等于删除（墓碑）。所以任何故障都能写成「在原文后面追加若干行」，原文一个字节都不用动。
注入后的文本交给真解析器（esch2.parse_text）→ 真连通计算（ir.build_ir）→ 真规则，测的是整条真链路。

红线：本文件只读盘、不落盘。临时副本（tempcopy / dump）的落盘代码全在 run_bench.py 里。

已知限制（如实）：只支持「每只脚一根短线 + 线上挂 NET 标签」的画法（demo555 如此）。
引脚直连长导线、总线、跨页端口没验证过，遇到就抛 InjectError，不猜、不静默跳过。
"""
import collections
import copy
import hashlib
import json
import math
import os
import re

from lceda_preflight import esch2
from lceda_preflight import ir as _ir

ALIAS_LEN = 20          # ALIAS 延长段的长度（画布单位）
_TOL = 0.011            # 与 ir._on_segment 的默认容差一致

# 选择器「到地的电容」用的地网判断。故意不 import 被测规则里的 helpers：量尺不能跟着被测对象一起变。
_GND_RE = re.compile(r"^(?:[ADPSC]?GND\w*|GROUND|VSS\w*|0V)$", re.I)


class InjectError(Exception):
    """题目配置有问题（找不到引脚、落点撞线、改动超出声明）。出现即整轮退出码 2，不算漏检。"""


# ------------------------------------------------------------------ 单行拆/拼
def _split(line):
    """与 esch2.parse_text 同一套拆法：'<头>||<体>|' → (head, body)；空体（墓碑）→ {}。"""
    head_s, sep, rest = line.partition("||")
    head = json.loads(head_s)
    if not sep:
        return head, {}
    body_s = rest[:-1] if rest.endswith("|") else rest
    return head, (json.loads(body_s) if body_s.strip() else {})


def _emit(head, body):
    """body=None → 墓碑 '{...}|||'（与客户端自己写的墓碑同一格式）。"""
    def j(o):
        return json.dumps(o, ensure_ascii=False, separators=(",", ":"))
    return j(head) + "||" + (j(body) + "|" if body is not None else "|")


# ------------------------------------------------------------------ 几何
def _pt(x, y):
    return (round(x, _ir._NDIG), round(y, _ir._NDIG))


def _on(p, seg):
    return _ir._on_segment(p, seg[0], seg[1])


def _same_pt(p, q):
    return abs(p[0] - q[0]) <= _TOL and abs(p[1] - q[1]) <= _TOL


def _orient(p, q, r):
    return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])


def _joined(s1, s2):
    """两条线段在 build_ir 眼里算不算连通：一方端点落在另一方上。"""
    return _on(s1[0], s2) or _on(s1[1], s2) or _on(s2[0], s1) or _on(s2[1], s1)


def _collide(s1, s2):
    """新画的线段不许碰现有线段：端点相触或中段交叉都算撞。"""
    if _joined(s1, s2):
        return True
    d1, d2 = _orient(s2[0], s2[1], s1[0]), _orient(s2[0], s2[1], s1[1])
    d3, d4 = _orient(s1[0], s1[1], s2[0]), _orient(s1[0], s1[1], s2[1])
    eps = 1e-9
    if min(abs(d1), abs(d2), abs(d3), abs(d4)) <= eps:
        return False
    return ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0))


def _segs(lines):
    return [(_pt(b["startX"], b["startY"]), _pt(b["endX"], b["endY"])) for _h, b in lines]


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


# ------------------------------------------------------------------ 视图（文本 → 索引 + IR）
class _Page:
    __slots__ = ("fname", "start", "end", "comps", "children", "attrs_of", "wires", "lines_of_wire")


class _View:
    """某一份文本（干净的或注入后的）的索引 + 真 IR。只读。"""

    def __init__(self, files, name, head_cache):
        self.files = files
        self.pages = []
        self.max_ticket = 0
        docs_by_file = collections.OrderedDict()
        for fname, lines in files.items():
            docs = esch2.parse_text("\n".join(lines), fname)
            docs_by_file[fname] = docs
            starts = []
            for i, raw in enumerate(lines):
                ln = raw.rstrip("\r")
                if not ln.strip():
                    continue
                head = head_cache.get(ln)
                if head is None:
                    head = head_cache[ln] = _split(ln)[0]
                t = head.get("ticket")
                if _is_num(t) and t > self.max_ticket:
                    self.max_ticket = int(t)
                if head.get("type") == "DOCHEAD":
                    starts.append(i)
            if len(starts) != len(docs):
                raise InjectError("%s: DOCHEAD 行数 %d 与解析出的文档数 %d 对不上" % (fname, len(starts), len(docs)))
            for i, doc in enumerate(docs):
                if doc.doc_type != "SCH_PAGE":
                    continue
                end = starts[i + 1] if i + 1 < len(starts) else len(lines)
                self.pages.append(self._index(fname, starts[i], end, doc))
        self.ir = _ir.build_ir(docs_by_file, name)
        self._page_of_cid = collections.defaultdict(list)
        for pg in self.pages:
            for cid in pg.comps:
                self._page_of_cid[cid].append(pg)

    @staticmethod
    def _index(fname, start, end, doc):
        pg = _Page()
        pg.fname, pg.start, pg.end = fname, start, end
        state = {}
        for h, b in doc.recs:
            state[(h["type"], h["id"])] = (h, b)
        live = {k: v for k, v in state.items() if v[1]}       # 与 Doc.latest() 同口径：墓碑剔除
        pg.comps, pg.wires = {}, {}
        pg.children = collections.defaultdict(list)            # parentId → [(head, body)]，含没有 key 的
        pg.attrs_of = collections.defaultdict(dict)            # parentId → key → (head, body)
        pg.lines_of_wire = collections.defaultdict(list)
        for (t, i), hb in live.items():
            b = hb[1]
            if t == "COMPONENT":
                pg.comps[i] = hb
            elif t == "WIRE":
                pg.wires[i] = hb
            elif t == "LINE":
                pg.lines_of_wire[b.get("lineGroup")].append(hb)
            elif t == "ATTR" and b.get("parentId") is not None:
                pg.children[b["parentId"]].append(hb)
                if b.get("key"):
                    pg.attrs_of[b["parentId"]][b["key"]] = hb
        return pg

    # ---------- 定位 ----------
    def page_of(self, comp):
        pgs = self._page_of_cid.get(comp.uuid, [])
        if len(pgs) != 1:
            raise InjectError("器件 %s 在 %d 个原理图页里找到，期望恰好 1 个" % (comp.ref, len(pgs)))
        return pgs[0]

    def page_pins(self, page):
        """该页上全部 (位号, 引脚号, 坐标)。"""
        out = []
        for c in self.ir.components.values():
            if c.uuid in page.comps and self._page_of_cid[c.uuid] == [page]:
                for p in c.pins:
                    out.append((c.ref, p.number, (p.x, p.y)))
        return out

    def comp(self, ref):
        if not isinstance(ref, str) or not ref:
            raise InjectError("位号写法不对：%r" % (ref,))
        c = self.ir.comp(ref)
        if c is None:
            raise InjectError("没有器件 %s" % ref)
        return c

    def pin(self, pin_spec):
        if not isinstance(pin_spec, str) or "." not in pin_spec:
            raise InjectError("引脚写法不对（应为 位号.引脚号）：%r" % (pin_spec,))
        ref, num = pin_spec.split(".", 1)
        comp = self.comp(ref)
        pin = comp.pin(num)
        if pin is None:
            raise InjectError("%s 没有引脚 %s" % (ref, num))
        return comp, pin

    def wires_at(self, page, pt):
        return [wid for wid, ls in page.lines_of_wire.items() if any(_on(pt, s) for s in _segs(ls))]

    def locate(self, pin_spec):
        """'R1.2' → 这只脚上的那根短线。找到 0 根或多于 1 根一律报错，不猜。"""
        comp, pin = self.pin(pin_spec)
        page = self.page_of(comp)
        pt = (pin.x, pin.y)
        hit = self.wires_at(page, pt)
        if len(hit) != 1:
            raise InjectError("%s 上找到 %d 根线，期望恰好 1 根" % (pin_spec, len(hit)))
        wid = hit[0]
        if wid not in page.wires:
            raise InjectError("%s 的线段没有对应的 WIRE 记录（lineGroup=%r）" % (pin_spec, wid))
        return {"spec": pin_spec, "ref": comp.ref, "num": pin.number, "page": page, "wid": wid, "pt": pt,
                "lines": page.lines_of_wire[wid], "net_attr": page.attrs_of.get(wid, {}).get("NET")}

    def assert_private(self, loc, what):
        """这根线只许连着这一只脚：碰到别的引脚或别的线，动它就会连带改到别人。"""
        page, mine = loc["page"], _segs(loc["lines"])
        for ref, num, pt in self.page_pins(page):
            if (ref, num) != (loc["ref"], loc["num"]) and any(_on(pt, s) for s in mine):
                raise InjectError("%s：%s 的线还连着 %s.%s，%s 会连带改到它" % (what, loc["spec"], ref, num, what))
        for wid, ls in page.lines_of_wire.items():
            if wid != loc["wid"] and any(_joined(a, b) for a in mine for b in _segs(ls)):
                raise InjectError("%s：%s 的线还接着另一根线，%s 会连带改到别处" % (what, loc["spec"], what))

    def far_end(self, loc):
        """短线上不挨着引脚的那一头：返回 (远端点, 延长方向单位向量, 远端所在 LINE 记录)。"""
        deg = collections.Counter()
        segs = _segs(loc["lines"])
        for a, b in segs:
            deg[a] += 1
            deg[b] += 1
        ends = [p for p, n in deg.items() if n == 1 and not _same_pt(p, loc["pt"])]
        if len(ends) != 1:
            raise InjectError("%s 的线有 %d 个远端，期望恰好 1 个（不是简单短线）" % (loc["spec"], len(ends)))
        far = ends[0]
        for (a, b), rec in zip(segs, loc["lines"]):
            if far in (a, b):
                other = b if far == a else a
                n = math.hypot(far[0] - other[0], far[1] - other[1])
                if n <= _TOL:
                    break
                return far, ((far[0] - other[0]) / n, (far[1] - other[1]) / n), rec
        raise InjectError("%s 的线长度为 0，定不了延长方向" % loc["spec"])

    def assert_free(self, page, new_segs, new_pts, what, ignore_wire=None, shared=None):
        """新画的线段/引脚落点不许碰到现有的引脚和线（shared = 故意共用的那个接点）。"""
        pins = self.page_pins(page)
        for s in new_segs:
            for ref, num, pt in pins:
                if _on(pt, s):
                    raise InjectError("%s：新线段撞到引脚 %s.%s" % (what, ref, num))
        for wid, ls in page.lines_of_wire.items():
            for old in _segs(ls):
                for s in new_segs:
                    if wid == ignore_wire:
                        other_end = s[1] if shared is not None and _same_pt(s[0], shared) else s[0]
                        if _on(other_end, old):
                            raise InjectError("%s：新线段落回原线上" % what)
                    elif _collide(s, old):
                        raise InjectError("%s：新线段撞到现有导线" % what)
                for pt in new_pts:
                    if _on(pt, old):
                        raise InjectError("%s：新引脚落在现有导线上" % what)
        for pt in new_pts:
            for ref, num, old in pins:
                if _same_pt(pt, old):
                    raise InjectError("%s：新引脚与 %s.%s 重合" % (what, ref, num))


# ------------------------------------------------------------------ Session / Mutation
class Session:
    """一套 fixture 的只读内存视图。一题一个 fork，互不污染。"""

    def __init__(self, eprj3_path):
        manifest = _ir.check_manifest(eprj3_path)
        self.eprj3 = os.path.abspath(str(eprj3_path))
        self.root = _ir.project_dir(eprj3_path)
        paths = _ir.find_schematic_files(eprj3_path)        # 与 ir.load_project 走同一条路
        if not paths:
            raise InjectError("%s: 工程里找不到任何 .esch2 原理图文件" % self.root)
        self.files = collections.OrderedDict()
        for p in paths:
            rel = os.path.relpath(p, self.root)
            with open(p, "r", encoding="utf-8", newline="") as f:
                text = f.read()
            lines = text.split("\n")                          # 禁用 splitlines()：要能原样往返
            if "\n".join(lines) != text:
                raise InjectError("%s: 文本无法原样往返" % rel)
            mem, disk = esch2.parse_text(text, rel), esch2.parse_file(p)
            if [(d.head, d.recs) for d in mem] != [(d.head, d.recs) for d in disk]:
                raise InjectError("%s: 内存解析与文件解析结果不一致" % rel)
            self.files[rel] = lines
        self.name = manifest.get("name", os.path.basename(self.root))
        self._head_cache = {}
        self._clean = _View(self.files, self.name, self._head_cache)

    @property
    def clean_ir(self):
        """未注入的 IR（缓存）。只读，别改它。"""
        return self._clean.ir

    def fork(self, salt):
        """salt = 题目 id，用来生成确定性的新记录 id。"""
        return Mutation(self, str(salt))


_OPS = {
    "CUT": ({"pin"}, set()),
    "NETSET": ({"pin", "net"}, set()),
    "ATTR": ({"ref", "key", "value"}, set()),
    "VAL": ({"ref", "value"}, set()),
    "DEL": ({"ref"}, {"with_stubs"}),
    "CLONE": ({"ref", "new_ref", "dx", "dy", "nets"}, set()),
    "ALIAS": ({"pin", "net"}, set()),
}

_SELECTORS = {
    "resistor_on_net": {"net"},
    "cap_on_pin": {"pin"},
    "pin_by_name": {"ref", "name"},
    "far_pin": {"of", "near_net"},
    "series_resistor_of_led": {"led"},
    "led_signal_pin": {"led"},
    "any_pin_on_net": {"net"},
}


class Mutation:
    def __init__(self, session, salt):
        self.session = session
        self.salt = salt
        self.files = collections.OrderedDict((k, list(v)) for k, v in session.files.items())
        self.appended = collections.OrderedDict()       # fname → 追加了几行
        self.resolved = {"refs": [], "pins": []}        # 选择器解析出的目标（给 touch 占位符用）
        self._seq = 0
        self._ticket = session._clean.max_ticket
        self._cache = session._clean

    # ---------- 基础 ----------
    def _view(self):
        if self._cache is None:
            self._cache = _View(self.files, self.session.name, self.session._head_cache)
        return self._cache

    def _new_id(self):
        self._seq += 1
        return "fi" + hashlib.sha1(("%s|%d" % (self.salt, self._seq)).encode("utf-8")).hexdigest()[:12]

    def _head(self, rtype, rid):
        self._ticket += 1
        return {"type": rtype, "ticket": self._ticket, "id": rid}

    def _tomb(self, rec):
        return (self._head(rec[0]["type"], rec[0]["id"]), None)

    def _append(self, page, recs):
        """把记录追加到目标页文档区间的末尾（区间末尾若是空行，插在空行之前）。"""
        lines = self.files[page.fname]
        pos = page.end
        while pos - 1 > page.start and not lines[pos - 1].strip():
            pos -= 1
        lines[pos:pos] = [_emit(h, b) for h, b in recs]
        self.appended[page.fname] = self.appended.get(page.fname, 0) + len(recs)
        self._cache = None

    def text(self, fname):
        """注入后的完整文本。"""
        if fname not in self.files:
            raise InjectError("工程里没有文件 %s" % fname)
        return "\n".join(self.files[fname])

    def changed_files(self):
        return list(self.appended)

    def build(self):
        """→ 注入后的 CircuitIR（走真解析器 + 真连通计算）。"""
        return self._view().ir

    # ---------- 选择器（一律在干净 IR 上解析成唯一目标） ----------
    def _ref(self, x):
        if isinstance(x, dict):
            got = self._select(x)
            if "." in got:
                raise InjectError("选择器 %s 给的是引脚，这里要的是器件" % x.get("select"))
            return got
        return x

    def _pin(self, x):
        if isinstance(x, dict):
            got = self._select(x)
            if "." not in got:
                raise InjectError("选择器 %s 给的是器件，这里要的是引脚" % x.get("select"))
            return got
        return x

    @staticmethod
    def _one(cands, what):
        cands = sorted(set(cands))
        if len(cands) != 1:
            raise InjectError("选择器 %s 解析出 %d 个目标 %s，期望恰好 1 个" % (what, len(cands), cands))
        return cands[0]

    def _select(self, sel):
        kind = sel.get("select")
        if kind not in _SELECTORS:
            raise InjectError("未知选择器 %r" % (kind,))
        if set(sel) - {"select"} != _SELECTORS[kind]:
            raise InjectError("选择器 %s 的字段应为 %s，实际 %s"
                              % (kind, sorted(_SELECTORS[kind]), sorted(set(sel) - {"select"})))
        clean = self.session._clean
        cir = clean.ir

        def two_pin(prefix, net):
            if net not in cir.nets:
                raise InjectError("选择器 %s：没有网络 %s" % (kind, net))
            return [c.ref for c, _p in cir.net_pins(net) if c.prefix == prefix and len(c.pins) == 2]

        def series_r(led_ref):
            led = clean.comp(led_ref)
            nets = {p.net for p in led.pins if p.net and not _GND_RE.match(p.net)}
            return led, self._one([r for n in nets for r in two_pin("R", n) if r != led.ref], kind)

        if kind == "resistor_on_net":
            got = self._one(two_pin("R", sel["net"]), kind)
        elif kind == "cap_on_pin":
            _c, pin = clean.pin(self._pin(sel["pin"]))
            if not pin.net:
                raise InjectError("选择器 cap_on_pin：引脚悬空，没有网络")
            cands = []
            for ref in two_pin("C", pin.net):
                others = [p for p in cir.comp(ref).pins if p.net != pin.net]
                if len(others) == 1 and others[0].net and _GND_RE.match(others[0].net):
                    cands.append(ref)
            got = self._one(cands, kind)
        elif kind == "pin_by_name":
            comp = clean.comp(self._ref(sel["ref"]))
            want = str(sel["name"]).strip().upper()
            got = self._one(["%s.%s" % (comp.ref, p.number) for p in comp.pins if p.name.strip().upper() == want], kind)
        elif kind == "far_pin":
            comp = clean.comp(self._ref(sel["of"]))
            if not any(p.net == sel["near_net"] for p in comp.pins):
                raise InjectError("选择器 far_pin：%s 没有脚在 %s 上" % (comp.ref, sel["near_net"]))
            got = self._one(["%s.%s" % (comp.ref, p.number) for p in comp.pins if p.net != sel["near_net"]], kind)
        elif kind == "series_resistor_of_led":
            got = series_r(self._ref(sel["led"]))[1]
        elif kind == "led_signal_pin":
            led, r = series_r(self._ref(sel["led"]))
            shared = {p.net for p in cir.comp(r).pins if p.net}
            got = self._one(["%s.%s" % (led.ref, p.number) for p in led.pins if p.net in shared], kind)
        else:   # any_pin_on_net：按 (位号, 引脚号) 排序后第一只「短线能干净定位」的脚
            if sel["net"] not in cir.nets:
                raise InjectError("选择器 any_pin_on_net：没有网络 %s" % sel["net"])
            got = None
            for ref, num in sorted(cir.nets[sel["net"]].pins):
                try:
                    clean.far_end(clean.locate("%s.%s" % (ref, num)))
                except InjectError:
                    continue
                got = "%s.%s" % (ref, num)
                break
            if got is None:
                raise InjectError("选择器 any_pin_on_net：%s 上没有能定位短线的引脚" % sel["net"])
        self.resolved["pins" if "." in got else "refs"].append(got)
        return got

    # ---------- 六个原语 ----------
    def apply(self, op):
        """op 是题库里的一个 dict。未知 op、缺字段、多余字段一律报错（防手滑写错键名被默默忽略）。"""
        if not isinstance(op, dict) or op.get("op") not in _OPS:
            raise InjectError("未知注入步骤 %r" % (op.get("op") if isinstance(op, dict) else op,))
        need, opt = _OPS[op["op"]]
        keys = set(op) - {"op"}
        if not need <= keys or keys - need - opt:
            raise InjectError("%s 的字段应为 %s（可选 %s），实际 %s" % (op["op"], sorted(need), sorted(opt), sorted(keys)))
        k = op["op"]
        if k == "CUT":
            self.cut(op["pin"])
        elif k == "NETSET":
            self.netset(op["pin"], op["net"])
        elif k == "ATTR":
            self.attr(op["ref"], op["key"], op["value"])
        elif k == "VAL":
            self.attr(op["ref"], "Value", op["value"])
        elif k == "DEL":
            self.delete(op["ref"], op.get("with_stubs", False))
        elif k == "CLONE":
            self.clone(op["ref"], op["new_ref"], op["dx"], op["dy"], op["nets"])
        else:
            self.alias(op["pin"], op["net"])

    @staticmethod
    def _net_name(net):
        if not isinstance(net, str) or not net.strip() or net != net.strip():
            raise InjectError("网络名写法不对：%r" % (net,))
        return net

    def _stub_tombs(self, loc):
        page, wid = loc["page"], loc["wid"]
        return [self._tomb(page.wires[wid])] + [self._tomb(r) for r in loc["lines"]] + \
               [self._tomb(r) for r in page.children.get(wid, [])]

    def cut(self, pin):
        """引脚断开：墓碑掉这只脚的短线（WIRE、全部 LINE、线上的标签）。"""
        v = self._view()
        loc = v.locate(self._pin(pin))
        v.assert_private(loc, "CUT")
        self._append(loc["page"], self._stub_tombs(loc))

    def netset(self, pin, net):
        """错接网络：改这只脚短线上 NET 标签的值。"""
        net = self._net_name(net)
        v = self._view()
        loc = v.locate(self._pin(pin))
        v.assert_private(loc, "NETSET")
        if loc["net_attr"] is None:
            raise InjectError("NETSET：%s 的线上没有 NET 标签（改用 ALIAS 或扩展引擎）" % loc["spec"])
        h, b = loc["net_attr"]
        nb = copy.deepcopy(b)
        nb["value"] = net
        self._append(loc["page"], [(self._head("ATTR", h["id"]), nb)])

    def attr(self, ref, key, value):
        """改/加器件实例属性（阻值、耐压、封装、料号…）。VAL 就是 key="Value" 的别名。"""
        if not isinstance(key, str) or not key or key == "Designator":
            raise InjectError("ATTR：属性名不对 %r（改位号请用 CLONE/DEL）" % (key,))
        if not isinstance(value, str):
            raise InjectError("ATTR：属性值必须是字符串，实际 %r" % (value,))
        v = self._view()
        comp = v.comp(self._ref(ref))
        page = v.page_of(comp)
        have = page.attrs_of.get(comp.uuid, {})
        if key in have:
            h, b = have[key]
            nb = copy.deepcopy(b)
            nb["value"] = value
            rec = (self._head("ATTR", h["id"]), nb)
        else:
            nb = copy.deepcopy(have["Designator"][1])     # 能按位号找到它，Designator 一定在
            nb.update({"key": key, "value": value, "keyVisible": False, "valueVisible": False})
            rec = (self._head("ATTR", self._new_id()), nb)
        self._append(page, [rec])

    def delete(self, ref, with_stubs=False):
        """删器件：墓碑掉 COMPONENT 及其全部子属性；with_stubs=True 时连各脚短线一起删。"""
        if not isinstance(with_stubs, bool):
            raise InjectError("DEL：with_stubs 必须是 true/false")
        v = self._view()
        comp = v.comp(self._ref(ref))
        page = v.page_of(comp)
        recs = [self._tomb(page.comps[comp.uuid])] + [self._tomb(r) for r in page.children.get(comp.uuid, [])]
        if with_stubs:
            seen = set()
            for p in comp.pins:
                spec = "%s.%s" % (comp.ref, p.number)
                if not v.wires_at(page, (p.x, p.y)):
                    continue                              # 这只脚本来就没接线
                loc = v.locate(spec)
                v.assert_private(loc, "DEL(with_stubs)")
                if loc["wid"] not in seen:
                    seen.add(loc["wid"])
                    recs += self._stub_tombs(loc)
        self._append(page, recs)

    def clone(self, ref, new_ref, dx, dy, nets):
        """多并一个器件：复制器件 + 子属性 + 各脚短线，整体平移，全部换新 id，NET 按 nets 改。"""
        if not isinstance(new_ref, str) or not re.match(r"^[A-Za-z]+\d+$", new_ref):
            raise InjectError("CLONE：新位号写法不对 %r" % (new_ref,))
        if not (_is_num(dx) and _is_num(dy)):
            raise InjectError("CLONE：dx/dy 必须是数字")
        if not isinstance(nets, dict):
            raise InjectError("CLONE：nets 必须是 {引脚号: 网络名}")
        v = self._view()
        comp = v.comp(self._ref(ref))
        if v.ir.comp(new_ref) is not None:
            raise InjectError("CLONE：位号 %s 已存在" % new_ref)
        page = v.page_of(comp)
        unknown = sorted(set(nets) - {p.number for p in comp.pins})
        if unknown:
            raise InjectError("CLONE：%s 没有引脚 %s" % (comp.ref, unknown))

        def shifted(body, parent):
            nb = copy.deepcopy(body)
            nb["parentId"] = parent
            if _is_num(nb.get("x")):
                nb["x"] += dx
            if _is_num(nb.get("y")):
                nb["y"] += dy
            return nb

        new_cid = self._new_id()
        cb = copy.deepcopy(page.comps[comp.uuid][1])
        cb["x"], cb["y"] = (cb.get("x") or 0) + dx, (cb.get("y") or 0) + dy
        recs = [(self._head("COMPONENT", new_cid), cb)]
        for _h, b in page.children.get(comp.uuid, []):
            nb = shifted(b, new_cid)
            if nb.get("key") == "Designator":
                nb["value"] = new_ref
            recs.append((self._head("ATTR", self._new_id()), nb))
        new_segs, new_pts = [], []
        for p in comp.pins:
            spec = "%s.%s" % (comp.ref, p.number)
            new_pts.append(_pt(p.x + dx, p.y + dy))
            if not v.wires_at(page, (p.x, p.y)):
                if p.number in nets:
                    raise InjectError("CLONE：%s 没接线，没法给它指定网络" % spec)
                continue
            loc = v.locate(spec)
            v.assert_private(loc, "CLONE")
            if p.number not in nets:
                raise InjectError("CLONE：必须给有线的引脚 %s 指定网络名（不猜）" % spec)
            if loc["net_attr"] is None:
                raise InjectError("CLONE：%s 的线上没有 NET 标签" % spec)
            new_wid = self._new_id()
            recs.append((self._head("WIRE", new_wid), copy.deepcopy(page.wires[loc["wid"]][1])))
            for _h, lb in loc["lines"]:
                nl = copy.deepcopy(lb)
                nl["lineGroup"] = new_wid
                nl["startX"], nl["endX"] = nl["startX"] + dx, nl["endX"] + dx
                nl["startY"], nl["endY"] = nl["startY"] + dy, nl["endY"] + dy
                new_segs.append((_pt(nl["startX"], nl["startY"]), _pt(nl["endX"], nl["endY"])))
                recs.append((self._head("LINE", self._new_id()), nl))
            for _h, ab in page.children.get(loc["wid"], []):
                na = shifted(ab, new_wid)
                if na.get("key") == "NET":
                    na["value"] = self._net_name(nets[p.number])
                recs.append((self._head("ATTR", self._new_id()), na))
        v.assert_free(page, new_segs, new_pts, "CLONE")
        self._append(page, recs)

    def alias(self, pin, net):
        """同一根线两个名字：在短线远端再接一小段新线，挂上另一个 NET 标签。"""
        net = self._net_name(net)
        v = self._view()
        loc = v.locate(self._pin(pin))
        page = loc["page"]
        far, (ux, uy), far_line = v.far_end(loc)
        end = _pt(far[0] + ALIAS_LEN * ux, far[1] + ALIAS_LEN * uy)
        v.assert_free(page, [(far, end)], [], "ALIAS", ignore_wire=loc["wid"], shared=far)
        tmpl = loc["net_attr"]
        if tmpl is None:
            raise InjectError("ALIAS：%s 的线上没有 NET 标签可作模板" % loc["spec"])
        new_wid = self._new_id()
        lb = copy.deepcopy(far_line[1])
        lb.update({"lineGroup": new_wid, "startX": far[0], "startY": far[1], "endX": end[0], "endY": end[1]})
        ab = copy.deepcopy(tmpl[1])
        ab.update({"parentId": new_wid, "value": net, "x": end[0], "y": end[1]})
        self._append(page, [(self._head("WIRE", new_wid), copy.deepcopy(page.wires[loc["wid"]][1])),
                            (self._head("LINE", self._new_id()), lb),
                            (self._head("ATTR", self._new_id()), ab)])

    # ---------- 护栏②：改动范围 ----------
    def diff(self):
        """与干净 IR 的差异：
        {"pins_changed": {"R2.2": ("GND", "VBUS")}, "comps_removed": [...], "comps_added": [...],
         "props_changed": {"R1": ["Value"]}, "aliases_changed": [["GND", "VBAT"]]}
        aliases_changed = 一张网被贴了多个不同名字的情况有变（引脚的网名可能没变，但规则看得见）。"""
        a, b = self.session.clean_ir, self.build()
        out = {"pins_changed": {}, "comps_removed": sorted(set(a.components) - set(b.components)),
               "comps_added": sorted(set(b.components) - set(a.components)), "props_changed": {}}
        ka, kb = ({(tuple(c["names"]), tuple(c["pins"])) for c in ir.alias_conflicts} for ir in (a, b))
        out["aliases_changed"] = [list(n) for n in sorted({names for names, _pins in ka ^ kb})]
        for ref in a.components:
            if ref not in b.components:
                continue
            ca, cb = a.components[ref], b.components[ref]
            na = {p.number: p.net for p in ca.pins}
            nb = {p.number: p.net for p in cb.pins}
            for num in sorted(set(na) | set(nb)):
                if na.get(num) != nb.get(num):
                    out["pins_changed"]["%s.%s" % (ref, num)] = (na.get(num), nb.get(num))
            keys = sorted(k for k in set(ca.props) | set(cb.props) if ca.props.get(k) != cb.props.get(k))
            if keys:
                out["props_changed"][ref] = keys
        return out

    def diff_is_empty(self):
        return not any(self.diff().values())

    def _expand_refs(self, token, whole):
        if "?" not in token:
            return [token]
        if not token.endswith("?") or not token[:-1].isalpha():
            raise InjectError("touch 占位符写法不对：%r" % whole)
        pref = token[:-1].upper()
        got = sorted({r for r in self.resolved["refs"] if re.match(r"[A-Za-z]+", r).group(0).upper() == pref})
        if not got:
            raise InjectError("touch 占位符 %r 没有对应的选择器解析结果" % whole)
        return got

    def allowed(self, touch):
        """把题目的 touch 声明（含 R? / D1.? 占位符）展开成允许变化的集合。"""
        if not isinstance(touch, list):
            raise InjectError("touch 必须是数组")
        out = {"pins": set(), "removed": set(), "added": set(), "props": set(), "nets": set()}
        for tok in touch:
            if not isinstance(tok, str) or not tok:
                raise InjectError("touch 里的条目必须是非空字符串：%r" % (tok,))
            if tok.startswith("*net:"):
                out["nets"].add(tok[5:])
            elif tok[0] in "+-":
                out["added" if tok[0] == "+" else "removed"].update(self._expand_refs(tok[1:], tok))
            elif "#" in tok:
                ref, key = tok.split("#", 1)
                out["props"].update((r, key) for r in self._expand_refs(ref, tok))
            elif "." in tok:
                ref, num = tok.split(".", 1)
                refs = self._expand_refs(ref, tok)
                if num == "?":
                    got = [p for p in self.resolved["pins"] if p.split(".", 1)[0] in refs]
                    if not got:
                        raise InjectError("touch 占位符 %r 没有对应的选择器解析结果" % tok)
                    out["pins"].update(got)
                else:
                    out["pins"].update("%s.%s" % (r, num) for r in refs)
            else:
                raise InjectError("touch 条目看不懂：%r" % tok)
        return out

    def check_touch(self, touch):
        """差异里出现 touch 之外的任何东西 → 报错；声明了要变却没变（注入没生效）→ 也报错。返回差异。"""
        ok = self.allowed(touch)
        d = self.diff()
        bad = []
        for spec, (old, new) in d["pins_changed"].items():
            if spec not in ok["pins"] and old not in ok["nets"] and new not in ok["nets"]:
                bad.append("引脚 %s：%s → %s" % (spec, old, new))
        bad += ["网络多名 %s" % "/".join(n) for n in d["aliases_changed"] if not set(n) & ok["nets"]]
        bad += ["器件被删 %s" % r for r in d["comps_removed"] if r not in ok["removed"]]
        bad += ["器件新增 %s" % r for r in d["comps_added"] if r not in ok["added"]]
        bad += ["属性 %s#%s" % (r, k) for r, ks in d["props_changed"].items() for k in ks if (r, k) not in ok["props"]]
        if bad:
            raise InjectError("改动超出 touch 声明：" + "；".join(bad))
        if touch and not any(d.values()):
            raise InjectError("注入没生效：电路与干净工程没有任何差异")
        return d
