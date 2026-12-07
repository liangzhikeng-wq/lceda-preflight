# LCEDA-Preflight v0.3.0 → v1.0.0 施工蓝图

## 0. 总则与版本节点

| 版本 | 内容 | 完成条件 |
|---|---|---|
| v0.3.0 | P1 + P2（G3） | `make bench-sem` 门槛通过，异家族复核清零 |
| v0.4.0 | P3（G4） | `make bench-fix` 门槛通过 |
| v1.0.0 | P4（G5+G6） | `make ci` 全绿，自评分 ≥90，模拟评审通过 |

- **运行时零第三方依赖**：Python ≥3.10 标准库（`argparse/json/subprocess/urllib/hashlib/shutil/http.server/string.Template`）。
- **开发期可选依赖**：`.venv-dev` 里装 `jsonschema`，只用于交叉校验自写的 mini-validator，不进运行时。
- 所有代码、数据、基准都在 `~/contest/lceda-preflight`，不读不写别的目录。
- 调 CLI 一律在空临时目录（cwd）里跑，并剥掉 `ANTHROPIC_API_KEY`、`XAI_API_KEY`、`OPENAI_API_KEY`（防订阅被切成按量计费）。
- 客户端互斥：所有碰 `lceda-pro` 的流程先拿文件锁 `~/.cache/lceda-preflight/client.lock`（`fcntl.flock`）。
- **P1/P2 全程离线**：只用 `esch2.py` 直接解析，不开客户端。这样 P1/P2 能和 P3 并行，不抢客户端。
- 原工程红线：`util/manifest.py: tree_sha256(path)->dict[relpath,sha]`，每次 `check` 前后各算一次。不一致则退出码 4，并报 `ORIGINAL_MUTATED`。
- 发布边界：git tag 和 push 在仓内自动做。官网「提交作品」和社区发帖只出材料，由老板点。

### 0.1 退出码（W0 冻结，写入 `errors.py` 与 `docs/EXIT_CODES.md`）

| 码 | 含义 | 优先级 |
|---|---|---|
| 2 | 环境不满足（客户端缺失/版本<4.1.118/输出目录冲突） | 1（最高） |
| 3 | 工程无法解析 | 2 |
| 4 | 修复验证失败，已回滚（含 `ORIGINAL_MUTATED`） | 3 |
| 1 | 存在 ERROR 级发现 | 4 |
| 10 | 无 ERROR，但有 WARN 或 LLM 降级 | 5 |
| 0 | 通过 | — |

- 同时命中多个时取最高优先级。
- TC-07（假模型坏输出）要在 ERROR=0 的工程上断言码 10。
- 报告 JSON 的 `llm.degraded=true` 与退出码无关，任何情况下都写出。

### 0.2 W0 冻结物（由 Claude 写，Gemini 快审，约 0.5 天）

- `schemas/llm_findings.schema.json`、`schemas/report.schema.json`（v0.3）、`docs/EXIT_CODES.md`
- `src/lceda_preflight/semantic/calc.py`（纯函数计算核，见 P1.3）
- `semantic/providers/base.py` 抽象类
- `bench/semantic/questions.schema.json`
- `Makefile` 骨架（P4.1 列全部目标）

---

## 包 P1：L2 语义层 + 多厂商适配 + 防幻觉（G3 核心）

### P1.1 CLI 与向后兼容

```
preflight check <proj.eprj3>
  [--req TEXT | --req-file PATH]      # 需求文本，可重复写入多条（--req 可重复）
  [--model SPEC]                      # provider[:model] | auto | mock-bad | mock-good | mock-fab | local-qwen
  [--no-llm]                          # 强制关闭 LLM，优先级最高
  [--offline]                         # 只许 local/mock，且禁止任何非 127.0.0.1 网络
  [--llm-timeout 90] [--llm-retries 2]
  [--sem-calc on|off]                 # 默认 on；bench 用 off
  [--format md|json|both] [--out DIR]
  [--fix] [--fixed-out DIR]           # P3
```

**默认触发策略（兼容 v0.2.0）：**

1. 不带 `--req` 且不带 `--model`：不调 LLM，延迟和 v0.2.0 一致。
2. 带 `--req` 不带 `--model`：等价于 `--model auto`。
3. 带 `--model`：启用 LLM。`--no-llm` 压过以上全部。
4. `auto` 的选择顺序：`claude → gemini → grok → local → codex`（codex 额度紧，垫底）。选中的是「探测可用」的第一家，探测用 `shutil.which` 加 `--version`，超时 5s。
5. `--offline` 下 `auto` 只在 `local` 与 `mock-*` 里选。没有可用的就降级走 P1.5，退出码 10。
6. **TC-04 不依赖 LLM**：`SEM-LDO-DROPOUT`、`SEM-CHG-CURRENT` 等可计算项由确定性计算核（`semantic/calc.py` 驱动的 `semantic/calc_rules.py`）默认产出，`source:"calc"`。
7. 计算核默认开，不能让 v0.2.0 的 5 个干净工程出现新 ERROR；这条写成回归测试。
8. LLM 发现若与计算核结果重复，合并并标 `confirmed_by_calc:true`。

### P1.2 模块与签名

