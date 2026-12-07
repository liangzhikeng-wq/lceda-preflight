"""故障注入基准运行器：跑题 → 判定 → 统计 → 出报告（规格书 F2 §2.4 / §2.5）。

    python -m bench.run_bench [--items bench/items.json] [--out bench/out]
           [--only D05,C03] [--fixture demo555] [--mode memory|tempcopy]
           [--save-baseline] [--freeze [--force]] [--allow-unfrozen]
           [--allow-missing-fixtures] [--dump D05 --to DIR]

退出码：0 = 全达标；1 = 检出率或误报不达标；2 = 完整性问题（原工程被改、有 INVALID 题、
题库校验失败/指纹对不上、缺 fixture 又没带放行开关）。完整性优先于成绩：出 2 时报告照出，首行写「本轮成绩无效」。

三道护栏：① 跑前跑后对每个 fixture 目录逐文件算 SHA256，不等就整轮判废；
② 每题声明 touch（允许变化的范围），注入后的电路差异超出声明或为空 → INVALID；
③ 题库指纹锁 items.lock，题库被改过就拒跑。
"""
import argparse
import datetime
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(_HERE)
if os.path.join(REPO, "src") not in sys.path:      # 允许不装包直接 python -m bench.run_bench
    sys.path.insert(0, os.path.join(REPO, "src"))

from lceda_preflight import cli as _cli                      # noqa: E402
from lceda_preflight.cli_bridge import tree_hashes           # noqa: E402
from lceda_preflight.ir import project_dir                   # noqa: E402
from lceda_preflight.rules import RULES, run_rules           # noqa: E402

from bench.fault_injector import InjectError, Session        # noqa: E402

SEV = {"WARN": 1, "ERROR": 2}
PASS_RATE = 0.90
BASE_RULES = 12                     # 补丁前的规则数；规则数是它才允许无 --force 冻结
G1 = {"total": 70, "groups": {"D": 14, "T": 11, "C": 14, "E": 15, "S": 16},
      "stars": {"D05", "T01", "T06", "C03", "C06", "C09", "E02", "E03", "E07", "E10", "S03", "S04"}}

_TOP_KEYS = {"schema_version", "source", "scope", "fixtures", "items", "note"}
_ITEM_REQ = {"id", "fixture", "title", "ops", "expect", "touch", "neighbor"}
_ITEM_OPT = {"star", "conditional", "replaces", "note"}
_EXPECT_REQ = {"rule", "min_severity"}
_EXPECT_OPT = {"refs_any", "nets_any", "title_contains"}
_NEIGHBOR_KEYS = {"title", "ops", "touch"}
_NEUTRAL_KEYS = {"id", "fixture", "title", "ops", "touch"}


class BenchConfigError(Exception):
    """题库/锁/命令行本身有问题 → 退出码 2。"""


