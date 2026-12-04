**项目名称**：出板前哨 LCEDA-Preflight —— 嘉立创EDA 出板前 AI 设计审查与自动修复 Agent
**参赛赛道**：AI Agent 赛道
**开源仓库**：https://github.com/liangzhikeng-wq/lceda-preflight（赛期新建，持续公开开发）
**话题**：#嘉立创EDA AI生态热身赛

### ① 用户任务与应用场景

**目标用户**：用嘉立创EDA专业版画板并在嘉立创打板/贴片的学生、电子爱好者、创客和中小团队硬件工程师。

**用户任务**：原理图画完、准备下单打板之前，想用一条命令（或在 Claude Code / Codex 等 Agent 里说一句话），回答三个问题：「这块板有没有会导致返板的设计错误？能不能自动改？改完是否真的对？」

**真实痛点**：返板要重新付板费和贴片费，还要多等一个快递周期。Type-C 的 CC 下拉缺失、LDO 压差不够、充电电流电阻算错、去耦/上拉/限流缺失、缺封装或缺料号，这些都是常见的返板原因。EDA 自带的 ERC/DRC 只查连通性和几何规则，查不出设计意图层面的错误。直接把网表交给通用大模型，又会出现编造位号、修完没法验证的问题。

**本项目做法**：读取真实 `.eprj3` 工程，转成标准化电路中间表示，依次做「确定性规则检查 + 大模型语义审查」。对可修复的问题，在**工程副本**上自动修复，然后重新抽取、复查并调用 ERC/DRC 验证，最后输出带位号定位的报告和修改前后的差异。同一版本、同一测试集在多家厂商模型上实测，结果公开。

### ② `lceda-pro` CLI / Source API / `.eprj3` 接入方案

**前置条件**：嘉立创EDA 专业版 ≥ v4.1.118（官方 `easyeda-cli-skill` 推荐版本），支持在线、半离线、离线三种模式。本项目已在 **JLCEDA Pro 4.1.123（macOS，半离线模式）** 上完成全部能力实测。已按官方要求完成热身用例：「请先安装并使用嘉立创EDA CLI Skill，做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电。」热身产出的 `.eprj3` 工程（24 个真实器件、18 个网络，`format validate` 通过，冷启动重新打开可读）同时作为本项目的第 1 个参考工程。

