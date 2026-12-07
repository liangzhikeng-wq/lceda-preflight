# 出板前哨（LCEDA-Preflight）`v1.0.0` 官方参赛提交包

> 生成时间：`2026-12-07T02:34:56-08:00` · 仓库：`https://github.com/liangzhikeng-wq/lceda-preflight` · 标签：`v1.0.0` · 赛道：嘉立创EDA「AI驱动硬件开发 工具生态热身赛」AI Agent 赛道
> **提示**：以下「表单直填区」文字可直接复制粘贴至 `https://oshwhub.com/activities/ai-hardware-tool-ecosystem` 作品提交页面。

---

## 一、表单直填区（直接复制粘贴）

### 1. 作品名称
**出板前哨（LCEDA-Preflight）：面向嘉立创EDA专业版的 AI 原理图出板前审查与副本自动修复 Agent**

### 2. 一句话简介
专为嘉立创EDA 专业版（`.eprj3`）打造的「三层架构」出板前自检工具：纯标准库 L1 确定性规则毫秒排雷 + L2 防幻觉多厂商语义审查 + L3 只改副本自动修复闭环（含原生 MCP 服务与 Agent Skill），原工程零污染、全流程可复现。

### 3. 核心解决什么痛点
硬件工程师画完原理图最怕“打板回来才发现低级硬伤”：USB-C 漏 5.1kΩ CC 下拉不供电、D+/D− 反接、LDO 压差不够、TP4056 充电电流配错烧电池、晶振负载电容算错不起振。传统 ERC 只管连通性不管工程语义；直接把原理图扔给通用大模型又容易编造不存在的位号、胡算公式甚至改坏原工程。

**LCEDA-Preflight** 用三层纵深架构彻底解决：
1. **L1 确定性规则层（0 LLM，毫秒级）**：直接解析 `.eprj3`/`.esch2` 并与嘉立创EDA 专业版客户端 Protel2 网表逐引脚交叉校验，13 条权威规范规则覆盖 5 套真实 LCSC 器件参考工程，70 题故障注入基准达到 **69/70 (98.6%，12/12 ★全中、0 误报)**。
2. **L2 语义与需求核对层（防幻觉 Grounder + 5 厂商评测）**：内置 8 个带数据手册出处的纯计算核函数（`calc.py`），支持 `--req "充电电流≤500mA"` 自然语言约束与 5 家零现金模型通道（Claude / Gemini / Codex / Grok / 本地离线 Qwen），通过白名单+原文证据+纯相对容差复算+自由文本位号扫描将上报编造数压死为 **0**；24 题实测 4 家前沿家族全过线（**120/120 Schema 100%，0 上报编造**）。
3. **L3 只改副本自动修复闭环（`--fix`）**：经由 `lceda-pro` 官方源数据 API 对独立副本执行 5 类自动修复（含 **F1 自动放 LCSC 器件 `C23186` 并画短线挂网络标签**），修复后强制跑 `format validate` + IR 重抽 + L1/L2 复查 + 客户端 `sch_Drc.check`（识别 `fatalError` 与集合差）+ 网表交叉校验；全绿才原子落盘 `<stem>.preflight-fixed.eprj3`，任一异常自动回滚返回退出码 `4`。实机 22 题基准达成 **20/20 (100.0%)**，破坏注入回滚 **2/2**，新增 DRC 错误 **0**，原工程全树 SHA256 **100% 不变**，残留 CLI 会话 **0**。
4. **AI Agent 生态原生接入**：提供纯标准库 MCP JSON-RPC 2.0 stdio 服务（`preflight mcp`，暴露 `preflight_check` / `preflight_fix` / `preflight_explain`）与 `SKILL.md`，已通过真实 Claude Code 端到端 MCP 调用验证。

### 4. 5 分钟评委复现指南（零外部 Python 依赖）

