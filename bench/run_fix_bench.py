"""G4 副本自动修复闭环真实客户端基准（20 正常题 F1–F5 + 2 回滚题 RB-01/RB-02）。"""
import argparse
import collections
import datetime
import io
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from lceda_preflight import EXIT_FIX_FAIL, EXIT_OK, __version__  # noqa: E402
from lceda_preflight.cli import main as cli_main  # noqa: E402
from lceda_preflight.cli_bridge import LcedaClient, tree_hashes  # noqa: E402

CASES_PATH = os.path.join(ROOT, "bench", "fix", "cases.json")
MUTATE_JS = os.path.join(ROOT, "bench", "fix", "mutate_copy.js")


def _count_alive_cli_sessions(client):
    _rc, j, _out = client._call(["session", "list"], 30)
    if not j or not j.get("ok"):
        return -1
    return sum(1 for s in (j.get("value") or []) if s.get("origin") == "cli" and s.get("status") == "alive")


def _prepare_fault_copy(client, fx_dir, mutations, dst_dir):
    shutil.copytree(fx_dir, dst_dir)
    if not mutations:
        return
    manifest = next(fn for fn in sorted(os.listdir(dst_dir)) if fn.endswith(".eprj3"))
    sid = client.open_headless(os.path.join(dst_dir, manifest))
    try:
        client.invoke_file(sid, MUTATE_JS, {"mutations": mutations}, timeout_ms=120000)
    finally:
        client.close(sid)
        client.close_all_mine()


