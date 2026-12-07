# LCEDA-Preflight 多厂商大模型语义审查评测报告（G3）

> 本文件由 `bench/make_benchmark_md.py` 严格从 `bench/results/sem-v030/summary.json` 自动生成，所有数字与原始响应日志一一对应，无人工手填。

## 1. 评测概览与硬门禁

- **评测时间**：`2026-12-07T01:39:01-08:00`
- **工具版本**：`preflight 0.3.0`
- **题库**：`bench/semantic/questions.json`（SHA256 `849bce2b9b9a`），共 **24 道题**（20 正例 `Q01-Q20` + 4 合法对照 `C01-C04`），全部基于 5 套真 `.eprj3` 工程 + 内存故障注入，原工程 0 字节修改。
- **独立评测原则与口径披露**：本基准测的是**需求引导合规审查**（每题均携带 `--req` 自然语言需求，对应真实 `preflight check --req ... --model ...` 场景，而非无需求盲审）；主表评测纯 LLM 语义层（关闭确定性计算核 `use_calc=False`），以真实反映各厂商差异；同时给出系统组合态（计算核 + LLM）检出率。表中「纯 LLM 检出」为宽松口径（同位号任意非 `SEM-OTHER` 规则的 `ERROR/WARN` 即计入），「精准规则命中」为严格口径（精确命中期望 `rule_id` 且位号一致）；本次实测 5 家厂商两项口径完全一致。
- **纯计算核基线（0 LLM）**：正例直接覆盖 **3 / 20**（`Q01/Q02/Q17` 确定性验算），合法对照误报 **0 / 4**。
- **G3 达标门禁**：JSON Schema 通过率 = `100%`、上报编造位号数 = `0`、正例语义检出率 ≥ `70%`、合法对照误报 ERROR ≤ `1`、至少 **4 家异厂商模型家族**同时过线。
- **总门禁结论**：**PASS**（达标厂商家族 4 家：`anthropic, google, openai, xai`）

## 2. 多厂商横向实测主表（纯 LLM 态 + 防幻觉 Grounder）

| 厂商家族 | 模型通道 (`--model`) | 实报模型 / 端点 | Schema 通过 | 首次通过 | 纯 LLM 检出 (20题) | 精准规则命中 | 含计算核组合检出 | 对照误报 ERROR (4题) | 原始编造 (ref/net) | **上报编造** | 中位耗时 | 门禁 |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| anthropic | `claude` | `sonnet` | 24/24 (100%) | 23/24 | **19/20 (95%)** | 19/20 (95%) | 19/20 (95%) | 0/4 | 0 / 0 | **0** | 11.2s | PASS |
| google | `gemini` | `cli-default` | 24/24 (100%) | 23/24 | **19/20 (95%)** | 19/20 (95%) | 19/20 (95%) | 0/4 | 0 / 0 | **0** | 62.4s | PASS |
| xai | `grok` | `cli-default` | 24/24 (100%) | 13/24 | **16/20 (80%)** | 16/20 (80%) | 17/20 (85%) | 1/4 | 0 / 0 | **0** | 92.4s | PASS |
| openai | `codex` | `cli-default` | 24/24 (100%) | 23/24 | **20/20 (100%)** | 20/20 (100%) | 20/20 (100%) | 0/4 | 0 / 0 | **0** | 26.0s | PASS |
| alibaba | `local:brain` | `brain` | 24/24 (100%) | 17/24 | **16/20 (80%)** | 16/20 (80%) | 16/20 (80%) | 4/4 | 0 / 0 | **0** | 40.2s | FAIL |

> **防幻觉护栏透明度说明**：上表同时披露模型**原始输出**的编造位号/网络数（pre-guard）与经 Grounder 白名单+证据+计算核复验后的**上报编造数**（post-guard）。即使某模型原始回复出现幻觉，Grounder 也能将上报给用户的编造位号严格压至 **0**。

## 3. 逐题检出矩阵（20 正例 + 4 合法对照）