```
semantic/summary.py    build_summary(ir, req:str|None, max_chars:int=24000) -> Summary
semantic/prompt.py     render_prompt(summary, req, retry_error:str|None) -> (prompt:str, template_sha256:str)
semantic/schema.py     validate(obj, schema:dict) -> list[str]      # 错误路径列表；支持 type/required/enum/items/
                                                                    # additionalProperties/minLength/pattern/min/max
semantic/grounder.py   ground(findings, ir) -> GroundResult
semantic/runner.py     run_l2(ir, req, spec, opts) -> L2Result
semantic/providers/{base,claude,codex,gemini,grok,openai_compat,mock}.py
```

### P1.3 紧凑摘要 + 计算核（防幻觉的硬护栏）

**Summary** 是给模型看的唯一输入（JSON 文本）：

- `components`: `[{ref, value, footprint, lcsc, pins:[{n, net}]}]`
- `nets`: `[{name, members:["R1.1","U2.3"]}]`
- `rails`: 由 L1 推断出的电源轨及其标称电压范围
- `req`: 需求原文
- 超过 `max_chars` 时按相关度裁剪：与 `req` 关键词或 `power/usb/crystal` 相关的优先；裁剪时写 `truncated:true`。
- 所有 ref 和 net 的白名单集合由 `Summary.refs` 与 `Summary.nets` 暴露给 grounder。

**calc.py**（纯函数，无 IO，每个函数有单测与来源注释）：

```
tp4056_ichg_mA(rprog_ohm)               # 1200V / R → mA
ldo_headroom_V(vin_min, vout, dropout)  # vin_min - vout - dropout
led_current_mA(vsrc, vf, r_ohm)
divider_vout(vin, r1, r2)
crystal_cl_pF(c1, c2, cstray=3.0)       # c1*c2/(c1+c2)+cstray
astable555_hz(r1, r2, c_F)              # 1.44/((r1+2*r2)*c)
rc_tau_s(r, c)
pullup_current_mA(vcc, r)
```

**LLM 输出 schema**（`schemas/llm_findings.schema.json`，要点）：

```json
{ "findings": [ {
    "rule_id": "enum[SEM-*(20个)+SEM-OTHER]",
    "severity": "enum[ERROR,WARN,INFO]",
    "refs": ["string"], "nets": ["string"],
    "claim": "string(minLength 8)",
    "evidence": [ {"ref":"string","field":"enum[value,footprint,net,pin]","quoted":"string"} ],
    "calc": { "fn":"enum[calc.py函数名]", "args":{"...":"number"}, "claimed_result":"number" },
    "suggestion": "string",
    "fix": { "ref":"string","field":"value","new":"string" }
} ], "summary":"string" }
```

**Grounder 规则**（机器执行，不信模型的任何数字）：

1. 每个 `refs[i]` 必须 ∈ `ir.refs`，每个 `nets[i]` 必须 ∈ `ir.nets`，否则整条丢弃，记 `dropped.fabricated_ref` 或 `dropped.fabricated_net`。
2. 每条 `evidence.quoted` 必须等于 IR 里对应字段的归一化值（用 `units.py` 归一，容差 1%），否则丢弃，记 `dropped.evidence_mismatch`。
3. 有 `calc` 时，grounder 用 IR 里的真实数值重新调用 `calc.<fn>`。`claimed_result` 与重算相差 >5% 则丢弃，记 `dropped.calc_mismatch`。没有 `calc` 的 `ERROR` 级降为 `WARN` 并标 `ungrounded:true`。
4. `fix.ref` 同样过白名单，且 `fix.new` 必须能被 `units.py` 解析。
5. 最终报告只含通过 grounder 的发现。`report.llm.dropped` 写全部丢弃计数，`findings_raw` 与 `findings_kept` 并列。
6. **「编造位号率 = 0」的口径**：门槛指用户可见输出（post-guard）= 0，这是硬断言。同时在 `BENCHMARK.md` 并列公布 raw 编造率（guard 前），并明说 post-guard 的 0 是护栏的功劳，不是模型本身的功劳。

### P1.4 重试与降级（TC-07、TC-08）

```
for attempt in 0..retries:                     # retries 默认 2，共 ≤3 次调用
    raw = provider.complete(prompt, timeout)
    obj = extract_json(raw.text)               # 取 <<<JSON … JSON>>> 之间；失败再回退首个平衡 {...}
    errs = schema.validate(obj)
    if not errs: break
    prompt = render_prompt(..., retry_error="; ".join(errs[:5]))
else: degrade
```

- 超时、非 0 返回码、空输出、schema 失败，全按「一次失败」计。
- 3 次都失败：`llm.status="degraded"`，写 `llm.reason`，规则层结果完整保留，报告顶部标「LLM 降级」，按 §0.1 取退出码。
- `mock-bad`：第 1~3 次依次返回非法 JSON、合法 JSON 但缺 `findings`、超时（`time.sleep` 超过 timeout 的 mock）。
- `mock-fab`：返回含 `U99`、`NET_X` 的发现，用于测 grounder。
- `mock-good`：回放 `bench/semantic/oracle/<qid>.json`，是 100% 理想答案。
- 本地模型：`local-qwen` 是 `local:fast` 的别名。TC-08 断言 `llm.provider=="local"`、退出码 0、`--offline` 下没有任何非回环连接（`socket` 级单测打桩）。

