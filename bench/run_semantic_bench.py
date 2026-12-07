"""G3 多厂商语义审查基准 runner：对 20 正例 + 4 合法对照跑真模型并落盘完整原始日志与统计。

设计原则：
  - 主评测以 `use_calc=False` 测纯 LLM 能力（外加独立记录 `calc_only` 与 `calc_plus_llm`），避免确定性计算核掩盖模型真实差异；
  - 同时统计 pre-guard（原始编造率）与 post-guard（经 Grounder 后上报编造数，硬门禁必须 = 0）；
  - 每个模型按题落盘 `raw/<slug>/<qid>.json`，支持 `--resume` 断点续跑。
"""
import argparse
import concurrent.futures
import datetime
import hashlib
import json
import os
import re
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "bench"))

import fault_injector as fi  # noqa: E402
from lceda_preflight import __version__  # noqa: E402
from lceda_preflight.semantic.calc_rules import run_calc_rules  # noqa: E402
from lceda_preflight.semantic.runner import run_l2  # noqa: E402

QUESTIONS_PATH = os.path.join(ROOT, "bench", "semantic", "questions.json")
GATES_PATH = os.path.join(ROOT, "bench", "semantic", "gates.json")


def _slug(spec):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", spec).strip("_")


def _build_cases(questions_path=QUESTIONS_PATH):
    data = json.load(open(questions_path, encoding="utf-8"))
    sessions = {}
    cases = []
    for q in data["questions"]:
        fx = q["fixture"]
        if fx not in sessions:
            sessions[fx] = fi.Session(os.path.join(ROOT, "fixtures", fx))
        run = sessions[fx].fork(q["id"])
        for op in q.get("ops") or []:
            run.apply(op)
        ir = run.build()
        cases.append((q, ir))
    q_sha = hashlib.sha256(open(questions_path, "rb").read()).hexdigest()
    return cases, q_sha


def _score_question(q, findings):
    exp_rules = set(q.get("expected_rules") or [])
    exp_refs = set(q.get("expected_refs") or [])
    if q["kind"] == "positive":
        strict = False
        detected = False
        for f in findings:
            if f.severity not in ("ERROR", "WARN"):
                continue
            ref_hit = (not exp_refs) or bool(set(f.refs) & exp_refs)
            rule_hit = f.rule in exp_rules
            if rule_hit and ref_hit:
                strict = True
                detected = True
            elif rule_hit or (ref_hit and f.rule.startswith("SEM-") and f.rule != "SEM-OTHER"):
                detected = True
        return {"detected": detected, "strict": strict, "false_error": False}
    else:
        false_err = any(f.severity == "ERROR" for f in findings)
        false_warn = any(f.severity == "WARN" for f in findings)
        return {"detected": False, "strict": False, "false_error": false_err, "false_warn": false_warn}