# ------------------------------------------------------------------ 题库加载与校验
def _read_json(path, what):
    try:
        with open(path, "rb") as f:
            raw = f.read()
        return raw, json.loads(raw.decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise BenchConfigError("%s 读不了或不是合法 JSON：%s（%s）" % (what, path, exc))


def _keys(d, req, opt, where):
    if not isinstance(d, dict):
        raise BenchConfigError("%s 必须是对象" % where)
    missing, extra = sorted(req - set(d)), sorted(set(d) - req - opt)
    if missing or extra:
        raise BenchConfigError("%s 字段不对：缺 %s，多 %s" % (where, missing, extra))


def _str_list(v, where, allow_empty=True):
    if not isinstance(v, list) or any(not isinstance(x, str) or not x for x in v) or (not v and not allow_empty):
        raise BenchConfigError("%s 必须是%s字符串数组" % (where, "" if allow_empty else "非空"))


def load_items(path):
    """读题库并做 §2.3.1 的启动校验。返回 spec（多带 _sha256 / _path）。"""
    raw, spec = _read_json(path, "题库")
    _keys(spec, _TOP_KEYS - {"note"}, {"note"}, "题库顶层")
    if spec["schema_version"] != 1:
        raise BenchConfigError("题库 schema_version 只认 1")
    if spec["scope"] not in ("g1", "partial"):
        raise BenchConfigError("题库 scope 只能是 g1（完整 70 题）或 partial（阶段性题库，不能当 G1 成绩）")
    if not isinstance(spec["fixtures"], dict) or not spec["fixtures"] or \
            any(not isinstance(v, str) or not v for v in spec["fixtures"].values()):
        raise BenchConfigError("题库 fixtures 必须是 {名字: 路径} 且不为空")
    if not isinstance(spec["items"], list) or not spec["items"]:
        raise BenchConfigError("题库 items 必须是非空数组")
    seen, groups, stars = set(), {}, set()
    for it in spec["items"]:
        where = "题目 %s" % (it.get("id") if isinstance(it, dict) else "?")
        _keys(it, _ITEM_REQ, _ITEM_OPT, where)
        iid = it["id"]
        if not isinstance(iid, str) or len(iid) != 3 or iid[0] not in G1["groups"] or not iid[1:].isdigit():
            raise BenchConfigError("题目 id 写法不对：%r（应为 D01…S16）" % (iid,))
        if iid in seen:
            raise BenchConfigError("题目 id 重复：%s" % iid)
        seen.add(iid)
        if it["fixture"] not in spec["fixtures"]:
            raise BenchConfigError("%s 的 fixture %r 不在 fixtures 表里" % (where, it["fixture"]))
        if not isinstance(it["title"], str) or not it["title"].strip():
            raise BenchConfigError("%s 缺题面 title" % where)
        if not isinstance(it["ops"], list) or not it["ops"]:
            raise BenchConfigError("%s 的 ops 必须是非空数组" % where)
        _str_list(it["touch"], "%s 的 touch" % where, allow_empty=False)
        e = it["expect"]
        _keys(e, _EXPECT_REQ, _EXPECT_OPT, "%s 的 expect" % where)
        if e["rule"] not in RULES and not (isinstance(e["rule"], str) and e["rule"][:1] == "R" and e["rule"][1:].isdigit()):
            raise BenchConfigError("%s 的 expect.rule 写法不对：%r" % (where, e["rule"]))
        if e["min_severity"] not in SEV:
            raise BenchConfigError("%s 的 expect.min_severity 只能是 ERROR / WARN" % where)
        if not e.get("refs_any") and not e.get("nets_any"):
            raise BenchConfigError("%s 的 expect 必须给 refs_any 或 nets_any（位置对不上不算检出）" % where)
        for k in ("refs_any", "nets_any"):
            if k in e:
                _str_list(e[k], "%s 的 expect.%s" % (where, k), allow_empty=False)
        if "title_contains" in e and (not isinstance(e["title_contains"], str) or not e["title_contains"]):
            raise BenchConfigError("%s 的 expect.title_contains 必须是非空字符串" % where)
        nb = it["neighbor"]
        _keys(nb, _NEIGHBOR_KEYS, set(), "%s 的 neighbor" % where)
        if not isinstance(nb["ops"], list):
            raise BenchConfigError("%s 的 neighbor.ops 必须是数组" % where)
        _str_list(nb["touch"], "%s 的 neighbor.touch" % where)
        for k in ("star", "conditional"):
            if k in it and not isinstance(it[k], bool):
                raise BenchConfigError("%s 的 %s 必须是 true/false" % (where, k))
        groups[iid[0]] = groups.get(iid[0], 0) + 1
        if it.get("star"):
            stars.add(iid)
    # 数量与 ★ 口径：完整题库严格对齐蓝图；阶段性题库只能是它的子集，且 ★ 标记必须与蓝图一致
    if spec["scope"] == "g1":
        if len(seen) != G1["total"] or groups != G1["groups"]:
            raise BenchConfigError("完整题库必须 70 题且分组 = %s，实际 %d 题 %s" % (G1["groups"], len(seen), groups))
        if stars != G1["stars"]:
            raise BenchConfigError("★ 题必须恰好是 %s，实际 %s" % (sorted(G1["stars"]), sorted(stars)))
    else:
        over = {g: n for g, n in groups.items() if n > G1["groups"][g]}
        if over:
            raise BenchConfigError("分组题数超过蓝图上限：%s" % over)
        if stars != (G1["stars"] & seen):
            raise BenchConfigError("★ 标记与蓝图不一致：应为 %s，实际 %s" % (sorted(G1["stars"] & seen), sorted(stars)))
    spec["_sha256"] = hashlib.sha256(raw).hexdigest()
    spec["_path"] = os.path.abspath(path)
    return spec


def load_neutral(path, spec):
    """中性改动专项（可没有这个文件）。返回 (条目列表, sha256 或 None)。"""
    if not os.path.exists(path):
        return [], None
    raw, data = _read_json(path, "中性改动库")
    _keys(data, {"schema_version", "items"}, {"note"}, "中性改动库顶层")
    if not isinstance(data["items"], list):
        raise BenchConfigError("中性改动库 items 必须是数组")
    ids = set()
    for it in data["items"]:
        where = "中性改动 %s" % (it.get("id") if isinstance(it, dict) else "?")
        _keys(it, _NEUTRAL_KEYS, set(), where)
        if it["id"] in ids:
            raise BenchConfigError("中性改动 id 重复：%s" % it["id"])
        ids.add(it["id"])
        if it["fixture"] not in spec["fixtures"]:
            raise BenchConfigError("%s 的 fixture %r 不在 fixtures 表里" % (where, it["fixture"]))
        if not isinstance(it["ops"], list) or not it["ops"]:
            raise BenchConfigError("%s 的 ops 必须是非空数组" % where)
        _str_list(it["touch"], "%s 的 touch" % where)
    return data["items"], hashlib.sha256(raw).hexdigest()


# ------------------------------------------------------------------ 护栏③：题库指纹锁
def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _git_head():
    try:
        r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True, timeout=10)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _load_lock(lock_path):
    if not os.path.exists(lock_path):
        return None
    _raw, lock = _read_json(lock_path, "题库指纹锁")
    if not isinstance(lock, dict) or not isinstance(lock.get("current"), dict) or not isinstance(lock.get("history"), list):
        raise BenchConfigError("题库指纹锁格式不对：%s" % lock_path)
    return lock


