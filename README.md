# 出板前哨 · LCEDA-Preflight

> **#嘉立创EDA AI生态热身赛**（AI Agent 赛道）
> 在你点「下单打板」之前，由 AI Agent 结合确定性规则引擎与多家大模型，找出嘉立创EDA（`.eprj3`）工程里的设计意图错误，在工程副本上自动修复，并用 ERC/DRC 与重新抽取证明修好了。原工程逐字节不动。

## 当前进度（v0.2.0 已发布 · G1 闸门达成：5 套真机参考工程 + 13 条规则 + 70 题基准 98.6%，已过异家族复核）

- ✅ 官网立项报名已通过（《嘉立创EDA AI驱动硬件开发 工具生态热身赛》AI Agent 赛道）
- ✅ 已在 **JLCEDA Pro 4.1.123（macOS arm64，半离线模式）** 完成 9 项 CLI / Source API 能力探底（8 PASS / 1 PARTIAL / 0 BLOCKED）与 300 元件工程 5.2s 压测
- ✅ 已完成 **5 套真机参考工程**（`demo555` / `tp4056` / `ch340` / `esp32c3` / `stm32`），全部通过 5 步联机验收（离线 IR 与客户端 Protel2 网表 **100% 一致**、干净工程 **0 ERROR**、目录 SHA256 锁存证，详见 `ops/verify_v020_evidence.json`）
- ✅ 已完成 **70 题完整 G1 故障注入基准**（`bench/out/g1.md`）：`v0.1.0` 基线 `53/70 (75.7%)` → `v0.2.0` **`69/70 (98.6%)`**（12/12 ★ 题全检出），干净工程 ERROR `0/5`，近邻误报 `0/70`，中性误报 `0/20`
- ✅ 全量测试 **859 passed, 4 skipped**，新增审计版 Markdown 报告（`--markdown-out`）
- ✅ 详见 [v0.2.0 参赛技术说明书](docs/CONTEST_SUBMISSION_V020.md)、[v0.2.0 架构说明](docs/ARCHITECTURE_V020.md)、[规则手册](docs/RULES_CATALOG.md)、[Phase 0 实测报告](docs/PROBE_REPORT.md)

## 快速上手（v0.2.0 L1 保底完赛包）

```bash
python3 -m venv --system-site-packages .venv   # 或 make venv；本包只用标准库
.venv/bin/python -m pip install -e . --no-build-isolation --no-deps

# 离线体检并生成审计版 Markdown 报告（不需要 EDA 客户端，直接解析 .esch2）
.venv/bin/python -m lceda_preflight check fixtures/demo555/demo555.eprj3 --offline \
    --json out/report.json --markdown-out out/report.md

# 联机体检（先 format validate，再只对工程副本 open，并与客户端网表交叉校验）
.venv/bin/python -m lceda_preflight check fixtures/demo555/demo555.eprj3

.venv/bin/python -m lceda_preflight rules      # 列出 R01–R13 及依据
.venv/bin/python -m bench.run_bench            # 跑 70 题完整 G1 故障注入基准
.venv/bin/python -m pytest -o addopts="" -q    # 跑全量测试
```

13 条规则（USB-C CC 下拉、D+/D− 配对、IC 去耦、LDO 输入输出电容、LED 限流、I²C 上拉、复位/使能悬空与接死、悬空引脚、短路/电源地冲突、额定电压、晶振负载电容、封装/料号缺失、成对信号线短路）的依据、触发条件与不报条件见 [`docs/RULES_CATALOG.md`](docs/RULES_CATALOG.md)。原则：宁可漏报，不误报。

退出码：`0` 通过 · `1` 有 ERROR · `2` 环境不满足（客户端缺失或版本低于 4.1.118） · `3` 工程无法解析（不留残留文件） · `4` 修复失败已回滚（预留） · `10` 降级告警。

## 核心架构（演进中）

```text
.eprj3 ──(lceda-pro CLI / Source API)──► L0 归一化 Circuit IR（器件/引脚/网络/属性/料号）
                                               │
                 ┌─────────────────────────────┼─────────────────────────────┐
                 ▼                             ▼                             ▼
      L1 确定性规则引擎（13条规则）    L2 多厂商 LLM 语义审查 Agent        用户自然语言需求
                 └──────────────┬──────────────┘
                                ▼
      L3 副本自动修复 ──► 重新抽取 → 重跑 L1/L2 → CLI ERC/DRC 闭环复验（失败自动回滚）
                                ▼
      L4 结构化报告 + 网表 Diff + 截图导出 + 标准化退出码
```

## 路线图

- **Phase 0（已完成）**：CLI / Source API / `.eprj3` 探底与 555 热身基准验证
- **v0.1 – v0.2（L1 保底完赛包 · 已发布 `v0.2.0`）**：Circuit IR 抽取层 + 13 条确定性规则 + 5 套真机参考工程（5 步验收全过）+ 70 题故障注入基准集（98.6% 检出 / 0 误报）+ 审计版 Markdown 报告
- **v0.3 – v0.4（L2 竞争包 · 进行中）**：LLM 语义审查层 + 多厂商适配器（≥4 家）+ 副本自动修复与闭环验证 + 异常处理
- **v0.5 – v0.9（社区放测）**：Skill / MCP 封装 + 开源工程体检 + 公开 Issue 24h 响应迭代
- **v1.0（正式交付）**：冻结基准集与多厂商实测矩阵 + 5 分钟复现文档 + 完整演示视频

## 开发说明

本项目由 AI Agent 协作开发（跨模型家族独立复核），所有开发提交、基准日志与测试脚本均公开可复现。

## 许可证

[MIT License](LICENSE)
