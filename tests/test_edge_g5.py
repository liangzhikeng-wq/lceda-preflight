"""G5 边界与容错完整测试集（make test-edge）：TC-05 / TC-06 / TC-07 / TC-08 / TC-09。"""
import http.server
import io
import json
import os
import shutil
import socketserver
import statistics
import sys
import threading
import time
import pytest

from lceda_preflight import EXIT_ENV, EXIT_OK, EXIT_PARSE, EXIT_WARN
from lceda_preflight.cli import main as cli_main
from lceda_preflight.cli_bridge import LcedaClient
from lceda_preflight.ir import load_project
from lceda_preflight.rules import run_rules

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO555 = os.path.join(ROOT, "fixtures", "demo555")
SCALE300 = os.path.join(ROOT, "fixtures", "scale300")


def _run_cli(argv, client=None):
    out, err = io.StringIO(), io.StringIO()
    rc = cli_main(argv, client=client, out=out, err=err)
    return rc, out.getvalue(), err.getvalue()


def test_tc05_truncated_esch2_returns_exit_3_and_zero_leftovers(tmp_path):
    """TC-05：截断损坏的 .esch2 必须返回退出码 3，不打印 Python Traceback，且不留下任何输出文件。"""
    bad_proj = tmp_path / "broken_proj"
    shutil.copytree(DEMO555, bad_proj)
    esch = bad_proj / "sch" / "Schematic1" / "P1.esch2"
    raw = esch.read_bytes()
    esch.write_bytes(raw[: len(raw) // 2 - 17])  # 故意拦腰截断 JSON 行

    out_dir = tmp_path / "outs"
    out_dir.mkdir()
    jp = out_dir / "report.json"
    mp = out_dir / "audit.md"
    rp = out_dir / "legacy.md"

    rc, out, err = _run_cli([
        "check", str(bad_proj), "--offline",
        "--json", str(jp), "--markdown-out", str(mp), "--report", str(rp),
    ])
    assert rc == EXIT_PARSE
    assert "Traceback" not in err
    assert "Traceback" not in out
    assert list(out_dir.iterdir()) == []


def test_tc06_missing_or_old_client_returns_exit_2(tmp_path):
    """TC-06：缺失客户端或版本 <4.1.118 时返回退出码 2，并给出明确中文提示。"""
    jp = tmp_path / "r.json"
    # 1. 不存在的客户端路径
    rc1, _o1, err1 = _run_cli(["check", DEMO555, "--client", "/nonexistent/lceda-pro-xyz", "--json", str(jp)])
    assert rc1 == EXIT_ENV
    assert "不存在" in err1 or "找不到" in err1
    assert not jp.exists()

    # 2. 模拟低版本客户端 4.1.100 < 4.1.118
    def fake_old_runner(cmd, timeout):
        return 0, json.dumps({"ok": True, "value": {"connected": True, "bridgeVersion": "4.1.100.abc"}}), ""

    old_client = LcedaClient(binary=sys.executable, runner=fake_old_runner)
    rc2, _o2, err2 = _run_cli(["check", DEMO555, "--json", str(jp)], client=old_client)
    assert rc2 == EXIT_ENV
    assert "4.1.118" in err2
    assert not jp.exists()


def test_tc07_bad_llm_graceful_degrade_exit_10(tmp_path):
    """TC-07：LLM 连续返回非法输出重试耗尽后，保留 L1 结果，标记 llm.degraded=True，返回退出码 10。"""
    jp = tmp_path / "r.json"
    mp = tmp_path / "audit.md"
    rc, _out, err = _run_cli([
        "check", DEMO555, "--offline", "--model", "mock-bad",
        "--json", str(jp), "--markdown-out", str(mp),
    ])
    assert rc == EXIT_WARN
    rep = json.loads(jp.read_text(encoding="utf-8"))
    assert rep["llm"]["degraded"] is True
    assert rep["llm"]["attempts"] == 3
    assert rep["summary"]["rules_run"] >= 13
    assert "LLM 降级" in err
    assert "LLM 降级" in mp.read_text(encoding="utf-8")


def test_tc08_offline_local_model_exit_0_and_blocks_cloud(tmp_path, monkeypatch):
    """TC-08：--offline --model local-qwen 离线成功返回 0；--offline --model claude 拒绝访问外网。"""
    # 1. 云端模型在 --offline 下必须降级拒绝
    jp_cloud = tmp_path / "cloud.json"
    rc_cloud, _o, _e = _run_cli(["check", DEMO555, "--offline", "--model", "claude", "--json", str(jp_cloud)])
    assert rc_cloud == EXIT_WARN
    rep_cloud = json.loads(jp_cloud.read_text(encoding="utf-8"))
    assert rep_cloud["llm"]["degraded"] is True and "离线" in rep_cloud["llm"]["reason"]

    # 2. 本地回环 HTTP 服务在 --offline --model local-qwen 下正常通过
    class _Stub(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return
        def do_GET(self):
            body = json.dumps({"data": [{"id": "fast"}]}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def do_POST(self):
            _ = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            body = json.dumps({
                "model": "qwen-offline-stub",
                "choices": [{"message": {"role": "assistant", "content": '<<<JSON\n{"findings": [], "summary": "离线通过"}\nJSON>>>'}}],
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = socketserver.TCPServer(("127.0.0.1", 0), _Stub)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        monkeypatch.setenv("PREFLIGHT_LOCAL_BASE_URL", "http://127.0.0.1:%d/v1" % port)
        jp = tmp_path / "local.json"
        rc, _o, _e = _run_cli(["check", DEMO555, "--offline", "--model", "local-qwen", "--json", str(jp)])
        assert rc == EXIT_OK
        rep = json.loads(jp.read_text(encoding="utf-8"))
        assert rep["llm"]["provider"] == "local"
        assert rep["llm"]["status"] == "ok"
    finally:
        srv.shutdown()
        srv.server_close()


def test_tc09_scale300_components_under_10_4s():
    """TC-09：≥300 器件合法工程（fixtures/scale300）离线解析 + 全套 L1 规则 3 次中位耗时 ≤ 10.4s。"""
    assert os.path.isdir(SCALE300), "缺少 fixtures/scale300，请先运行 bench/gen_scale300.py"
    times = []
    comp_cnt = 0
    for _ in range(3):
        t0 = time.monotonic()
        ir = load_project(SCALE300)
        findings, ran = run_rules(ir)
        dt = time.monotonic() - t0
        times.append(dt)
        comp_cnt = len(ir.components)
        assert len(ran) >= 13
        assert [f for f in findings if f.severity == "ERROR"] == []
    med = statistics.median(times)
    assert comp_cnt >= 300
    assert med <= 10.4, "scale300 中位耗时 %.3fs 超过 10.4s 门槛" % med
