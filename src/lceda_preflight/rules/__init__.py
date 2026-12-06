"""确定性规则引擎：R01–R13。

每条规则 = 一个 `fn(ir) -> [Finding]` 的纯函数，用 `@rule` 登记。规则只读 IR，不改工程。
一条规则崩溃不能拖垮整次检查：run_rules 会把异常转成一条 WARN 并继续。
"""
import collections
from dataclasses import dataclass, field

ERROR = "ERROR"
WARN = "WARN"
_ORDER = {ERROR: 0, WARN: 1}


@dataclass
class Finding:
    rule: str
    severity: str
    title: str
    message: str
    refs: list = field(default_factory=list)
    nets: list = field(default_factory=list)
    suggestion: str = ""
    evidence: dict = field(default_factory=dict)

    def to_dict(self):
        return {"rule": self.rule, "severity": self.severity, "title": self.title,
                "message": self.message, "refs": list(self.refs), "nets": list(self.nets),
                "suggestion": self.suggestion, "evidence": self.evidence}


@dataclass
class RuleSpec:
    id: str
    name: str
    severity: str          # 该规则可能给出的最高级别
    source: str            # 依据（数据手册/标准）
    func: object = None


RULES = collections.OrderedDict()


def rule(rule_id, name, severity, source):
    def deco(fn):
        RULES[rule_id] = RuleSpec(rule_id, name, severity, source, fn)
        return fn
    return deco


def run_rules(ir, only=None):
    """返回 (findings, rules_run)。only = 规则 id 集合（None = 全部）。"""
    findings, ran = [], []
    for rid in sorted(RULES):
        if only and rid not in only:
            continue
        spec = RULES[rid]
        ran.append(rid)
        try:
            findings.extend(spec.func(ir) or [])
        except Exception as exc:  # noqa: BLE001  单条规则崩溃不拖垮整体
            findings.append(Finding(rid, WARN, "规则执行异常（%s）" % spec.name,
                                    "规则 %s 内部出错：%s: %s。其余规则不受影响，请把这个工程反馈给开发者。"
                                    % (rid, type(exc).__name__, exc),
                                    evidence={"internal_error": True}))
    findings.sort(key=lambda f: (_ORDER.get(f.severity, 9), f.rule, ",".join(f.refs), ",".join(f.nets)))
    return findings, ran


# 登记规则（import 即注册），再按编号排序，保证 `preflight rules` 与报告顺序稳定
from . import usb, power, signals, bom, pairs  # noqa: E402,F401

for _k in sorted(RULES):
    RULES.move_to_end(_k)
