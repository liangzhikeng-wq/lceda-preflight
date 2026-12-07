"""安全的 `lceda-pro` 桥接。

硬约束（docs/PROBE_REPORT.md 的 4 个坑 + 立项书安全约束）：
1. 版本 < 4.1.118 / 客户端缺失 / 连不上 → EnvError（退出码 2）。
2. 打开前必须先 `format validate`，只看**内层** `value.ok`（外层 ok 和退出码在文件有问题时仍是 true/0）；
   坏文件 → ProjectParseError（退出码 3）。打开损坏工程客户端不会报错，所以不能省。
3. `open` 返回后工程树还没装好：invoke 里轮询 `getAllSchematicPagesInfo()` 到非空（见 js/extract.js）。
4. 原工程与编辑器双向同步：**只对副本开会话**，前后断言原工程全树 SHA256 不变。
5. 只关自己开的会话（`session close --destroy`），在 finally 里关；绝不碰 origin=user 的会话。
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from contextlib import contextmanager

from . import MIN_CLIENT_VERSION
from .errors import EnvError, PreflightError, ProjectParseError

DEFAULT_MAC_APP = "/Applications/嘉立创EDA(专业版).app/Contents/MacOS/LCEDA-Pro"
JS_EXTRACT = os.path.join(os.path.dirname(__file__), "js", "extract.js")


class IntegrityError(PreflightError):
    """原工程哈希在检查前后发生变化——硬闸，绝不放行。"""
    exit_code = 1


def _default_runner(cmd, timeout):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise EnvError("lceda-pro 调用超时（%ss）：%s" % (timeout, " ".join(cmd[1:3])))
    except OSError as exc:
        raise EnvError("无法执行 lceda-pro：%s" % exc)
    return p.returncode, p.stdout, p.stderr


def parse_version(text):
    """'4.1.123.e61f456f' / 'JLCEDA Pro 4.1.123.e61f456f' → (4,1,123)；解析不了返回 None。"""
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(x) for x in m.groups()) if m else None


def tree_hashes(root):
    """目录下全部文件的 {相对路径: sha256}。"""
    out = {}
    for dp, _dn, fns in os.walk(root):
        for fn in sorted(fns):
            p = os.path.join(dp, fn)
            h = hashlib.sha256()
            with open(p, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            out[os.path.relpath(p, root)] = h.hexdigest()
    return out


class LcedaClient:
    def __init__(self, binary=None, runner=None, timeout=120):
        self.binary = binary
        self._run = runner or _default_runner
        self.timeout = timeout
        self.version = None
        self._opened = []     # 只记录**本进程自己开的**会话 id

    # ---------- 探测 ----------
    def locate(self):
        cand = self.binary or os.environ.get("LCEDA_PRO_BIN") or shutil.which("lceda-pro")
        if not cand and os.path.exists(DEFAULT_MAC_APP):
            cand = DEFAULT_MAC_APP
        if not cand:
            raise EnvError("找不到 lceda-pro 客户端。请安装 嘉立创EDA 专业版 ≥ %s，或用 --client / 环境变量 LCEDA_PRO_BIN 指定路径。"
                           % ".".join(map(str, MIN_CLIENT_VERSION)))
        if os.sep in cand and not os.path.exists(cand):
            raise EnvError("lceda-pro 路径不存在：%s" % cand)
        self.binary = cand
        return cand

    def _call(self, args, timeout=None):
        """跑一条命令，返回 (退出码, JSON 或 None, 原始 stdout)。"""
        rc, out, err = self._run([self.binary] + list(args), timeout or self.timeout)
        try:
            j = json.loads(out) if out and out.strip().startswith("{") else None
        except ValueError:
            j = None
        return rc, j, out

    def ensure(self):
        """客户端存在 + 版本 ≥ 4.1.118 + 连通；否则 EnvError。"""
        self.locate()
        rc, j, out = self._call(["doctor"], 30)
        ver_text = None
        if j and j.get("ok") and isinstance(j.get("value"), dict):
            v = j["value"]
            if v.get("connected") is False:
                raise EnvError("lceda-pro 已找到但未连通客户端（doctor.connected=false）。请先启动嘉立创EDA 专业版。")
            ver_text = v.get("bridgeVersion")
        if not ver_text:   # 退路：--help 首行是版本
            rc2, out2, _e = self._run([self.binary, "--help"], 30)
            ver_text = (out2 or "").splitlines()[0] if out2 else ""
        ver = parse_version(ver_text)
        if ver is None:
            raise EnvError("无法确定 lceda-pro 版本（doctor 与 --help 都没有版本号）。")
        self.version = ver
        if ver < MIN_CLIENT_VERSION:
            raise EnvError("lceda-pro 版本 %s 低于要求的 %s，请升级嘉立创EDA 专业版。"
                           % (".".join(map(str, ver)), ".".join(map(str, MIN_CLIENT_VERSION))))
        return ver

    # ---------- 校验（打开前必做） ----------
    def validate_file(self, path):
        """`format validate`：只信内层 value.ok。坏文件 → ProjectParseError。"""
        rc, j, out = self._call(["format", "validate", "--file", str(path)], 60)
        if j is None:
            raise ProjectParseError("%s: format validate 没有返回可解析的结果（退出码 %s）" % (path, rc),
                                    [{"file": str(path), "line": 0, "problem": "validate 无输出"}])
        if not j.get("ok"):
            msg = (j.get("error") or {}).get("message") or (j.get("error") or {}).get("code") or "未知错误"
            raise ProjectParseError("%s: format validate 失败（%s）" % (path, msg),
                                    [{"file": str(path), "line": 0, "problem": str(msg)}])
        val = j.get("value")
        if not isinstance(val, dict) or val.get("ok") is not True:      # 坑2：外层 ok:true 不算数
            problems = [p for p in (val or {}).get("problems", []) if p.get("severity") == "error"]
            first = problems[0] if problems else {}
            raise ProjectParseError(
                "%s: 格式校验未通过（%s，第 %s 行；共 %d 个错误）"
                % (path, first.get("code", "?"), first.get("fileLine", "?"), len(problems)),
                [{"file": str(path), "line": p.get("fileLine", 0), "problem": p.get("code", "")} for p in problems])
        return val.get("summary", {})

    # ---------- 会话 ----------
    def open_headless(self, eprj3_copy):
        rc, j, out = self._call(["open", "--headless", "--path", str(eprj3_copy)], 120)
        sid = ((j or {}).get("value") or {}).get("sessionId") if j and j.get("ok") else None
        if not sid:
            raise EnvError("lceda-pro open 失败：%s" % (out or "")[:200])
        self._opened.append(sid)
        return sid

    def close(self, sid):
        """只允许关自己开的会话；仅在客户端确认关闭（ok:true）时从活动列表移除，失败返回 False 以便重试。"""
        if sid not in self._opened:
            return False
        try:
            rc, j, _out = self._call(["session", "close", "--session", sid, "--destroy"], 60)
            ok = bool(isinstance(j, dict) and j.get("ok") is True)
            if ok:
                self._opened.remove(sid)
            return ok
        except Exception:  # noqa: BLE001
            return False

    def close_all_mine(self):
        for sid in list(self._opened):
            ok = self.close(sid)
            if not ok and sid in self._opened:
                self.close(sid)  # 失败再重试一次

    def invoke_file(self, sid, js_path, args=None, timeout_ms=180000):
        cmd = ["invoke", "--session", sid, "--code-file", str(js_path), "--timeout", str(timeout_ms)]
        if args:
            cmd += ["--args", json.dumps(args)]
        rc, j, out = self._call(cmd, timeout_ms / 1000 + 30)
        if not j or not j.get("ok"):
            err = ((j or {}).get("error") or {})
            raise EnvError("invoke 失败：%s %s" % (err.get("code", ""), (err.get("message") or out or "")[:200]))
        return j.get("value")

    # ---------- 高层：对副本抽取客户端网表 ----------
    def extract_netlist(self, project_dir, eprj3_name, with_drc=False):
        """在**副本**上打开会话，取 Protel2 网表；finally 必关会话并删副本。

        返回 dict: netlist(解析后 {net: {REF-PIN}}), raw_netlist, pages, drc, timingsMs。
        原工程目录哈希前后不一致 → IntegrityError。
        """
        before = tree_hashes(project_dir)
        tmp = tempfile.mkdtemp(prefix="preflight_")
        sid = None
        try:
            work = os.path.join(tmp, "work")
            shutil.copytree(project_dir, work)
            sid = self.open_headless(os.path.join(work, eprj3_name))
            val = self.invoke_file(sid, JS_EXTRACT, {"drc": bool(with_drc), "pollMs": 30000})
            raw = val.get("netlistProtel2") or ""
            if not isinstance(raw, str) or not raw.strip():
                raise EnvError("客户端返回的 Protel2 网表为空")
            return {"netlist": parse_protel2(raw), "raw_netlist": raw, "pages": val.get("pages", []),
                    "drc": val.get("drc"), "timingsMs": val.get("timingsMs", {})}
        finally:
            if sid:
                self.close(sid)
            self.close_all_mine()
            shutil.rmtree(tmp, ignore_errors=True)
            after = tree_hashes(project_dir)
            if after != before:
                raise IntegrityError("原工程文件在检查过程中发生变化（SHA256 不一致）——已中止，请人工核对：%s"
                                     % sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k)))


def parse_protel2(text):
    """Protel2 网表 → {net: {'REF-PIN', ...}}。网络块形如 `(\\n<名>\\n<REF-PIN ...>\\n...)`。"""
    nets = {}
    for m in re.finditer(r"\(\r?\n([^\r\n]+)\r?\n((?:[^\r\n]+\r?\n)+?)\)", text):
        name = m.group(1).strip()
        for ln in m.group(2).splitlines():
            ln = ln.strip()
            if ln:
                nets.setdefault(name, set()).add(ln.split()[0])
    return nets


def crosscheck(ir, cli_nets):
    """IR 与客户端网表逐网络、逐引脚比对。无名网络（$ 开头）按引脚集合匹配。"""
    mine = ir.net_pin_sets()

    def split(d):
        named = {k: v for k, v in d.items() if not k.startswith("$")}
        anon = {frozenset(v) for k, v in d.items() if k.startswith("$")}
        return named, anon

    m_named, m_anon = split(mine)
    c_named, c_anon = split(cli_nets)
    diffs = []
    for n in sorted(set(m_named) | set(c_named)):
        a, b = m_named.get(n), c_named.get(n)
        if a != b:
            diffs.append({"net": n, "ir_only": sorted((a or set()) - (b or set())),
                          "client_only": sorted((b or set()) - (a or set()))})
    for s in sorted(m_anon ^ c_anon, key=sorted):
        diffs.append({"net": "$anon", "ir_only": sorted(s) if s in m_anon else [],
                      "client_only": sorted(s) if s in c_anon else []})
    return {
        "match": not diffs,
        "nets_ir": len(mine), "nets_client": len(cli_nets),
        "pins_ir": sum(len(v) for v in mine.values()), "pins_client": sum(len(v) for v in cli_nets.values()),
        "diffs": diffs,
    }
