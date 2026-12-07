"""纯标准库 MCP (Model Context Protocol) JSON-RPC 2.0 stdio 服务。

暴露 3 个工具：
  - preflight_check: 对 .eprj3 工程执行 L1/L2 出板前检查（默认离线，支持 --req / --model / --rules）
  - preflight_fix: 对 .eprj3 工程执行只改副本的 L3 自动修复闭环（需本机连接嘉立创EDA专业版，强制独立且尚不存在的输出目录，MCP 端永不覆盖已有目录）
  - preflight_explain: 查询规则编号（R01–R13 或 SEM-*）的定义、严重度与权威数据手册依据
"""
import json
import os
import sys

from . import __version__
from .cli_bridge import LcedaClient, crosscheck
from .errors import EnvError, PreflightError, ProjectParseError
from .fix.runner import run_autofix
from .ir import check_manifest, find_schematic_files, load_project, project_dir
from .report import build_report
from .rules import RULES, run_rules
from .semantic.runner import run_l2

PROTOCOL_VERSION = "2024-11-05"

SEMANTIC_RULE_DOCS = {
    "SEM-CHG-CURRENT": "TP4056 充电电流公式 I=1200V/R_prog 与自然语言充电电流需求不符（含 1000mA 芯片硬上限）。",
    "SEM-LDO-DROPOUT": "单节锂电池（VBAT 3.0–4.2V）直接给高压差 LDO（如 AMS1117 ~1.1V）供电导致压差不足掉电。",
    "SEM-LED-CURRENT": "LED 串联限流电阻阻值导致工作电流超限。",
    "SEM-555-FREQ": "NE555 无稳态振荡频率 f=1.44/((R1+2*R2)*C) 与需求严重偏离。",
    "SEM-VOLT-DOMAIN": "跨电压域信号直连风险（如 5V CH340 串口直连 3.3V 非 5V 容忍 MCU）。",
    "SEM-USB-DP-SWAP": "USB D+/D- 差分线极性交叉反接。",
    "SEM-CRYSTAL-MISSING": "外置晶振型号芯片缺少对应晶振（如 CH340G 缺 12MHz 晶振）。",
    "SEM-RESET-EN": "MCU/模组 EN 使能脚缺少上拉或 RC 复位回路。",
    "SEM-BOOT-STRAP": "MCU 启动配置脚（如 ESP32-C3 IO9）电平配置错误导致误进下载模式。",
    "SEM-PWR-BUDGET": "稳压器额定输出电流低于峰值负载需求。",
    "SEM-I2C-PULLUP": "I²C 上拉阻值过小（灌电流超限）或缺失。",
    "SEM-RESET-NRST": "MCU NRST 复位脚缺少对地去耦电容。",
    "SEM-BOOT-PIN": "STM32 BOOT0 启动脚拉高导致无法从主 Flash 启动。",
    "SEM-CRYSTAL-LOAD": "无源晶振外接负载电容与标称 CL 失配（C_eq=C1*C2/(C1+C2)+3pF）。",
    "SEM-USB-CC-ROLE": "USB Type-C Sink 端 CC 5.1kΩ 下拉电阻误接到电源轨。",
    "SEM-REQ-CONFLICT": "电路静态耗电或功能结构与用户需求冲突。",
    "SEM-BAT-PROTECT": "电池入口缺少防反接保护器件。",
    "SEM-THERMAL": "线性稳压器/功率器件功耗发热超出封装承受能力。",
}

TOOLS = [
    {
        "name": "preflight_check",
        "description": "检查嘉立创EDA 专业版 .eprj3 工程原理图，返回结构化 JSON 审查报告（支持 L1 规则 + L2 语义计算/多厂商模型）。",
        "inputSchema": {
            "type": "object",
            "required": ["path"],
            "properties": {
                "path": {"type": "string", "description": ".eprj3 文件路径或其所在工程目录绝对路径"},
                "offline": {"type": "boolean", "default": True, "description": "是否离线检查（默认 true；false 时联机与客户端网表交叉校验）"},
                "req": {"type": "string", "description": "可选自然语言设计需求，例如 '充电电流≤500mA'"},
                "model": {"type": "string", "description": "可选 L2 模型通道（如 local-qwen / claude / gemini / grok / codex / mock-good）"},
                "rules": {"type": "string", "description": "可选逗号分隔规则子集，如 'R01,R05'"},
            },
        },
    },
    {
        "name": "preflight_fix",
        "description": "对可自动修复的缺陷执行只改副本的 L3 自动修复闭环（生成副本 + 客户端 DRC/网表复验，失败自动回滚，绝不修改原工程，MCP 端禁止覆盖已存在目录）。",
        "inputSchema": {
            "type": "object",
            "required": ["path", "fixed_out"],
            "properties": {
                "path": {"type": "string", "description": "原工程 .eprj3 文件或其所在目录路径"},
                "fixed_out": {"type": "string", "description": "副本输出目录路径（必须尚不存在且不能与原工程目录重叠）"},
                "req": {"type": "string", "description": "可选设计需求约束，例如 '充电电流≤500mA'"},
            },
        },
    },
    {
        "name": "preflight_explain",
        "description": "查询 LCEDA-Preflight 规则编号（R01–R13 或 SEM-*）的含义、严重度与权威数据手册/规范依据。",
        "inputSchema": {
            "type": "object",
            "required": ["rule_id"],
            "properties": {
                "rule_id": {"type": "string", "description": "规则编号，例如 R01、R05、SEM-CHG-CURRENT"},
            },
        },
    },
]


