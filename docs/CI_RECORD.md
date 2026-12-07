# CI 实测记录（`v1.0.0`）

- **执行时间**：`2026-12-07`
- **环境**：macOS (Apple Silicon) · Python `3.11.18` · 嘉立创EDA 专业版 `4.1.123`
- **命令与结果**：
  1. `make ci`（离线一键 CI：`test` + `test-edge` + `bench-sem-mock`）：
     - `pytest -v -m "not live"`：**`934 passed, 4 skipped, 2 deselected`**
     - `pytest -v tests/test_edge_g5.py tests/test_mcp.py`：**`9 passed`**（TC-05..TC-09 + MCP 全生命周期与异常加固）
     - `bench-sem-mock`：**`24 semantic questions verified`**，`mock-fab` 24/24 拦截 → `0` 上报编造
  2. `LCEDA-Pro format validate --file fixtures/scale300/sch/Schematic1/P1.esch2`：**`ok=True, error=0`**（312 器件 / 185 网络 / 1170 引脚）
  3. `make bench-sem`（5 厂商 120 题）：**`passing_families=['anthropic', 'google', 'openai', 'xai'] (4/4)`**，120/120 Schema 100%，0 上报编造（`BENCHMARK.md`）
  4. `make bench-fix`（真机 22 题）：**`20/20 (100.0%) | rollback 2/2 | new_drc=0 | alive_cli=0 | gate=PASS`**（`docs/FIX_BENCH_REPORT.md`）
  5. 真实 Claude Code 端到端 MCP 调用：原始 JSON-RPC 2.0 stdio 往返 + `claude -p --output-format json` 工具调用全部成功（`docs/evidence/mcp_claude.txt`）
  6. `make submission`：**`Self score: 98.15 / 100`**（实时跑测 + JSON 证据自动计算），9/9 关键指标数字与 JSON 证据同源核对通过。
