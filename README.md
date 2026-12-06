# 出板前哨 · LCEDA-Preflight

> **#嘉立创EDA AI生态热身赛**（AI Agent 赛道）
> 在你点「下单打板」之前，由 AI Agent 结合确定性规则引擎与多家大模型，找出嘉立创EDA（`.eprj3`）工程里的设计意图错误，在工程副本上自动修复，并用 ERC/DRC 与重新抽取证明修好了。原工程逐字节不动。

## 当前进度（v0.1.0 已发布：Phase 0 探底 + L1 确定性审查引擎，已过异家族复核）

- ✅ 已在 **JLCEDA Pro 4.1.123（macOS arm64，半离线模式）** 完成全部 9 项 CLI / Source API / `.eprj3` 能力实测（8 PASS / 1 PARTIAL / 0 BLOCKED）
- ✅ 已完成官方 555 呼吸灯 + Type-C 充电热身工程（24 器件 / 18 网络 / 66 引脚与客户端网表 100% 一致）
- ✅ 已完成 300 元件工程规则层压测（全链路实测 5.2 秒）
- ✅ 详见 [Phase 0 实测报告](docs/PROBE_REPORT.md) 与 [立项方案](docs/PROPOSAL.md)

## 快速上手（v0.1 L1 保底包）

```bash
python3 -m venv --system-site-packages .venv   # 或 make venv；本包只用标准库
.venv/bin/python -m pip install -e . --no-deps # 装出 `preflight` 命令（可选）

# 离线体检（不需要 EDA 客户端，直接解析 .esch2）
.venv/bin/python -m lceda_preflight check fixtures/demo555/demo555.eprj3 --offline \
    --json out/report.json --report out/report.md

# 联机体检（先 format validate，再只对工程副本 open，并与客户端网表交叉校验）
.venv/bin/python -m lceda_preflight check fixtures/demo555/demo555.eprj3

.venv/bin/python -m lceda_preflight rules      # 列出 R01–R13 及依据
make test                                      # 离线单测
```

13 条规则（USB-C CC 下拉、D+/D− 配对、IC 去耦、LDO 输入输出电容、LED 限流、I²C 上拉、复位/使能悬空与接死、悬空引脚、短路/电源地冲突、额定电压、晶振负载电容、封装/料号缺失、成对信号线短路）的依据、触发条件与不报条件见 [`docs/RULES_CATALOG.md`](docs/RULES_CATALOG.md)。原则：宁可漏报，不误报。

退出码：`0` 通过 · `1` 有 ERROR · `2` 环境不满足（客户端缺失或版本低于 4.1.118） · `3` 工程无法解析（不留残留文件） · `4` 修复失败已回滚（预留） · `10` 降级告警。

## 核心架构（演进中）

```text
.eprj3 ──(lceda-pro CLI / Source API)──► L0 归一化 Circuit IR（器件/引脚/网络/属性/料号）
                                               │
                 ┌─────────────────────────────┼─────────────────────────────┐
                 ▼                             ▼                             ▼
      L1 确定性规则引擎（12条规则）    L2 多厂商 LLM 语义审查 Agent        用户自然语言需求
                 └──────────────┬──────────────┘
                                ▼
      L3 副本自动修复 ──► 重新抽取 → 重跑 L1/L2 → CLI ERC/DRC 闭环复验（失败自动回滚）
                                ▼
      L4 结构化报告 + 网表 Diff + 截图导出 + 标准化退出码
```

## 路线图

- **Phase 0（已完成）**：CLI / Source API / `.eprj3` 探底与 555 热身基准验证
- **v0.1 – v0.2（L1 保底包）**：Circuit IR 抽取层 + 12 条确定性规则 + 5 个参考工程 + ≥60 故障注入基准集
- **v0.3 – v0.4（L2 竞争包）**：LLM 语义审查层 + 多厂商适配器（≥4 家）+ 副本自动修复与闭环验证 + 异常处理
- **v0.5 – v0.9（社区放测）**：Skill / MCP 封装 + 开源工程体检 + 公开 Issue 24h 响应迭代
- **v1.0（正式交付）**：冻结基准集与多厂商实测矩阵 + 5 分钟复现文档 + 完整演示视频

## 开发说明

本项目由 AI Agent 协作开发（跨模型家族独立复核），所有开发提交、基准日志与测试脚本均公开可复现。

## 许可证

[MIT License](LICENSE)
