"""`preflight` 命令行入口。

退出码：
  0  检查完成，没有达到 --fail-on 门槛的问题
  1  检查完成，发现 ERROR 级问题（--fail-on error，默认）/ 或原工程完整性被破坏
  2  环境不满足（找不到 lceda-pro、版本 < 4.1.118、连不上客户端）
  3  工程无法解析（坏文件；不会留下任何输出文件）
  4  自动修复失败并已回滚（预留，Sprint 1 的 check 不改工程）
  10 降级告警：检查完成但与客户端网表交叉校验不一致
"""
import argparse
import os
import sys
import tempfile

from . import (EXIT_ENV, EXIT_OK, EXIT_PARSE, EXIT_WARN, __version__)
from .cli_bridge import LcedaClient, crosscheck
from .errors import EnvError, PreflightError, ProjectParseError
from .ir import check_manifest, find_schematic_files, load_project, project_dir
from .report import build_report, to_markdown
from .rules import RULES, run_rules

EXIT_FINDINGS = 1


def _write_atomic(path, text):
    d = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".preflight_", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _parser():
    p = argparse.ArgumentParser(prog="preflight", description="出板前哨：嘉立创EDA 专业版原理图出板前自检")
    p.add_argument("--version", action="version", version="preflight %s" % __version__)
    sub = p.add_subparsers(dest="cmd")
    c = sub.add_parser("check", help="检查一个 .eprj3 工程")
    c.add_argument("path", help=".eprj3 文件（或其所在目录）")
    c.add_argument("--offline", action="store_true", help="只解析文件，不调用 lceda-pro 客户端")
    c.add_argument("--json", metavar="OUT", help="把完整结果写成 JSON")
    c.add_argument("--report", metavar="OUT.md", help="把人话报告写成 Markdown")
    c.add_argument("--client", metavar="PATH", help="lceda-pro 可执行文件路径（默认自动查找）")
    c.add_argument("--drc", action="store_true", help="联机时顺带跑客户端自带 DRC，结果放进 JSON")
    c.add_argument("--rules", metavar="R01,R02", help="只跑指定规则（逗号分隔）")
    c.add_argument("--fail-on", choices=("error", "warn", "never"), default="error",
                   help="发现该级别及以上问题时退出码为 1（默认 error）")
    sub.add_parser("rules", help="列出全部规则")
    return p


def _print_summary(rep, out):
    s = rep["summary"]
    out.write("preflight %s · %s（%s）\n" % (__version__, rep["project"], "联机" if rep["mode"] == "online" else "离线"))
    out.write("元件 %d · 网络 %d · 引脚 %d/%d 已连接\n" % (s["components"], s["nets"], s["pins_connected"], s["pins_total"]))
    cc = rep.get("crosscheck")
    if cc:
        out.write("客户端网表交叉校验：%s（%d 网络 / %d 引脚）\n"
                  % ("一致" if cc["match"] else "不一致", cc["nets_client"], cc["pins_client"]))
    out.write("规则 %d 条 → ERROR %d · WARN %d\n" % (s["rules_run"], s["errors"], s["warnings"]))
    for f in rep["findings"]:
        out.write("  [%s] %s %s — %s\n" % (f["severity"], f["rule"], f["title"], f["message"]))


def _check(args, client=None, out=None, err=None):
    out = out or sys.stdout
    err = err or sys.stderr
    path = args.path
    only = {r.strip().upper() for r in args.rules.split(",")} if args.rules else None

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

    cc = None
    degraded = False
    if mode == "online":
        res = client.extract_netlist(project_dir(path), os.path.basename(_manifest_file(path)), with_drc=args.drc)
        cc = crosscheck(ir, res["netlist"])
        degraded = not cc["match"]
        drc = res.get("drc")
    rep = build_report(ir, findings, ran, mode, crosscheck=cc, drc=drc, client_version=ver, source=os.path.abspath(path))

    if args.json:
        import json
        _write_atomic(args.json, json.dumps(rep, ensure_ascii=False, indent=2) + "\n")
    if args.report:
        _write_atomic(args.report, to_markdown(rep))
    _print_summary(rep, out)

    s = rep["summary"]
    if args.fail_on == "error" and s["errors"]:
        return EXIT_FINDINGS
    if args.fail_on == "warn" and (s["errors"] or s["warnings"]):
        return EXIT_FINDINGS
    if degraded:
        err.write("警告：本工具的网表与客户端网表不一致，结果仅供参考（退出码 10）。\n")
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
