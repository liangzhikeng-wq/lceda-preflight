"""G6 MCP stdio 服务与 SKILL.md 完整性单测。"""
import io
import json
import os

from lceda_preflight.mcp_server import handle_request, serve_stdio

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TP4056 = os.path.join(ROOT, "fixtures", "tp4056")


def test_skill_md_exists_and_has_frontmatter():
    p = os.path.join(ROOT, "SKILL.md")
    txt = open(p, encoding="utf-8").read()
    assert txt.startswith("---\n")
    assert "name: lceda-preflight" in txt
    assert "preflight check" in txt and "preflight mcp" in txt


def test_mcp_stdio_full_lifecycle():
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "ping"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
         "params": {"name": "preflight_explain", "arguments": {"rule_id": "R01"}}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
         "params": {"name": "preflight_check", "arguments": {"path": TP4056, "offline": True, "req": "充电电流≤500mA"}}},
        {"jsonrpc": "2.0", "id": 6, "method": "tools/call",
         "params": {"name": "preflight_check", "arguments": {"path": "/nonexistent/proj.eprj3", "offline": True}}},
    ]
    inp = io.StringIO("\n".join(json.dumps(r, ensure_ascii=False) for r in reqs) + "\n")
    out = io.StringIO()
    assert serve_stdio(stdin=inp, stdout=out) == 0

    resps = [json.loads(ln) for ln in out.getvalue().splitlines() if ln.strip()]
    assert len(resps) == 6  # notifications/initialized 不回消息

    assert resps[0]["result"]["serverInfo"]["name"] == "lceda-preflight"
    assert resps[1]["result"] == {}
    tool_names = [t["name"] for t in resps[2]["result"]["tools"]]
    assert tool_names == ["preflight_check", "preflight_fix", "preflight_explain"]

    r01 = json.loads(resps[3]["result"]["content"][0]["text"])
    assert r01["rule_id"] == "R01" and r01["severity"] == "ERROR"

    chk = json.loads(resps[4]["result"]["content"][0]["text"])
    assert chk["project"] == "tp4056"
    assert any(f["rule"] == "SEM-CHG-CURRENT" for f in chk["findings"])
    assert resps[4]["result"]["isError"] is False

    assert resps[5]["result"]["isError"] is True


def test_mcp_unknown_method_and_parse_error():
    r = handle_request({"jsonrpc": "2.0", "id": 9, "method": "no/such"})
    assert r["error"]["code"] == -32601
    out = io.StringIO()
    serve_stdio(stdin=io.StringIO("{broken json\n"), stdout=out)
    err = json.loads(out.getvalue().strip())
    assert err["error"]["code"] == -32700


def test_mcp_hardening_invalid_params_unexpected_error_and_no_overwrite(tmp_path):
    # 1. params 不是 dict -> -32602，不崩溃
    r1 = handle_request({"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": ["bad"]})
    assert r1["error"]["code"] == -32602

    # 2. arguments 不是 dict -> -32602
    r2 = handle_request({"jsonrpc": "2.0", "id": 11, "method": "tools/call",
                         "params": {"name": "preflight_explain", "arguments": "R01"}})
    assert r2["error"]["code"] == -32602

    # 3. 未知工具 -> -32601
    r3 = handle_request({"jsonrpc": "2.0", "id": 12, "method": "tools/call",
                         "params": {"name": "no_such_tool", "arguments": {}}})
    assert r3["error"]["code"] == -32601

    # 4. preflight_fix 禁止覆盖已存在目录（即使传入 overwrite=True 也拒绝）
    existing = tmp_path / "already_exists"
    existing.mkdir()
    r4 = handle_request({"jsonrpc": "2.0", "id": 13, "method": "tools/call",
                         "params": {"name": "preflight_fix",
                                    "arguments": {"path": TP4056, "fixed_out": str(existing), "overwrite": True}}})
    assert r4["result"]["isError"] is True
    assert "禁止覆盖" in r4["result"]["content"][0]["text"]

    # 5. 工具内抛出意外 OSError 时服务不退出，返回 isError=True
    import unittest.mock as mock
    with mock.patch("lceda_preflight.mcp_server._tool_explain", side_effect=OSError("disk boom")):
        inp = io.StringIO(json.dumps({
            "jsonrpc": "2.0", "id": 14, "method": "tools/call",
            "params": {"name": "preflight_explain", "arguments": {"rule_id": "R01"}},
        }) + "\n")
        out = io.StringIO()
        assert serve_stdio(stdin=inp, stdout=out) == 0
        resp = json.loads(out.getvalue().strip())
        assert resp["result"]["isError"] is True and "disk boom" in resp["result"]["content"][0]["text"]
