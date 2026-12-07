# 出板前哨（LCEDA-Preflight）`v1.0.0`

面向 **嘉立创EDA 专业版（`.eprj3`）** 的开源原理图出板前设计审查、防幻觉语义核对与只改副本自动修复 Agent（纯 Python 标准库，零外部运行时依赖，MIT 协议）。

> 参赛项目：嘉立创EDA「AI驱动硬件开发 工具生态热身赛」AI Agent 赛道 · `#嘉立创EDA AI生态热身赛`
> 提交直填材料见 [`docs/SUBMISSION_PACKAGE_V100.md`](docs/SUBMISSION_PACKAGE_V100.md) · 自评分见 [`docs/SELF_SCORE.md`](docs/SELF_SCORE.md)

## 核心能力（三层纵深架构）

1. **L1 确定性规则引擎（`R01–R14`，0 LLM，毫秒级）**
   - 直接解析 `.eprj3`/`.esch2` 建立 Circuit IR，联机时经 `lceda-pro` 客户端导出 Protel2 网表逐引脚交叉校验。
   - 5 套真实 LCSC 器件参考工程（`demo555` / `tp4056` / `ch340` / `esp32c3` / `stm32`）100% 联机一致、0 ERROR；70 题冻结故障注入基准 **69/70 (98.6%，12/12 ★全中、0 误报)**。
2. **L2 语义与需求核对层（计算核 + 多厂商 LLM + 防幻觉 Grounder）**
   - 内置 8 个带数据手册出处的纯计算核（`calc.py`），支持 `--req "充电电流≤500mA"` 自然语言约束；不传 `--model` 时绝不静默联网。
   - Grounder 四道硬护栏（位号/网络白名单 + 原文证据 + 纯相对容差 ≤5% 算术自洽复算 + 自由文本位号扫描），上报编造数锁死为 **0**。
   - 横向实测 5 家零现金模型（Claude / Gemini / Codex / Grok / 本地离线 Qwen），**120/120 Schema 100%，0 上报编造，4 家前沿家族全过线**（详见 [`BENCHMARK.md`](BENCHMARK.md)）。
3. **L3 只改副本自动修复闭环（`--fix`）**
   - 绝不碰原工程：文件锁互斥 → 独立副本修改（覆盖 **F1 自动从 LCSC 放 5.1kΩ 电阻并连线** 与 **F2–F5 阻容精确调参**）→ `format validate` + IR 重抽 + 客户端 `sch_Drc.check`（识别 `fatalError` 与集合差）+ 网表交叉校验 → 同盘原子替换落盘 `<stem>.preflight-fixed.eprj3`，任一异常全量回滚返回退出码 `4`。
   - 嘉立创EDA 专业版 `4.1.123` 实机 22 题基准：**20/20 (100.0%)**（F1–F5 每类 4/4）、破坏注入回滚 **2/2**、新增 DRC 错误 **0**、原工程 SHA256 **100% 不变**、残留 CLI 会话 **0**（详见 [`docs/FIX_BENCH_REPORT.md`](docs/FIX_BENCH_REPORT.md)）。
4. **AI Agent 生态原生接入（MCP + Skill）**
   - 纯标准库 JSON-RPC 2.0 MCP stdio 服务（`preflight mcp` / `preflight --mcp stdio`），暴露 `preflight_check` / `preflight_fix` / `preflight_explain` 三工具，附 [`SKILL.md`](SKILL.md) 与真实 Claude Code 端到端 MCP 调用留证（[`docs/evidence/mcp_claude.txt`](docs/evidence/mcp_claude.txt)）。

## 5 分钟快速上手

