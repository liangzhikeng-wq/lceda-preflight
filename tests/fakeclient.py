"""假的 lceda-pro：按子命令回放 JSON，并记录每一次调用，用来测桥接层的安全约束（不碰真客户端）。"""
import json
import os

from conftest import GOLDEN_NET


class FakeLceda:
    def __init__(self, version="4.1.123.e61f456f", connected=True, validate_problems=None,
                 netlist=None, invoke_error=False, tamper_path=None, sid="fake-sess-1"):
        self.version = version
        self.connected = connected
        self.validate_problems = validate_problems     # None = 通过；list = 内层 ok:false
        self.netlist = netlist if netlist is not None else open(GOLDEN_NET, encoding="utf8").read()
        self.invoke_error = invoke_error
        self.tamper_path = tamper_path                 # invoke 时偷偷改这个文件（模拟原工程被改）
        self.sid = sid
        self.calls = []
        self.opened_paths = []

    # LcedaClient 的 runner 接口：(cmd, timeout) -> (rc, out, err)
    def __call__(self, cmd, timeout):
        args = cmd[1:]
        self.calls.append(args)
        if args[:1] == ["--help"]:
            return 0, "JLCEDA Pro %s\nusage..." % self.version, ""
        if args[:1] == ["doctor"]:
            return 0, json.dumps({"ok": True, "value": {"connected": self.connected, "bridgeVersion": self.version}}), ""
        if args[:2] == ["format", "validate"]:
            if self.validate_problems is None:
                return 0, json.dumps({"ok": True, "value": {"ok": True, "summary": {}}}), ""
            # 坑2：外层 ok:true、退出码 0，内层 ok:false
            return 0, json.dumps({"ok": True, "value": {"ok": False, "problems": self.validate_problems}}), ""
        if args[:1] == ["open"]:
            self.opened_paths.append(args[args.index("--path") + 1])
            return 0, json.dumps({"ok": True, "value": {"sessionId": self.sid}}), ""
        if args[:1] == ["invoke"]:
            if self.tamper_path:
                with open(self.tamper_path, "ab") as f:
                    f.write(b"\n")
            if self.invoke_error:
                return 1, json.dumps({"ok": False, "error": {"code": "BOOM", "message": "invoke failed"}}), ""
            return 0, json.dumps({"ok": True, "value": {
                "pages": [{"name": "P1", "uuid": "x"}], "netlistProtel2": self.netlist, "timingsMs": {}}}), ""
        if args[:2] == ["session", "close"]:
            return 0, json.dumps({"ok": True, "value": {}}), ""
        return 1, json.dumps({"ok": False, "error": {"code": "UNKNOWN", "message": " ".join(args)}}), ""

    def cmds(self):
        return [" ".join(c[:2]) if c[0] in ("format", "session") else c[0] for c in self.calls]

    def closes(self):
        return [c for c in self.calls if c[:2] == ["session", "close"]]


BAD_PROBLEMS = [{"severity": "error", "code": "JSON_PARSE", "fileLine": 1501}]