def _render_md(summary):
    lines = [
        "# G4 副本自动修复闭环实测报告（`make bench-fix`）",
        "",
        "> 本文件由 `bench/run_fix_bench.py` 从 `bench/results/fix-v040/summary.json` 自动生成。",
        "",
        "## 1. 门禁汇总",
        "",
        "- **评测时间**：`%s`" % summary["ts"],
        "- **工具版本**：`preflight %s` · 嘉立创EDA 专业版 `%s`" % (summary["tool_version"], summary["client_version"]),
        "- **总成功率（20 题）**：**%d / %d (%.1f%%)**（门禁 ≥ 90%%）"
        % (summary["normal_pass"], summary["normal_total"], summary["normal_rate"] * 100),
        "- **新增客户端 DRC 错误总数**：**%d**（门禁 = 0）" % summary["new_drc_total"],
        "- **原工程全树 SHA256 不变**：**%d / %d (100%%)**" % (summary["orig_unchanged_cnt"], summary["total_cases"]),
        "- **破坏注入自动回滚（退出码 4 + 零残留）**：**%d / %d**" % (summary["rollback_pass"], summary["rollback_total"]),
        "- **结束时残留 alive CLI 会话**：**%d**（门禁 = 0）" % summary["alive_cli_sessions_end"],
        "- **总门禁结论**：**%s**" % ("PASS" if summary["gate_pass"] else "FAIL"),
        "",
        "## 2. 分类成功率（5 类修复，每类 4 题，门禁 ≥ 75%）",
        "",
        "| 类别 | 说明 | 通过 / 总数 | 成功率 |",
        "| --- | --- | ---: | ---: |",
    ]
    labels = {
        "F1": "R01 缺 CC 下拉 → 自动补 5.1kΩ 器件并连线（TC-02）",
        "F2": "R01 CC 下拉阻值错误 → 改 5.1kΩ",
        "F3": "R05 LED 串联限流电阻偏小 → E24 限流修正",
        "F4": "SEM-CHG-CURRENT TP4056 充电电流需求 → 改 PROG 阻值（TC-03）",
        "F5": "R11 晶振负载电容失配/不对称 → 2*(CL-3pF) E12 修正",
    }
    for cls in ("F1", "F2", "F3", "F4", "F5"):
        st = summary["by_class"][cls]
        lines.append("| %s | %s | %d / %d | %.0f%% |" % (cls, labels[cls], st["pass"], st["total"], st["rate"] * 100))

    lines += [
        "",
        "## 3. 逐题实测明细（22 题）",
        "",
        "| 编号 | 类别 | 工程 | 退出码 | 修复状态 | 前→后问题 | 新增DRC | 原件不变 | 耗时 | 说明 |",
        "| --- | --- | --- | ---: | --- | :---: | ---: | :---: | ---: | --- |",
    ]
    for r in summary["results"]:
        lines.append(
            "| %s | %s | %s | %d | `%s` | %d→%d | %d | %s | %.1fs | %s |"
            % (
                r["id"], r["fix_class"], r["fixture"], r["rc"], r["status"],
                r["before_total"], r["after_total"], r["new_drc"],
                "✓" if r["orig_unchanged"] else "✗",
                r["elapsed_s"], r["note"],
            )
        )
    lines.append("")
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description="G4 自动修复闭环真实客户端基准")
    p.add_argument("--cases", default=CASES_PATH)
    p.add_argument("--out", default=os.path.join(ROOT, "bench", "results", "fix-v040"))
    p.add_argument("--report-md", default=os.path.join(ROOT, "docs", "FIX_BENCH_REPORT.md"))
    p.add_argument("--check-gates", action="store_true")
    args = p.parse_args(argv)

    os.makedirs(args.out, exist_ok=True)
    cases = json.load(open(args.cases, encoding="utf-8"))["cases"]

    client = LcedaClient()
    ver = client.ensure()
    ver_str = ".".join(map(str, ver))
    results = []
    tmp_root = tempfile.mkdtemp(prefix="bench_fix_")

    try:
        for case in cases:
            cid = case["id"]
            t0 = time.monotonic()
            work_orig = os.path.join(tmp_root, cid + "_orig")
            work_fixed = os.path.join(tmp_root, cid + "_fixed")
            jp = os.path.join(tmp_root, cid + ".json")

            _prepare_fault_copy(client, os.path.join(ROOT, "fixtures", case["fixture"]), case["mutations"], work_orig)
            h0 = tree_hashes(work_orig)

            argv_cli = ["check", work_orig, "--fix", "--fixed-out", work_fixed, "--json", jp]
            if case.get("req"):
                argv_cli += ["--req", case["req"]]
            prev_sab = os.environ.get("PREFLIGHT_FIX_SABOTAGE")
            if case.get("sabotage"):
                os.environ["PREFLIGHT_FIX_SABOTAGE"] = "1"
            else:
                os.environ.pop("PREFLIGHT_FIX_SABOTAGE", None)

            out_buf, err_buf = io.StringIO(), io.StringIO()
            try:
                rc = cli_main(argv_cli, client=client, out=out_buf, err=err_buf)
            finally:
                if prev_sab is None:
                    os.environ.pop("PREFLIGHT_FIX_SABOTAGE", None)
                else:
                    os.environ["PREFLIGHT_FIX_SABOTAGE"] = prev_sab

            orig_unchanged = (tree_hashes(work_orig) == h0)
            rep = json.load(open(jp, encoding="utf-8")) if os.path.isfile(jp) else {}
            fx = rep.get("fix") or {}
            judge = fx.get("judge") or {}
            status = fx.get("status", "error")
            elapsed = round(time.monotonic() - t0, 2)

            if case["fix_class"] == "ROLLBACK":
                ok = (rc == EXIT_FIX_FAIL and status == "rolled_back" and not os.path.exists(work_fixed) and orig_unchanged)
            else:
                ok = (
                    rc == EXIT_OK
                    and status == "fixed"
                    and judge.get("passed") is True
                    and judge.get("new_drc_errors", 1) == 0
                    and os.path.isfile(os.path.join(work_fixed, ".preflight-fixed.json"))
                    and orig_unchanged
                )

            rec = {
                "id": cid,
                "fix_class": case["fix_class"],
                "fixture": case["fixture"],
                "ok": ok,
                "rc": rc,
                "status": status,
                "orig_unchanged": orig_unchanged,
                "before_total": judge.get("before_total", len(rep.get("findings") or [])),
                "after_total": judge.get("after_total", -1),
                "new_drc": judge.get("new_drc_errors", 0),
                "elapsed_s": elapsed,
                "note": case["note"],
                "error": fx.get("error", ""),
            }
            results.append(rec)
            sys.stdout.write("[%s] %s (%s): ok=%s rc=%d status=%s %d->%d drc+%d %.1fs\n" % (
                cid, case["fix_class"], case["fixture"], ok, rc, status,
                rec["before_total"], rec["after_total"], rec["new_drc"], elapsed,
            ))
            sys.stdout.flush()
    finally:
        client.close_all_mine()
        shutil.rmtree(tmp_root, ignore_errors=True)

    alive_end = _count_alive_cli_sessions(client)
    normal = [r for r in results if r["fix_class"] != "ROLLBACK"]
    rb = [r for r in results if r["fix_class"] == "ROLLBACK"]
    by_class = collections.OrderedDict()
    for cls in ("F1", "F2", "F3", "F4", "F5"):
        sub = [r for r in normal if r["fix_class"] == cls]
        p_cnt = sum(1 for r in sub if r["ok"])
        by_class[cls] = {"pass": p_cnt, "total": len(sub), "rate": round(p_cnt / len(sub), 4) if sub else 0.0}

    norm_pass = sum(1 for r in normal if r["ok"])
    norm_rate = round(norm_pass / len(normal), 4) if normal else 0.0
    rb_pass = sum(1 for r in rb if r["ok"])
    new_drc_total = sum(r["new_drc"] for r in normal)
    orig_ok_cnt = sum(1 for r in results if r["orig_unchanged"])

    gate_pass = (
        norm_rate >= 0.90
        and all(st["rate"] >= 0.75 for st in by_class.values())
        and new_drc_total == 0
        and orig_ok_cnt == len(results)
        and rb_pass == len(rb)
        and alive_end == 0
    )
    summary = {
        "tool_version": __version__,
        "client_version": ver_str,
        "ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "total_cases": len(results),
        "normal_pass": norm_pass,
        "normal_total": len(normal),
        "normal_rate": norm_rate,
        "rollback_pass": rb_pass,
        "rollback_total": len(rb),
        "new_drc_total": new_drc_total,
        "orig_unchanged_cnt": orig_ok_cnt,
        "alive_cli_sessions_end": alive_end,
        "by_class": by_class,
        "gate_pass": gate_pass,
        "results": results,
    }
    sp = os.path.join(args.out, "summary.json")
    with open(sp, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    md = _render_md(summary)
    with open(args.report_md, "w", encoding="utf-8") as f:
        f.write(md)
    print("\nFix Bench Summary: %d/%d (%.1f%%) | rollback %d/%d | new_drc=%d | alive_cli=%d | gate=%s" % (
        norm_pass, len(normal), norm_rate * 100, rb_pass, len(rb), new_drc_total, alive_end,
        "PASS" if gate_pass else "FAIL",
    ))
    if args.check_gates and not gate_pass:
        sys.exit(1)


if __name__ == "__main__":
    main()
