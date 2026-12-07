---
name: lceda-preflight
description: 嘉立创EDA 专业版（.eprj3）出板前原理图设计审查、自然语言需求核对与只改副本自动修复闭环。
---

# 出板前哨（LCEDA-Preflight）Agent Skill

## 适用场景
- 用户提供一个嘉立创EDA 专业版工程（`.eprj3` 文件或工程目录），希望在打板前排查常见硬伤（USB-C CC 下拉、D+/D− 差分、去耦、LDO 压差、LED 限流、I²C 上拉、MCU 复位/启动脚、晶振负载电容、耐压余量等）。
- 用户附带自然语言设计约束（例如“充电电流≤500mA”“单节锂电池直接供电”），需要结合原理图做语义核对。
- 用户需要对可修复缺陷（F1 补 CC 下拉电阻并连线、F2 CC 阻值、F3 LED 限流、F4 TP4056 充电电流、F5 晶振负载电容）自动生成经过客户端 DRC/网表复验的副本工程。

## 命令行用法

```bash
# 1. 离线快速审查（0 客户端依赖、0 大模型依赖、毫秒级）
preflight check <project_dir> --offline --json report.json --markdown-out audit.md

# 2. 联机审查（含嘉立创EDA专业版 Protel2 网表逐引脚交叉校验）
preflight check <project_dir> --json report.json

# 3. 带设计需求的语义审查（确定性计算核，不联网）
preflight check <project_dir> --offline --req "充电电流≤500mA"

# 4. 启用多厂商 L2 语义模型（零现金订阅 CLI 或本地离线 Qwen）
preflight check <project_dir> --offline --req "充电电流≤500mA" --model local-qwen
preflight check <project_dir> --req "单节锂电池供电" --model claude

# 5. 只改副本自动修复闭环（生成 <stem>.preflight-fixed.eprj3，验证失败自动回滚返回退出码 4）
preflight check <project_dir> --req "充电电流≤500mA" --fix --fixed-out /path/to/fixed_copy

# 6. 启动纯标准库 MCP stdio 服务（暴露 preflight_check / preflight_fix / preflight_explain）
preflight mcp
# 或
preflight --mcp stdio
```

## 退出码约定
- `0`：检查通过（或 `--fix` 修复后副本复验通过且 0 ERROR）
- `1`：发现达到 `--fail-on` 门槛的问题（默认 `error`）
- `2`：环境不满足（缺少/低版本 `<4.1.118` 客户端、输出路径冲突或参数冲突）
- `3`：工程文件损坏无法解析（零残留文件，不打印 Traceback）
- `4`：`--fix` 副本验证未通过，已自动回滚（不留半成品目录）
- `10`：降级告警（客户端网表交叉校验不一致，或 LLM 输出未通过 Schema 校验并已降级保留 L1 结果）

## 安全红线
- **严禁直接修改原工程**：`--fix` 与 `preflight_fix` 强制在独立副本目录施工，前后断言原工程全树 SHA256 不变。
- **严禁静默外泄原理图**：不传 `--model` 时绝不调用任何云端模型；`--offline` 强制仅允许本机回环地址（`127.0.0.1`/`localhost`/`::1`）。
- **零现金隔离**：订阅制 CLI 子进程自动剥离主流按量付费 API Key 环境变量。