def _validate_project_path(raw_path):
    if not raw_path or not isinstance(raw_path, str):
        raise ValueError("path 必须是非空字符串")
    p = os.path.abspath(os.path.expanduser(raw_path))
    if not os.path.exists(p):
        raise ValueError("工程路径不存在：%s" % p)
    return p


def _tool_check(args):
    p = _validate_project_path(args.get("path"))
    offline = bool(args.get("offline", True))
    req = args.get("req") or None
    model = args.get("model") or None
    rules_raw = args.get("rules") or ""
    only = {r.strip().upper() for r in rules_raw.split(",") if r.strip()} if rules_raw else None
    if only:
        bad = sorted(only - set(RULES))
        if bad:
            raise ValueError("未知规则：%s" % ", ".join(bad))

    check_manifest(p)
    ver = cc = drc = None
    mode = "offline"
    if not offline:
        client = LcedaClient()
        ver = client.ensure()
        for sf in find_schematic_files(p):
            client.validate_file(sf)
        mode = "online"

    ir = load_project(p)
    findings, ran = run_rules(ir, only)
    l2 = run_l2(ir, req=req, model_spec=model, offline=offline, use_calc=(only is None))
    all_findings = list(findings) + list(l2.findings)

    if mode == "online":
        manifest = next(fn for fn in sorted(os.listdir(project_dir(p))) if fn.endswith(".eprj3"))
        res = client.extract_netlist(project_dir(p), manifest, with_drc=False)
        cc = crosscheck(ir, res["netlist"])
        drc = res.get("drc")

    include_llm = l2.llm_enabled or bool(model) or bool(req)
    return build_report(
        ir, all_findings, ran, mode,
        crosscheck=cc, drc=drc, client_version=ver, source=p,
        llm=l2.to_dict() if include_llm else None,
        req=req,
    )


def _tool_fix(args):
    p = _validate_project_path(args.get("path"))
    fixed_out = args.get("fixed_out")
    if not fixed_out or not isinstance(fixed_out, str):
        raise ValueError("fixed_out 必须提供独立的副本输出目录路径")
    dst = os.path.abspath(os.path.expanduser(fixed_out))
    if os.path.exists(dst):
        raise ValueError("MCP 安全限制：fixed_out 目录已存在（%s），MCP 模式禁止覆盖已有目录" % dst)
    req = args.get("req") or None

    check_manifest(p)
    ir = load_project(p)
    findings, _ran = run_rules(ir)
    l2 = run_l2(ir, req=req, model_spec=None, no_llm=True, offline=True, use_calc=True)
    all_findings = list(findings) + list(l2.findings)
    res = run_autofix(
        p, before_ir=ir, before_findings=all_findings,
        fixed_out=dst,
        overwrite=False, req=req, use_calc=True,
    )
    return res.to_dict()


def _tool_explain(args):
    rid = str(args.get("rule_id") or "").strip().upper()
    if rid in RULES:
        spec = RULES[rid]
        return {
            "rule_id": rid,
            "layer": "L1-deterministic",
            "severity": spec.severity,
            "name": spec.name,
            "source": spec.source,
        }
    if rid in SEMANTIC_RULE_DOCS:
        return {
            "rule_id": rid,
            "layer": "L2-semantic",
            "description": SEMANTIC_RULE_DOCS[rid],
            "calc_backed": rid in ("SEM-CHG-CURRENT", "SEM-LDO-DROPOUT"),
        }
    return {
        "rule_id": rid,
        "error": "未知规则编号",
        "available_l1": sorted(RULES),
        "available_l2": sorted(SEMANTIC_RULE_DOCS),
    }


def handle_request(req):
    """处理单条 JSON-RPC 2.0 请求，返回响应 dict（通知类消息返回 None）。"""
    if not isinstance(req, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    method = req.get("method")
    rid = req.get("id")
    raw_params = req.get("params")
    if raw_params is not None and not isinstance(raw_params, dict):
        if rid is None:
            return None
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "Invalid params: must be an object"}}
    params = raw_params or {}

    if method == "notifications/initialized":
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "lceda-preflight", "version": __version__},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        if rid is None:
            return None
        name = params.get("name")
        targs = params.get("arguments")
        if targs is None:
            targs = {}
        elif not isinstance(targs, dict):
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "Invalid tool arguments: must be an object"}}
        try:
            if name == "preflight_check":
                data = _tool_check(targs)
            elif name == "preflight_fix":
                data = _tool_fix(targs)
            elif name == "preflight_explain":
                data = _tool_explain(targs)
            else:
                return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "Unknown tool: %s" % name}}
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}],
                    "isError": False,
                },
            }
        except (ValueError, EnvError, ProjectParseError, PreflightError) as exc:
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"error": str(exc)}, ensure_ascii=False)}],
                    "isError": True,
                },
            }
        except Exception as exc:  # noqa: BLE001  MCP 服务绝不因单次工具异常崩溃
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"error": "internal error: %s" % exc}, ensure_ascii=False)}],
                    "isError": True,
                },
            }
    if rid is None:
        return None
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "Method not found: %s" % method}}


def serve_stdio(stdin=None, stdout=None):
    """按行读取 NDJSON JSON-RPC 2.0 消息（兼容 MCP stdio 传输），单条异常永不导致服务退出。"""
    inp = stdin or sys.stdin
    out = stdout or sys.stdout
    for raw_line in inp:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            try:
                resp = handle_request(msg)
            except Exception as exc:  # noqa: BLE001
                rid = msg.get("id") if isinstance(msg, dict) else None
                resp = {"jsonrpc": "2.0", "id": rid, "error": {"code": -32603, "message": "Internal error: %s" % exc}}
        if resp is not None:
            out.write(json.dumps(resp, ensure_ascii=False) + "\n")
            out.flush()
    return 0