| 能力 | 接入方式（均已实测） | 验证方法 | 实测不支持时的降级方案 |
|---|---|---|---|
| 探测客户端路径和版本 | 官方 `scripts/detect-easyeda-cli.sh` 找可执行文件；再用 `lceda-pro doctor` 读 `bridgeVersion`（客户端无 `--version` 参数，传入会以退出码 2 报 `UNKNOWN_FLAG`），`lceda-pro mode query` 读运行模式 | 版本 < 4.1.118 或客户端未连通时以退出码 2 退出 | — |
| 打开指定 `.eprj3` | 先 `lceda-pro format validate --file <.esch2>` 预检（打开损坏文件客户端不会报错，必须先校验），再 `lceda-pro open --headless --path <工程>.eprj3` 得到 `sessionId`；`lceda-pro invoke --session <id> --code-file …` 内先 `eda.dmt_Project.waitForReady()` 并轮询 `eda.dmt_Schematic.getAllSchematicPagesInfo()` 直到页信息非空；用完 `lceda-pro session close --session <id> --destroy`，`lceda-pro session list` 区分自己与用户的会话 | 打开后原理图页数 > 0、器件数大于 0 | 先通过 GUI 导出再读 |
| 读原理图器件、引脚、网络、属性 | `eda.sch_SourcePrimitiveComponent.get`（器件及完整属性）、`eda.sch_SourcePin.getGeometry`（引脚几何）；同时直接解析 `.esch2` 的 `WIRE`/`LINE`/`ATTR(NET)` 记录并合并内嵌 `DEVICE` 文档的默认属性；用 `lceda-pro doc api` / `lceda-pro doc format` 查询签名与格式 | 抽出的 IR 与客户端 `eda.sch_Netlist.getNetlist('Protel2')` 的器件数、网络数、引脚归属**逐项一致**（热身工程实测 18 网络 / 66 引脚 100% 相同） | 解析 CLI 导出的网表和 BOM |
| 改属性值（阻值、容值等参数） | `eda.sch_SourcePrimitiveComponent.update`（注意 `properties` 为整表覆盖，需剔除保留键后回写），再 `eda.sch_SourceDocument.waitForPersistReady()` 等落盘（换料号 `replace` 作为后续扩展能力） | 重新抽取后属性已改变（实测 R3 `1.2kΩ`→`2.4kΩ`，API 与直接解析双重确认），原工程 5 个文件 SHA256 不变 | 只输出修复清单 |
| 新增器件并连线 | `eda.sch_SourcePrimitiveComponent.add` → `eda.sch_SourcePin.getGeometry` → `eda.sch_SourcePrimitiveWire.add`（引脚引出短线）→ `eda.sch_SourcePrimitiveAttribute.addNetLabel`（同名网络标签连通），删线用 `…Wire.removePinWires`；写完后 `waitForPersistReady`，读画布派生结果前再 `eda.sch_Document.waitForAllDocsConsistent()` | 重新抽取后网表包含新增连接（实测整套热身工程由代码生成：24 个器件 + 66 条线 + 66 个标签，网表正确） | 这类修复降级为「建议修复」，不计入自动修复目标 |
| 跑 ERC/DRC 并取报告 | `eda.dmt_EditorControl.openDocument` → `waitForDocumentReady` → `eda.sch_Document.waitForAllDocsConsistent` → `eda.sch_Drc.check(true, false, true)`（经 `lceda-pro invoke` 调用；无独立 drc 子命令），返回数组，每项含 `type`（warn/error/fatalError）、`rule`、涉及图元的 `primitiveId` / `designator` | 能解析出错误条数与规则名（热身工程实测：0 error、2 warn：`CHECKFLOATPIN`、`ATTRMATCHCODE`） | 只用本项目 L1 规则复查 |
| 导出网表、BOM、截图 | `eda.sch_ManufactureData.getNetlistFile` / `getBomFile`（csv、xlsx）/ `getPngFile`；`eda.sch_Netlist.getNetlist('JLCEDA' \| 'Protel2')` 取内存网表 | 文件存在且能解析（实测：网表 28.9 KB、BOM 15 行、PNG 1600 px，均已核对） | — |
| `.eprj3` 文件格式 | `lceda-pro doc format` 查格式；`lceda-pro format validate --file …` 做结构校验（读内层 `value.ok` 与 `summary`，外层 `ok` 和退出码在文件有问题时仍可能为 0/true）；`.esch2` 为逐行 JSON 记录 | 只读解析，用来交叉核对；校验能定位坏行（`DATA_NOT_JSON`、`RAW_NEWLINE_OR_GLUED`、`REF_DANGLING` 等） | — |
| 供 Agent 调用 | 本项目自带 SKILL.md 和 MCP 服务，可以和官方 CLI 的 MCP server 模式（`lceda-pro --mcp stdio` / `lceda-pro --mcp http --host 127.0.0.1 --port <端口> --token <令牌>`；实测提供 `LCEDA-Pro.help` / `discover` / `call` 三个工具，无令牌返回 401）并用 | 在 Claude Code / Codex 里一句话能跑通 | — |

**安全约束**：`.eprj3` 文件夹工程与编辑器双向同步（磁盘改动会被编辑器重载），因此**一律只对工程副本开会话**，修复只写到 `<工程名>.preflight-fixed.eprj3` 副本，原工程 SHA256 前后一致，作为自动断言。工具只关闭自己开启的会话，不触碰用户已有会话。

### ③ 核心目标（收敛、可量化、可自动断言；括号内为权重）