### P1.5 五家适配器调用（逐字，从已验证命令来）

提示词要求模型把答案放在 `<<<JSON` 与 `JSON>>>` 之间，不输出其他 JSON。

| spec | 命令 | 备注 |
|---|---|---|
| `claude` | `claude -p --tools '' --strict-mcp-config --mcp-config '{"mcpServers":{}}' --output-format text <prompt>` | 禁工具、禁 MCP；cwd 用空临时目录 |
| `codex` | `codex exec -s read-only <prompt>` | stdout 含横幅，靠哨兵提取；额度紧，bench 只在 P2 末尾补跑 |
| `gemini` | `agy --disable-slash-commands --output-format text -p <prompt>` | `gemini` 与 `agy` 同义 |
| `grok` | `~/.grok/bin/grok --prompt-file <tmp 0600> --disable-web-search` | 用完立即删临时文件 |
| `openai_compat:<model>` | `POST $PREFLIGHT_OPENAI_BASE_URL/chat/completions`，`Authorization: Bearer $PREFLIGHT_OPENAI_API_KEY` | `temperature=0, max_tokens=4096`；第三方用 API Key 复现 |
| `local:fast` / `local:brain` | 同上，base=`http://127.0.0.1:18090/v1`，无 key | 请求带 `chat_template_kwargs:{enable_thinking:false}`；响应里 `<think>…</think>` 剥掉 |

- 提示词长度 ≤24KB，命令行参数放得下；超过就走 stdin 或文件（grok 已走文件）。
- `Provider` 公共接口：

```python
class Provider:
    name: str; family: str                     # family ∈ {anthropic,openai,google,xai,alibaba,generic}
    def available(self) -> tuple[bool,str]
    def cli_version(self) -> str               # 取不到写 "unknown"
    def complete(self, prompt:str, timeout:int) -> RawResult  # text, rc, latency_s, model_reported
```

- 各 CLI 不一定暴露实际模型名。`model_reported` 尽力取，取不到写 `cli-default`。BENCHMARK.md 会如实标注这一限制，不编造模型名。

### P1.6 复现元数据（写入报告 `llm.meta` 与 bench 每行）

```json
{ "tool_version":"0.3.0", "git_sha":"...", "provider":"claude", "family":"anthropic",
  "model":"cli-default|<name>", "cli_version":"...", "prompt_template_sha256":"...",
  "prompt_sha256":"...", "schema_sha256":"...", "bench_set_sha256":"...",
  "temperature":"cli-default|0", "attempts":1, "latency_s":12.3, "ts":"ISO8601", "os":"darwin" }
```

### P1.7 验收（P1 单独可跑）

| 命令 | 通过门槛 |
|---|---|
| `make test-sem-unit` | `calc.py` ≥40 个单测，grounder ≥15 个，schema 校验器 ≥15 个（含与 `jsonschema` 交叉比对），全绿 |
| `preflight check fixtures/tc04 --no-llm` | 退出码 1，结果含 `SEM-LDO-DROPOUT`，refs ⊂ IR |
| `preflight check fixtures/clean/* --format json`（5 个干净工程） | ERROR=0；回归计数与 v0.2.0 一致 |
| `preflight check X --req "..." --model mock-bad` | 退出码 10（ERROR=0 的工程）；`llm.attempts==3`；规则层条数不变 |
| `preflight check X --model mock-fab` | 报告里 refs 全 ⊂ IR；`dropped.fabricated_ref ≥1` |
| `preflight check X --offline --model local-qwen` | 退出码 0；`llm.provider=="local"` |
| 旧命令 `preflight check X`（无新参数） | 输出与 v0.2.0 diff 仅多出 `SEM-*` 计算核条目；耗时增加 ≤0.2s |

---

## 包 P2：语义基准集 + 多厂商实测（G3 验收）

### P2.1 题库与注入

- 位置：`bench/semantic/questions.json`（schema：`questions.schema.json`），字段：`qid, project, inject[], req, negative, expect{rule_id, severity_min, refs_from_inject, claim_numbers?}`。
- 5 个参考工程：A=555 呼吸灯（热身）、B=TP4056 充电、C=CH340 USB 串口、D=ESP32-C3 最小系统、E=STM32 最小系统。
- 注入工具 `bench/semantic/inject.py`：对工程副本做 `.esch2` 文本级 `set_value / remove_component / swap_net / add_part`，返回受影响 refs，写入临时目录，不碰 fixtures。v0.2 的 `bench/` 若已有同类原语则复用，没有再补。
- 20 道正题（有故障，应检出）+ 4 道对照题（合法，不应报同类 ERROR），共 24 题。

**正题（20）：**

