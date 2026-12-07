"""`preflight` 命令行入口。

退出码：
  0  检查完成，没有达到 --fail-on 门槛的问题
  1  检查完成，发现 ERROR 级问题（--fail-on error，默认）/ 或原工程完整性被破坏
  2  环境不满足（找不到 lceda-pro、版本 < 4.1.118、连不上客户端）；
     或输出路径有冲突（两个输出参数指向同一个文件 / 输出会覆盖输入工程），此时不写任何文件
  3  工程无法解析（坏文件；不会留下任何输出文件）
  4  自动修复失败并已回滚（预留，Sprint 1 的 check 不改工程）
  10 降级告警：检查完成但与客户端网表交叉校验不一致
     （优先级低于 1：先判 --fail-on，命中就返回 1；没命中时网表不一致才返回 10）
"""
import argparse
import os
import sys
import tempfile

from . import (EXIT_ENV, EXIT_FIX_FAIL, EXIT_OK, EXIT_PARSE, EXIT_WARN, __version__)
from .cli_bridge import LcedaClient, crosscheck
from .errors import EnvError, PreflightError, ProjectParseError
from .fix.runner import _is_same_or_descendant, default_fixed_dir, run_autofix
from .ir import check_manifest, find_schematic_files, load_project, project_dir
from .report import build_report, to_markdown
from .report_md import to_audit_markdown
from .rules import RULES, run_rules
from .semantic.runner import run_l2

EXIT_FINDINGS = 1


# 嘉立创EDA 工程原件的扩展名（比较时不分大小写）。工程目录里这类文件一律不许被任何输出参数盖掉。
PROTECTED_EXTS = frozenset((
    ".eprj", ".eprj2", ".eprj3", ".epro", ".epro2",          # 工程清单 / 工程包
    ".esch", ".esch2", ".epcb", ".epcb2", ".epan", ".epan2",  # 原理图 / 电路板 / 拼板
    ".ecfg",                                                  # 图页配置
    ".esym", ".esym2", ".efoo", ".efoo2", ".edev", ".edev2",  # 符号 / 封装 / 器件
    ".elib", ".elib2", ".elibz", ".elibz2",                   # 库
))


def _dest_entry(path):
    """这次写盘真正会被替换掉的「目录项」：父目录解开符号链接，最后一段文件名**不解**。

    `os.replace(tmp, 目标)` 换的是这个目录项本身；目标若是符号链接，被换掉的是链接，不是链接指向的文件。
    所以查路径冲突时，这个位置和「完全解开后的位置」两个都要查。
    """
    p = str(path) or os.curdir
    head, tail = os.path.split(p)
    if not tail:                                  # 结尾带斜杠
        head, tail = os.path.split(head)
    if tail in ("", ".", ".."):                   # 指向的是目录，不是文件
        return os.path.realpath(p)
    return os.path.join(os.path.realpath(head or "."), tail)


def _write_atomic(path, text):
    dest = _dest_entry(path)                      # 临时文件和最终文件保证在同一个（已解开链接的）目录里
    d = os.path.dirname(dest) or "."
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".preflight_", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf8") as f:
            f.write(text)
        os.replace(tmp, dest)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _same_path(a, b):
    """两个路径是不是同一个文件/目录（解开符号链接；已存在的再比 inode，防大小写不敏感的文件系统和硬链接）。"""
    if os.path.realpath(a) == os.path.realpath(b):
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _same_target(a, b):
    """两个输出路径会不会写到同一个文件。同目录下只差大小写的文件名也算（macOS/Windows 上就是同一个文件）。"""
    if _same_path(a, b):
        return True
    ra, rb = os.path.realpath(a), os.path.realpath(b)
    return (_same_path(os.path.dirname(ra), os.path.dirname(rb))
            and os.path.basename(ra).casefold() == os.path.basename(rb).casefold())


def _same_entry(a, b):
    """两个「目录项」是不是同一个（不解最后一段的符号链接；同目录下只差大小写也算）。"""
    return a == b or (_same_path(os.path.dirname(a), os.path.dirname(b))
                      and os.path.basename(a).casefold() == os.path.basename(b).casefold())