| 编号 | 目标 | 量化验收标准 | 证据 |
|---|---|---|---|
| **G1 工程接入（20%）** | 读取真实 `.eprj3` 并生成电路 IR | 5 个参考工程（555 呼吸灯 / TP4056 充电 / CH340 USB 串口 / ESP32-C3 最小系统 / STM32 最小系统）100% 抽取成功；IR 的器件数、网络数与 CLI 导出网表 **100% 一致** | `make test-extract` 日志 |
| **G2 确定性审查（25%）** | 12 条规则检出注入故障 | 故障注入集（≥60 个故障，覆盖 12 类规则）**检出率 ≥ 90%**；5 个干净参考工程的 ERROR 级误报 **= 0** | `make bench-rules` 输出的统计 JSON |
| **G3 LLM 语义审查与多厂商兼容（20%）** | 大模型完成语义题，并兼容多家厂商 | 同一版本、同一语义测试集（≥20 题），**≥4 家厂商**同时满足：输出 100% 符合 Schema（允许重试 2 次）、**编造位号率 = 0**、语义检出率 ≥ 70% | `BENCHMARK.md`（模型名/版本、样例、预期、命令、日志） |
| **G4 自动修复闭环（20%）** | 在副本上修复并完成验证 | ≥4 类可修复故障（其中改值类 ≥3）修复成功率 **≥ 90%**；修复后 ERC/DRC **新增错误 = 0**；原工程哈希不变率 **100%** | `make bench-fix` 日志 |
| **G5 异常与边界（10%）** | 所有异常情况可控退出 | TC-05～TC-09 共 5 类异常，100% 按约定退出码退出，未处理的崩溃 = 0 | `make test-edge` |
| **G6 可交付与可复现（5%）** | 第三方能复现 | 中文 README 5 分钟复现流程；`make test` 一条命令跑完 ≥10 个用例；单个 ≤300 元件工程的规则层审查（校验 + 打开 + 读取 + 网表 + DRC + 解析 + 关闭，不含大模型）**≤ 10.4 秒**（Phase 0 实测基线 5.2 秒 × 2 倍余量） | README + CI 记录 |

### ④ 验收样例表（全部可以自动断言）

| 用例 | 类型 | 输入 | 操作 | 预期结果 | 自动断言 |
|---|---|---|---|---|---|
| TC-01 | 正常 | 555 呼吸灯 + Type-C 充电（热身工程，干净版） | `preflight check demo555.eprj3` | 无 ERROR，生成报告 | 退出码 0；`errors==0`；报告文件存在；原工程哈希不变 |
| TC-02 | 正常·故障检出与修复 | 同一工程，删掉 CC1/CC2 的 5.1k 下拉 | `preflight check --fix` | 检出 R01（含位号和网络），副本中补上 2 个 5.1kΩ 下拉，复查通过 | 结果包含 `R01`；修复后 `R01` 计数为 0；ERC 新增为 0 |
| TC-03 | 需求变更 | TP4056 工程，PROG=1.2kΩ，需求写「充电电流 ≤ 500mA」 | `preflight check --req "充电电流≤500mA" --fix` | LLM 层算出当前约 1000mA，判为超标，把 PROG 改成 2.4kΩ（约 500mA） | 结果包含 `SEM-CHG-CURRENT`；修复后阻值在 2.4kΩ ±5% 以内；复查通过 |
| TC-04 | 语义故障 | 锂电池直接给压差约 1V 的 3.3V LDO 供电 | `preflight check` | 报「电池 3.0～4.2V 区间内 LDO 压差不够」，严重级别为 ERROR | 结果包含 `SEM-LDO-DROPOUT`；引用的位号存在于 IR 中 |
| TC-05 | 异常 | 被截断或损坏的 `.eprj3` | `preflight check bad.eprj3` | 打开前先做格式校验，给出明确提示，不留下部分写入 | 退出码 3；没有新文件生成；无未处理异常 |
| TC-06 | 异常 | 客户端未安装，或版本 < 4.1.118 | `preflight check` | 提示升级或安装路径 | 退出码 2 |
| TC-07 | 异常 | 模型返回非法 JSON 或超时（用故障注入的假模型模拟） | `preflight check --model mock-bad` | 重试 2 次后降级为只跑规则层，报告里标明「LLM 降级」 | 退出码 10（正常完成但 LLM 降级告警）；规则层结果完整 |
| TC-08 | 边界 | 断网（离线模式） | `preflight check --offline --model local-qwen` | 规则层完整运行，语义层改用本地模型 | 退出码 0；结果中模型字段为 local |
| TC-09 | 边界 | 300 元件规模大工程（规则层压测） | `preflight check big300.eprj3` | 在阈值时间内完成 | 耗时 ≤ 10.4 秒（与 G6 口径一致） |
| TC-10 | 基准 | 故障注入集（≥60 个故障，12 类） | `make bench-rules` | 检出率 ≥ 90%，干净工程误报为 0 | 统计 JSON 中的阈值断言 |

**退出码约定**：0 正常；2 环境不满足；3 工程无法解析；4 修复验证失败（已回滚）；10 正常但有警告（LLM 降级）。