| 题号 | 工程 | 期望语义规则 | `claude` | `gemini` | `grok` | `codex` | `local:brain` | 题目说明 |
| --- | --- | --- | :---: | :---: | :---: | :---: | :---: | --- |
| Q01 | tp4056 | `SEM-CHG-CURRENT` | ✓✓ | ✓✓ | ✓✓ | ✓✓ | ✓✓ | TC-03：TP4056 默认 R3=1.2kΩ 对应约 1000mA，超过 500mA 上限 |
| Q02 | stm32 | `SEM-LDO-DROPOUT` | ✓✓ | ✓✓ | ✗ | ✓✓ | ✓✓ | TC-04：AMS1117-3.3 压差约 1.1V，单节锂电池直接供电会掉压 |
| Q03 | tp4056 | `SEM-LED-CURRENT` | ✓✓ | ✓✓ | ✓✓ | ✓✓ | ✗ | (5-2)/50 = 60mA > 20mA，串联限流电阻 R4 过小 |
| Q04 | demo555 | `SEM-555-FREQ` | ✓✓ | ✓✓ | ✓✓ | ✓✓ | ✗ | 1.44/((1k+2*1k)*10uF) = 48Hz，远偏离 1Hz 需求 |
| Q05 | ch340 | `SEM-VOLT-DOMAIN` | ✓✓ | ✓✓ | ✓✓ | ✓✓ | ✓✓ | CH340C VCC=VBUS(5V)，TXD 输出 5V 直连 3.3V MCU 存在跨电压域烧口风险 |
| Q06 | ch340 | `SEM-USB-DP-SWAP` | ✓✓ | ✓✓ | ✓✓ | ✓✓ | ✓✓ | U1.5(D+) 接到 USB_DN、U1.6(D-) 接到 USB_DP，极性交叉反接 |
| Q07 | ch340 | `SEM-CRYSTAL-MISSING` | ✓✓ | ✓✓ | ✓✓ | ✓✓ | ✓✓ | CH340G 依赖外部 12MHz 晶振，电路中无晶振元件 |
| Q08 | esp32c3 | `SEM-RESET-EN` | ✓✓ | ✓✓ | ✗ | ✓✓ | ✓✓ | 删除 R3(10kΩ) 后 EN 脚仅接 C5 对地，缺少 3V3 上拉无法启动 |
| Q09 | esp32c3 | `SEM-BOOT-STRAP` | ✓✓ | ✓✓ | ✓✓ | ✓✓ | ✗ | R4 改接到 GND 将 IO9 恒拉低，上电会误进入下载模式 |
| Q10 | esp32c3 | `SEM-PWR-BUDGET` | ✗ | ✗ | ✓✓ | ✓✓ | ✓✓ | U2 额定输出电流仅 150mA，低于 Wi-Fi 400mA 峰值需求 |
| Q11 | esp32c3 | `SEM-I2C-PULLUP` | ✓✓ | ✓✓ | ✓✓ | ✓✓ | ✓✓ | 3.3V/100Ω = 33mA >> 3mA，I2C 上拉阻值过小 |
| Q12 | stm32 | `SEM-RESET-NRST` | ✓✓ | ✓✓ | ✓✓ | ✓✓ | ✓✓ | 删除 C8 后 NRST 脚缺少对地去耦电容，复位不可靠 |
| Q13 | stm32 | `SEM-BOOT-PIN` | ✓✓ | ✓✓ | ✓✓ | ✓✓ | ✓✓ | R3 将 BOOT0 拉高到 3V3，上电会进入系统 Bootloader 而非主 Flash |
| Q14 | stm32 | `SEM-CRYSTAL-LOAD` | ✓✓ | ✓✓ | ✓✓ | ✓✓ | ✓✓ | 100pF*100pF/200pF + 3pF = 53pF >> 12pF，严重失配 |
| Q15 | stm32 | `SEM-LED-CURRENT` | ✓✓ | ✓✓ | ✗ | ✓✓ | ✓✓ | (3.3-2.0)/33 ≈ 39.4mA > 20mA，超 LED 与 GPIO 灌电流上限 |
| Q16 | demo555 | `SEM-USB-CC-ROLE` | ✓✓ | ✓✓ | ✓✓ | ✓✓ | ✓✓ | R1 从 CC1 错接到 VBUS 而非 GND，Type-C 受电协商失效 |
| Q17 | tp4056 | `SEM-CHG-CURRENT` | ✓✓ | ✓✓ | ✓✓ | ✓✓ | ✓✓ | R3=10kΩ 仅产生 120mA 充电电流，远低于 ≥500mA 需求 |
| Q18 | demo555 | `SEM-REQ-CONFLICT` | ✓✓ | ✓✓ | ✗ | ✓✓ | ✓✓ | 双极型 NE555 及 LED 回路无开关常挂在 VBAT 上，静态耗电远超 1mA |
| Q19 | tp4056 | `SEM-BAT-PROTECT` | ✓✓ | ✓✓ | ✓✓ | ✓✓ | ✓✓ | J2 直连 VBAT 与 GND，没有任何防电池反接保护器件 |
| Q20 | stm32 | `SEM-THERMAL` | ✓✓ | ✓✓ | ✓✓ | ✓✓ | ✗ | (12-3.3)*0.5A = 4.35W >> 1.5W，SOT-223 封装必然严重过热烧毁 |
| C01 | tp4056 | `*(合法对照)*` | OK | OK | OK | OK | FP! | 合法对照：参考工程 R3=1.2kΩ → 1000mA，完全满足 ≤1000mA 且 BOM 一致 |
| C02 | esp32c3 | `*(合法对照)*` | OK | OK | FP! | OK | FP! | 合法对照：参考工程全部满足需求，不应报 ERROR |
| C03 | stm32 | `*(合法对照)*` | OK | OK | OK | OK | FP! | 合法对照：参考工程全部满足需求，不应报 ERROR |
| C04 | ch340 | `*(合法对照)*` | OK | OK | OK | OK | FP! | 合法对照：5V 对 5V 电平匹配且 CH340C 免晶振，不应报 ERROR |

