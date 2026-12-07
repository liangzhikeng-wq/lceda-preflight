#!/usr/bin/env python3
"""参考工程验收流水线（蓝图 §2.1 的 5 步）。只读：除了 --update-golden / --write-lock 明确要求写的两个文件，不改任何东西。

  步骤 1  format validate，只信内层 value.ok                     （联机；--offline 时 SKIPPED）
  步骤 2  在副本上开会话，取客户端 Protel2 网表，和 golden 比对  （联机；--offline 时 SKIPPED）
  步骤 3  离线解析出的网表 vs golden 网表，必须 100% 一致
  步骤 4  离线解析 + 跑全部规则，必须 0 ERROR
  步骤 5  原工程目录 SHA256：和锁文件一致 + 验收前后不变（没有锁文件或锁文件坏了 = FAIL；首次建锁加 --write-lock）

用法：
  python scripts/probe/verify_fixture.py demo555 --offline          # 离线干跑（不需要 EDA 客户端）
  python scripts/probe/verify_fixture.py tp4056 --update-golden --write-lock   # 真机建好后首次验收：五步全过才存 golden 网表 + 目录哈希锁
  python scripts/probe/verify_fixture.py tp4056                     # 之后每次验收：对着 golden 和锁文件查
  python scripts/probe/verify_fixture.py path/to/x.eprj3 --json out/x.verify.json

退出码：0 = 通过（离线干跑通过时结论是 OFFLINE_PASS，不等于五步验收通过）；1 = 有步骤没过；
        2 = 环境问题（客户端缺失/连不上）或参数不安全（如输出文件指到工程目录里）；3 = 工程不存在或解析不了。
"""
import argparse
import json
import os
import re
import sys
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.join(ROOT, "src") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "src"))

from lceda_preflight.cli_bridge import (  # noqa: E402
    IntegrityError, LcedaClient, crosscheck, parse_protel2, tree_hashes)
from lceda_preflight.errors import EnvError, ProjectParseError  # noqa: E402
from lceda_preflight.ir import check_manifest, find_schematic_files, load_project, project_dir  # noqa: E402
from lceda_preflight.rules import run_rules  # noqa: E402

EXIT_OK, EXIT_FAIL, EXIT_ENV, EXIT_PARSE = 0, 1, 2, 3
IGNORED = {".DS_Store"}          # Finder 自己生成的文件，不算工程内容
PASS, FAIL, SKIPPED = "PASS", "FAIL", "SKIPPED"


def tree_lock(root):
    """工程目录 {相对路径: sha256}，忽略 .DS_Store；路径统一用 /。"""
    return {k.replace(os.sep, "/"): v for k, v in tree_hashes(root).items() if os.path.basename(k) not in IGNORED}


def diff_trees(a, b):
    return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))


def resolve(target, root=ROOT):
    """fixture 名（demo555）或 .eprj3 / 工程目录路径 → (名字, .eprj3 路径)。找不到 → ProjectParseError。"""
    t = str(target)
    if os.sep not in t and "/" not in t and not t.endswith(".eprj3") and not os.path.exists(t):
        d = os.path.join(root, "fixtures", t)
        if not os.path.isdir(d):
            raise ProjectParseError("fixture「%s」还没建：%s 不存在（先用 scripts/probe/build_%s.js 真机建图）" % (t, d, t))
        t = d
    if os.path.isdir(t):
        cands = sorted(f for f in os.listdir(t) if f.endswith(".eprj3"))
        if not cands:
            raise ProjectParseError("%s: 目录里没有 .eprj3 清单文件" % t)
        t = os.path.join(t, cands[0])
    if not os.path.isfile(t):
        raise ProjectParseError("%s: 工程文件不存在" % t)
    t = os.path.abspath(t)
    return os.path.basename(os.path.dirname(t)), t


def read_lock(path):
    """读锁文件并严格校验结构，返回 {相对路径: sha256}。结构不对一律 ValueError（坏锁不能当成"没锁"放行）。"""
    with open(path, encoding="utf8") as f:
        data = json.load(f)
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, dict) or not files:
        raise ValueError("files 必须是非空的 {相对路径: sha256} 表")
    if data.get("algo") != "sha256":
        raise ValueError("algo 必须是 sha256")
    for k, v in files.items():
        if not isinstance(k, str) or not k or k.startswith("/") or "\\" in k or ".." in k.split("/"):
            raise ValueError("非法路径：%r" % (k,))
        if not isinstance(v, str) or not re.fullmatch(r"[0-9a-f]{64}", v):
            raise ValueError("%s 的哈希不是 64 位小写十六进制" % k)
    return files