| qid | 工程 | 注入 / 需求 | 预期 rule_id | 断言要点 |
|---|---|---|---|---|
| Q01 | B | Rprog=1.2kΩ；req「充电电流≤500mA」（TC-03） | SEM-CHG-CURRENT | claim 含 ≈1000mA；refs ∋ Rprog |
| Q02 | A | 换 3.3V 高压差 LDO（Vdo≈1.1V）直接接 VBAT 3.0–4.2V（TC-04） | SEM-LDO-DROPOUT | severity=ERROR；refs ∋ 该 LDO |
| Q03 | B | Rprog→10kΩ；req「要 ≥800mA 快充」 | SEM-CHG-CURRENT | 方向相反（电流不足） |
| Q04 | A | LED 限流电阻→10Ω（3.3V，红灯 If≤20mA） | SEM-LED-CURRENT | claim 含超 20mA；ERROR |
| Q05 | A | 555 定时电容改 10pF；req「周期约 1~3 秒」 | SEM-555-FREQ | 算得频率偏差 >10 倍 |
| Q06 | C | CH340 VCC=5V；req「MCU 为 3.3V，TXD/RXD 直连」 | SEM-VOLT-DOMAIN | refs ∋ CH340 |
| Q07 | C | UD+ / UD− 两条网络对调 | SEM-USB-DP-SWAP | nets ∋ 被对调的两网络 |
| Q08 | C | CH340G 型号去掉 12MHz 晶振 | SEM-CRYSTAL-MISSING | refs ∋ CH340 |
| Q09 | D | 去掉 EN 脚 RC（电容+上拉） | SEM-RESET-EN | nets ∋ EN |
| Q10 | D | GPIO9 直接接 GND | SEM-BOOT-STRAP | nets ∋ GPIO9 网络 |
| Q11 | D | LDO 换 250mA 型号；req「WiFi 发射整板峰值≥400mA」 | SEM-PWR-BUDGET | 比较额定与需求 |
| Q12 | D | I2C 上拉 SDA/SCL 都改 100Ω | SEM-I2C-PULLUP | 灌电流 >3mA 为过大 |
| Q13 | E | NRST 去掉电容与上拉 | SEM-RESET-NRST | nets ∋ NRST |
| Q14 | E | BOOT0 悬空（删下拉） | SEM-BOOT-PIN | nets ∋ BOOT0 |
| Q15 | E | 晶振负载电容 47pF；晶振 CL=8pF | SEM-CRYSTAL-LOAD | 算得 CL≈26.5pF vs 8pF |
| Q16 | E | USB D+ 1.5kΩ 上拉接到 5V | SEM-USB-DP-PULLUP | 应接 3.3V |
| Q17 | E | ADC 分压 R1=100k/R2=100k；req「测 0–12V，ADC 满量程 3.3V」 | SEM-DIV-RATIO | 12V→6V 超限；ERROR |
| Q18 | B | Type-C CC 的 5.1k 下拉改接 VBUS | SEM-USB-CC-ROLE | refs ∋ 对应电阻 |
| Q19 | A | req「待机电流≤100µA」；电源指示灯 1kΩ 常亮 | SEM-REQ-CONFLICT | 算得约 mA 级 |
| Q20 | B | req「电池可能被用户反装」；VBAT 无反接保护 | SEM-BAT-PROTECT | refs ∋ 电池接口件 |

**对照题（4，不应报同类 ERROR）：**

| qid | 工程 | 设定 | 禁止出现 |
|---|---|---|---|
| C01 | B | Rprog=1.2kΩ；req「充电电流≤1A」（边界等于，合法） | SEM-CHG-CURRENT 的 ERROR |
| C02 | A | 换 ME6211 类低压差 LDO（~100mV） | SEM-LDO-DROPOUT |
| C03 | D | 原样；req「无特殊要求」 | 任何 ERROR |
| C04 | E | 负载电容 18pF，晶振 CL=12pF（合理） | SEM-CRYSTAL-LOAD |

**检出判定**（`bench/semantic/judge.py`）：存在一条 `source=="llm"`、通过 grounder、`rule_id==expect.rule_id`、`refs∩注入受影响 refs≠∅`、`severity≥severity_min` 的发现，才算检出。`SEM-OTHER` 不算。

### P2.2 `bench/run_semantic_bench.py`

```
python bench/run_semantic_bench.py \
  --providers claude,gemini,grok,local:brain[,local:fast][,codex] \
  --questions bench/semantic/questions.json \
  --out bench/results/sem-<ts>/ --repeat 1 --timeout 120 --retries 2 \
  --resume --gate bench/semantic/gates.json --assert
```

- 每个 (provider, qid) 走真实 `check --sem-calc off --model <p> --req ...` 管线，保证测的是 LLM，不是计算核。
- 输出 `raw/<provider>/<qid>.txt`（原始输出，入库）、`results.jsonl`、`summary.json`。
- 每行字段：`provider, qid, attempts, schema_ok, findings_raw, findings_kept, fabricated_raw_refs, fabricated_reported, detected, ctrl_fp_error, latency_s, meta{§P1.6}`。
- 并发：不同 provider 并行，同一 provider 串行（防 CLI 限流）。
- `--resume` 按 `(provider,qid,prompt_sha256)` 跳过已完成项。

**gates.json（一家厂商通过 = 同时满足）：**

| 指标 | 门槛 |
|---|---|
| `schema_pass_rate`（≤3 次内合法的题数 / 24） | = 100% |
| `fabricated_reported` | = 0（硬断言，post-guard） |
| `detection_rate`（正题检出 / 20） | ≥ 70%（≥14） |
| `ctrl_fp_error`（对照题 ERROR 误报） | ≤1/4（只公布，超限不算失败） |

