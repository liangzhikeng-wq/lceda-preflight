# LCEDA-Preflight 运行状态

- **阶段**：Phase 2a · **`v0.2.0`（G1 闸门达成，保底完赛包已发布）**
- **最新状态（2026-12-07）**：
  - **官网立项**：《嘉立创EDA AI驱动硬件开发 工具生态热身赛》报名已通过（开放提交作品入口，截止 `2027-02-12`）。
  - **5 套真机参考工程全过 5 步联机验收**：`demo555`（24 件/18 网/66 脚）、`tp4056`（12/10/35）、`ch340`（7/9/29）、`esp32c3`（18/13/79）、`stm32`（20/13/63），全部离线 IR vs 客户端 Protel2 网表 100% 一致、0 ERROR、目录 SHA256 锁落盘于 `tests/golden/`，联机 5 步原始存证见 `ops/verify_v020_evidence.json`（0 残留 CLI 会话）。
  - **70 题完整 G1 故障注入基准达标**：`v0.1.0` 基线 **53/70（75.7%，0/12 ★）** → Pack C **66/70（94.3%，11/12 ★）** → `v0.2.0` **69/70（98.6%，12/12 ★）**（达标线 ≥63），干净工程 ERROR **0/5**，近邻对照误报 **0/70**，中性改动误报 **0/20**，原工程 SHA256 零变动；`--mode tempcopy` 16/16 全过。
  - **规则与报告**：13 条确定性规则（R01–R13）+ 审计版 `--markdown-out` 报告 + 工程原件与符号链接路径护栏；全量测试 **859 passed, 4 skipped**（含真客户端联机）。
- **复核状态**：`CROSS_FAMILY_VERIFIED`——Pack A/B/C/文档包及本次真机收口全部经 **OpenAI Codex（gpt-6-astra）** 异家族独立只读复核通过（本次真机收口 R1→R2→R3 清零 1 项 BLOCKER 与 7 项 MUST-FIX，R3 裁决 **`VERDICT: PASS`**，已合并 `main` 并打标 `v0.2.0`）。
- **下一步**：P2b（`2027-01-07` 前，G2 闸门）——补齐 L2 多厂商 LLM 语义审查层 + L3 副本自动修复闭环 + A 档 4 家厂商首轮基准；`12-20` 评估嘉立创官方专用 Agent 兼容接入。

## 常用命令

```bash
make venv                                     # 建 .venv（借系统 pytest）
.venv/bin/pip install -e . --no-build-isolation --no-deps
.venv/bin/python -m pytest -o addopts="" -q   # 全量测试（859 passed, 4 skipped）
.venv/bin/python -m bench.run_bench           # 70 题完整 G1 基准（69/70 = 98.6%）
.venv/bin/python -m lceda_preflight check fixtures/demo555/demo555.eprj3 --offline --markdown-out out/demo555.md
```

退出码：0 通过 / 1 有 ERROR（可用 `--fail-on` 调）/ 2 环境不满足 / 3 工程无法解析 / 4 修复失败已回滚（预留）/ 10 降级告警（与客户端网表不一致）。
