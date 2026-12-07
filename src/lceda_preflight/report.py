"""检查结果 → JSON 字典 / Markdown 文本。"""
from . import __version__


def build_report(ir, findings, rules_run, mode, crosscheck=None, drc=None, client_version=None, source="", llm=None, req=None, fix=None):
    errs = sum(1 for f in findings if f.severity == "ERROR")
    warns = sum(1 for f in findings if f.severity == "WARN")
    rep = {
        "tool": "preflight", "version": __version__, "project": ir.name, "source": source,
        "mode": mode,                                   # offline / online
        "client_version": ".".join(map(str, client_version)) if client_version else None,
        "summary": {"errors": errs, "warnings": warns, "rules_run": len(rules_run), **ir.summary()},
        "rules_run": list(rules_run),
        "findings": [f.to_dict() for f in findings],
        "crosscheck": crosscheck,
        "drc": drc,
        "notes": list(ir.notes),
        "sources": ir.sources,
        "nets": ir.to_dict()["nets"],
    }
    if llm is not None:
        rep["llm"] = llm
    if req:
        rep["req"] = req
    if fix is not None:
        rep["fix"] = fix
    return rep


def to_markdown(rep):
    s = rep["summary"]
    lines = ["# 出板前哨检查报告：%s" % rep["project"], "",
             "- 模式：%s%s" % ("联机（含客户端网表交叉校验）" if rep["mode"] == "online" else "离线（只解析文件）",
                              "，客户端 %s" % rep["client_version"] if rep.get("client_version") else ""),
             "- 规模：%d 个元件 · %d 个网络 · 引脚 %d/%d 已连接" % (s["components"], s["nets"], s["pins_connected"], s["pins_total"]),
             "- 规则：跑了 %d 条 → **ERROR %d** · **WARN %d**" % (s["rules_run"], s["errors"], s["warnings"]), ""]
    cc = rep.get("crosscheck")
    if cc:
        lines += ["## 与客户端网表交叉校验", "",
                  "- 结论：%s（IR %d 网络/%d 引脚；客户端 %d 网络/%d 引脚）"
                  % ("完全一致" if cc["match"] else "**不一致**", cc["nets_ir"], cc["pins_ir"], cc["nets_client"], cc["pins_client"])]
        for d in cc["diffs"][:20]:
            lines.append("  - 网络 %s：仅本工具有 %s；仅客户端有 %s" % (d["net"], d["ir_only"], d["client_only"]))
        lines.append("")
    llm = rep.get("llm")
    if llm and llm.get("enabled"):
        lines += ["## 语义审查（L2）", ""]
        if llm.get("degraded"):
            lines.append("- **LLM 降级**：%s（尝试 %d 次，已保留确定性规则层结果）"
                         % (llm.get("reason") or "模型不可用或输出未通过校验", llm.get("attempts", 0)))
        else:
            lines.append("- 状态：正常（通道 `%s` / 家族 `%s`，尝试 %d 次，保留 %d/%d 条，上报零编造：%d）"
                         % (llm.get("provider") or "auto", llm.get("family") or "unknown",
                            llm.get("attempts", 0), llm.get("findings_kept", 0), llm.get("findings_raw", 0),
                            llm.get("fabricated_reported", 0)))
            if llm.get("summary"):
                lines.append("- 摘要：%s" % llm["summary"])
        lines.append("")
    if not rep["findings"]:
        lines += ["## 结果", "", "没有发现问题。", ""]
    for sev, label in (("ERROR", "必须修（ERROR）"), ("WARN", "建议看（WARN）")):
        items = [f for f in rep["findings"] if f["severity"] == sev]
        if not items:
            continue
        lines += ["## %s · %d 条" % (label, len(items)), ""]
        for f in items:
            where = "、".join(f["refs"]) if f["refs"] else ""
            nets = "（网络 %s）" % "、".join(f["nets"]) if f["nets"] else ""
            lines.append("### [%s] %s" % (f["rule"], f["title"]))
            lines.append("")
            lines.append(f["message"] + (" 涉及：%s%s" % (where, nets) if (where or nets) else ""))
            if f["suggestion"]:
                lines.append("")
                lines.append("**怎么改**：" + f["suggestion"])
            lines.append("")
    if rep["notes"]:
        lines += ["## 抽取提示", ""] + ["- " + n for n in rep["notes"]] + [""]
    lines += ["---", "由 preflight %s 生成；规则依据见 docs/RULES_CATALOG.md。" % rep["version"], ""]
    return "\n".join(lines)
