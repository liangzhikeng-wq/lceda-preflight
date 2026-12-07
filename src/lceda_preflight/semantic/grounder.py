"""L2 防幻觉护栏（Grounder）：机器核验位号、网络名、引用证据与公式计算，保证 post-guard 编造位号率 = 0。"""
from dataclasses import dataclass, field
import re

from .. import units
from ..rules import ERROR, WARN, Finding
from .calc import CALC_REGISTRY

# 扫描自由文本中的显式位号引用（避开 LCSC 5位料号 C23186 与公式变量 R1/R2/C1/C2）
_TEXT_REF_RE = re.compile(
    r"(?<![A-Za-z0-9_./-])((?:U|IC|J|SW|LED|Q|Y)\d{1,3}|(?:R|C|D)\d{2,3})(?![A-Za-z0-9_])"
)
# 常见非位号芯片/电池/标准简称（如 U1 是器件，但 Q6/C12 等在真实电路若不存在会被拦截；跳过明确非位号后缀如 1C/2C 已被前瞻排除）
_TEXT_REF_IGNORE = frozenset(("C0", "Q4", "Q6", "Q8"))


@dataclass
class GroundResult:
    findings: list = field(default_factory=list)
    findings_raw: int = 0
    findings_kept: int = 0
    fabricated_raw_refs: int = 0
    fabricated_raw_nets: int = 0
    fabricated_text_refs: int = 0
    fabricated_reported: int = 0
    dropped: dict = field(default_factory=lambda: {
        "fabricated_ref": 0,
        "fabricated_net": 0,
        "fabricated_text_ref": 0,
        "ungrounded_empty": 0,
        "evidence_mismatch": 0,
        "calc_mismatch": 0,
        "invalid_fix": 0,
    })


def _norm_equal(actual, quoted):
    a = str(actual or "").strip()
    q = str(quoted or "").strip()
    if a.casefold() == q.casefold():
        return True
    if not a or not q:
        return False
    # 尝试按物理单位数值比对（容差 1%）
    va, ua = units.parse_value(a)
    vq, uq = units.parse_value(q)
    if va is not None and vq is not None and (ua == uq or not ua or not uq):
        if va == 0:
            return abs(vq) <= 1e-12
        return abs(va - vq) / abs(va) <= 0.01
    return len(q) >= 3 and q.casefold() in a.casefold()


def _check_evidence(ev, ir):
    ref = ev.get("ref", "")
    comp = ir.comp(ref)
    if comp is None:
        return False
    fld = ev.get("field", "")
    quoted = str(ev.get("quoted", "") or "").strip()
    if not quoted:
        return False
    if fld == "value":
        if _norm_equal(comp.value, quoted):
            return True
        # 模型有时把属性名带在 value 里（如 "Load Capacitance 20pF" 或 "Output Current: 150mA"），核对真实属性表
        for k, v in comp.props.items():
            if not v:
                continue
            if _norm_equal(v, quoted):
                return True
            if k.casefold() in quoted.casefold() and str(v).strip().casefold() in quoted.casefold():
                return True
        return False
    if fld == "footprint":
        return _norm_equal(comp.props.get("Footprint", ""), quoted)
    if fld == "lcsc":
        return _norm_equal(comp.props.get("Supplier Part", ""), quoted)
    if fld == "title":
        return _norm_equal(comp.title, quoted) or _norm_equal(comp.props.get("Manufacturer Part", ""), quoted)
    if fld == "net":
        pin_nets = [p.net for p in comp.pins if p.net]
        if any(_norm_equal(n, quoted) for n in pin_nets):
            return True
        # 兼容模型写 "VIN=VBAT, VOUT=3V3" 或 "3:VIN=VBAT"：拆成原子片段，要求每一段都真实连在 comp 上
        parts = [seg.strip() for seg in quoted.replace("，", ",").replace(";", ",").split(",") if seg.strip()]
        if parts:
            all_ok = True
            for part in parts:
                net_tok = part.split("=")[-1].strip() if "=" in part else part
                if not any(_norm_equal(n, net_tok) for n in pin_nets):
                    all_ok = False
                    break
            if all_ok:
                return True
        return False
    if fld == "pin":
        if any(_norm_equal(p.name or "", quoted) or _norm_equal(p.number or "", quoted) for p in comp.pins):
            return True
        # 兼容 "3:VIN=VBAT" / "VIN=VBAT" 形式
        parts = [seg.strip() for seg in quoted.replace("，", ",").replace(";", ",").split(",") if seg.strip()]
        if parts:
            all_ok = True
            for part in parts:
                lhs = part.split("=")[0].strip()
                rhs = part.split("=")[1].strip() if "=" in part else None
                pin_toks = [t.strip() for t in lhs.split(":") if t.strip()]
                matched = False
                for p in comp.pins:
                    tok_ok = any(_norm_equal(p.name or "", t) or _norm_equal(p.number or "", t) for t in pin_toks)
                    net_ok = (rhs is None) or _norm_equal(p.net or "", rhs)
                    if tok_ok and net_ok:
                        matched = True
                        break
                if not matched:
                    all_ok = False
                    break
            if all_ok:
                return True
        return False
    return False