def _ident(path):
    """路径"身份"：解析符号链接后，再抹平大小写和 Unicode 写法差异。
    macOS/Windows 的磁盘默认不分大小写（g.net 和 G.NET 是同一个文件），光比 realpath 字符串会漏判；
    这里一律按不分大小写处理——在分大小写的磁盘上会多拦"只差大小写"的两个路径，宁可多拦。"""
    return unicodedata.normalize("NFC", os.path.realpath(path)).casefold()


def _inside(path, directory):
    p, d = _ident(path), _ident(directory)
    return p == d or p.startswith(d + os.sep)


def guard_outputs(pdir, golden, lock, json_out=None, update_golden=False, write_lock=False):
    """动手前检查所有要写的文件：不许落在被验收的工程目录里；golden / 锁文件 / 报告三者的
    最终路径和临时路径（.tmp）两两不许重合（_write_atomic 先写 .tmp 再改名，撞上就会吃掉别的文件）。违规 → ValueError。"""
    roles = {"golden 网表": golden, "锁文件": lock}
    if json_out:
        roles["--json 报告"] = json_out
    writes = set()
    if update_golden:
        writes.add("golden 网表")
    if write_lock:
        writes.add("锁文件")
    if json_out:
        writes.add("--json 报告")
    # 每个角色占用的路径：读的只占最终路径；要写的还占 .tmp
    occupied = {r: {_ident(p)} | ({_ident(p + ".tmp")} if r in writes else set()) for r, p in roles.items()}
    for r in writes:
        for p in (roles[r], roles[r] + ".tmp"):      # 必须用原始路径：把抹平后的身份串再解析一遍符号链接可能指到别处
            if _inside(p, pdir):
                raise ValueError("%s 不许写进被验收的工程目录：%s" % (r, p))
    names = sorted(roles)
    for i, r1 in enumerate(names):
        for r2 in names[i + 1:]:
            clash = occupied[r1] & occupied[r2]
            if clash:
                raise ValueError("%s 和 %s 的路径（含临时文件 .tmp）撞了：%s" % (r1, r2, sorted(clash)))


