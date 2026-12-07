"""L3 副本自动修复执行器：文件锁互斥 → 临时暂存副本修改 → 客户端 DRC & 网表复验 → 同盘原子替换或全量回滚。"""
from contextlib import contextmanager
from dataclasses import dataclass, field
import datetime
import fcntl
import json
import os
import shutil
import tempfile

from .. import __version__
from ..cli_bridge import IntegrityError, LcedaClient, crosscheck, parse_protel2, tree_hashes
from ..errors import EnvError
from ..ir import find_schematic_files, load_project, project_dir
from ..rules import run_rules
from ..semantic.runner import run_l2
from .judge import JudgeResult, evaluate_fix
from .planner import build_fix_plan

_JS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "js")
JS_APPLY_FIX = os.path.join(_JS_DIR, "apply_fix.js")
JS_DRC = os.path.join(_JS_DIR, "drc.js")
RESERVED_KEYS_PATH = os.path.join(_JS_DIR, "reserved_keys.json")
DEFAULT_LOCK_PATH = os.path.expanduser("~/.cache/lceda-preflight/client.lock")


@contextmanager
def client_lock(lock_path=DEFAULT_LOCK_PATH):
    """串行化对本机嘉立创EDA专业版客户端的写会话访问，防止并发冲突。"""
    os.makedirs(os.path.dirname(lock_path), exist_ok=True)
    with open(lock_path, "a+", encoding="utf-8") as fp:
        fcntl.flock(fp.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fp.fileno(), fcntl.LOCK_UN)


def _manifest_basename(proj_dir):
    for fn in sorted(os.listdir(proj_dir)):
        if fn.endswith(".eprj3"):
            return fn
    raise EnvError("目录 %s 下找不到 .eprj3 清单文件" % proj_dir)


def _same_node(a, b):
    try:
        if os.path.samefile(a, b):
            return True
    except OSError:
        pass
    ra, rb = os.path.realpath(a), os.path.realpath(b)
    return ra == rb or ra.casefold() == rb.casefold()


def _is_same_or_descendant(child, parent):
    """判断 child 是否就是 parent 或落在 parent 目录树下（兼容 macOS 大小写不敏感与符号链接）。"""
    cur = os.path.realpath(child)
    par = os.path.realpath(parent)
    while True:
        if _same_node(cur, par):
            return True
        nxt = os.path.dirname(cur)
        if nxt == cur:
            return False
        cur = nxt


def _same_or_inside(target, orig):
    return _is_same_or_descendant(target, orig) or _is_same_or_descendant(orig, target)


def default_fixed_dir(orig_dir):
    ro = os.path.realpath(orig_dir)
    return ro + ".preflight-fixed"


def resolve_fixed_target(path, fixed_out=None):
    """解析最终副本目录与清单名：(orig_dir, target_dir, fixed_manifest)。"""
    orig_dir = os.path.realpath(project_dir(path))
    orig_manifest = _manifest_basename(orig_dir)
    stem = os.path.splitext(orig_manifest)[0]
    fixed_manifest = stem + ".preflight-fixed.eprj3"

    target_dir = os.path.realpath(fixed_out) if fixed_out else default_fixed_dir(orig_dir)
    if target_dir.casefold().endswith(".eprj3"):
        fixed_manifest = os.path.basename(target_dir)
        target_dir = os.path.dirname(target_dir)
    return orig_dir, target_dir, fixed_manifest


@dataclass
class FixResult:
    status: str                           # fixed | nothing_to_fix | rolled_back
    passed: bool
    orig_dir: str
    fixed_dir: str = ""
    fixed_eprj3: str = ""
    plan: dict = field(default_factory=dict)
    applied: list = field(default_factory=list)
    judge: JudgeResult = None
    after_findings: list = field(default_factory=list)
    error: str = ""

    def to_dict(self):
        return {
            "status": self.status,
            "passed": self.passed,
            "orig_dir": self.orig_dir,
            "fixed_dir": self.fixed_dir,
            "fixed_eprj3": self.fixed_eprj3,
            "plan": self.plan,
            "applied": self.applied,
            "judge": self.judge.to_dict() if self.judge else None,
            "error": self.error,
        }


