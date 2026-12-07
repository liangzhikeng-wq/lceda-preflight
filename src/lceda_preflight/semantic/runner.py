"""L2 语义审查执行器：计算核 + 多厂商 LLM 重试/降级 + 防幻觉 Grounder + 复现元数据。"""
from dataclasses import dataclass, field
import datetime
import hashlib
import json
import os
import platform
import subprocess

from .. import __version__
from .calc_rules import run_calc_rules
from .grounder import GroundResult, ground
from .prompt import extract_json, render_prompt
from .providers import resolve_provider
from .schema import validate
from .summary import build_summary

_PKG_SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "llm_findings.schema.json")
_REPO_SCHEMA_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
    "schemas", "llm_findings.schema.json",
)


def _load_schema():
    path = _PKG_SCHEMA_PATH if os.path.isfile(_PKG_SCHEMA_PATH) else _REPO_SCHEMA_PATH
    raw = open(path, "rb").read()
    return json.loads(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest()


def _git_sha():
    try:
        root = os.path.dirname(os.path.dirname(_REPO_SCHEMA_PATH))
        return subprocess.check_output(["git", "-C", root, "rev-parse", "--short", "HEAD"],
                                       stderr=subprocess.DEVNULL, text=True, timeout=2).strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


@dataclass
class L2Result:
    findings: list = field(default_factory=list)
    llm_enabled: bool = False
    degraded: bool = False
    status: str = "skipped"           # skipped | ok | degraded
    reason: str = ""
    provider: str = ""
    family: str = ""
    summary_text: str = ""
    attempts: int = 0
    raw_text: str = ""
    ground: GroundResult = field(default_factory=GroundResult)
    meta: dict = field(default_factory=dict)

    def to_dict(self):
        return {
            "enabled": self.llm_enabled,
            "status": self.status,
            "degraded": self.degraded,
            "reason": self.reason,
            "provider": self.provider,
            "family": self.family,
            "attempts": self.attempts,
            "summary": self.summary_text,
            "findings_raw": self.ground.findings_raw,
            "findings_kept": self.ground.findings_kept,
            "fabricated_raw_refs": self.ground.fabricated_raw_refs,
            "fabricated_raw_nets": self.ground.fabricated_raw_nets,
            "fabricated_reported": self.ground.fabricated_reported,
            "dropped": dict(self.ground.dropped),
            "meta": dict(self.meta),
        }


def _merge_findings(calc_findings, llm_findings):
    """合并确定性计算核发现与 LLM 发现；同 (rule, refs交集) 标记 confirmed_by_calc=True。"""
    merged = list(calc_findings)
    calc_index = [(f.rule, set(f.refs), f) for f in calc_findings]
    for lf in llm_findings:
        lrefs = set(lf.refs)
        hit = None
        for r_id, c_refs, cf in calc_index:
            if r_id == lf.rule and (c_refs & lrefs or not c_refs):
                hit = cf
                break
        if hit is not None:
            hit.evidence["confirmed_by_llm"] = True
            lf.evidence["confirmed_by_calc"] = True
        else:
            merged.append(lf)
    return merged


def run_l2(ir, req=None, model_spec=None, no_llm=False, offline=False,
           timeout=90, retries=2, use_calc=True, provider_obj=None):
    """执行 L2 语义审查，返回 L2Result。绝不抛未处理异常导致规则层崩溃。"""
    calc_findings = run_calc_rules(ir, req=req) if use_calc else []
    # 安全默认：仅当显式指定 --model（或注入 provider_obj）时才调用 LLM；单传 --req 不静默发云端
    want_llm = (not no_llm) and (bool(model_spec) or provider_obj is not None)
    if not want_llm:
        return L2Result(findings=calc_findings, llm_enabled=False, status="skipped")

    res = L2Result(findings=list(calc_findings), llm_enabled=True)
    try:
        prov = provider_obj if provider_obj is not None else resolve_provider(model_spec or "auto", offline=offline)
    except Exception as exc:
        res.status = "degraded"
        res.degraded = True
        res.reason = str(exc)
        return res

    if prov is None:
        res.status = "degraded"
        res.degraded = True
        res.reason = "未找到可用的 %s LLM 通道，已降级为仅规则层" % ("离线本地" if offline else "已配置")
        return res

    res.provider = prov.name
    res.family = prov.family
    try:
        ok_avail, why_avail = prov.available()
    except Exception as exc:
        ok_avail, why_avail = False, str(exc)
    if not ok_avail:
        res.status = "degraded"
        res.degraded = True
        res.reason = "模型通道不可用：%s" % why_avail
        return res

    try:
        schema_obj, schema_sha = _load_schema()
        summary = build_summary(ir, req=req)
        prompt, tpl_sha = render_prompt(summary, req=req, retry_error=None)
        prompt_sha = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    except Exception as exc:
        res.status = "degraded"
        res.degraded = True
        res.reason = "L2 初始化失败（已降级保留 L1 结果）：%s" % str(exc)[:240]
        return res

    last_err = ""
    last_raw = ""
    last_model = "cli-default"
    total_latency = 0.0
    parsed_obj = None

    for attempt in range(1, max(0, int(retries)) + 2):
        res.attempts = attempt
        try:
            raw = prov.complete(prompt, timeout=timeout)
        except Exception as exc:
            last_err = "provider 异常: %s" % str(exc)[:200]
            prompt, _ = render_prompt(summary, req=req, retry_error=last_err)
            continue
        total_latency += raw.latency_s
        last_raw = raw.text or ""
        last_model = raw.model_reported or "cli-default"
        if raw.rc != 0 or not last_raw.strip():
            last_err = raw.error or ("provider exited with rc=%d" % raw.rc)
            prompt, _ = render_prompt(summary, req=req, retry_error=last_err)
            continue
        try:
            obj = extract_json(last_raw)
        except ValueError as exc:
            last_err = "JSON 提取失败: %s" % exc
            prompt, _ = render_prompt(summary, req=req, retry_error=last_err)
            continue
        errs = validate(obj, schema_obj)
        if not errs:
            parsed_obj = obj
            break
        last_err = "; ".join(errs[:5])
        prompt, _ = render_prompt(summary, req=req, retry_error=last_err)

    res.raw_text = last_raw
    res.meta = {
        "tool_version": __version__,
        "git_sha": _git_sha(),
        "provider": prov.name,
        "family": prov.family,
        "model": last_model,
        "cli_version": prov.cli_version(),
        "prompt_template_sha256": tpl_sha,
        "prompt_sha256": prompt_sha,
        "schema_sha256": schema_sha,
        "temperature": 0 if prov.name in ("local", "openai_compat") else "cli-default",
        "attempts": res.attempts,
        "latency_s": round(total_latency, 3),
        "ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "os": platform.system().lower(),
    }

    if parsed_obj is None:
        res.status = "degraded"
        res.degraded = True
        res.reason = "LLM 经过 %d 次尝试仍未通过校验：%s" % (res.attempts, last_err[:240])
        return res

    gr = ground(parsed_obj.get("findings") or [], ir)
    res.ground = gr
    res.summary_text = str(parsed_obj.get("summary") or "")
    res.status = "ok"
    res.degraded = False
    res.findings = _merge_findings(calc_findings, gr.findings)
    return res
