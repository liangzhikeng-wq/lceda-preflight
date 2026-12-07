# L2 语义审查层架构与防幻觉设计（`v0.3.0`）

> 对应立项书 G3 目标（权重 20%）：面向自然语言设计需求与跨参数语义缺陷的可核验、多厂商、可离线降级审查层。

## 1. 分层定位：确定性先行，大模型补全

```text
Circuit IR (.eprj3/.esch2)
  ├── L1 确定性规则引擎 (R01–R14)：拓扑/电气硬错误，0 LLM，毫秒级
  └── L2 语义审查层
        ├── L2a 确定性计算核 (calc.py + calc_rules.py)
        │     · 8 个带公式出处的纯计算函数（TP4056 / LDO 压差 / LED / 分压 / 晶振 / 555 / RC / I2C 上拉）
        │     · 覆盖 TC-03（充电电流超限）与 TC-04（单节锂电池直供高压差 LDO）
        │     · 0 LLM 依赖，--no-llm 时仍生效
        └── L2b 多厂商 LLM + 防幻觉 Grounder (runner.py + grounder.py)
              · 统一紧凑 IR JSON 摘要 + 固定哨兵提示词（<<<JSON ... JSON>>>）
              · 纯标准库 JSON Schema 校验（schemas/llm_findings.schema.json）
              · 失败自动携带 Schema 报错重试（默认最多 3 次），耗尽优雅降级（退出码 10）
              · Grounder 4 道硬核验：位号白名单 / 网络白名单 / IR 原文证据 / 计算核误差 ≤5% 复算
```

## 2. 防幻觉 4 道硬护栏（Grounder）

1. **位号白名单**：每条 `finding.refs` 与 `fix.ref` 必须 100% 属于真实 IR `ir.components`，命中即丢弃并记入 `fabricated_raw_refs`，保障 `fabricated_reported == 0`。
2. **网络白名单**：每条 `finding.nets` 必须 100% 属于真实 IR `ir.nets`，否则丢弃并记入 `fabricated_raw_nets`。
3. **IR 原文证据核验**：若模型提供 `evidence[]`，逐条回查 IR 真实属性/引脚/网络（允许 1% 物理单位数值容差与同器件真连接复合写法），引用失实即丢弃。
4. **计算核算术自洽复算**：若模型提供 `calc`，调用 `CALC_REGISTRY` 同名纯函数按纯相对容差 ≤5% 复算（不设绝对容差漏洞），偏差 >5% 即丢弃，通过后标 `arithmetic_consistent=True`（注意：L2b 的 `calc` 核验算术自洽，真实 IR 数值直接计算由 L2a `calc_rules.py` 承担）。
5. **自由文本位号扫描与非空锚定**：除结构化 `refs`/`nets`/`evidence.ref`/`fix.ref` 外，扫描 `claim` 正文中的显式位号引用并拒绝无 `refs` 且无 `nets` 的空锚定条目；被截留的 `evidence.ref` / `fix.ref` / 自由文本编造位号全部如实计入 `fabricated_raw_refs`。

所有报告与 `BENCHMARK.md` **同时公开**原始编造数（pre-guard）与护栏后上报编造数（post-guard），不隐藏模型真实幻觉率。

## 3. 五厂商零现金适配与离线隔离

| 通道 (`--model`) | 厂商家族 | 调用方式 | 离线模式 (`--offline`) |
| --- | --- | --- | --- |
| `claude` | Anthropic | 本机订阅 CLI (`claude -p --tools "" --strict-mcp-config`) | 拒绝（防止外网访问） |
| `gemini` | Google | 本机订阅 CLI (`agy --disable-slash-commands --output-format text -p`) | 拒绝 |
| `grok` | xAI | 本机订阅 CLI (`grok --prompt-file --disable-web-search`) | 拒绝 |
| `codex` | OpenAI | 本机订阅 CLI (`codex exec -s read-only`) | 拒绝 |
| `local` / `local-qwen` / `local:brain` | Alibaba (Qwen) | 本机 OpenAI-compatible HTTP（默认 `http://127.0.0.1:18090/v1`） | **允许（强制回环地址校验）** |
| `openai_compat:<model>` | 任意第三方 | OpenAI-compatible HTTP（`PREFLIGHT_OPENAI_BASE_URL` + `PREFLIGHT_OPENAI_API_KEY`） | 拒绝 |
| `mock-good` / `mock-bad` / `mock-fab` | 内置测试替身 | 零外部依赖，供 CI 验证 Schema、降级（TC-07）与零编造 | **允许** |

安全隔离：所有 CLI 子进程均在空临时目录运行、关闭 `stdin`，并从环境副本中剥离全部主流按量付费变量（`ANTHROPIC_API_KEY` / `ANTHROPIC_AUTH_TOKEN` / `ANTHROPIC_BASE_URL` / `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENAI_ORG_ID` / `CODEX_API_KEY` / `GEMINI_API_KEY` / `GOOGLE_API_KEY` / `GOOGLE_GEMINI_BASE_URL` / `XAI_API_KEY` / `GROK_API_KEY` / `XAI_BASE_URL`），杜绝订阅工具误走按量付费接口；本地回环调用自动绕过 HTTP 代理。

## 4. 退出码与向后兼容契约

- 不传 `--model` 时：**绝不静默调用云端或本地 LLM**（即使传了 `--req` 也仅运行确定性计算核 `calc_rules`）。
- `--sem-calc` 默认 `on`（行为变更说明：若工程含单节锂电池 `VBAT` 直供高压差 LDO 如 `AMS1117`，`v0.3.0` 起无需任何参数即可直接报 `SEM-LDO-DROPOUT` ERROR；如需完全回到 `v0.2.0` 仅 L1 行为可传 `--sem-calc off`）。
- 不传 `--model` / `--req` / `--req-file` 时：保持 `v0.1.0`/`v0.2.0` 完全一致的 JSON 顶层键集合（不增加 `llm` 键）。
- 传入 `--model` 或 `--req` 时：JSON 增设 `llm` 审计块（含 `status`、`degraded`、`attempts`、`fabricated_raw_*`、`fabricated_reported` 与完整复现 `meta`）。
- 退出码优先级：`2`（环境/路径冲突）→ `3`（坏工程）→ `1`（命中 `--fail-on` 门槛）→ `10`（网表不一致或 **LLM 降级**）→ `0`。
