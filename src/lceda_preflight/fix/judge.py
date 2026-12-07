"""L3 自动修复验收裁判（纯函数，无 IO）：比对修复前后 6 项硬指标决定放行或回滚。"""
from collections import Counter
from dataclasses import dataclass, field

_DRC_ERROR_TYPES = frozenset(("error", "err", "fatal", "fatalerror"))


def extract_drc_error_counter(drc_val):
    """提取客户端 DRC 中 error/fatalError 级条目的多重集合 Counter（排除 warn 如 ATTRMATCHCODE/CHECKFLOATPIN）。

    None 表示 DRC 未成功返回，调用方必须单独拦截而非当成 0 错误。
    """
    c = Counter()
    if drc_val is None:
        return c
    if isinstance(drc_val, bool):
        if not drc_val:
            c[("bool", "false")] += 1
        return c
    if isinstance(drc_val, int):
        if drc_val > 0:
            c[("int", "count")] += drc_val
        return c
    if isinstance(drc_val, list):
        for item in drc_val:
            if isinstance(item, dict):
                kind = str(item.get("type") or item.get("severity") or "error").strip().lower()
                if kind not in _DRC_ERROR_TYPES:
                    continue
                rule = str(item.get("rule") or item.get("code") or "DRC")
                prims = item.get("primitives")
                if isinstance(prims, list) and prims:
                    for pr in prims:
                        if isinstance(pr, dict):
                            sig = (kind, rule, str(pr.get("designator") or pr.get("name") or pr.get("primitiveId") or ""))
                        else:
                            sig = (kind, rule, str(pr))
                        c[sig] += 1
                else:
                    c[(kind, rule, str(item.get("message") or ""))] += 1
            else:
                c[("raw", str(item))] += 1
        return c
    if isinstance(drc_val, dict):
        if "errors" in drc_val and isinstance(drc_val["errors"], list):
            for e in drc_val["errors"]:
                c[("error", str(e))] += 1
            return c
        if "errorCount" in drc_val and isinstance(drc_val["errorCount"], int) and drc_val["errorCount"] > 0:
            c[("errorCount", "total")] += drc_val["errorCount"]
            return c
        if "problems" in drc_val and isinstance(drc_val["problems"], list):
            for p in drc_val["problems"]:
                kind = str(p.get("type") or p.get("severity") or "error").strip().lower()
                if kind in _DRC_ERROR_TYPES:
                    c[(kind, str(p.get("code") or p.get("rule") or ""), str(p.get("message") or ""))] += 1
            return c
        if drc_val.get("ok") is False:
            c[("dict", "ok=false")] += 1
    return c


def count_drc_errors(drc_val):
    """兼容接口：返回客户端 DRC 中 error/fatalError 级条目总数。"""
    return sum(extract_drc_error_counter(drc_val).values())


def _finding_sig(f):
    return (f.rule, f.severity, tuple(sorted(f.refs)), tuple(sorted(f.nets)), f.title)


@dataclass
class JudgeResult:
    passed: bool
    orig_unchanged: bool
    validate_ok: bool
    crosscheck_ok: bool
    drc_before_errors: int
    drc_after_errors: int
    new_drc_errors: int
    before_total: int
    after_total: int
    before_errors: int
    after_errors: int
    targets_resolved: bool
    new_l1_errors: int
    reasons: list = field(default_factory=list)

    def to_dict(self):
        return {
            "passed": self.passed,
            "orig_unchanged": self.orig_unchanged,
            "validate_ok": self.validate_ok,
            "crosscheck_ok": self.crosscheck_ok,
            "drc_before_errors": self.drc_before_errors,
            "drc_after_errors": self.drc_after_errors,
            "new_drc_errors": self.new_drc_errors,
            "before_total": self.before_total,
            "after_total": self.after_total,
            "before_errors": self.before_errors,
            "after_errors": self.after_errors,
            "targets_resolved": self.targets_resolved,
            "new_l1_errors": self.new_l1_errors,
            "reasons": list(self.reasons),
        }