def _candidates(path):
    """一个输出参数可能动到的全部位置：①会被替换的目录项（末段不解链接）②完全解开链接后的位置。

    临时文件 `.preflight_*` 和 ① 在同一个目录里，所以查了 ① 的归属也就查了临时文件的归属。
    """
    out = [_dest_entry(path)]
    real = os.path.realpath(str(path))
    if real != out[0]:
        out.append(real)
    return out


def _rel_parts(entry, directory):
    """entry（末段不再解链接）在 directory 里的相对路径分段；就是 directory 本身返回 []；不在里面返回 None。

    逐级往上比（解链接 + inode），文件还不存在、大小写不敏感的文件系统也能判。
    """
    if _same_entry(entry, os.path.realpath(directory)):
        return []
    parts = [os.path.basename(entry)]
    p = os.path.dirname(entry)
    while True:
        if _same_path(p, directory):
            return parts
        parent = os.path.dirname(p)
        if parent == p:
            return None
        parts.insert(0, os.path.basename(p))
        p = parent


def _inside(path, directory):
    """path 可能动到的任一位置是不是 directory 本身或落在它里面。"""
    return any(_rel_parts(c, directory) is not None for c in _candidates(path))


def _output_conflict(args):
    """写任何输出之前先查路径。有冲突返回一句人话，没有返回 None。

    每个输出参数都按两个位置查（见 `_candidates`）：会被替换的目录项、完全解开符号链接后的位置。任一命中就算。

    - 任意两个输出参数会动到同一个位置 → 冲突；
    - 任何输出指向本工具要读的输入文件（.eprj3 清单、sch/ 下的 .esch2）→ 冲突；
    - 任何输出落在输入工程目录里，且是嘉立创工程原件扩展名（`PROTECTED_EXTS`，不分大小写），
      或落在工程里已有的子目录下（sch/、pcb/、panel/ 等），或就是工程目录本身 → 冲突；
    - --markdown-out 更严：不许落进输入工程目录（含子目录、含工程里指向外面的符号链接）。
      --json / --report 是 v0.1.0 的老参数，为了不改老行为，仍允许在工程根目录下写新的报告文件（如 r.json、r.md）。
    """
    outs = [(flag, val, _candidates(val))
            for flag, val in (("--json", args.json), ("--report", args.report),
                              ("--markdown-out", getattr(args, "markdown_out", None))) if val]
    for i, (fa, a, ca) in enumerate(outs):
        for fb, _b, cb in outs[i + 1:]:
            if any(_same_entry(x, y) or _same_target(x, y) for x in ca for y in cb):
                return "%s 和 %s 指向同一个文件（%s），后写的会盖掉先写的" % (fa, fb, os.path.realpath(a))
    pdir = project_dir(args.path)
    src = str(args.path)
    inputs = []
    if os.path.isdir(src):
        inputs += [os.path.join(src, fn) for fn in sorted(os.listdir(src)) if fn.endswith(".eprj3")]
    else:
        inputs.append(src)
    inputs += find_schematic_files(src)
    for flag, _val, cands in outs:
        for f in inputs:
            if any(_same_target(c, f) for c in cands):
                return "%s 指向输入工程文件本身（%s），写出去会覆盖原工程" % (flag, os.path.realpath(f))
        for c in cands:
            parts = _rel_parts(c, pdir)
            if parts is None:
                continue
            if flag == "--markdown-out":
                return "--markdown-out 落在输入工程目录里（%s），请换到工程目录以外的位置" % os.path.realpath(pdir)
            if not parts:
                return "%s 指向输入工程目录本身（%s），请给一个文件路径" % (flag, os.path.realpath(pdir))
            if os.path.splitext(parts[-1])[1].casefold() in PROTECTED_EXTS:
                return "%s 指向工程目录里的工程原件类型文件（%s），写出去会覆盖原工程" % (flag, c)
            if len(parts) > 1 and os.path.isdir(os.path.join(pdir, parts[0])):
                return ("%s 落在工程已有的子目录 %s/ 里（%s），写出去可能覆盖原工程；请写到工程根目录或工程以外"
                        % (flag, parts[0], c))
    if getattr(args, "fix", False):
        f_out = getattr(args, "fixed_out", None)
        if f_out:
            f_dir = os.path.dirname(os.path.realpath(f_out)) if str(f_out).casefold().endswith(".eprj3") else os.path.realpath(f_out)
        else:
            f_dir = default_fixed_dir(pdir)
        for flag, _val, cands in outs:
            for c in cands:
                if _rel_parts(c, f_dir) is not None or _is_same_or_descendant(c, f_dir):
                    return "%s 落在 --fix 副本输出目录里（%s），会破坏副本或影响回滚" % (flag, f_dir)
    return None