def freeze(spec, neutral_sha, lock_path, force=False):
    """生成/更新 items.lock。规则数 = 12（补丁前）才允许直接冻结；其余情况必须 --force 并留痕。"""
    lock = _load_lock(lock_path)
    after_patch = len(RULES) != BASE_RULES
    if after_patch and not force:
        raise BenchConfigError("当前规则数 %d ≠ %d（已打过补丁），冻结必须加 --force，并会在锁里记 frozen_after_patch"
                               % (len(RULES), BASE_RULES))
    entry = {"items_sha256": spec["_sha256"], "neutral_sha256": neutral_sha, "frozen_at": _now(),
             "git_head": _git_head(), "rules_count": len(RULES), "scope": spec["scope"],
             "items_total": len(spec["items"]), "frozen_after_patch": after_patch}
    if lock is not None:
        cur = lock["current"]
        if (cur.get("items_sha256"), cur.get("neutral_sha256")) == (entry["items_sha256"], entry["neutral_sha256"]):
            return lock, False                                 # 指纹没变，什么都不写
        if not force:
            raise BenchConfigError("题库已冻结且内容变了；确属允许的改动（补题/条件题换题）才加 --force 重新冻结")
        history = lock["history"] + [cur]
    else:
        history = []
    lock = {"schema_version": 1, "current": entry, "history": history}
    _cli._write_atomic(lock_path, json.dumps(lock, ensure_ascii=False, indent=2) + "\n")
    return lock, True


def check_frozen(spec, neutral_sha, lock_path):
    """→ {"frozen": 有没有锁, "match": 指纹对不对, "lock": 当前锁条目, "why": 说明}"""
    lock = _load_lock(lock_path)
    if lock is None:
        return {"frozen": False, "match": False, "lock": None, "history": 0, "why": "题库还没冻结（没有 items.lock）"}
    cur = lock["current"]
    why = []
    if cur.get("items_sha256") != spec["_sha256"]:
        why.append("items.json 与冻结时的指纹不一致")
    if cur.get("neutral_sha256") != neutral_sha:
        why.append("neutral.json 与冻结时的指纹不一致")
    return {"frozen": True, "match": not why, "lock": cur, "history": len(lock["history"]), "why": "；".join(why)}


# ------------------------------------------------------------------ 临时副本（唯一会落盘的地方，且只落在临时目录）
_PROTECTED = set()          # 原工程目录的真实路径；任何写入都不许落在它们里面


def _inside(path, root):
    path, root = os.path.realpath(path), os.path.realpath(root)
    return path == root or path.startswith(root + os.sep)


def _guarded_write(path, text, allowed_root):
    if not _inside(path, allowed_root) or os.path.realpath(path) == os.path.realpath(allowed_root):
        raise BenchConfigError("拒绝写入：%s 不在允许的目录 %s 里" % (path, allowed_root))
    for prot in _PROTECTED:
        if _inside(path, prot):
            raise BenchConfigError("拒绝写入：%s 落在原工程目录 %s 里" % (path, prot))
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def _copy_with_mutation(sess, m, dst, allowed_root):
    for prot in _PROTECTED:
        if _inside(dst, prot):
            raise BenchConfigError("拒绝把副本放进原工程目录：%s" % dst)
    shutil.copytree(sess.root, dst)
    for fname in m.changed_files():
        _guarded_write(os.path.join(dst, fname), m.text(fname), allowed_root)
    return os.path.join(dst, os.path.relpath(sess.eprj3, sess.root)) if os.path.isfile(sess.eprj3) else dst


def _findings_via_cli(sess, m):
    """tempcopy 模式：把注入后的工程写成临时副本，走完整命令行，读回它的 JSON 结果。"""
    tmp = tempfile.mkdtemp(prefix="lceda_bench_")
    try:
        target = _copy_with_mutation(sess, m, os.path.join(tmp, "proj"), tmp)
        out_json = os.path.join(tmp, "result.json")
        rc = _cli.main(["check", target, "--offline", "--json", out_json], out=io.StringIO(), err=io.StringIO())
        if rc not in (0, 1) or not os.path.exists(out_json):
            raise InjectError("命令行在注入后的副本上没跑通（退出码 %s）" % rc)
        with open(out_json, encoding="utf-8") as f:
            return json.load(f)["findings"]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ 单题判定
def _key(f):
    return (f["rule"], f["severity"], f["title"], tuple(sorted(f["refs"])), tuple(sorted(f["nets"])))


def _brief(f):
    return {"rule": f["rule"], "severity": f["severity"], "title": f["title"],
            "refs": list(f["refs"]), "nets": list(f["nets"])}


def _matches(f, e):
    """这条 Finding 算不算「期望的那一条」：同规则 + 级别够 + 位置对得上 + 标题含指定词。"""
    return (f["rule"] == e["rule"] and SEV.get(f["severity"], 0) >= SEV[e["min_severity"]]
            and (not e.get("refs_any") or bool(set(e["refs_any"]) & set(f["refs"])))
            and (not e.get("nets_any") or bool(set(e["nets_any"]) & set(f["nets"])))
            and (not e.get("title_contains") or e["title_contains"] in f["title"]))