def _run_drc_session(client, work_dir, eprj3_name):
    sid = None
    try:
        sid = client.open_headless(os.path.join(work_dir, eprj3_name))
        val = client.invoke_file(sid, JS_DRC, {"pollMs": 30000})
        raw_nl = val.get("netlistProtel2") or ""
        return {
            "drc": val.get("drc"),
            "netlist": parse_protel2(raw_nl) if raw_nl else {},
            "raw_netlist": raw_nl,
            "elapsedMs": val.get("elapsedMs", 0),
        }
    finally:
        if sid:
            client.close(sid)
        client.close_all_mine()


def _atomic_publish_dir(stage_dir, target_dir, overwrite=False):
    """在 target_dir 同父目录下同盘暂存 + 备份旧目标 + 原子 rename；失败恢复旧目标且不留半成品。"""
    parent = os.path.dirname(target_dir) or "."
    os.makedirs(parent, exist_ok=True)
    sibling_stage = tempfile.mkdtemp(prefix=".preflight_fix_pub_", dir=parent)
    os.rmdir(sibling_stage)
    backup_dir = None
    moved_target = False
    try:
        shutil.copytree(stage_dir, sibling_stage)
        if os.path.exists(target_dir):
            if not overwrite:
                raise EnvError("修复输出目录已存在：%s（如需覆盖请显式传入 --overwrite）" % target_dir)
            backup_dir = tempfile.mkdtemp(prefix=".preflight_fix_bak_", dir=parent)
            os.rmdir(backup_dir)
            os.rename(target_dir, backup_dir)
        os.rename(sibling_stage, target_dir)
        moved_target = True
        if backup_dir and os.path.exists(backup_dir):
            shutil.rmtree(backup_dir, ignore_errors=True)
    except BaseException:
        if not moved_target and os.path.exists(sibling_stage):
            shutil.rmtree(sibling_stage, ignore_errors=True)
        if backup_dir and os.path.exists(backup_dir) and not os.path.exists(target_dir):
            try:
                os.rename(backup_dir, target_dir)
            except OSError:
                pass
        raise