def _parser():
    p = argparse.ArgumentParser(prog="preflight", description="出板前哨：嘉立创EDA 专业版原理图出板前自检")
    p.add_argument("--version", action="version", version="preflight %s" % __version__)
    p.add_argument("--mcp", choices=("stdio",), help="以 MCP (Model Context Protocol) stdio 服务模式启动")
    sub = p.add_subparsers(dest="cmd")
    c = sub.add_parser("check", help="检查一个 .eprj3 工程")
    c.add_argument("path", help=".eprj3 文件（或其所在目录）")
    c.add_argument("--offline", action="store_true", help="只解析文件，不调用 lceda-pro 客户端")
    c.add_argument("--json", metavar="OUT", help="把完整结果写成 JSON")
    c.add_argument("--report", metavar="OUT.md", help="把人话报告写成 Markdown")
    c.add_argument("--markdown-out", metavar="OUT.md", dest="markdown_out",
                   help="把审计版报告写成 Markdown（摘要表 + 按 ERROR/WARN/INFO 分组 + 根因与修复建议 + 数据来源）")
    c.add_argument("--client", metavar="PATH", help="lceda-pro 可执行文件路径（默认自动查找）")
    c.add_argument("--drc", action="store_true", help="联机时顺带跑客户端自带 DRC，结果放进 JSON")
    c.add_argument("--rules", metavar="R01,R02", help="只跑指定规则（逗号分隔）")
    c.add_argument("--fail-on", choices=("error", "warn", "never"), default="error",
                   help="发现该级别及以上问题时退出码为 1（默认 error）")
    c.add_argument("--req", action="append", default=[], metavar="TEXT",
                   help="附加设计需求约束（可多次传入），例如 --req '充电电流≤500mA'")
    c.add_argument("--req-file", metavar="FILE", dest="req_file",
                   help="从 UTF-8 文本文件读取需求约束（每行一条）")
    c.add_argument("--model", metavar="SPEC",
                   help="启用 L2 语义审查并指定模型通道（auto / claude / gemini / grok / codex / local / local:fast / local:brain / local-qwen / openai-compat:<model> / mock-good / mock-bad / mock-fab）")
    c.add_argument("--no-llm", action="store_true", dest="no_llm",
                   help="禁用 LLM 语义审查，仅运行确定性规则与计算核")
    c.add_argument("--llm-timeout", type=int, default=90, dest="llm_timeout",
                   help="单次 LLM 调用超时秒数（默认 90）")
    c.add_argument("--llm-retries", type=int, default=2, dest="llm_retries",
                   help="LLM 失败或 Schema 校验不通过时的最大重试次数（默认 2，总计最多 3 次）")
    c.add_argument("--sem-calc", choices=("on", "off"), default="on", dest="sem_calc",
                   help="确定性计算核语义规则开关（默认 on）")
    c.add_argument("--fix", action="store_true",
                   help="对可自动修复的缺陷生成副本工程并完成客户端 DRC/网表复验（绝不修改原工程；失败自动回滚返回退出码 4）")
    c.add_argument("--fixed-out", metavar="DIR", dest="fixed_out",
                   help="指定 --fix 副本输出目录（默认与原工程同级的 <原目录>.preflight-fixed）")
    c.add_argument("--overwrite", action="store_true",
                   help="允许 --fix 覆盖已存在的副本输出目录")
    sub.add_parser("rules", help="列出全部规则")
    sub.add_parser("mcp", help="启动 MCP JSON-RPC 2.0 stdio 服务")
    return p