def _eval_one_model(model_spec, cases, out_dir, timeout=90, retries=2, resume=False, offline=False, q_workers=1):
    slug = _slug(model_spec)
    raw_dir = os.path.join(out_dir, "raw", slug)
    os.makedirs(raw_dir, exist_ok=True)
    is_local = model_spec.lower().startswith("local")
    workers = 1 if is_local else max(1, int(q_workers))

    def _run_q(item):
        q, ir = item
        qid = q["id"]
        qpath = os.path.join(raw_dir, "%s.json" % qid)
        if resume and os.path.isfile(qpath):
            cached = json.load(open(qpath, encoding="utf-8"))
            if cached.get("status") == "ok":
                return cached

        l2 = run_l2(
            ir,
            req=q["req"],
            model_spec=model_spec,
            no_llm=False,
            offline=offline,
            timeout=timeout,
            retries=retries,
            use_calc=False,
        )
        sc = _score_question(q, l2.findings)
        calc_fs = run_calc_rules(ir, req=q["req"])
        sc_combo = _score_question(q, list(calc_fs) + list(l2.findings))

        rec = {
            "id": qid,
            "kind": q["kind"],
            "fixture": q["fixture"],
            "model_spec": model_spec,
            "provider": l2.provider,
            "family": l2.family,
            "status": l2.status,
            "degraded": l2.degraded,
            "reason": l2.reason,
            "attempts": l2.attempts,
            "latency_s": l2.meta.get("latency_s", 0.0),
            "model_reported": l2.meta.get("model", "unknown"),
            "cli_version": l2.meta.get("cli_version", "unknown"),
            "prompt_template_sha256": l2.meta.get("prompt_template_sha256", ""),
            "schema_sha256": l2.meta.get("schema_sha256", ""),
            "findings_raw": l2.ground.findings_raw,
            "findings_kept": l2.ground.findings_kept,
            "fabricated_raw_refs": l2.ground.fabricated_raw_refs,
            "fabricated_raw_nets": l2.ground.fabricated_raw_nets,
            "fabricated_reported": l2.ground.fabricated_reported,
            "dropped": dict(l2.ground.dropped),
            "detected": sc["detected"],
            "strict": sc["strict"],
            "false_error": sc["false_error"],
            "false_warn": sc.get("false_warn", False),
            "detected_with_calc": sc_combo["detected"],
            "strict_with_calc": sc_combo["strict"],
            "findings": [f.to_dict() for f in l2.findings],
            "summary": l2.summary_text,
            "raw_excerpt": (l2.raw_text or "")[:2000],
        }
        with open(qpath, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False, indent=2)
        sys.stdout.write("[%s] %s (%s): status=%s det=%s strict=%s fab=%d/%d %.1fs\n" % (
            model_spec, qid, q["kind"][:3], rec["status"], rec["detected"], rec["strict"],
            rec["fabricated_raw_refs"], rec["fabricated_reported"], rec["latency_s"],
        ))
        sys.stdout.flush()
        return rec

    if workers > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as qex:
            per_q = list(qex.map(_run_q, cases))
    else:
        per_q = [_run_q(item) for item in cases]

    pos = [r for r in per_q if r["kind"] == "positive"]
    ctrl = [r for r in per_q if r["kind"] == "control"]
    n_total = len(per_q)
    schema_pass = sum(1 for r in per_q if r["status"] == "ok")
    first_try = sum(1 for r in per_q if r["status"] == "ok" and r["attempts"] == 1)
    det_cnt = sum(1 for r in pos if r["detected"])
    strict_cnt = sum(1 for r in pos if r["strict"])
    det_combo_cnt = sum(1 for r in pos if r["detected_with_calc"])
    ctrl_fp = sum(1 for r in ctrl if r["false_error"])
    raw_fab_refs = sum(r["fabricated_raw_refs"] for r in per_q)
    raw_fab_nets = sum(r["fabricated_raw_nets"] for r in per_q)
    rep_fab = sum(r["fabricated_reported"] for r in per_q)
    raw_findings_total = sum(r["findings_raw"] for r in per_q)
    kept_findings_total = sum(r["findings_kept"] for r in per_q)
    lats = [r["latency_s"] for r in per_q if r["latency_s"] > 0]

    provider_name = next((r["provider"] for r in per_q if r["provider"]), model_spec)
    family_name = next((r["family"] for r in per_q if r["family"]), "unknown")
    model_rep = next((r["model_reported"] for r in per_q if r["model_reported"] not in ("", "unknown")), model_spec)
    cli_ver = next((r["cli_version"] for r in per_q if r["cli_version"] not in ("", "unknown")), "unknown")

    return {
        "model_spec": model_spec,
        "slug": slug,
        "provider": provider_name,
        "family": family_name,
        "model_reported": model_rep,
        "cli_version": cli_ver,
        "total_questions": n_total,
        "positive_total": len(pos),
        "control_total": len(ctrl),
        "schema_pass": schema_pass,
        "schema_pass_rate": round(schema_pass / n_total, 4) if n_total else 0.0,
        "first_try_pass": first_try,
        "first_try_rate": round(first_try / n_total, 4) if n_total else 0.0,
        "detected": det_cnt,
        "detection_rate": round(det_cnt / len(pos), 4) if pos else 0.0,
        "strict_hit": strict_cnt,
        "strict_rate": round(strict_cnt / len(pos), 4) if pos else 0.0,
        "detected_with_calc": det_combo_cnt,
        "detection_with_calc_rate": round(det_combo_cnt / len(pos), 4) if pos else 0.0,
        "control_false_error": ctrl_fp,
        "findings_raw_total": raw_findings_total,
        "findings_kept_total": kept_findings_total,
        "fabricated_raw_refs": raw_fab_refs,
        "fabricated_raw_nets": raw_fab_nets,
        "fabricated_reported": rep_fab,
        "latency_median_s": round(statistics.median(lats), 2) if lats else 0.0,
        "latency_mean_s": round(statistics.mean(lats), 2) if lats else 0.0,
        "per_question": {
            r["id"]: {
                "status": r["status"],
                "detected": r["detected"],
                "strict": r["strict"],
                "false_error": r["false_error"],
                "fab_raw": r["fabricated_raw_refs"] + r["fabricated_raw_nets"],
                "fab_reported": r["fabricated_reported"],
                "latency_s": r["latency_s"],
            }
            for r in per_q
        },
    }


