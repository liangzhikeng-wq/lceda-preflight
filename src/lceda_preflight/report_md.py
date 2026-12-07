"""审计版 Markdown 报告（`preflight check --markdown-out OUT.md`）。

输入就是 `report.build_report()` 给出的那份字典（和 `--json` 写出去的是同一份），本模块只读不改，
所以这里的每个数字都和 JSON / 终端摘要同源，不会各算各的。

和老的 `--report`（report.to_markdown，保持原样不动）的区别：
  · 开头有摘要统计表；按 ERROR → WARN → INFO 分组，每组先给一张索引表再逐条展开；
  · 每条写清：规则编号、涉及器件、涉及网络、根因、修复建议、规则依据；
  · 单独一节说明数据来源（离线只解析文件 / 联机与客户端网表交叉校验），带原理图文件 SHA256；
  · 所有来自工程的文字（位号、网络名、属性值、路径）都转义，`|`、反引号、换行不会把表格撑破。
"""
import re

from .rules import RULES

# (级别, 标题, 一句话含义, 条目编号前缀)
SEVERITIES = (
    ("ERROR", "必须修", "照这样打板，板子大概率不能用或会烧", "E"),
    ("WARN", "建议看", "多半是疏忽或不合常规，确认是有意为之可以忽略", "W"),
    ("INFO", "仅供参考", "不影响出板的提示", "I"),
)