def _inject(sess, salt, ops, touch, mode):
    """注入 → 护栏② → 跑规则。返回 (findings 字典列表, 差异, 选择器解析结果)。"""
    m = sess.fork(salt)
    for op in ops:
        m.apply(op)
    d = m.check_touch(touch)
    if mode == "tempcopy":
        findings = _findings_via_cli(sess, m)
    else:
        findings = [f.to_dict() for f in run_rules(m.build())[0]]
    return findings, d, m.resolved


def _safe_inject(sess, salt, ops, touch, mode):
    try:
        return _inject(sess, salt, ops, touch, mode), None
    except InjectError as exc:
        return None, str(exc)
    except BenchConfigError:
        raise
    except Exception as exc:  # noqa: BLE001  注入后的文本让解析器/连通计算崩了，也是题目问题，不算漏检
        return None, "%s: %s" % (type(exc).__name__, exc)


def _diff_brief(d):
    return {"pins_changed": {k: list(v) for k, v in d["pins_changed"].items()}, "comps_removed": d["comps_removed"],
            "comps_added": d["comps_added"], "props_changed": d["props_changed"],
            "aliases_changed": d["aliases_changed"]}


def run_control(sess, salt, entry, clean_keys, mode, expect=None):
    """近邻对照 / 中性改动：注入后新增 ERROR 必须为 0。
    近邻还多一条：不许报出「本题期望的那种报警」（哪怕只是 WARN）——好坏两种情况报得一样，等于规则分不清。"""
    out = {"title": entry["title"]}
    if not entry["ops"]:
        if entry["touch"]:
            return dict(out, status="INVALID", why="对照没有任何注入步骤，却声明了 touch")
        return dict(out, status="OK", new_errors=[], same_as_expected=[], new_warns=0, note="空对照：等同干净工程")
    got, why = _safe_inject(sess, salt, entry["ops"], entry["touch"], mode)
    if got is None:
        return dict(out, status="INVALID", why=why)
    findings, d, _res = got
    new = [f for f in findings if _key(f) not in clean_keys]
    errs = [_brief(f) for f in new if f["severity"] == "ERROR"]
    same = [_brief(f) for f in new if expect and f["severity"] != "ERROR" and _matches(f, expect)]
    return dict(out, status="FALSE_POSITIVE" if errs or same else "OK", new_errors=errs, same_as_expected=same,
                new_warns=sum(1 for f in new if f["severity"] == "WARN"), diff=_diff_brief(d))


def run_item(sess, item, clean_keys, mode="memory"):
    e = item["expect"]
    res = {"id": item["id"], "fixture": item["fixture"], "title": item["title"], "star": bool(item.get("star")),
           "conditional": bool(item.get("conditional")), "expect": e}
    got, why = _safe_inject(sess, item["id"], item["ops"], item["touch"], mode)
    if got is None:
        return dict(res, status="INVALID", why=why)
    findings, d, resolved = got
    new = [f for f in findings if _key(f) not in clean_keys]              # 只认注入后「新出现」的
    hit = [f for f in new if _matches(f, e)]
    hit_keys = {_key(f) for f in hit}
    return dict(res, status="DETECTED" if hit else "MISSED", matched=[_brief(f) for f in hit],
                also_reported=[_brief(f) for f in new if _key(f) not in hit_keys],
                diff=_diff_brief(d), resolved=resolved,
                neighbor=run_control(sess, item["id"] + "#nb", item["neighbor"], clean_keys, mode, expect=e))