def _write_atomic(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf8", newline="") as f:
        f.write(text)
    os.replace(tmp, path)


def verify(target, offline=False, golden=None, lock=None, update_golden=False, write_lock=False,
           client=None, client_bin=None, root=ROOT, json_out=None):
    """跑 5 步，返回报告 dict（verdict / exit_code / steps）。工程找不到或环境问题直接抛异常；参数不安全抛 ValueError。
    golden 和锁文件只在全部步骤通过后才写；json_out 只用来做写入位置检查，报告由调用方写。"""
    if offline and update_golden:
        raise ValueError("--offline 拿不到客户端网表，不能和 --update-golden 一起用")
    name, eprj3 = resolve(target, root)
    pdir = project_dir(eprj3)
    golden = golden or os.path.join(root, "tests", "golden", name + ".protel2.net")
    lock = lock or os.path.join(root, "tests", "golden", name + ".tree.sha256.json")
    guard_outputs(pdir, golden, lock, json_out, update_golden, write_lock)
    steps = []

    def step(no, title, status, detail, **extra):
        steps.append(dict(step=no, title=title, status=status, detail=detail, **extra))

    # ---- 步骤 5 前半：先拍哈希快照，并和锁文件比 ----
    before = tree_lock(pdir)
    lock_note = ""
    lock_bad = None
    if os.path.isfile(lock):
        try:
            locked = read_lock(lock)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            locked, lock_bad = None, "锁文件读不了或结构不对：%s" % exc
        if locked is not None:
            changed = diff_trees(locked, before)
            if changed:
                lock_bad = "工程目录和锁文件不一致（被改过）：%s" % changed
            else:
                lock_note = "与锁文件一致（%d 个文件）" % len(before)
    elif write_lock:
        lock_note = "首次建锁：之前没有锁文件，验收前的改动查不出来，只做了前后对比"
    else:
        lock_bad = "没有锁文件：%s（查不出验收前有没有被改过；首次建锁请加 --write-lock）" % lock

    check_manifest(eprj3)
    sch_files = find_schematic_files(eprj3)
    if not sch_files:
        raise ProjectParseError("%s: 工程里没有 .esch2 原理图文件" % eprj3)

    # ---- 步骤 1/2：联机部分 ----
    client_raw = None
    candidate = None                 # --update-golden 时的候选 golden 文本，全部通过后才落盘
    integrity_err = None
    if offline:
        step(1, "format validate（内层 value.ok）", SKIPPED, "--offline：没有调用客户端，未验证")
        step(2, "客户端 Protel2 网表（副本上取）", SKIPPED, "--offline：没有调用客户端，未验证")
    else:
        client = client or LcedaClient(binary=client_bin)
        ver = client.ensure()
        try:
            for f in sch_files:
                client.validate_file(f)
            step(1, "format validate（内层 value.ok）", PASS, "%d 个 .esch2 通过，客户端 %s" % (len(sch_files), ".".join(map(str, ver))))
        except ProjectParseError as exc:
            step(1, "format validate（内层 value.ok）", FAIL, str(exc))
        if steps[-1]["status"] == PASS:
            try:
                res = client.extract_netlist(pdir, os.path.basename(eprj3))
                client_raw = res["raw_netlist"]
                cnets = res["netlist"]
                if update_golden:
                    candidate = client_raw
                    step(2, "客户端 Protel2 网表（副本上取）", PASS if cnets else FAIL,
                         "取到 %d 个网络，作为候选 golden（全部步骤通过后才写入 %s）" % (len(cnets), golden))
                elif not os.path.isfile(golden):
                    step(2, "客户端 Protel2 网表（副本上取）", FAIL, "golden 不存在：%s（首次验收请加 --update-golden）" % golden)
                else:
                    with open(golden, encoding="utf8") as f:
                        gnets = parse_protel2(f.read())
                    if gnets == cnets:
                        step(2, "客户端 Protel2 网表（副本上取）", PASS, "客户端网表与 golden 一致（%d 网络）" % len(cnets))
                    else:
                        bad = sorted(n for n in set(gnets) | set(cnets) if gnets.get(n) != cnets.get(n))
                        step(2, "客户端 Protel2 网表（副本上取）", FAIL, "客户端网表与 golden 不一致（golden 过期或工程被改）：%s" % bad[:20])
            except IntegrityError as exc:
                integrity_err = str(exc)
                step(2, "客户端 Protel2 网表（副本上取）", FAIL, integrity_err)
        else:
            step(2, "客户端 Protel2 网表（副本上取）", SKIPPED, "步骤 1 没过，不打开工程")

    # ---- 步骤 3/4：离线解析 ----
    ir = load_project(eprj3)
    summary = ir.summary()
    if update_golden and candidate is None:
        step(3, "IR vs golden 网表 100% 一致", FAIL, "--update-golden 但没拿到客户端网表，没有可比对的候选 golden")
    elif not update_golden and not os.path.isfile(golden):
        step(3, "IR vs golden 网表 100% 一致", FAIL, "golden 不存在：%s" % golden)
    else:
        if update_golden:
            gnets = parse_protel2(candidate)
        else:
            with open(golden, encoding="utf8") as f:
                gnets = parse_protel2(f.read())
        if not gnets:
            step(3, "IR vs golden 网表 100% 一致", FAIL, "golden 里一个网络都解析不出来（空文件或格式不对）：%s" % golden)
        else:
            cc = crosscheck(ir, gnets)
            ok = bool(cc["match"]) and cc["nets_ir"] == cc["nets_client"] > 0 and cc["pins_ir"] == cc["pins_client"] > 0
            step(3, "IR vs golden 网表 100% 一致", PASS if ok else FAIL,
                 "网络 %d/%d · 引脚 %d/%d（IR/golden）%s" % (cc["nets_ir"], cc["nets_client"], cc["pins_ir"], cc["pins_client"],
                                                       "" if ok else "；差异 %d 处" % len(cc["diffs"])),
                 diffs=cc["diffs"][:50])
    findings, ran = run_rules(ir)
    errors = [f for f in findings if f.severity == "ERROR"]
    warns = [f for f in findings if f.severity == "WARN"]
    step(4, "离线规则检查 0 ERROR", PASS if not errors and ran else FAIL,
         "规则 %d 条 → ERROR %d · WARN %d" % (len(ran), len(errors), len(warns)),
         errors=[{"rule": f.rule, "title": f.title} for f in errors],
         warnings=[{"rule": f.rule, "title": f.title} for f in warns])

    # ---- 步骤 5 后半：前后对比 ----
    after = tree_lock(pdir)
    moved = diff_trees(before, after)
    if lock_bad:
        step(5, "原工程目录 SHA256 锁", FAIL, lock_bad)
    elif moved or integrity_err:
        step(5, "原工程目录 SHA256 锁", FAIL, "验收过程中原工程文件变了：%s" % (moved or integrity_err))
    else:
        step(5, "原工程目录 SHA256 锁", PASS, "验收前后不变；" + lock_note)

    failed = [s for s in steps if s["status"] == FAIL]
    skipped = [s for s in steps if s["status"] == SKIPPED]
    if failed:
        verdict = "FAIL"
    elif skipped:
        verdict = "OFFLINE_PASS"        # 步骤 1/2 没做，不能当成五步验收通过
    else:
        verdict = "PASS"
    golden_written = None
    if update_golden:
        if verdict == "PASS":
            _write_atomic(golden, candidate)
            golden_written = golden
        else:
            golden_written = "没写：有步骤没过，旧 golden 原样保留"
    lock_written = None
    if write_lock:
        if verdict == "FAIL":
            lock_written = "没写：有步骤没过"
        else:
            _write_atomic(lock, json.dumps({"fixture": name, "algo": "sha256", "ignored": sorted(IGNORED), "files": after},
                                           ensure_ascii=False, indent=1, sort_keys=True) + "\n")
            lock_written = lock
    return {
        "fixture": name, "project": eprj3, "mode": "offline" if offline else "online", "verdict": verdict,
        "exit_code": EXIT_FAIL if failed else EXIT_OK, "summary": summary, "golden": golden, "lock": lock,
        "lock_written": lock_written, "golden_written": golden_written, "steps": sorted(steps, key=lambda s: s["step"]),
    }


def main(argv=None, client=None, out=None):
    out = out or sys.stdout
    ap = argparse.ArgumentParser(prog="verify_fixture.py", description="参考工程 5 步验收流水线")
    ap.add_argument("target", help="fixture 名（如 demo555）或 .eprj3 / 工程目录路径")
    ap.add_argument("--offline", action="store_true", help="离线干跑：跳过步骤 1/2（不调用 EDA 客户端）")
    ap.add_argument("--golden", help="golden Protel2 网表路径（默认 tests/golden/<名>.protel2.net）")
    ap.add_argument("--lock", help="目录哈希锁文件（默认 tests/golden/<名>.tree.sha256.json）")
    ap.add_argument("--update-golden", action="store_true", help="把客户端网表写成 golden（只在联机时可用）")
    ap.add_argument("--write-lock", action="store_true", help="全部通过后写入/更新目录哈希锁")
    ap.add_argument("--client", help="lceda-pro 可执行文件路径")
    ap.add_argument("--json", help="把完整报告写到这个 JSON 文件")
    a = ap.parse_args(argv)
    if a.offline and a.update_golden:
        ap.error("--offline 拿不到客户端网表，不能和 --update-golden 一起用")
    try:
        rep = verify(a.target, offline=a.offline, golden=a.golden, lock=a.lock, update_golden=a.update_golden,
                     write_lock=a.write_lock, client=client, client_bin=a.client, json_out=a.json)
    except ValueError as exc:
        out.write("参数问题：%s\n" % exc)
        return EXIT_ENV
    except ProjectParseError as exc:
        out.write("无法验收：%s\n" % exc)
        return EXIT_PARSE
    except EnvError as exc:
        out.write("环境问题：%s\n" % exc)
        return EXIT_ENV
    if a.json:
        _write_atomic(a.json, json.dumps(rep, ensure_ascii=False, indent=2) + "\n")
    s = rep["summary"]
    out.write("verify_fixture · %s（%s）\n" % (rep["fixture"], "离线干跑" if a.offline else "联机"))
    out.write("元件 %d · 网络 %d · 引脚 %d/%d 已连接\n" % (s["components"], s["nets"], s["pins_connected"], s["pins_total"]))
    for st in rep["steps"]:
        out.write("  [%s] 步骤 %d %s — %s\n" % (st["status"], st["step"], st["title"], st["detail"]))
    if rep["golden_written"]:
        out.write("golden 网表：%s\n" % rep["golden_written"])
    if rep["lock_written"]:
        out.write("目录哈希锁：%s\n" % rep["lock_written"])
    note = {"PASS": "五步全过", "FAIL": "有步骤没过",
            "OFFLINE_PASS": "离线部分通过；步骤 1/2 没做，不等于五步验收通过"}[rep["verdict"]]
    out.write("结论：%s（%s）\n" % (rep["verdict"], note))
    return rep["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