def _print_summary(rep, out):
    s = rep["summary"]
    out.write("preflight %s · %s（%s）\n" % (__version__, rep["project"], "联机" if rep["mode"] == "online" else "离线"))
    out.write("元件 %d · 网络 %d · 引脚 %d/%d 已连接\n" % (s["components"], s["nets"], s["pins_connected"], s["pins_total"]))
    cc = rep.get("crosscheck")
    if cc:
        out.write("客户端网表交叉校验：%s（%d 网络 / %d 引脚）\n"
                  % ("一致" if cc["match"] else "不一致", cc["nets_client"], cc["pins_client"]))
    llm = rep.get("llm")
    if llm and llm.get("enabled"):
        if llm.get("degraded"):
            out.write("语义审查（L2）：LLM 降级 — %s（尝试 %d 次）\n"
                      % (llm.get("reason") or "通道不可用", llm.get("attempts", 0)))
        else:
            out.write("语义审查（L2）：%s/%s · 保留 %d/%d 条 · 上报编造 %d\n"
                      % (llm.get("provider"), llm.get("family"),
                         llm.get("findings_kept", 0), llm.get("findings_raw", 0),
                         llm.get("fabricated_reported", 0)))
    out.write("规则 %d 条 → ERROR %d · WARN %d\n" % (s["rules_run"], s["errors"], s["warnings"]))
    for f in rep["findings"]:
        out.write("  [%s] %s %s — %s\n" % (f["severity"], f["rule"], f["title"], f["message"]))
    fx = rep.get("fix")
    if fx:
        if fx["status"] == "fixed":
            out.write("自动修复：成功 → %s（动作 %d 项，修复后 ERROR %d）\n"
                      % (fx["fixed_eprj3"], len(fx.get("applied") or []), fx["judge"]["after_errors"]))
        elif fx["status"] == "rolled_back":
            out.write("自动修复：验证未通过，已回滚（退出码 4）— %s\n" % fx.get("error", ""))
        else:
            out.write("自动修复：无可自动修复项\n")


def _load_req_text(args):
    parts = [s.strip() for s in (getattr(args, "req", None) or []) if s and s.strip()]
    rf = getattr(args, "req_file", None)
    if rf:
        try:
            with open(rf, encoding="utf-8") as f:
                for line in f:
                    s = line.strip()
                    if s:
                        parts.append(s)
        except OSError as exc:
            raise EnvError("无法读取 --req-file %s：%s" % (rf, exc))
    return "\n".join(parts) if parts else None