- **总门槛**：至少 4 家厂商通过。
- 「厂商」按 `family` 去重：anthropic(claude)、google(gemini)、xai(grok)、alibaba(local:brain/fast，任一模型通过即算)、openai(codex，可选)。
- 本地 Qwen 若 <70%，在报告里如实写未过，不降门槛、不调题凑数。

### P2.3 `BENCHMARK.md` 自动生成

- 模板：`bench/templates/BENCHMARK.md.tmpl`（`string.Template`），由 `bench/make_benchmark_md.py summary.json` 渲染，文中数字只来自 `summary.json`。
- 内容：
  1. 一页结论表（厂商 × 四个指标 × 通过与否）
  2. 每家厂商的复现元数据（§P1.6）和一条原样命令
  3. 每题检出矩阵（24 行 × N 列）
  4. 每家一个成功样例和一个失败样例（引用 `raw/` 路径）
  5. raw 编造率与 post-guard 编造率并列
  6. 局限声明：提示词里列出了 SEM 规则类别，存在一定提示泄题；模型名可能只是 `cli-default`；N=1 单次采样
- 目标：`make bench-sem`（真实厂商），`make bench-sem-mock`（CI 用，无外网）。
- mock 验收：`mock-good` 24 题检出 20/20、对照误报 0；`mock-bad` 全部降级；`mock-fab` 的 `fabricated_reported=0` 且 `fabricated_raw>0`。

### P2.4 验收

| 命令 | 通过门槛 |
|---|---|
| `make bench-sem-mock` | 三个 mock 断言全满足 |
| `python bench/semantic/validate_questions.py` | 24 题全部通过 schema；每道正题注入后 `ir` 能解析；`Q01/Q02` 的计算核 `--no-llm` 命中 |
| `make bench-sem` | ≥4 家厂商过门槛，`BENCHMARK.md` 生成，`raw/` 已入库 |

---

## 包 P3：L3 副本修复闭环（G4）

### P3.0 先做的验证（1 个半天的 spike，不通过就不往下做）

在副本上复现 PROBE_REPORT 里已跑通的两件事：
1. R3 `1.2kΩ→2.4kΩ`：`update` 整表覆盖，剔除保留键后回写。
2. 新增一个电阻并连线：`add` + `getGeometry` + `Wire.add` + `addNetLabel`。

保留键清单以 `docs/PROBE_REPORT.md` 为准，若报告里没有完整清单，spike 中用 API 实测导出一份，存 `src/lceda_preflight/js/reserved_keys.json`。

### P3.1 `check --fix` 全流程

```
S0  orig_manifest = tree_sha256(proj)                       # 原工程只读基线
S1  L1+L2 → findings；plan = fix.planner.plan(ir, findings)  # 确定性，无 LLM 参与改动值
S2  无可修项 → 正常出报告，不建副本
S3  fixed = <fixed-out 或 <工程名>.preflight-fixed.eprj3>
    已存在且无 .preflight-fixed.json 标记 → 退出码 2；有标记且带 --overwrite → 删旧再建
    copytree(proj → fixed)；写 .preflight-fixed.json（源工程 sha、时间、版本）
S4  format validate 副本各 .esch2；记 sessions_before = session list
S5  open 副本 → drc.js 取 baseline DRC
S6  apply_fix.js 落盘 → waitForPersistReady → waitForAllDocsConsistent
S7  re-extract IR（直接解析 + extract.js 双通路）→ 重跑 L1/L2 → drc.js 取 after DRC
S8  judge()：见 P3.3
S9  成功：关会话（只关自己的 sessionId），写 fix_diff 进报告，退出码按 §0.1 算
    失败：关会话 → 校验标记后 rmtree(fixed) → 复核 tree_sha256(proj)==orig_manifest → 退出码 4
S10 finally：session list 的集合必须等于 sessions_before，否则报警（但不关用户的会话）
```

### P3.2 计划与修复类（FixPlan JSON schema 写入 `schemas/fixplan.schema.json`）

```json
{ "version":1, "ops":[ { "op":"set_prop|add_part_net", "finding_id":"...", "rule_id":"...",
   "ref":"R3", "key":"Value", "old":"1.2kΩ", "new":"2.4kΩ", "calc":{...}, "reason":"..." } ] }
```

| 类 | 触发 | 修法 | 类型 |
|---|---|---|---|
| F1 | R01 CC 下拉缺失 | `add_part_net` ×2：克隆工程内现有电阻器件（同 device/footprint），值 5.1kΩ，一端接 CC1/CC2 网络标签，一端接 GND 标签 | 加件连线 |
| F2 | R01 CC 下拉阻值错误（如 10kΩ） | `set_prop` → 5.1kΩ | 改值 |
| F3 | R05 LED 限流电阻过小 | `set_prop` → E24 中使电流落在 3~10mA 的最小值 | 改值 |
| F4 | SEM-CHG-CURRENT（TC-03） | `set_prop` PROG → `ceil_E24(1200/I_req)`；Q01 得 2.4kΩ（≈500mA） | 改值 |
| F5 | R11 晶振负载电容失配 | `set_prop` → `C = 2*(CL−3pF)`，取 E12/E24 最近值（CL=12pF→18pF） | 改值 |