```bash
git clone https://github.com/liangzhikeng-wq/lceda-preflight.git
cd lceda-preflight
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -e . --no-build-isolation --no-deps

# 1. 离线一键 CI（全套单测 + G5 边界测试 + 语义 Mock 链路，约 15 秒）
make ci

# 2. 离线检查 + 自然语言充电电流约束（TC-03，不联网）
.venv/bin/preflight check fixtures/tp4056 --offline --req "充电电流≤500mA" --markdown-out /tmp/audit.md

# 3. 联机检查 + 只改副本自动修复（需本机运行嘉立创EDA专业版 ≥4.1.118）
.venv/bin/preflight check fixtures/tp4056 --req "充电电流≤500mA" --fix --fixed-out /tmp/tp4056_fixed

# 4. 启动纯标准库 MCP 服务
.venv/bin/preflight mcp
```

## 立项目标达成汇总（G1–G6）

| 目标 | 权重 | 核心指标与实测结果 | 证据 |
| --- | ---: | --- | --- |
| G1 真实工程与网表一致 | 20% | 5 套真 `.eprj3` 工程 100% 联机网表一致、0 ERROR、28 文件 SHA256 锁定 | `ops/verify_v020_evidence.json` |
| G2 确定性规则与故障基准 | 25% | 70 题故障注入 69/70 (98.6%)、12/12 ★全中、0/20 误报、tempcopy 16/16 | `bench/items.lock` |
| G3 语义层与多厂商评测 | 20% | 5 厂商 120 题 100% Schema、0 上报编造、4 家前沿家族全过线 | [`BENCHMARK.md`](BENCHMARK.md) |
| G4 副本自动修复闭环 | 20% | 真机 20/20 (100%)、F1–F5 每类 4/4、2/2 回滚、0 新增 DRC、0 残留会话 | [`docs/FIX_BENCH_REPORT.md`](docs/FIX_BENCH_REPORT.md) |
| G5 边界容错与大图性能 | 10% | TC-05..TC-09 全绿；`fixtures/scale300` (312 器件) 通过 `format validate` 且解析+审查 <1s | `tests/test_edge_g5.py` |
| G6 Skill 与 MCP 生态 | 5% | `SKILL.md` + 纯标准库 MCP stdio 三工具 + 真实 Claude MCP 端到端留证 | [`docs/evidence/mcp_claude.txt`](docs/evidence/mcp_claude.txt) |

## 退出码约定

| 退出码 | 含义 |
| ---: | --- |
| `0` | 检查通过（或 `--fix` 修复后副本复验通过且 0 ERROR） |
| `1` | 命中 `--fail-on` 门槛（默认 `error`） |
| `2` | 环境不满足（客户端缺失 / 版本 `<4.1.118` / 输出路径冲突 / 参数冲突） |
| `3` | 工程损坏无法解析（零残留文件、无 Traceback） |
| `4` | `--fix` 副本复验未通过并已自动回滚（不留半成品目录） |
| `10` | 降级告警（客户端网表交叉校验不一致，或 LLM 校验耗尽降级保留 L1 结果） |

## 关键文档索引

- 立项规格：[`docs/PROPOSAL.md`](docs/PROPOSAL.md) · 总规划：[`docs/BLUEPRINT_V030_TO_V100.md`](docs/BLUEPRINT_V030_TO_V100.md)
- 规则清单：[`docs/RULES_CATALOG.md`](docs/RULES_CATALOG.md) · L2 语义架构：[`docs/SEMANTIC_DESIGN.md`](docs/SEMANTIC_DESIGN.md)
- 评测报告：[`BENCHMARK.md`](BENCHMARK.md) · [`docs/FIX_BENCH_REPORT.md`](docs/FIX_BENCH_REPORT.md) · [`docs/SELF_SCORE.md`](docs/SELF_SCORE.md)
- 参赛提交：[`docs/SUBMISSION_PACKAGE_V100.md`](docs/SUBMISSION_PACKAGE_V100.md) · [`docs/SUBMISSION_CHECKLIST.md`](docs/SUBMISSION_CHECKLIST.md) · [`CHANGELOG.md`](CHANGELOG.md)