def _check(args, client=None, out=None, err=None):
    out = out or sys.stdout
    err = err or sys.stderr
    path = args.path
    only = {r.strip().upper() for r in args.rules.split(",")} if args.rules else None

    bad = _output_conflict(args)                      # 输出路径冲突 → 2，一个文件都不写
    if bad:
        err.write("输出路径冲突：%s。没有写任何文件。\n" % bad)
        return EXIT_ENV

    want_fix = bool(getattr(args, "fix", False))
    if want_fix and args.offline:
        err.write("参数冲突：--fix 需要调用嘉立创EDA专业版客户端对副本执行修改与 DRC 复验，不能与 --offline 同用。\n")
        return EXIT_ENV

    req_text = _load_req_text(args)                   # --req-file 读不到 → 2，不写任何文件
    check_manifest(path)                              # 清单坏 → 3
    cli_nets = drc = ver = None
    mode = "offline"
    if not args.offline:
        client = client or LcedaClient(binary=args.client)
        ver = client.ensure()                          # 缺失/低版本 → 2
        for f in find_schematic_files(path):           # 坑1/坑2：打开前先 format validate，只看内层 ok
            client.validate_file(f)
        mode = "online"
    ir = load_project(path)                            # 离线解析（坏文件 → 3，含行号）
    findings, ran = run_rules(ir, only)

    l2 = run_l2(
        ir,
        req=req_text,
        model_spec=getattr(args, "model", None),
        no_llm=bool(getattr(args, "no_llm", False)),
        offline=bool(args.offline),
        timeout=int(getattr(args, "llm_timeout", 90)),
        retries=int(getattr(args, "llm_retries", 2)),
        use_calc=(getattr(args, "sem_calc", "on") == "on" and only is None),
    )
    all_findings = list(findings) + list(l2.findings)

    cc = None
    cc_degraded = False
    if mode == "online":
        res = client.extract_netlist(project_dir(path), os.path.basename(_manifest_file(path)), with_drc=args.drc)
        cc = crosscheck(ir, res["netlist"])
        cc_degraded = not cc["match"]
        drc = res.get("drc")

    fix_res = None
    if want_fix:
        fix_res = run_autofix(
            path,
            before_ir=ir,
            before_findings=all_findings,
            client=client,
            fixed_out=getattr(args, "fixed_out", None),
            overwrite=bool(getattr(args, "overwrite", False)),
            req=req_text,
            only_rules=only,
            use_calc=(getattr(args, "sem_calc", "on") == "on"),
        )

    include_llm = l2.llm_enabled or bool(getattr(args, "model", None)) or bool(req_text)
    rep = build_report(
        ir, all_findings, ran, mode,
        crosscheck=cc, drc=drc, client_version=ver, source=os.path.abspath(path),
        llm=l2.to_dict() if include_llm else None,
        req=req_text,
        fix=fix_res.to_dict() if fix_res is not None else None,
    )

    if args.json:
        import json
        _write_atomic(args.json, json.dumps(rep, ensure_ascii=False, indent=2) + "\n")
    if args.report:
        _write_atomic(args.report, to_markdown(rep))
    if getattr(args, "markdown_out", None):
        _write_atomic(args.markdown_out, to_audit_markdown(rep))
    _print_summary(rep, out)

    if fix_res is not None:
        if fix_res.status == "rolled_back":
            err.write("自动修复验证失败并已回滚（退出码 4）：%s\n" % fix_res.error)
            return EXIT_FIX_FAIL
        if fix_res.status == "fixed":
            after_errs = sum(1 for f in fix_res.after_findings if f.severity == "ERROR")
            after_warns = sum(1 for f in fix_res.after_findings if f.severity == "WARN")
            if args.fail_on == "error" and after_errs:
                return EXIT_FINDINGS
            if args.fail_on == "warn" and (after_errs or after_warns):
                return EXIT_FINDINGS
            if cc_degraded or l2.degraded:
                return EXIT_WARN
            return EXIT_OK

    s = rep["summary"]
    if args.fail_on == "error" and s["errors"]:
        return EXIT_FINDINGS
    if args.fail_on == "warn" and (s["errors"] or s["warnings"]):
        return EXIT_FINDINGS
    if cc_degraded or l2.degraded:
        reasons = []
        if cc_degraded:
            reasons.append("网表与客户端不一致")
        if l2.degraded:
            reasons.append("LLM 降级（%s）" % (l2.reason or "通道不可用"))
        err.write("警告：%s，结果仅供参考（退出码 10）。\n" % "；".join(reasons))
        return EXIT_WARN
    return EXIT_OK


def _manifest_file(path):
    p = str(path)
    if os.path.isdir(p):
        for fn in sorted(os.listdir(p)):
            if fn.endswith(".eprj3"):
                return os.path.join(p, fn)
    return p


def main(argv=None, client=None, out=None, err=None):
    err = err or sys.stderr
    p = _parser()
    args = p.parse_args(argv)
    if args.mcp == "stdio" or args.cmd == "mcp":
        from .mcp_server import serve_stdio
        return serve_stdio()
    if args.cmd == "rules":
        for rid, spec in RULES.items():
            (out or sys.stdout).write("%s  [%s]  %s\n    依据：%s\n" % (rid, spec.severity, spec.name, spec.source))
        return EXIT_OK
    if args.cmd != "check":
        p.print_help(err)
        return EXIT_ENV
    if args.rules:
        bad = sorted({r.strip().upper() for r in args.rules.split(",")} - set(RULES))
        if bad:
            p.error("未知规则 %s（可用：%s）" % (bad, ", ".join(RULES)))
    try:
        return _check(args, client=client, out=out, err=err)
    except EnvError as exc:
        err.write("环境不满足：%s\n" % exc)
        return EXIT_ENV
    except ProjectParseError as exc:
        err.write("工程无法解析：%s\n" % exc)
        for i in getattr(exc, "issues", None) or []:
            err.write("  - %s:%s %s\n" % (i.get("file", ""), i.get("line", ""), i.get("problem", "")))
        return EXIT_PARSE
    except PreflightError as exc:
        err.write("错误：%s\n" % exc)
        return exc.exit_code


if __name__ == "__main__":      # pragma: no cover
    sys.exit(main())