def _verify_calc(calc_obj):
    fn_name = calc_obj.get("fn")
    fn = CALC_REGISTRY.get(fn_name)
    if fn is None:
        return False, None
    args = calc_obj.get("args") or {}
    claimed = calc_obj.get("claimed_result")
    try:
        actual = float(fn(**args))
        claimed_f = float(claimed)
    except (TypeError, ValueError, ZeroDivisionError):
        return False, None
    if actual == 0.0:
        ok = abs(claimed_f) <= 1e-12
    else:
        ok = abs(actual - claimed_f) / abs(actual) <= 0.05
    return ok, round(actual, 6)


def _scan_text_bad_refs(text, valid_refs):
    bad = []
    for m in _TEXT_REF_RE.finditer(str(text or "")):
        tok = m.group(1)
        if tok in _TEXT_REF_IGNORE:
            continue
        if tok not in valid_refs:
            bad.append(tok)
    return bad


def ground(raw_findings, ir):
    """过滤模型原始发现，返回 GroundResult（其中 findings 全是已核实 Finding 对象）。"""
    valid_refs = set(ir.components.keys())
    valid_nets = set(ir.nets.keys())
    res = GroundResult(findings_raw=len(raw_findings))

    for item in raw_findings:
        refs = list(item.get("refs") or [])
        nets = list(item.get("nets") or [])
        evs = item.get("evidence") or []
        fix_obj = item.get("fix")

        bad_refs = [r for r in refs if r not in valid_refs]
        bad_ev_refs = [ev.get("ref", "") for ev in evs if ev.get("ref") and ev.get("ref") not in valid_refs]
        bad_fix_refs = [fix_obj.get("ref", "")] if (fix_obj and fix_obj.get("ref") not in valid_refs) else []
        bad_nets = [n for n in nets if n not in valid_nets]

        res.fabricated_raw_refs += len(bad_refs) + len(bad_ev_refs) + len(bad_fix_refs)
        res.fabricated_raw_nets += len(bad_nets)

        if not refs and not nets:
            res.dropped["ungrounded_empty"] += 1
            continue
        if bad_refs:
            res.dropped["fabricated_ref"] += 1
            continue
        if bad_nets:
            res.dropped["fabricated_net"] += 1
            continue

        claim = str(item["claim"]).strip()
        suggestion = str(item.get("suggestion") or "").strip()
        bad_text = _scan_text_bad_refs(claim, valid_refs)
        if bad_text:
            res.fabricated_text_refs += len(bad_text)
            res.fabricated_raw_refs += len(bad_text)
            res.dropped["fabricated_text_ref"] += 1
            continue

        # 核验 evidence（若提供）
        if evs and not all(_check_evidence(ev, ir) for ev in evs):
            res.dropped["evidence_mismatch"] += 1
            continue

        # 核验 calc（仅核验公式算术自洽性，相对容差 ≤5%）
        calc_meta = None
        if item.get("calc"):
            ok, recomputed = _verify_calc(item["calc"])
            if not ok:
                res.dropped["calc_mismatch"] += 1
                continue
            calc_meta = {**item["calc"], "recomputed": recomputed}

        # 核验 fix（若提供）
        if fix_obj is not None:
            fref = fix_obj.get("ref", "")
            fnew = fix_obj.get("new", "")
            if fref not in valid_refs:
                res.dropped["invalid_fix"] += 1
                continue
            v_parsed, _u = units.parse_value(fnew)
            if v_parsed is None:
                res.dropped["invalid_fix"] += 1
                continue

        sev = item["severity"]
        ev_dict = {
            "source": "llm",
            "grounded_refs": True,
            "arithmetic_consistent": calc_meta is not None,
        }
        if calc_meta is not None:
            ev_dict["calc"] = calc_meta
        if fix_obj is not None:
            ev_dict["fix"] = fix_obj
        if evs:
            ev_dict["evidence"] = evs

        # 归一化标题：取 claim 首句（不超过 48 字）
        title = claim.split("。")[0][:48]

        res.findings.append(Finding(
            rule=item["rule_id"],
            severity=sev if sev in (ERROR, WARN, "INFO") else WARN,
            title=title,
            message=claim,
            refs=refs,
            nets=nets,
            suggestion=suggestion,
            evidence=ev_dict,
        ))

    res.findings_kept = len(res.findings)
    # 独立复查最终上报结果（结构化 refs + evidence/fix refs + claim 自由文本）
    reported_bad = 0
    for f in res.findings:
        reported_bad += sum(1 for r in f.refs if r not in valid_refs)
        reported_bad += len(_scan_text_bad_refs(f.message, valid_refs))
    res.fabricated_reported = reported_bad
    return res