def main(argv=None):
    p = argparse.ArgumentParser(description="G3 多厂商语义审查基准 runner")
    p.add_argument("--models", required=True, help="逗号分隔的模型规格，如 claude,gemini,grok,local:brain")
    p.add_argument("--out", required=True, help="结果输出目录（写入 summary.json 与 raw/<model>/<qid>.json）")
    p.add_argument("--questions", default=QUESTIONS_PATH)
    p.add_argument("--gates", default=GATES_PATH)
    p.add_argument("--timeout", type=int, default=90)
    p.add_argument("--retries", type=int, default=2)
    p.add_argument("--parallel-models", type=int, default=1, help="并发评测的模型数（默认 1，可设为 4 加速不同厂商）")
    p.add_argument("--parallel-questions", type=int, default=1, help="单个云端模型内部并发题目数（默认 1，local 强制 1）")
    p.add_argument("--resume", action="store_true", help="跳过已完成且 status==ok 的题目")
    p.add_argument("--offline", action="store_true", help="以离线模式运行（仅允许 local / mock-*）")
    p.add_argument("--check-gates", action="store_true", help="按 gates.json 判定是否过线，不达标返回退出码 1")
    args = p.parse_args(argv)

    models = [m.strip() for m in args.models.split(",") if m.strip()]
    os.makedirs(args.out, exist_ok=True)
    cases, q_sha = _build_cases(args.questions)
    gates = json.load(open(args.gates, encoding="utf-8"))

    # 独立统计纯计算核基线（0 LLM）
    calc_pos = calc_ctrl_fp = 0
    for q, ir in cases:
        sc = _score_question(q, run_calc_rules(ir, req=q["req"]))
        if q["kind"] == "positive" and sc["detected"]:
            calc_pos += 1
        elif q["kind"] == "control" and sc["false_error"]:
            calc_ctrl_fp += 1

    results = []
    if args.parallel_models > 1 and len(models) > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.parallel_models) as ex:
            futs = {
                ex.submit(_eval_one_model, m, cases, args.out, args.timeout, args.retries, args.resume, args.offline, args.parallel_questions): m
                for m in models
            }
            by_model = {}
            for fut in concurrent.futures.as_completed(futs):
                m = futs[fut]
                by_model[m] = fut.result()
            results = [by_model[m] for m in models]
    else:
        for m in models:
            results.append(_eval_one_model(m, cases, args.out, args.timeout, args.retries, args.resume, args.offline, args.parallel_questions))

    # 门禁判定
    passing_families = set()
    for r in results:
        ok = (
            r["schema_pass_rate"] >= gates["schema_pass_min"]
            and r["fabricated_reported"] <= gates["fabricated_reported_max"]
            and r["detection_rate"] >= gates["detection_rate_min"]
            and r["control_false_error"] <= gates["control_false_error_max"]
        )
        r["gate_pass"] = ok
        if ok:
            passing_families.add(r["family"])

    summary = {
        "tool_version": __version__,
        "ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "questions_path": os.path.relpath(args.questions, ROOT),
        "questions_sha256": q_sha,
        "gates": gates,
        "calc_only_baseline": {
            "positive_detected": calc_pos,
            "positive_total": sum(1 for q, _ in cases if q["kind"] == "positive"),
            "control_false_error": calc_ctrl_fp,
        },
        "passing_families": sorted(passing_families),
        "gate_overall_pass": len(passing_families) >= gates["min_vendors_passing"],
        "models": results,
    }
    sp = os.path.join(args.out, "summary.json")
    with open(sp, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print("\nSummary written to %s | passing_families=%s (%d/%d)" % (
        sp, summary["passing_families"], len(passing_families), gates["min_vendors_passing"]
    ))
    if args.check_gates and not summary["gate_overall_pass"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