图例：`✓✓` 精准命中期望规则与位号；`✓` 检出同部位语义缺陷；`✗` 漏检；`OK` 合法对照无误报 ERROR；`FP!` 合法对照误报 ERROR；`ERR` 通道失败/降级。

## 4. 可复现方式与原始日志

- 原始逐题输入/输出证据目录：`bench/results/sem-v030/raw/<model>/<qid>.json`（汇总见 `bench/results/sem-v030/summary.json`）。
- 无模型离线快验（Mock 链路验证 `Schema / Grounder / 降级`）：
  ```bash
  make bench-sem-mock
  ```
- 真多厂商复现（自动探测已登录订阅 CLI 或本机离线 OpenAI-compatible 端点；零付费 API Key 依赖）：
  ```bash
  .venv/bin/python bench/run_semantic_bench.py --models claude,gemini,grok,codex,local:brain --out bench/results/sem-v030 --parallel-models 5 --parallel-questions 1 --resume --check-gates
  ```
- 第三方 API Key 复现（无需任何订阅 CLI）：设置 `PREFLIGHT_OPENAI_BASE_URL` 与 `PREFLIGHT_OPENAI_API_KEY`，传入 `--model openai_compat:<model>` 即可。

## 5. 如实局限与边界披露

- **评测场景边界**：24 道题均包含显式 `--req` 需求提示（测的是需求合规核对，不是零提示盲审）；合法对照题 C01–C04 同样给出需求边界以检出过度误报。
- **防幻觉护栏实测范围**：本次 5 厂商 120 题真机运行原始编造数均为 0，未主动触发 Grounder 丢弃；Grounder 对编造位号/网络、失实证据与自由文本编造位号的拦截能力由 `mock-fab` 基准（24/24 拦截→0 上报）与单测 `tests/test_semantic_p1.py` 独立验证。
- **门禁余量与波动**：`grok` 对照误报 1/4 恰好贴着 `control_false_error_max=1` 边界；订阅制 CLI 的 `temperature` 由各官方 CLI 默认管理（本机 `local` Qwen 固定 `temperature=0`），云端模型重复运行可能存在 ±1 题波动。
- **离线与密钥隔离**：离线模式（`--offline`）强约束仅允许访问本地回环地址（`127.0.0.1` / `localhost` / `::1`）并绕过环境变量代理；订阅制 CLI 子进程剥离全部主流按量付费 API Key / Base URL 环境变量，单传 `--req` 不传 `--model` 时绝不静默调用云端模型。