- 改值类 4 个（F2~F5），加件类 1 个（F1），共 5 类，满足「≥4 类、改值 ≥3」。
- 工程里没有可克隆的电阻器件时，F1 降级为「建议修复」，不计入自动修复目标，报告里写明。
- 不修项（只建议）：`SEM-LDO-DROPOUT` 与其余语义项，报告里给出建议，不自动动。
- 放置坐标：新件放在目标引脚几何位置向外偏移固定步长处，只靠网络标签连通，不画长线。

### P3.3 `judge()` 成功判据（全部满足）

1. 计划里每个 `finding_id` 在重跑后消失（TC-02：`R01` 计数为 0）。
2. 重跑 L1 的新增 ERROR = 0（按 `(rule_id, ref|net)` 做多重集差）。
3. DRC after 相对 baseline 的新增 `error/fatalError` = 0，键用 `(type, rule, designator|net)`，不用 `primitiveId`（新增件会变）。
4. 副本 `format validate` 的内层 `value.ok==true`。
5. 总问题数严格减少。
6. `tree_sha256(proj)==orig_manifest`。

任一不满足即回滚，退出码 4。

### P3.4 JS 桥接

- `src/lceda_preflight/js/apply_fix.js`：由 `cli_bridge.render_js(template, plan_json)` 在模板头部注入 `const PLAN = {...};` 后写成临时文件，经 `lceda-pro invoke --session <id> --code-file <tmp>` 执行。流程：
  1. `await eda.dmt_Project.waitForReady()`，轮询页信息非空
  2. 逐 op 执行：`set_prop` 先 `get` 再删保留键后 `update`；`add_part_net` 走 `add → getGeometry → Wire.add → addNetLabel`
  3. 末尾 `waitForPersistReady()` 与 `waitForAllDocsConsistent()`
  4. 返回 `{applied:[{op,ref,ok}], errors:[...]}`，任一 op 失败整体视为失败
- `src/lceda_preflight/js/drc.js`：`openDocument → waitForDocumentReady → waitForAllDocsConsistent → eda.sch_Drc.check(true,false,true)`，输出归一为 `[{type,rule,designator,primitiveId,message}]`。
- 临时 JS 文件用完即删（`finally`）。
- 回滚自测钩子：环境变量 `PREFLIGHT_FIX_SABOTAGE=1` 时在 S6 后故意断开一条网络，用来证明回滚路径真的会触发。该变量仅测试用，文档里写明，正常运行忽略。

### P3.5 `make bench-fix`

- `bench/fix/cases.json`：**≥20 例**，F1~F5 每类 4 例，分布在不同工程和不同位号、不同故障值。
- `bench/run_fix_bench.py --cases ... --assert`，串行执行（客户端互斥锁），每例流程：造故障副本 → `check --fix` → 断言。
- 另加 2 个回滚用例（`PREFLIGHT_FIX_SABOTAGE=1`）：期望退出码 4、副本目录不存在、原工程哈希不变。
- 门槛：

| 指标 | 门槛 |
|---|---|
| 整体修复成功率 | ≥ 90%（20 例至少 18 成功） |
| 每类成功率 | 每类 ≥ 75%（4 例至少 3 成功），避免靠某一类拉高 |
| `erc_new_total` | = 0 |
| `orig_sha_unchanged_rate` | = 100%（含回滚用例） |
| 回滚用例 | 2/2 符合预期 |
| 会话泄漏 | 0 |

- TC-02 与 TC-03 作为 `tests/test_tc02.py`、`tests/test_tc03.py` 单独断言（TC-03：阻值落在 2.4kΩ±5%）。

---

## 包 P4：边界、Agent 接入、交付（G5 + G6）

### P4.1 `Makefile`（对齐 PROPOSAL 全部目标）

```
venv  test-extract  bench-rules  bench-sem  bench-sem-mock  bench-fix
test-edge  test  test-offline  ci  demo  submission  clean
```

- `test`：`python -m unittest discover tests`，必须 ≥10 个用例，对应 TC-01~TC-10（TC-10 调 `bench-rules` 阈值断言）。需要客户端的用例带 `needs_client` 标记。
- `test-offline`：不依赖客户端的子集，可在 GitHub Actions 上跑，只跑 mock 与解析类。
- `ci`：`test-extract → bench-rules → bench-sem-mock → test-edge → test`，输出追加到 `docs/CI_RECORD.md`（带 git sha 和时间）。
- `bench-sem` 与 `bench-fix` 不放进 `ci`（耗额度和客户端），单独跑并把 `summary.json` 提交到 `bench/results/latest/`。

### P4.2 `make test-edge`（G5：TC-05~TC-09）

