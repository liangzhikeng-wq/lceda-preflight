# 更新日志（CHANGELOG）

## v1.0.0 (2026-12-07) — G5 边界测试、G6 MCP/Skill 生态与正式参赛发布

### 新增
- **G5 边界与容错完整套件（`make test-edge` + `fixtures/scale300/`）**：
  - 生成 312 器件、185 网络、1170 引脚合法工程 `fixtures/scale300/`（通过真实 `LCEDA-Pro format validate`，`error=0`），解析+全套 L1 规则中位耗时远低于 10.4s 门槛。
  - 完整覆盖 TC-05（截断坏文件退出码 3 零残留零 Traceback）、TC-06（缺失/低版本客户端退出码 2）、TC-07（坏 LLM 重试耗尽优雅降级退出码 10）、TC-08（`--offline --model local-qwen` 离线回环通过）、TC-09（300+ 器件性能门禁）。
- **G6 Agent Skill 与纯标准库 MCP stdio 服务**：
  - 仓库根目录 `SKILL.md` 与 `src/lceda_preflight/mcp_server.py`（`preflight mcp` / `preflight --mcp stdio`），暴露 `preflight_check` / `preflight_fix` / `preflight_explain` 三工具，并通过真实 Claude Code 端到端 MCP 调用留证（`docs/evidence/mcp_claude.txt`）。
- **官方参赛提交包与真机演示图（`make demo` + `make submission`）**：
  - 导出 5 张真机 1600px 高清原理图 PNG（`docs/demo/`，含 TC-02 补件前后与 TC-03 改阻值对比）。
  - 自动生成 `docs/SELF_SCORE.md`、`docs/SUBMISSION_PACKAGE_V100.md`、`docs/SUBMISSION_CHECKLIST.md`、`docs/COMMUNITY_POST.md` 与 `docs/CI_RECORD.md`，数字一致性由脚本强校验。

## v0.4.0 (2026-12-07) — G4 副本自动修复闭环（L3）

### 新增
- **L3 副本自动修复引擎（`src/lceda_preflight/fix/` + `src/lceda_preflight/js/{apply_fix,drc}.js` + `reserved_keys.json`）**：
  - 覆盖 5 类可自动修复缺陷：F1（R01 缺 CC1/CC2 5.1kΩ 下拉 → 自动放件 `C23186` 并画 20 单位短线与网络标签，TC-02）、F2（R01 CC 下拉阻值错误 → `5.1kΩ`）、F3（R05 LED 限流电阻偏小 → E24 限流修正）、F4（`SEM-CHG-CURRENT` TP4056 充电电流需求 → E24 调整 PROG 电阻，TC-03）、F5（R11 晶振负载电容失配/不对称 → `2*(CL-3pF)` E12 修正）。
  - 严守只改副本红线：文件锁互斥（`~/.cache/lceda-preflight/client.lock`）→ 临时暂存目录修改 → `format validate` → IR 重抽与 L1/L2 复查 → 客户端 `sch_Drc.check` + Protel2 网表交叉校验 → 6 项裁判全绿才原子落盘 `<stem>.preflight-fixed.eprj3` + `.preflight-fixed.json`；任一项失败立即全量回滚删除暂存并返回退出码 `4`。
  - CLI 参数：`--fix` / `--fixed-out` / `--overwrite`（与 `--offline` 互斥，防误用）。
- **G4 真实客户端基准（`make bench-fix` + `docs/FIX_BENCH_REPORT.md`）**：
  - 嘉立创EDA 专业版 `4.1.123` 实测 **20/20 (100.0%)**（F1–F5 每类 4/4）、破坏注入自动回滚 **2/2**、新增 DRC 错误 **0**、原工程全树 SHA256 不变 **22/22**、结束时残留 alive CLI 会话 **0**。

## v0.3.0 (2026-12-07) — G3 语义审查层与 5 厂商评测基准

### 新增
- **L2 语义审查层（`src/lceda_preflight/semantic/`）**：
  - 8 个纯函数工程计算核（`calc.py`：`tp4056_ichg_mA` / `ldo_headroom_V` / `led_current_mA` / `divider_vout` / `crystal_cl_pF` / `astable555_hz` / `rc_tau_s` / `pullup_current_mA`，含 `ceil_series` / `floor_series` / `nearest_series`）。
  - 确定性计算规则（`calc_rules.py`）：覆盖 TC-03（TP4056 充电电流上限/下限及 1000mA 芯片硬上限）与 TC-04（单节锂电池 `VBAT` 直供高压差 LDO）。
  - 5 厂商零现金模型适配器（`claude` / `gemini` / `grok` / `codex` / 本机离线 `local:brain` / 通用 `openai_compat:<model>` / 离线 `mock-*`），子进程剥离全部主流按量付费 API Key / Base URL，离线模式强制回环地址校验并绕过代理。
  - 防幻觉 Grounder（`grounder.py`）：位号/网络白名单、IR 原文证据核验、纯相对容差 ≤5% 公式算术自洽复算、自由文本显式位号扫描、非空锚定校验，保障上报编造数为 0。
  - CLI 参数：`--req` / `--req-file` / `--model` / `--no-llm` / `--llm-timeout` / `--llm-retries` / `--sem-calc {on,off}`；仅在显式传 `--model` 时调用 LLM，单传 `--req` 绝不静默发云端；LLM 失败/校验耗尽自动优雅降级返回退出码 `10`。
- **G3 多厂商语义评测基准（`bench/semantic/` + `BENCHMARK.md`）**：
  - 24 题需求引导合规题库（20 正例 `Q01-Q20` + 4 合法对照 `C01-C04`，基于 5 套真 `.eprj3` 工程内存注入）。
  - 5 厂商实测结果（120 题 100% Schema 通过、0 上报编造，`anthropic / google / openai / xai` 4 家全部过线，`alibaba` 本机离线 Qwen3.8-27B 如实记录）。

### 行为变更（向下兼容说明）
- `--sem-calc` 默认 `on`：若工程含单节锂电池 `VBAT` 直供高压差 LDO（如 `AMS1117`），即使不传 `--model`/`--req` 也会直接报 `SEM-LDO-DROPOUT` ERROR（5 套参考工程保持 0 ERROR；如需严格退回 `v0.2.0` 行为可传 `--sem-calc off`）。
- 不传 `--model` / `--req` / `--req-file` 时，JSON 报告顶层键集合与 `v0.2.0` 保持完全一致。

## v0.2.0 (2026-12-06) — 5 套真实 `.eprj3` 参考工程与 70 题 G1 基准达标

- 实机嘉立创EDA 专业版 `4.1.123` 导出 14 颗 LCSC 真实器件引脚，建成 `demo555` / `tp4056` / `ch340` / `esp32c3` / `stm32` 共 5 套参考工程并 100% 通过 5 步联机网表交叉校验。
- 70 题故障注入基准冻结并验证三阶段跃升：`53/70 (75.7%)` → `66/70 (94.3%)` → **`69/70 (98.6%，12/12 ★)`**，0 误报，859 项单测全绿。

## v0.1.0 (2026-12-03) — L1 规则引擎与 `.eprj3/.esch2` 解析底座

- 首个纯标准库离线解析器 + `lceda-pro` 联机网表交叉校验 + 13 条确定性原理图规则 + `demo555` 工程。