def run_autofix(path, *, before_ir, before_findings, client=None, fixed_out=None,
                overwrite=False, req=None, only_rules=None, use_calc=True,
                sabotage=None, lock_path=DEFAULT_LOCK_PATH):
    """对原工程执行只改副本的 L3 自动修复闭环，返回 FixResult。"""
    orig_dir, target_dir, fixed_manifest = resolve_fixed_target(path, fixed_out)
    orig_manifest = _manifest_basename(orig_dir)

    if _same_or_inside(target_dir, orig_dir):
        raise EnvError("修复输出目录（%s）不能与原工程目录（%s）重叠" % (target_dir, orig_dir))
    if os.path.exists(target_dir) and not overwrite:
        raise EnvError("修复输出目录已存在：%s（如需覆盖请显式传入 --overwrite）" % target_dir)

    plan = build_fix_plan(before_ir, before_findings)
    if not plan["actions"]:
        return FixResult(
            status="nothing_to_fix",
            passed=True,
            orig_dir=orig_dir,
            plan=plan,
            after_findings=list(before_findings),
        )

    if sabotage is None:
        sabotage = os.environ.get("PREFLIGHT_FIX_SABOTAGE") == "1"

    reserved_keys = json.load(open(RESERVED_KEYS_PATH, encoding="utf-8"))
    client = client or LcedaClient()
    client.ensure()

    orig_before = tree_hashes(orig_dir)
    tmp_root = tempfile.mkdtemp(prefix="preflight_fix_")
    base_copy = os.path.join(tmp_root, "baseline")
    stage_dir = os.path.join(tmp_root, "staging")

    try:
        with client_lock(lock_path):
            # 锁内复查目标目录是否存在，避免双进程并发绕过 --overwrite 保护
            if os.path.exists(target_dir) and not overwrite:
                raise EnvError("修复输出目录已存在：%s（如需覆盖请显式传入 --overwrite）" % target_dir)

            # 1. 基线 DRC（在只读临时副本上跑，绝不碰原工程）
            shutil.copytree(orig_dir, base_copy)
            base_drc_res = _run_drc_session(client, base_copy, orig_manifest)

            # 2. 建暂存副本并重命名清单为 <stem>.preflight-fixed.eprj3
            shutil.copytree(orig_dir, stage_dir)
            os.replace(os.path.join(stage_dir, orig_manifest), os.path.join(stage_dir, fixed_manifest))
            for sf in find_schematic_files(stage_dir):
                client.validate_file(sf)

            # 3. 调 apply_fix.js 对暂存副本施加全部修复动作并确认落盘
            sid = None
            try:
                sid = client.open_headless(os.path.join(stage_dir, fixed_manifest))
                apply_res = client.invoke_file(
                    sid,
                    JS_APPLY_FIX,
                    {
                        "actions": plan["actions"],
                        "reservedKeys": reserved_keys,
                        "sabotage": bool(sabotage),
                        "pollMs": 30000,
                    },
                    timeout_ms=180000,
                )
            finally:
                if sid:
                    client.close(sid)
                client.close_all_mine()

            # 4. 修复后 format validate + IR 重抽 + L1/L2 复查 + 客户端 DRC/网表复验
            validate_ok = True
            try:
                for sf in find_schematic_files(stage_dir):
                    client.validate_file(sf)
            except Exception:
                validate_ok = False

            after_ir = load_project(stage_dir)
            after_l1, _ran = run_rules(after_ir, only_rules)
            after_l2 = run_l2(
                after_ir,
                req=req,
                model_spec=None,
                no_llm=True,
                offline=True,
                use_calc=(use_calc and only_rules is None),
            )
            after_findings = list(after_l1) + list(after_l2.findings)

            after_drc_res = _run_drc_session(client, stage_dir, fixed_manifest)
            cc = crosscheck(after_ir, after_drc_res["netlist"])
            orig_after = tree_hashes(orig_dir)
            orig_unchanged = (orig_after == orig_before)
            if not orig_unchanged:
                raise IntegrityError("原工程目录在修复过程中发生变化，已强制中止")

            judge = evaluate_fix(
                plan,
                before_findings,
                after_findings,
                orig_unchanged=orig_unchanged,
                validate_ok=validate_ok,
                crosscheck_ok=bool(cc["match"]),
                drc_before=base_drc_res["drc"],
                drc_after=after_drc_res["drc"],
                require_drc=True,
            )

            if not judge.passed:
                return FixResult(
                    status="rolled_back",
                    passed=False,
                    orig_dir=orig_dir,
                    plan=plan,
                    applied=(apply_res or {}).get("applied", []),
                    judge=judge,
                    after_findings=after_findings,
                    error="；".join(judge.reasons),
                )

            # 5. 验证全绿：写入审计标记文件并同盘原子发布到目标目录
            receipt = {
                "tool": "preflight",
                "version": __version__,
                "ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                "orig_dir": orig_dir,
                "fixed_eprj3": fixed_manifest,
                "plan": plan,
                "applied": (apply_res or {}).get("applied", []),
                "judge": judge.to_dict(),
                "orig_tree_sha256": orig_before,
            }
            with open(os.path.join(stage_dir, ".preflight-fixed.json"), "w", encoding="utf-8") as rf:
                json.dump(receipt, rf, ensure_ascii=False, indent=2)

            _atomic_publish_dir(stage_dir, target_dir, overwrite=overwrite)

            # 发布后再做一次原件全树 SHA256 终审断言
            if tree_hashes(orig_dir) != orig_before:
                raise IntegrityError("发布副本后检测到原工程目录发生变化，已中止")

            return FixResult(
                status="fixed",
                passed=True,
                orig_dir=orig_dir,
                fixed_dir=target_dir,
                fixed_eprj3=os.path.join(target_dir, fixed_manifest),
                plan=plan,
                applied=(apply_res or {}).get("applied", []),
                judge=judge,
                after_findings=after_findings,
            )
    except (IntegrityError, EnvError):
        raise
    except Exception as exc:
        orig_after = tree_hashes(orig_dir)
        if orig_after != orig_before:
            raise IntegrityError("原工程在修复异常中发生变化，已中止")
        return FixResult(
            status="rolled_back",
            passed=False,
            orig_dir=orig_dir,
            plan=plan,
            error="修复执行异常并已回滚：%s" % exc,
        )
    finally:
        client.close_all_mine()
        shutil.rmtree(tmp_root, ignore_errors=True)