_WS_RE = re.compile(r"\s+")
# 反斜杠必须最先处理；& < > 换成实体，防止工程里的文字被当成 HTML 或实体解析
_ESC_RE = re.compile(r"([\\`*_|\[\]~#])")
_ENTITIES = (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;"))


def md_escape(value):
    """把任意文字变成可以安全放进 Markdown 正文和表格单元格的一行。

    换行/制表符压成一个空格（表格一行只能占一行）；`|`、反引号、`*`、`_` 等前面加反斜杠。
    """
    s = "" if value is None else str(value)
    s = _WS_RE.sub(" ", s).strip()
    for raw, ent in _ENTITIES:
        s = s.replace(raw, ent)
    return _ESC_RE.sub(r"\\\1", s)


def _join(values, empty="—"):
    vals = [md_escape(v) for v in values or [] if str(v).strip()]
    return "、".join(vals) if vals else empty


def _table(head, rows, align=None):
    align = align or ["---"] * len(head)
    out = ["| " + " | ".join(head) + " |", "| " + " | ".join(align) + " |"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return out


def _by_severity(findings):
    """{级别: [finding]}，保持报告里原有的先后顺序。认不得的级别归到 INFO，一条都不丢。"""
    known = {s[0] for s in SEVERITIES}
    groups = {s[0]: [] for s in SEVERITIES}
    for f in findings:
        sev = f.get("severity")
        groups[sev if sev in known else "INFO"].append(f)
    return groups


def severity_counts(rep):
    """{'ERROR': n, 'WARN': n, 'INFO': n}，按 findings 逐条数出来（测试拿它和 summary 对账）。"""
    return {sev: len(items) for sev, items in _by_severity(rep.get("findings") or []).items()}


def _verdict(counts):
    if counts["ERROR"]:
        return "**不建议出板**：有 %d 条 ERROR 必须先修。" % counts["ERROR"]
    if counts["WARN"]:
        return "**没有 ERROR**，有 %d 条 WARN 建议逐条看一眼。" % counts["WARN"]
    return "**没有发现问题**（只代表下面列出的规则没有命中，不代表电路一定正确）。"


def _source_lines(rep):
    online = rep.get("mode") == "online"
    lines = ["## 数据来源", ""]
    if online:
        ver = rep.get("client_version")
        lines.append("- **模式**：联机。先离线解析工程文件，再让嘉立创EDA 专业版客户端%s导出网表，两边逐网络、逐引脚比对。"
                     % ("（%s）" % md_escape(ver) if ver else ""))
    else:
        lines.append("- **模式**：离线。只解析磁盘上的工程文件，没有调用嘉立创EDA 客户端，也没有和客户端网表交叉校验。")
    if rep.get("source"):
        lines.append("- **工程路径**：%s" % md_escape(rep["source"]))
    for src in rep.get("sources") or []:
        if isinstance(src, dict):
            fname, sha = src.get("file", ""), src.get("sha256", "")
        else:                                   # 兼容 (相对路径, sha256) 元组写法
            fname, sha = (list(src) + ["", ""])[:2]
        lines.append("- **原理图文件**：%s（SHA256 %s）" % (md_escape(fname), md_escape(sha) or "未记录"))
    cc = rep.get("crosscheck")
    if cc:
        lines.append("- **客户端网表交叉校验**：%s（本工具 %d 网络 / %d 引脚；客户端 %d 网络 / %d 引脚）"
                     % ("完全一致" if cc.get("match") else "**不一致，本报告结果仅供参考**",
                        cc.get("nets_ir", 0), cc.get("pins_ir", 0), cc.get("nets_client", 0), cc.get("pins_client", 0)))
        diffs = cc.get("diffs") or []
        for d in diffs[:20]:
            lines.append("  - 网络 %s：仅本工具有 %s；仅客户端有 %s"
                         % (md_escape(d.get("net")), _join(d.get("ir_only"), "无"), _join(d.get("client_only"), "无")))
        if len(diffs) > 20:
            lines.append("  - ……其余 %d 处差异见 JSON 结果" % (len(diffs) - 20))
    elif online:
        lines.append("- **客户端网表交叉校验**：没有拿到结果。")
    if rep.get("drc") is not None:
        lines.append("- **客户端 DRC**：已随本次检查运行，原始结果在 JSON 输出的 `drc` 字段里。")
    llm = rep.get("llm")
    if llm and llm.get("enabled"):
        if llm.get("degraded"):
            lines.append("- **语义审查（L2）**：**LLM 降级**（%s；尝试 %d 次，仅保留确定性规则与计算核结果）。"
                         % (md_escape(llm.get("reason") or "通道不可用或未通过 Schema 校验"), llm.get("attempts", 0)))
        else:
            lines.append("- **语义审查（L2）**：已运行（通道 %s / 家族 %s；尝试 %d 次；通过 Grounder %d/%d 条；上报编造数 %d）。"
                         % (md_escape(llm.get("provider")), md_escape(llm.get("family")),
                            llm.get("attempts", 0), llm.get("findings_kept", 0), llm.get("findings_raw", 0),
                            llm.get("fabricated_reported", 0)))
    lines.append("")
    return lines


def _finding_lines(tag, f):
    spec = RULES.get(f.get("rule"))
    lines = ["### %s · [%s] %s" % (tag, md_escape(f.get("rule")), md_escape(f.get("title"))), ""]
    lines.append("- **命中规则**：%s%s" % (md_escape(f.get("rule")), " — %s" % md_escape(spec.name) if spec else ""))
    lines.append("- **涉及器件**：%s" % _join(f.get("refs")))
    lines.append("- **涉及网络**：%s" % _join(f.get("nets")))
    lines.append("- **根因**：%s" % (md_escape(f.get("message")) or "—"))
    lines.append("- **修复建议**：%s" % (md_escape(f.get("suggestion")) or "规则没有给出具体改法，请对照根因人工处理。"))
    if spec:
        lines.append("- **规则依据**：%s" % md_escape(spec.source))
    lines.append("")
    return lines


def to_audit_markdown(rep):
    s = rep["summary"]
    findings = rep.get("findings") or []
    groups = _by_severity(findings)
    counts = {sev: len(items) for sev, items in groups.items()}
    hit = sorted({str(f.get("rule")) for f in findings})

    lines = ["# 出板前哨审计报告：%s" % md_escape(rep.get("project")), "",
             "结论：" + _verdict(counts), "",
             "## 摘要", ""]
    lines += _table(["严重度", "数量", "含义"],
                    [["%s（%s）" % (sev, label), counts[sev], meaning] for sev, label, meaning, _t in SEVERITIES],
                    ["---", "---:", "---"])
    lines.append("")
    lines += _table(["项目", "数值"], [
        ["工程", md_escape(rep.get("project"))],
        ["检查模式", "联机" if rep.get("mode") == "online" else "离线"],
        ["元件数", s["components"]],
        ["网络数", s["nets"]],
        ["引脚（已连接 / 总数）", "%d / %d" % (s["pins_connected"], s["pins_total"])],
        ["执行规则数", s["rules_run"]],
        ["执行的规则", _join(rep.get("rules_run"))],
        ["命中的规则", _join(hit, "无")],
    ])
    lines.append("")
    lines += _source_lines(rep)

    for sev, label, _meaning, prefix in SEVERITIES:
        items = groups[sev]
        if not items and sev == "INFO":
            continue                              # 现有规则只出 ERROR/WARN；没有 INFO 就不占版面
        lines += ["## %s · %s（%d 条）" % (sev, label, len(items)), ""]
        if not items:
            lines += ["无。", ""]
            continue
        lines += _table(["编号", "规则", "问题", "器件", "网络"],
                        [["%s%d" % (prefix, i), md_escape(f.get("rule")), md_escape(f.get("title")),
                          _join(f.get("refs")), _join(f.get("nets"))] for i, f in enumerate(items, 1)])
        lines.append("")
        for i, f in enumerate(items, 1):
            lines += _finding_lines("%s%d" % (prefix, i), f)

    if rep.get("notes"):
        lines += ["## 抽取提示", ""] + ["- " + md_escape(n) for n in rep["notes"]] + [""]
    llm = rep.get("llm")
    if llm and llm.get("enabled"):
        footer = ("由 preflight %s 生成。L1 规则与计算核确定性运行，L2 语义发现均经零编造 Grounder 校验。"
                  "各规则的触发与不报条件见 docs/RULES\\_CATALOG.md。" % md_escape(rep.get("version")))
    else:
        footer = ("由 preflight %s 生成。规则是确定性的：同一份工程每次结果相同，不调用大模型。"
                  "各规则的触发与不报条件见 docs/RULES\\_CATALOG.md。" % md_escape(rep.get("version")))
    lines += ["---", "", footer, ""]
    return "\n".join(lines)