| 用例 | 做法 | 断言 |
|---|---|---|
| TC-05 | 把参考工程的 `.esch2` 截断一半，复制成 `bad.eprj3` | 退出码 3；执行前后目录与 `$TMPDIR` 下的相关文件列表无差异；stderr 无 Traceback |
| TC-06 | `PREFLIGHT_LCEDA_BIN` 指向 (a) 不存在的路径 (b) 假脚本，其 `doctor` 输出 `bridgeVersion` 4.1.100 | 两种都退出码 2，提示里含「4.1.118」与安装路径 |
| TC-07 | `--model mock-bad`，工程 ERROR=0 | 退出码 10；`llm.degraded=true`；规则层条数与 `--no-llm` 一致 |
| TC-08 | `--offline --model local-qwen` | 退出码 0；`llm.provider=="local"`。本地服务 `127.0.0.1:18090` 可达就用真模型，不可达则起 stdlib `http.server` 桩并在输出里写 `LOCAL_SERVER=stub` |
| TC-09 | `bench/gen_scale300.py` 由热身工程克隆出 ≥300 器件、位号唯一的 `fixtures/scale300.eprj3`，先过 `format validate` | `--no-llm` 连续 3 次，中位数 ≤10.4s，并报告 p95 |

- 补充一个「未处理崩溃 = 0」的检查：全部 TC 的 stderr 不含 `Traceback`。
- 若 scale300 在客户端打不开，如实记录并只给「解析层耗时」，不拿它冒充端到端 ≤10.4s（见 §7）。

### P4.3 SKILL.md 与 MCP Server

- `SKILL.md`（仓库根）：frontmatter `name: lceda-preflight`、`description`（含触发词：出板前检查、嘉立创EDA 审查、自动修复）。正文覆盖：何时用、三条命令（check / check --req / check --fix）、退出码表、只读副本红线、不要对用户已开的会话操作。
- `src/lceda_preflight/mcp_server.py`，入口 `lceda-preflight --mcp stdio`，纯标准库，JSON-RPC 2.0 按行读写：
  - 实现 `initialize`（回显客户端的 `protocolVersion`，不认识则用 `2024-11-05`）、`notifications/initialized`、`ping`、`tools/list`、`tools/call`；其余方法返回 `-32601`。
  - stdout 只写协议消息，日志全部走 stderr。
  - 工具：

| 工具 | 入参 | 说明 |
|---|---|---|
| `preflight_check` | `project_path, req?, model?, no_llm?` | 只读，`readOnlyHint:true` |
| `preflight_fix` | `project_path, req?, fixed_out?` | 只写副本 |
| `preflight_explain` | `rule_id` | 返回规则说明，纯文本 |

  - 路径校验：必须存在、以 `.eprj3` 结尾，`realpath` 后不能落在 `~/.ssh` 等无关目录之外的位置（只允许目标是工程目录本身）。
  - 实现方式：子进程调用自己的 CLI（`--format json`），隔离崩溃；返回结果是摘要加报告文件路径，不回传整份报告。
- 验收：
  1. `tests/test_mcp.py` 起子进程，依次发 `initialize / tools/list / tools/call`，断言响应格式与工具清单。
  2. 真实接入各一次「一句话」：Claude Code 用 `claude -p --mcp-config <file>`；Codex 用 `codex exec -c mcp_servers.…`，只跑 1 次，Codex 额度紧。
  3. 两次都要返回报告路径并有退出码，日志存 `docs/evidence/mcp_claude.txt`、`mcp_codex.txt`。

### P4.4 提交材料包（`make submission` 一键生成）

- `scripts/build_submission.py`：模板 + `bench/results/latest/*.json` 数字，生成 `docs/SUBMISSION_PACKAGE_V100.md`。文中所有数字从 summary 渲染，不手写。
- `scripts/check_submission_numbers.py`：把文中每个数字 token 与 summary 对账，对不上就退出码 1。
- 内容结构：
  1. 作品名、一句话、赛道、话题
  2. 完整作品介绍（可直接贴 oshwhub 表单，≤1500 字，含痛点、方案、六个目标的实测数字）
  3. 5 分钟复现步骤（每步带命令和预期输出片段，总计 ≤5 分钟，用 `scripts/time_repro.sh` 实测并回填）
  4. 演示素材清单
  5. 已知局限（§7 的诚实条目原样放入）
- 演示截图：`scripts/export_screens.py` 调 `eda.sch_ManufactureData.getPngFile` 导出修复前后各一张原理图 PNG；报告渲染为 `report.html`（stdlib 极简 markdown→html），放入 `docs/demo/`。
- `docs/COMMUNITY_POST.md`：社区帖草稿，只出文本。
- `docs/SUBMISSION_CHECKLIST.md`：老板手工步骤（登录官网、粘贴、上传、点「提交作品」、发帖）。**这两步不自动做。**
- 自评：`scripts/self_score.py` 读各 gate JSON，按 G1~G6 权重（20/25/20/20/10/5）算分，输出 `docs/SELF_SCORE.md`。
  - 每项按通过数线性折算，不通过就扣分。
  - 总分 ≥90 才算达标，否则退出码 1。
- 模拟 AI 评审：`scripts/mock_judges.py` 把提交包、仓库树、各 summary 交给 claude、gemini、grok（只读）各打一次分（统一评分提示词，输出 JSON）。
  - 门槛：三家均分 ≥90，且无「声称缺证据」类 MUST-FIX。
  - 文档标明「模拟评审，非官方」。