def evaluate_fix(plan, before_findings, after_findings, *,
                 orig_unchanged, validate_ok, crosscheck_ok,
                 drc_before=None, drc_after=None, require_drc=True):
    """6 项硬指标全绿才放行；任一失败则触发自动回滚与退出码 4。"""
    reasons = []
    drc_missing = require_drc and (drc_before is None or drc_after is None)
    cb = extract_drc_error_counter(drc_before)
    ca = extract_drc_error_counter(drc_after)
    drc_b = sum(cb.values())
    drc_a = sum(ca.values())
    # 按集合差算新增 DRC 错误：即使 1 个旧错消失同时 1 个新错出现，也会判 new_drc > 0
    new_drc = sum((ca - cb).values())

    before_errs = [f for f in before_findings if f.severity == "ERROR"]
    after_errs = [f for f in after_findings if f.severity == "ERROR"]
    before_err_sigs = {_finding_sig(f) for f in before_errs}
    new_err_list = [f for f in after_errs if _finding_sig(f) not in before_err_sigs]
    new_l1_errors = len(new_err_list)

    # 校验每个 plan action 对应的目标缺陷在修复后已消失（当 af.nets 为空如 R11 时按 ref 重叠即判未消失）
    targets_resolved = True
    for act in plan.get("actions") or []:
        rule = act["rule"]
        trefs = set(act.get("target_refs") or [])
        tnets = set(act.get("target_nets") or [])
        for af in after_findings:
            if af.rule != rule:
                continue
            ref_overlap = (not trefs) or bool(set(af.refs) & trefs)
            if tnets and af.nets:
                net_overlap = bool(set(af.nets) & tnets)
            else:
                net_overlap = True
            if ref_overlap and net_overlap:
                targets_resolved = False
                reasons.append("目标缺陷仍存在：[%s] %s（refs=%s, nets=%s）"
                               % (af.rule, af.title, af.refs, af.nets))
                break

    if not orig_unchanged:
        reasons.append("原工程目录 SHA256 发生变化")
    if not validate_ok:
        reasons.append("修复后副本未通过 format validate")
    if not crosscheck_ok:
        reasons.append("修复后副本 IR 与客户端网表交叉校验不一致")
    if drc_missing:
        reasons.append("缺少客户端 DRC 校验结果（drc_before/drc_after 为 None）")
    if new_drc > 0:
        reasons.append("客户端 DRC 新增 %d 个错误（前 %d → 后 %d）" % (new_drc, drc_b, drc_a))
    if new_l1_errors > 0:
        reasons.append("修复后引入 %d 个新的 ERROR：%s"
                       % (new_l1_errors, ", ".join("%s:%s" % (f.rule, f.title) for f in new_err_list[:3])))
    if len(after_findings) >= len(before_findings) and len(after_errs) >= len(before_errs):
        reasons.append("修复后问题总数未下降（前 %d 条 / %d ERROR → 后 %d 条 / %d ERROR）"
                       % (len(before_findings), len(before_errs), len(after_findings), len(after_errs)))

    passed = (
        orig_unchanged
        and validate_ok
        and crosscheck_ok
        and (not drc_missing)
        and new_drc == 0
        and targets_resolved
        and new_l1_errors == 0
        and (len(after_findings) < len(before_findings) or len(after_errs) < len(before_errs))
    )
    return JudgeResult(
        passed=passed,
        orig_unchanged=orig_unchanged,
        validate_ok=validate_ok,
        crosscheck_ok=crosscheck_ok,
        drc_before_errors=drc_b,
        drc_after_errors=drc_a,
        new_drc_errors=new_drc,
        before_total=len(before_findings),
        after_total=len(after_findings),
        before_errors=len(before_errs),
        after_errors=len(after_errs),
        targets_resolved=targets_resolved,
        new_l1_errors=new_l1_errors,
        reasons=reasons,
    )
