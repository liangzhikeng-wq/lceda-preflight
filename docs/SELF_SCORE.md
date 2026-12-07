# LCEDA-Preflight 立项书自评分报告（G1–G6 加权）

> 本文件由 `scripts/self_score.py` 实时读取各目标 JSON 证据并重跑验证套件自动计算生成（时间：`2026-12-07T02:34:56-08:00`）。

## 加权总分：**98.15 / 100**（立项合格线 ≥ 80，冲刺目标 ≥ 90）

| 目标 | 权重 | 得分 | 加权贡献 | 实时/证据实测数据 | 证据文件 |
| --- | ---: | ---: | ---: | --- | --- |
| G1 | 20% | 100 | 20.00 | 5/5 套真实 .eprj3 工程联机网表一致且 0 ERROR | `ops/verify_v020_evidence.json` |
| G2 | 25% | 99 | 24.75 | 实时实测 69/70 (98.6%)、★ 12/12、中性误报 0/20 | `bench/items.lock` |
| G3 | 20% | 92 | 18.40 | 5 厂商 120/120 Schema 通过、0 上报编造；4 家前沿家族过线（claude 95%/gemini 95%/grok 80%/codex 100%，均检出 92.5%）+ 本地 Qwen 对照 | `bench/results/sem-v030/summary.json` |
| G4 | 20% | 100 | 20.00 | 真机 20/20 (100.0%) 修复、回滚 2/2、新增 DRC 0、残留会话 0 | `bench/results/fix-v040/summary.json` |
| G5 | 10% | 100 | 10.00 | test_edge_g5.py 实时全绿；scale300 (312 器件) 3 次中位耗时 0.121s (门槛 ≤10.4s) | `tests/test_edge_g5.py` |
| G6 | 5% | 100 | 5.00 | SKILL.md + test_mcp.py 实时全绿 + 原始 JSON-RPC 与 Claude 端到端 MCP 调用留证 | `docs/evidence/mcp_claude.txt` |