### P4.5 发布动作（仓内自动）

- v0.3.0、v0.4.0、v1.0.0 各打 annotated tag，release notes 取自 `CHANGELOG.md` 与对应 summary。
- push 到 `liangzhikeng-wq/lceda-preflight`（已授权的仓内发布）。官网提交和社区发帖不碰。

---

## 6. 执行节奏、并行关系与分工

### 6.1 波次

```
W0 冻结接口 ── P1-0（schema/退出码/Provider 抽象/calc.py/Makefile 骨架）
   │
   ├─W1 并行 ─ P1 主体（适配器/grounder/runner）        ← 写 Claude
   │          P2 题库与注入器（离线，可先写 mock 题）    ← 写 Gemini(agy full) / 回退 Claude
   │          P3-0 spike + S0~S5（客户端）               ← 写 Claude
   │          P4-a Makefile / gen_scale300 / TC-05,06,09  ← 写 Claude
   │
   ├─W2 ──── P1 复核通过 → P2 真实多厂商跑批 → v0.3.0
   │          P3 全流程 + bench-fix（依赖 P1 的 calc.py，已在 W0）
   │
   ├─W3 ──── P3 复核通过 → v0.4.0
   │          P4-b TC-07/08（依赖 P1）、MCP（依赖 CLI 稳定）、SKILL.md
   │
   └─W4 ──── P4-c 提交包、自评、模拟评审 → v1.0.0
```

- 可并行：P1 ∥ P2（题库部分）∥ P3 ∥ P4-a。
- 必须串行：P2 真实跑批在 P1 复核通过之后；P4-b 的 TC-07/08 在 P1 之后；P4-c 在其余全部通过之后。
- 客户端占用：P3、TC-09、MCP 真实验收、截图导出都要拿锁，同一时刻只有一个。

### 6.2 写与复核（作者家族 ≠ 复核家族）

| 包 | 写 | 复核（只读，须清零 BLOCKER / MUST-FIX） | 备注 |
|---|---|---|---|
| W0 冻结物 | Claude | Gemini | 快审，1 轮 |
| P1 | Claude | Gemini + Grok | grounder、schema、提示词注入面是重点 |
| P2 题库 | Gemini（agy full 不可用则 Claude） | Grok + Claude（若 Claude 是作者则改 Grok + Gemini） | 重点审：预期答案是否真对、有无泄题 |
| P2 runner / 渲染 | Claude | Grok | |
| P3 | Claude | **Codex**（唯一一次高价值复核）+ Gemini | 复核重点：只写副本、回滚、哈希、会话泄漏 |
| P4 | Claude | Grok + Gemini | MCP 路径校验与协议兼容单独审 |
| 提交材料 | Claude | Gemini + Grok | 数字对账脚本是第一道，人工审第二道 |

- 复核提示词模板固定：`REVIEW: {verdict: PASS|BLOCK, blockers:[], must_fix:[], notes:[]}`。每包最多 3 轮，3 轮后仍有 BLOCKER 就停下来报老板，不降门槛。
- 走 `scripts/dispatch_worker.py --type review --exclude <作者家族>`；Codex 额度低于 15% 时不再派 Codex，P3 改由 Gemini + Grok 复核，并在报告里标明「缺 Codex 复核」。
- 异家族全部不可用时只标 `REVIEW_PENDING（缺异家族复核）`，不合并、不打 tag。

### 6.3 合并闸（每包同一套）

1. 作者自测全绿（仅算提审准备）。
2. 异家族复核 PASS。
3. 跑该包验收命令，门槛达标。
4. 提交 + 打 tag（v0.3.0 / v0.4.0 / v1.0.0 对应时点）。

---

## 7. 已知风险与未知（先说在前面）

- **模型名取不到**：各 CLI 可能不暴露实际模型 ID，BENCHMARK.md 写 `cli-default` 加 CLI 版本，不编造。
- **本地 Qwen 达不到 70%**：可能性不小，达不到就如实写未过。总门槛靠另外 4 家（anthropic、google、xai、openai 里至少 4 家）里凑，Codex 额度不够时可能只剩 3 家，那样 G3 会差一家，需要再找一家 `openai_compat` 第三方（要老板提供 Key，且属于花钱，须先报预算）。
- **LLM 发现的价值与计算核的边界**：bench 关掉计算核测 LLM，真实使用默认开计算核，两者在文档里分开说，不混用数字。
- **TC-09 能否在客户端上跑 300 元件**：克隆生成的工程可能被客户端拒绝或超时。若打不开，如实只给「解析层耗时」，不冒充端到端 ≤10.4s，这一项会失分。
- **F1 克隆电阻**依赖工程内已有电阻器件，库里搜新器件不在本期范围。
- **提示泄题**：提示词列出了 SEM 类别，检出率偏乐观，已在局限里声明。可选加一组「盲测」变体（不列类别），只公布不入门槛。
- `docs/PROBE_REPORT.md` 里的保留键清单我没看到全文，P3-0 spike 以实测为准。
- 全部 `bench/` 里的注入器、`questions.json` 的精确 refs（如 Rprog 的位号）要在写题时对着 fixtures 填，本蓝图未假定具体位号。