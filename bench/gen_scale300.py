"""生成 G5 TC-09 300+ 器件合法 .eprj3 规模测试工程（fixtures/scale300/）。

原理：完整保留 fixtures/tp4056 的全部 SYMBOL/FOOTPRINT/DEVICE/BLOB 文档段，
仅在 SCH_PAGE 文档段内将有效电路图元（COMPONENT/WIRE/LINE/ATTR）按网格平移复制 26 份（12×26=312 器件），
重映射 id/parentId/lineGroup/Designator/局部网名，保证 100% 通过 lceda-pro format validate 与 IR 0 ERROR。
"""
import copy
import json
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_FIXTURE = os.path.join(ROOT, "fixtures", "tp4056")
OUT_DIR = os.path.join(ROOT, "fixtures", "scale300")


def _split(line):
    h, sep, rest = line.partition("||")
    head = json.loads(h)
    if not sep:
        return head, None
    b = rest[:-1] if rest.endswith("|") else rest
    return head, (json.loads(b) if b.strip() else {})


def _emit(head, body):
    def j(o):
        return json.dumps(o, ensure_ascii=False, separators=(",", ":"))
    if body is None:
        return j(head)
    return j(head) + "||" + j(body) + "|"


def generate(copies=26, out_dir=OUT_DIR):
    if os.path.exists(out_dir):
        shutil.rmtree(out_dir)
    shutil.copytree(SRC_FIXTURE, out_dir)
    os.replace(os.path.join(out_dir, "tp4056.eprj3"), os.path.join(out_dir, "scale300.eprj3"))

    eprj_path = os.path.join(out_dir, "scale300.eprj3")
    eprj_txt = open(eprj_path, encoding="utf-8").read().replace("tp4056", "scale300")
    open(eprj_path, "w", encoding="utf-8").write(eprj_txt)

    esch_path = os.path.join(out_dir, "sch", "Schematic1", "P1.esch2")
    raw_lines = [ln.rstrip("\r\n") for ln in open(esch_path, encoding="utf-8") if ln.strip()]

    # 找到最后一个 DOCHEAD（SCH_PAGE）起点，前面的全部文档段原样保留
    sch_start = None
    for idx, ln in enumerate(raw_lines):
        h, b = _split(ln)
        if h.get("type") == "DOCHEAD" and (b or {}).get("docType") == "SCH_PAGE":
            sch_start = idx
    if sch_start is None:
        raise RuntimeError("未找到 SCH_PAGE 文档段")

    prefix_lines = list(raw_lines[:sch_start])
    sch_lines = raw_lines[sch_start:]

    # 解析 SCH_PAGE 内的原始记录：先保留原文（第 0 份），再对活跃的 COMPONENT/WIRE/LINE/ATTR 克隆 copies-1 份
    latest_order = []
    latest_map = {}
    max_ticket = 0
    for ln in sch_lines:
        h, b = _split(ln)
        t = h.get("ticket")
        if isinstance(t, int) and t > max_ticket:
            max_ticket = t
        if h.get("type") in ("DOCHEAD", "META", "CANVAS"):
            continue
        key = (h.get("type"), h.get("id"))
        if key not in latest_map:
            latest_order.append(key)
        latest_map[key] = (h, b)

    clone_types = frozenset(("COMPONENT", "WIRE", "LINE", "ATTR"))
    base_clone = [latest_map[k] for k in latest_order if latest_map[k][1] and latest_map[k][0].get("type") in clone_types]
    # 收集被复制对象的 id 集合（跳过不属于任何被复制对象的页级 ATTR）
    base_ids = {h["id"] for h, _b in base_clone if h.get("type") in ("COMPONENT", "WIRE", "LINE")}
    base_clone = [
        (h, b) for h, b in base_clone
        if h.get("type") != "ATTR" or b.get("parentId") in base_ids
    ]

    out_lines = prefix_lines + list(sch_lines)
    global_nets = frozenset(("GND", "VBUS", "VBAT", "3V3", "5V"))
    ticket = max_ticket + 10

    for k in range(1, copies):
        col = k % 5
        row = k // 5
        dx = col * 1400
        dy = row * 900
        id_map = {}
        for h, _b in base_clone:
            old_id = h.get("id")
            if old_id is not None and old_id not in id_map:
                id_map[old_id] = "%s_g%02d" % (old_id, k)

        for h, b in base_clone:
            nh = copy.deepcopy(h)
            nb = copy.deepcopy(b)
            ticket += 1
            nh["ticket"] = ticket
            if nh.get("id") in id_map:
                nh["id"] = id_map[nh["id"]]
            if "parentId" in nb and nb["parentId"] in id_map:
                nb["parentId"] = id_map[nb["parentId"]]
            if "lineGroup" in nb and nb["lineGroup"] in id_map:
                nb["lineGroup"] = id_map[nb["lineGroup"]]
            for xk in ("x", "startX", "endX"):
                if isinstance(nb.get(xk), (int, float)):
                    nb[xk] = nb[xk] + dx
            for yk in ("y", "startY", "endY"):
                if isinstance(nb.get(yk), (int, float)):
                    nb[yk] = nb[yk] + dy
            if nh.get("type") == "ATTR":
                akey = nb.get("key")
                aval = nb.get("value")
                if akey == "Designator" and isinstance(aval, str) and aval:
                    m = re.match(r"^([A-Za-z]+)(\d+)$", aval)
                    nb["value"] = "%s%d" % (m.group(1), int(m.group(2)) + k * 20) if m else "%s_%d" % (aval, k)
                elif akey == "Unique ID" and isinstance(aval, str) and aval:
                    nb["value"] = "%s_g%02d" % (aval, k)
                elif akey == "NET" and isinstance(aval, str) and aval and aval not in global_nets:
                    nb["value"] = "%s_G%02d" % (aval, k)
            out_lines.append(_emit(nh, nb))

    open(esch_path, "w", encoding="utf-8").write("\n".join(out_lines) + "\n")
    return out_dir


def main():
    out = generate()
    sys.path.insert(0, os.path.join(ROOT, "src"))
    from lceda_preflight.ir import load_project
    ir = load_project(out)
    print("Generated %s: components=%d nets=%d pins=%d" % (
        out, len(ir.components), len(ir.nets), sum(len(c.pins) for c in ir.components.values()),
    ))


if __name__ == "__main__":
    main()
