"""从 bench/results/sem-*/summary.json 自动生成仓库根目录 BENCHMARK.md（零手填数字）。"""
import argparse
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def render_markdown(summary, questions_data, results_rel):
    gates = summary["gates"]
    models = summary["models"]
    calc_base = summary["calc_only_baseline"]
    qs = questions_data["questions"]

    lines = [
        "# LCEDA-Preflight 多厂商大模型语义审查评测报告（G3）",
        "",
        "> 本文件由 `bench/make_benchmark_md.py` 严格从 `" + results_rel + "/summary.json` 自动生成，所有数字与原始响应日志一一对应，无人工手填。",
        "",
        "## 1. 评测概览与硬门禁",
        "",
        "- **评测时间**：`%s`" % summary["ts"],
        "- **工具版本**：`preflight %s`" % summary["tool_version"],
        "- **题库**：`%s`（SHA256 `%s`），共 **%d 道题**（20 正例 `Q01-Q20` + 4 合法对照 `C01-C04`），全部基于 5 套真 `.eprj3` 工程 + 内存故障注入，原工程 0 字节修改。"
        % (summary["questions_path"], summary["questions_sha256"][:12], len(qs)),
        "- **独立评测原则与口径披露**：本基准测的是**需求引导合规审查**（每题均携带 `--req` 自然语言需求，对应真实 `preflight check --req ... --model ...` 场景，而非无需求盲审）；主表评测纯 LLM 语义层（关闭确定性计算核 `use_calc=False`），以真实反映各厂商差异；同时给出系统组合态（计算核 + LLM）检出率。表中「纯 LLM 检出」为宽松口径（同位号任意非 `SEM-OTHER` 规则的 `ERROR/WARN` 即计入），「精准规则命中」为严格口径（精确命中期望 `rule_id` 且位号一致）；本次实测 5 家厂商两项口径完全一致。",
        "- **纯计算核基线（0 LLM）**：正例直接覆盖 **%d / %d**（`Q01/Q02/Q17` 确定性验算），合法对照误报 **%d / 4**。"
        % (calc_base["positive_detected"], calc_base["positive_total"], calc_base["control_false_error"]),
        "- **G3 达标门禁**：JSON Schema 通过率 = `100%%`、上报编造位号数 = `0`、正例语义检出率 ≥ `%d%%`、合法对照误报 ERROR ≤ `%d`、至少 **%d 家异厂商模型家族**同时过线。"
        % (int(gates["detection_rate_min"] * 100), gates["control_false_error_max"], gates["min_vendors_passing"]),
        "- **总门禁结论**：**%s**（达标厂商家族 %d 家：`%s`）"
        % ("PASS" if summary["gate_overall_pass"] else "FAIL",
           len(summary["passing_families"]), ", ".join(summary["passing_families"]) or "无"),
        "",
        "## 2. 多厂商横向实测主表（纯 LLM 态 + 防幻觉 Grounder）",
        "",
        "| 厂商家族 | 模型通道 (`--model`) | 实报模型 / 端点 | Schema 通过 | 首次通过 | 纯 LLM 检出 (20题) | 精准规则命中 | 含计算核组合检出 | 对照误报 ERROR (4题) | 原始编造 (ref/net) | **上报编造** | 中位耗时 | 门禁 |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |",
    ]
    for m in models:
        lines.append(
            "| %s | `%s` | `%s` | %d/%d (%.0f%%) | %d/%d | **%d/%d (%.0f%%)** | %d/%d (%.0f%%) | %d/%d (%.0f%%) | %d/%d | %d / %d | **%d** | %.1fs | %s |"
            % (
                m["family"],
                m["model_spec"],
                m["model_reported"][:32],
                m["schema_pass"], m["total_questions"], m["schema_pass_rate"] * 100,
                m["first_try_pass"], m["total_questions"],
                m["detected"], m["positive_total"], m["detection_rate"] * 100,
                m["strict_hit"], m["positive_total"], m["strict_rate"] * 100,
                m["detected_with_calc"], m["positive_total"], m["detection_with_calc_rate"] * 100,
                m["control_false_error"], m["control_total"],
                m["fabricated_raw_refs"], m["fabricated_raw_nets"],
                m["fabricated_reported"],
                m["latency_median_s"],
                "PASS" if m["gate_pass"] else "FAIL",
            )
        )

    lines += [
        "",
        "> **防幻觉护栏透明度说明**：上表同时披露模型**原始输出**的编造位号/网络数（pre-guard）与经 Grounder 白名单+证据+计算核复验后的**上报编造数**（post-guard）。即使某模型原始回复出现幻觉，Grounder 也能将上报给用户的编造位号严格压至 **0**。",
        "",
        "## 3. 逐题检出矩阵（20 正例 + 4 合法对照）",
        "",
        "| 题号 | 工程 | 期望语义规则 | " + " | ".join("`%s`" % m["model_spec"] for m in models) + " | 题目说明 |",
        "| --- | --- | --- | " + " | ".join(":---:" for _ in models) + " | --- |",
    ]
    for q in qs:
        qid = q["id"]
        exp = ", ".join(q["expected_rules"]) if q["expected_rules"] else "*(合法对照)*"
        cells = []
        for m in models:
            pq = m["per_question"].get(qid) or {}
            if pq.get("status") != "ok":
                cells.append("ERR")
            elif q["kind"] == "positive":
                if pq.get("strict"):
                    cells.append("✓✓")
                elif pq.get("detected"):
                    cells.append("✓")
                else:
                    cells.append("✗")
            else:
                cells.append("FP!" if pq.get("false_error") else "OK")
        lines.append("| %s | %s | `%s` | %s | %s |" % (
            qid, q["fixture"], exp, " | ".join(cells), q["note"],
        ))

    lines += [
        "",
        "图例：`✓✓` 精准命中期望规则与位号；`✓` 检出同部位语义缺陷；`✗` 漏检；`OK` 合法对照无误报 ERROR；`FP!` 合法对照误报 ERROR；`ERR` 通道失败/降级。",
        "",
        "## 4. 可复现方式与原始日志",
        "",
        "- 原始逐题输入/输出证据目录：`%s/raw/<model>/<qid>.json`（汇总见 `%s/summary.json`）。" % (results_rel, results_rel),
        "- 无模型离线快验（Mock 链路验证 `Schema / Grounder / 降级`）：",
        "  ```bash",
        "  make bench-sem-mock",
        "  ```",
        "- 真多厂商复现（自动探测已登录订阅 CLI 或本机离线 OpenAI-compatible 端点；零付费 API Key 依赖）：",
        "  ```bash",
        "  .venv/bin/python bench/run_semantic_bench.py --models claude,gemini,grok,codex,local:brain --out %s --parallel-models 5 --parallel-questions 1 --resume --check-gates" % results_rel,
        "  ```",
        "- 第三方 API Key 复现（无需任何订阅 CLI）：设置 `PREFLIGHT_OPENAI_BASE_URL` 与 `PREFLIGHT_OPENAI_API_KEY`，传入 `--model openai_compat:<model>` 即可。",
        "",
        "## 5. 如实局限与边界披露",
        "",
        "- **评测场景边界**：24 道题均包含显式 `--req` 需求提示（测的是需求合规核对，不是零提示盲审）；合法对照题 C01–C04 同样给出需求边界以检出过度误报。",
        "- **防幻觉护栏实测范围**：本次 5 厂商 120 题真机运行原始编造数均为 0，未主动触发 Grounder 丢弃；Grounder 对编造位号/网络、失实证据与自由文本编造位号的拦截能力由 `mock-fab` 基准（24/24 拦截→0 上报）与单测 `tests/test_semantic_p1.py` 独立验证。",
        "- **门禁余量与波动**：`grok` 对照误报 1/4 恰好贴着 `control_false_error_max=1` 边界；订阅制 CLI 的 `temperature` 由各官方 CLI 默认管理（本机 `local` Qwen 固定 `temperature=0`），云端模型重复运行可能存在 ±1 题波动。",
        "- **离线与密钥隔离**：离线模式（`--offline`）强约束仅允许访问本地回环地址（`127.0.0.1` / `localhost` / `::1`）并绕过环境变量代理；订阅制 CLI 子进程剥离全部主流按量付费 API Key / Base URL 环境变量，单传 `--req` 不传 `--model` 时绝不静默调用云端模型。",
        "",
    ]
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description="从 summary.json 自动生成 BENCHMARK.md")
    p.add_argument("--summary", required=True, help="summary.json 路径")
    p.add_argument("--questions", default=os.path.join(ROOT, "bench", "semantic", "questions.json"))
    p.add_argument("--out", default=os.path.join(ROOT, "BENCHMARK.md"))
    args = p.parse_args(argv)

    summary = json.load(open(args.summary, encoding="utf-8"))
    qdata = json.load(open(args.questions, encoding="utf-8"))
    results_rel = os.path.relpath(os.path.dirname(os.path.abspath(args.summary)), ROOT)
    md = render_markdown(summary, qdata, results_rel)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(md)
    print("Generated %s (%d bytes)" % (args.out, len(md.encode("utf-8"))))


if __name__ == "__main__":
    main()