```bash
git clone https://github.com/liangzhikeng-wq/lceda-preflight.git
cd lceda-preflight
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -e . --no-build-isolation --no-deps

# 1) 离线全套单测 + G5 边界测试 + Mock 语义链路（无需客户端、无需联网，约 15 秒）
make ci

# 2) 体验离线需求核对（TC-03：TP4056 1.2kΩ 对应 1000mA > 500mA，给出 2.4kΩ 方案）
.venv/bin/preflight check fixtures/tp4056 --offline --req "充电电流≤500mA" --markdown-out /tmp/audit.md

# 3) 体验真机副本自动修复（需本机运行嘉立创EDA专业版 ≥4.1.118；原工程零修改）
.venv/bin/preflight check fixtures/tp4056 --req "充电电流≤500mA" --fix --fixed-out /tmp/tp4056_fixed

# 4) 体验纯标准库 MCP stdio 服务
.venv/bin/preflight mcp
```

### 5. 立项目标达成总表（加权自评 **98.15 / 100**）

| 目标 | 权重 | 得分 | 实测达成数据 | 仓库证据 |
| --- | ---: | ---: | --- | --- |
| G1 | 20% | 100 | 5/5 套真实 .eprj3 工程联机网表一致且 0 ERROR | `ops/verify_v020_evidence.json` |
| G2 | 25% | 99 | 实时实测 69/70 (98.6%)、★ 12/12、中性误报 0/20 | `bench/items.lock` |
| G3 | 20% | 92 | 5 厂商 120/120 Schema 通过、0 上报编造；4 家前沿家族过线（claude 95%/gemini 95%/grok 80%/codex 100%，均检出 92.5%）+ 本地 Qwen 对照 | `bench/results/sem-v030/summary.json` |
| G4 | 20% | 100 | 真机 20/20 (100.0%) 修复、回滚 2/2、新增 DRC 0、残留会话 0 | `bench/results/fix-v040/summary.json` |
| G5 | 10% | 100 | test_edge_g5.py 实时全绿；scale300 (312 器件) 3 次中位耗时 0.121s (门槛 ≤10.4s) | `tests/test_edge_g5.py` |
| G6 | 5% | 100 | SKILL.md + test_mcp.py 实时全绿 + 原始 JSON-RPC 与 Claude 端到端 MCP 调用留证 | `docs/evidence/mcp_claude.txt` |

### 6. G3 多厂商语义审查实测摘要（详情见 `BENCHMARK.md`）

| 厂商家族 | 通道 | Schema 通过 | 检出率 (20正例) | 对照误报 (4题) | 上报编造 | 门禁 |
| --- | --- | ---: | ---: | ---: | ---: | :---: |
| anthropic | `claude` | 24/24 (100%) | 19/20 (95%) | 0/4 | 0 | PASS |
| google | `gemini` | 24/24 (100%) | 19/20 (95%) | 0/4 | 0 | PASS |
| xai | `grok` | 24/24 (100%) | 16/20 (80%) | 1/4 | 0 | PASS |
| openai | `codex` | 24/24 (100%) | 20/20 (100%) | 0/4 | 0 | PASS |
| alibaba | `local:brain` | 24/24 (100%) | 16/20 (80%) | 4/4 | 0 | FAIL |

### 7. 高清演示截图（真实嘉立创EDA专业版导出，`docs/demo/`）

- `docs/demo/fixture_esp32c3.png`
- `docs/demo/fixture_stm32.png`
- `docs/demo/tc02_after_autofix_cc1.png`
- `docs/demo/tc02_before_missing_cc1.png`
- `docs/demo/tc03_after_r3_2k4.png`

### 8. 如实局限与已知边界
- L2 语义基准采用需求引导合规审查（每题附 `--req`），并非无上下文盲审；真实 5 厂商 120 题均未出现原始编造，Grounder 拦截能力由 `mock-fab` 与单测独立验证。
- 本地 27B 离线模型（`local:brain`）在正例上达到 80% 检出、0 编造，但在合法对照题上偏保守（误报 4/4），如实记录在 `BENCHMARK.md`，适合作为离线初筛而非终审。
- `--fix` 自动修复目前聚焦 5 类高确定性缺陷（F1–F5），多颗并联晶振电容等复杂拓扑保守跳过交人工处理。
- 仅支持嘉立创EDA 专业版 `.eprj3`/`.esch2`（需客户端 ≥ `4.1.118` 执行联机网表与 `--fix`），暂不覆盖标准版格式与 PCB 布线修复。