# ------------------------------------------------------------------ 统计
def summarize(spec, results, clean, neutral, sha, frozen, flags, baseline):
    selected = flags["selected"]
    total = selected if flags["filtered"] else (G1["total"] if spec["scope"] == "g1" else len(spec["items"]))
    detected = [r for r in results if r["status"] == "DETECTED"]
    need = -(-total * 9 // 10)                                       # ≥90% 向上取整（70 题 → 63）
    clean_errors = sum(len(c["errors"]) for c in clean.values())
    nb_fp = [r for r in results if r.get("neighbor", {}).get("status") == "FALSE_POSITIVE"]
    nb_invalid = [r for r in results if r.get("neighbor", {}).get("status") == "INVALID"]
    neu_fp = [n for n in neutral if n["status"] == "FALSE_POSITIVE"]
    neu_invalid = [n for n in neutral if n["status"] == "INVALID"]
    invalid = [r for r in results if r["status"] == "INVALID"]
    skipped = [r for r in results if r["status"] == "SKIPPED"]

    integrity = []
    if not sha["ok"]:
        integrity.append("原工程文件在运行期间发生变化：" + "；".join(sha["changes"]))
    if invalid:
        integrity.append("有 %d 题 INVALID：%s" % (len(invalid), ",".join(r["id"] for r in invalid)))
    if nb_invalid:
        integrity.append("有 %d 个近邻对照 INVALID：%s" % (len(nb_invalid), ",".join(r["id"] for r in nb_invalid)))
    if neu_invalid:
        integrity.append("有 %d 条中性改动 INVALID：%s" % (len(neu_invalid), ",".join(n["id"] for n in neu_invalid)))
    if flags["missing_fixtures"] and not flags["allow_missing"]:
        integrity.append("缺 fixture：%s" % ",".join(flags["missing_fixtures"]))
    if not (frozen["frozen"] and frozen["match"]) and not flags["allow_unfrozen"]:
        integrity.append(frozen["why"])

    fails = []
    if len(detected) < need:
        fails.append("检出 %d/%d，低于达标线 %d" % (len(detected), total, need))
    if clean_errors:
        fails.append("干净工程有 %d 条 ERROR" % clean_errors)
    if nb_fp:
        fails.append("近邻对照误报 %d 题：%s" % (len(nb_fp), ",".join(r["id"] for r in nb_fp)))
    if neu_fp:
        fails.append("中性改动误报 %d 条：%s" % (len(neu_fp), ",".join(n["id"] for n in neu_fp)))
    if not (frozen["frozen"] and frozen["match"]):
        fails.append("题库未冻结或与锁不一致（带了 --allow-unfrozen 才跑的，不能当正式成绩）")
    if skipped:
        fails.append("有 %d 题 SKIPPED（缺 fixture）" % len(skipped))

    exit_code = 2 if integrity else (1 if fails else 0)
    caveats = []
    if spec["scope"] != "g1":
        caveats.append("阶段性题库（%d/%d 题），不是 G1 成绩" % (len(spec["items"]), G1["total"]))
    if flags["filtered"]:
        caveats.append("只跑了 %d 题（抽检/筛选），不是完整成绩" % selected)
    if flags["mode"] == "tempcopy":
        caveats.append("tempcopy 模式：注入后的工程写成临时副本，走完整命令行")
    if integrity:
        verdict = "成绩无效（%s）" % "；".join(integrity)
    elif fails:
        verdict = "未达标（%s）" % "；".join(fails)
    else:
        verdict = "达标"

    base = None
    if baseline:
        base = {"detected": baseline.get("detected"), "total": baseline.get("total"),
                "clean_errors": baseline.get("clean_errors"), "saved_at": baseline.get("saved_at"),
                "rules_count": baseline.get("rules_count"),
                "same_items": baseline.get("items_sha256") == spec["_sha256"], "items": baseline.get("items", {})}
    return {
        "generated_at": _now(), "mode": flags["mode"], "rules_count": len(RULES), "scope": spec["scope"],
        "items_sha256": spec["_sha256"], "frozen": frozen, "verdict": verdict, "exit_code": exit_code,
        "caveats": caveats, "integrity_problems": integrity, "fails": fails,
        "totals": {"total": total, "detected": len(detected), "need": need,
                   "rate": round(len(detected) / total, 4) if total else 0.0,
                   "missed": sum(1 for r in results if r["status"] == "MISSED"),
                   "invalid": len(invalid), "skipped": len(skipped), "clean_errors": clean_errors,
                   "neighbor_false_positives": len(nb_fp), "neighbors_run": sum(1 for r in results if "neighbor" in r),
                   "neutral_false_positives": len(neu_fp), "neutral_run": len(neutral)},
        "sha_guard": sha, "clean": clean, "baseline": base, "results": results, "neutral": neutral,
    }


# ------------------------------------------------------------------ Markdown 报告
def _fmt_findings(fs):
    return "；".join("%s[%s] %s" % (f["rule"], f["severity"], f["title"]) for f in fs) or "—"


def _table(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ") for c in r) + " |" for r in rows]
    return out


def to_markdown(rep):
    t, fz, base = rep["totals"], rep["frozen"], rep["baseline"]
    lock = fz.get("lock") or {}
    L = ["# G1 基准报告  %s  规则数 %d  题库指纹 %s  冻结于 %s"
         % (rep["generated_at"][:10], rep["rules_count"], rep["items_sha256"][:12], lock.get("frozen_at") or "未冻结"), ""]
    if rep["exit_code"] == 2:
        L += ["**本轮成绩无效**", ""]
    L += ["结论：%s" % rep["verdict"], ""]
    for c in rep["caveats"]:
        L.append("- 注意：%s" % c)
    if fz["frozen"] and not fz["match"]:
        L.append("- **题库与冻结指纹不一致：%s**" % fz["why"])
    if lock.get("frozen_after_patch"):
        L.append("- **题库是在打过补丁之后冻结的（frozen_after_patch）**")
    if base and not base["same_items"]:
        L.append("- 注意：基线是用另一版题库存的，对比仅供参考")
    L.append("")
    pct = "%.1f%%" % (t["rate"] * 100)
    if base:
        b_det = "%s/%s (%.1f%%)" % (base["detected"], base["total"], 100.0 * base["detected"] / base["total"]) \
            if base.get("total") else "未记录"
        b_err = base.get("clean_errors")
    else:
        b_det = b_err = "未记录"
    sha = rep["sha_guard"]
    L += _table(["项", "本轮", "补丁前基线", "目标"], [
        ["检出", "%d/%d (%s)" % (t["detected"], t["total"], pct), b_det, "≥%d" % t["need"]],
        ["干净工程 ERROR", t["clean_errors"], b_err, 0],
        ["近邻误报", "%d/%d" % (t["neighbor_false_positives"], t["neighbors_run"]), "—", 0],
        ["中性改动误报", "%d/%d" % (t["neutral_false_positives"], t["neutral_run"]), "—", 0],
        ["原工程 SHA256", ("未变" if sha["ok"] else "**变了**") + "（%d 套 %d 个文件）" % (sha["fixtures"], sha["files"]), "", "未变"],
    ])
    res = rep["results"]

    L += ["", "## 按工程", ""]
    rows = []
    for name in sorted({r["fixture"] for r in res}):
        rs = [r for r in res if r["fixture"] == name]
        c = rep["clean"].get(name)
        rows.append([name, len(rs), sum(r["status"] == "DETECTED" for r in rs), sum(r["status"] == "MISSED" for r in rs),
                     sum(r["status"] in ("INVALID", "SKIPPED") for r in rs),
                     "%d ERROR / %d WARN" % (len(c["errors"]), c["warns"]) if c else "缺 fixture"])
    L += _table(["工程", "题数", "检出", "漏检", "无效/跳过", "干净工程自身"], rows)
    L += ["", "## 按规则", ""]
    rows = []
    for rid in sorted({r["expect"]["rule"] for r in res}):
        rs = [r for r in res if r["expect"]["rule"] == rid]
        rows.append([rid, len(rs), sum(r["status"] == "DETECTED" for r in rs), sum(r["status"] == "MISSED" for r in rs),
                     sum(r["status"] in ("INVALID", "SKIPPED") for r in rs)])
    L += _table(["规则", "题数", "检出", "漏检", "无效/跳过"], rows)

    def base_of(r):
        return (base["items"].get(r["id"]) or "未记录") if base else "未记录"

    L += ["", "## 逐题结果", ""]
    L += _table(["id", "★", "题面", "期望", "补丁前", "本轮", "命中的 Finding", "近邻对照"],
                [[r["id"], "★" if r["star"] else "", r["title"],
                  "%s ≥%s" % (r["expect"]["rule"], r["expect"]["min_severity"]), base_of(r), r["status"],
                  _fmt_findings(r.get("matched", [])), r.get("neighbor", {}).get("status", "—")] for r in res])
    L += ["", "## ★ 题逐条", ""]
    stars = [r for r in res if r["star"]]
    L += _table(["id", "题面", "补丁前", "本轮", "命中的 Finding 标题"],
                [[r["id"], r["title"], base_of(r), r["status"], _fmt_findings(r.get("matched", []))] for r in stars]) \
        if stars else ["（本轮没有 ★ 题）"]
    L += ["", "## 条件题逐条", ""]
    cond = [r for r in res if r["conditional"]]
    L += _table(["id", "题面", "本轮"], [[r["id"], r["title"], r["status"]] for r in cond]) if cond else ["（本轮没有条件题）"]
    L += ["", "## 漏检清单", ""]
    missed = [r for r in res if r["status"] == "MISSED"]
    L += _table(["id", "题面", "期望什么", "实际新报了什么"],
                [[r["id"], r["title"], json.dumps(r["expect"], ensure_ascii=False), _fmt_findings(r["also_reported"])]
                 for r in missed]) if missed else ["（无）"]
    L += ["", "## 误报清单", ""]
    fps = [["近邻 " + r["id"], r["neighbor"]["title"],
            _fmt_findings(r["neighbor"]["new_errors"] + r["neighbor"]["same_as_expected"])]
           for r in res if r.get("neighbor", {}).get("status") == "FALSE_POSITIVE"]
    fps += [["中性 " + n["id"], n["title"], _fmt_findings(n["new_errors"])]
            for n in rep["neutral"] if n["status"] == "FALSE_POSITIVE"]
    for name, c in sorted(rep["clean"].items()):
        if c["errors"]:
            fps.append(["干净工程 " + name, "未注入", _fmt_findings(c["errors"])])
    L += _table(["哪个对照", "做了什么改动", "报了什么（ERROR，或与本题期望相同的报警）"], fps) if fps else ["（无）"]
    L += ["", "## INVALID / SKIPPED 清单", ""]
    bad = [[r["id"], r["status"], r.get("why", "")] for r in res if r["status"] in ("INVALID", "SKIPPED")]
    bad += [["近邻 " + r["id"], "INVALID", r["neighbor"].get("why", "")]
            for r in res if r.get("neighbor", {}).get("status") == "INVALID"]
    bad += [["中性 " + n["id"], "INVALID", n.get("why", "")] for n in rep["neutral"] if n["status"] == "INVALID"]
    L += _table(["哪一条", "状态", "原因"], bad) if bad else ["（无）"]
    if not sha["ok"]:
        L += ["", "## 原工程文件变化", ""] + ["- %s" % c for c in sha["changes"]]
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------ 主流程
def _parse(argv):
    p = argparse.ArgumentParser(prog="python -m bench.run_bench", description="故障注入基准")
    p.add_argument("--items", default=os.path.join(_HERE, "items.json"))
    p.add_argument("--out", default=os.path.join(_HERE, "out"))
    p.add_argument("--only", metavar="D05,C03", help="只跑这些题")
    p.add_argument("--fixture", help="只跑这套工程的题")
    p.add_argument("--mode", choices=("memory", "tempcopy"), default="memory")
    p.add_argument("--save-baseline", action="store_true", help="把本轮结果存成 baseline.json（补丁前跑一次）")
    p.add_argument("--freeze", action="store_true", help="生成 items.lock 后退出")
    p.add_argument("--force", action="store_true", help="配合 --freeze：题库变了/已打过补丁也重新冻结（留痕）")
    p.add_argument("--allow-unfrozen", action="store_true", help="题库和锁不一致也跑，但退出码最低为 1")
    p.add_argument("--allow-missing-fixtures", action="store_true", help="缺 fixture 的题记为 SKIPPED（开发期用）")
    p.add_argument("--dump", metavar="ID", help="把某题注入后的工程副本导出，配合 --to")
    p.add_argument("--to", metavar="DIR")
    return p.parse_args(argv)


def _fixture_path(p):
    return p if os.path.isabs(p) else os.path.join(REPO, p)


def _hash_all(paths):
    return {name: tree_hashes(project_dir(p)) for name, p in paths.items()}


def _sha_report(before, after):
    changes = []
    for name in sorted(before):
        b, a = before[name], after.get(name, {})
        for f in sorted(set(b) | set(a)):
            if f not in a:
                changes.append("%s/%s 被删" % (name, f))
            elif f not in b:
                changes.append("%s/%s 是多出来的" % (name, f))
            elif a[f] != b[f]:
                changes.append("%s/%s 内容变了" % (name, f))
    return {"ok": not changes, "changes": changes, "fixtures": len(before),
            "files": sum(len(v) for v in before.values()), "hashes": before}


def _refuse_protected(path, what):
    for prot in _PROTECTED:
        if _inside(path, prot):
            raise BenchConfigError("%s 不许放在原工程目录里：%s" % (what, path))


def _dump(spec, paths, args, frozen):
    if not args.to:
        raise BenchConfigError("--dump 必须配合 --to DIR")
    if not (frozen["frozen"] and frozen["match"]) and not args.allow_unfrozen:
        raise BenchConfigError("--dump：%s（确要导出加 --allow-unfrozen）" % frozen["why"])
    _refuse_protected(os.path.abspath(args.to), "--to")
    item = next((i for i in spec["items"] if i["id"] == args.dump), None)
    if item is None or item["fixture"] not in paths:
        raise BenchConfigError("--dump：没有题目 %s，或它的 fixture 不在" % args.dump)
    to = os.path.abspath(args.to)
    dst = os.path.join(to, args.dump)
    if os.path.exists(dst):
        raise BenchConfigError("--dump：%s 已存在，换个目录（不覆盖任何东西）" % dst)
    sess = Session(paths[item["fixture"]])
    m = sess.fork(item["id"])
    for op in item["ops"]:
        m.apply(op)
    m.check_touch(item["touch"])
    os.makedirs(to, exist_ok=True)
    _copy_with_mutation(sess, m, dst, to)
    sys.stdout.write("已导出 %s 注入后的工程副本：%s\n" % (args.dump, dst))
    if not (frozen["frozen"] and frozen["match"]):
        sys.stderr.write("注意：%s，这份副本不能当正式题目的证据（退出码 1）。\n" % frozen["why"])
        return 1
    return 0


def main(argv=None):
    args = _parse(argv)
    try:
        return _main(args)
    except BenchConfigError as exc:
        sys.stderr.write("基准无法运行（退出码 2）：%s\n" % exc)
        return 2
    except InjectError as exc:
        sys.stderr.write("注入失败（退出码 2）：%s\n" % exc)
        return 2


def _main(args):
    spec = load_items(args.items)
    bench_dir = os.path.dirname(spec["_path"])
    lock_path = os.path.join(bench_dir, "items.lock")
    neutral_items, neutral_sha = load_neutral(os.path.join(bench_dir, "neutral.json"), spec)

    all_paths = {name: _fixture_path(p) for name, p in spec["fixtures"].items()}
    paths = {n: p for n, p in all_paths.items() if os.path.exists(p)}
    missing = sorted(set(all_paths) - set(paths))
    _PROTECTED.clear()                                                 # 任何写入之前先立好保护
    _PROTECTED.update(os.path.realpath(project_dir(p)) for p in paths.values())
    out_dir = os.path.abspath(args.out)
    _refuse_protected(lock_path, "题库和它的指纹锁")
    _refuse_protected(out_dir, "--out")

    if args.freeze:
        lock, wrote = freeze(spec, neutral_sha, lock_path, force=args.force)
        sys.stdout.write("%s：题库指纹 %s（%d 题，规则数 %d）\n"
                         % ("已冻结" if wrote else "指纹没变，锁保持原样", lock["current"]["items_sha256"][:12],
                            lock["current"]["items_total"], lock["current"]["rules_count"]))
        return 0
    frozen = check_frozen(spec, neutral_sha, lock_path)

    before = _hash_all(paths)                                          # 护栏①：跑前指纹

    if args.dump:
        rc = _dump(spec, paths, args, frozen)
        sha = _sha_report(before, _hash_all(paths))
        if not sha["ok"]:
            raise BenchConfigError("导出过程中原工程文件变了：%s" % "；".join(sha["changes"]))
        return rc

    only = [x.strip() for x in args.only.split(",") if x.strip()] if args.only else None
    known = {i["id"] for i in spec["items"]}
    if only and set(only) - known:
        raise BenchConfigError("--only 里有题库没有的题：%s" % sorted(set(only) - known))
    if args.fixture and args.fixture not in spec["fixtures"]:
        raise BenchConfigError("--fixture %s 不在 fixtures 表里" % args.fixture)
    items = [i for i in spec["items"] if (not only or i["id"] in only) and (not args.fixture or i["fixture"] == args.fixture)]
    sampled = False
    if args.mode == "tempcopy" and not only and not args.fixture:      # 端到端抽检：★ 题 + 每套工程第 1 题
        first = {}
        for i in spec["items"]:
            first.setdefault(i["fixture"], i["id"])
        items = [i for i in spec["items"] if i.get("star") or i["id"] in first.values()]
        sampled = True
    filtered = bool(only or args.fixture or sampled)
    if args.save_baseline and (filtered or args.mode != "memory"):
        raise BenchConfigError("--save-baseline 只能在默认模式下跑全量题库时用")
    if not items:
        raise BenchConfigError("筛选后没有任何题目可跑")

    results, clean, neutral = [], {}, []
    for name in spec["fixtures"]:
        mine = [i for i in items if i["fixture"] == name]
        if name not in paths:
            results += [{"id": i["id"], "fixture": name, "title": i["title"], "star": bool(i.get("star")),
                         "conditional": bool(i.get("conditional")), "expect": i["expect"],
                         "status": "SKIPPED", "why": "缺 fixture %s" % all_paths[name]} for i in mine]
            continue
        sess = Session(paths[name])
        found, ran = run_rules(sess.clean_ir)
        cf = [f.to_dict() for f in found]
        clean[name] = {"errors": [_brief(f) for f in cf if f["severity"] == "ERROR"],
                       "warns": sum(1 for f in cf if f["severity"] == "WARN"), "rules_run": len(ran),
                       "summary": sess.clean_ir.summary()}
        keys = {_key(f) for f in cf}
        for item in mine:
            results.append(run_item(sess, item, keys, args.mode))
        if not filtered:
            for n in neutral_items:
                if n["fixture"] == name:
                    neutral.append(dict(run_control(sess, "neutral:" + n["id"], n, keys, args.mode), id=n["id"], fixture=name))
    results.sort(key=lambda r: [i["id"] for i in spec["items"]].index(r["id"]))

    sha = _sha_report(before, _hash_all(paths))                        # 护栏①：跑后指纹
    base_path = os.path.join(out_dir, "baseline.json")
    baseline = _read_json(base_path, "基线")[1] if os.path.exists(base_path) and not args.save_baseline else None
    flags = {"mode": args.mode, "filtered": filtered, "selected": len(items), "missing_fixtures": missing,
             "allow_missing": args.allow_missing_fixtures, "allow_unfrozen": args.allow_unfrozen}
    rep = summarize(spec, results, clean, neutral, sha, frozen, flags, baseline)

    stem = "g1" if not filtered and args.mode == "memory" else "g1.%s.partial" % args.mode
    dumps = lambda o: json.dumps(o, ensure_ascii=False, indent=2) + "\n"   # noqa: E731
    _cli._write_atomic(os.path.join(out_dir, stem + ".json"), dumps(rep))
    _cli._write_atomic(os.path.join(out_dir, stem + ".md"), to_markdown(rep))
    if args.save_baseline:
        if rep["exit_code"] == 2:
            sys.stderr.write("本轮成绩无效，不存基线。\n")
        else:
            _cli._write_atomic(base_path, dumps({
                "saved_at": rep["generated_at"], "rules_count": rep["rules_count"], "items_sha256": spec["_sha256"],
                "git_head": _git_head(), "scope": spec["scope"], "detected": rep["totals"]["detected"],
                "total": rep["totals"]["total"], "clean_errors": rep["totals"]["clean_errors"],
                "items": {r["id"]: r["status"] for r in results}}))
    t = rep["totals"]
    sys.stdout.write("%s｜检出 %d/%d｜干净工程 ERROR %d｜近邻误报 %d｜中性误报 %d｜原工程 SHA256 %s｜报告 %s\n"
                     % (rep["verdict"], t["detected"], t["total"], t["clean_errors"], t["neighbor_false_positives"],
                        t["neutral_false_positives"], "未变" if sha["ok"] else "变了",
                        os.path.join(out_dir, stem + ".md")))
    return rep["exit_code"]


if __name__ == "__main__":      # pragma: no cover
    sys.exit(main())
