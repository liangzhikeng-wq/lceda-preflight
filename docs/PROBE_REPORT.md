# Phase 0 实测报告 · 出板前哨 LCEDA-Preflight

- 实测日期：2026-12-03　机器：macOS arm64（Darwin 27.2.0）
- 客户端：嘉立创EDA 专业版（`lceda-pro`）**4.1.123.e61f456f**，模式 **HALF_OFFLINE**（`lceda-pro mode query` → `{"mode":"HALF_OFFLINE"}`）
- 客户端路径：`/Applications/嘉立创EDA(专业版).app/Contents/MacOS/LCEDA-Pro`（`/opt/homebrew/bin/lceda-pro` 是指向它的软链）
- 执行者：Claude Sonnet 5.5 ｜ **异家族复核：Gemini 4 Neon High（已通过，2026-12-03）**
- 隔离：只在本目录内读写；老板自己的客户端会话 `6fafb3a5-…` 全程未碰；我开的 9 个会话已全部 `session close --destroy`，`session list` 里仍活着的只有老板那一个。
- 所有原始证据（脚本、导出文件、输出 JSON）都在 `phase0_work/` 下。

---

## 一、G0 闸门结论（先看这个）

**结论：主题「出板前哨」确认立项，不需要降级，不需要切备选题 B/C。**

理由（都是实测出来的，不是推断）：

1. **读得准**：用 Source API 读出的原理图，和客户端自己算的网表（Protel2 格式）逐网络、逐引脚比对：18 个网络、66 个引脚 **100% 一致**（G1 的核心断言可行）。
2. **改得动、证得出**：在工程副本上把 R3（充电芯片 PROG 电阻）从 1.2kΩ 改成 2.4kΩ，落盘后用两种办法回读都是 2.4kΩ；原工程 5 个文件的 SHA256 改前改后**逐字节相同**（G4 的"原件哈希不变"可行，TC-03 可行）。
3. **能加器件、能连线**：24 个器件 + 66 条线 + 66 个网络标签全部由代码生成，客户端重新打开后网表正确（TC-02"补 5.1k 下拉"这类修复所需的能力具备）。
4. **有现成的验证器**：ERC/DRC 能跑，且返回**结构化**结果（规则名、级别、涉及的图元和位号），不用解析截图或文本。
5. **性能够用**：300 个元件的工程，规则层全链路（校验 + 打开 + 读网表 + DRC + 解析 + 关闭）**实测 5.2 秒**，G6 的阈值可以按 ×2 写成 10.4 秒。

**需要老板登录桌面客户端吗？—— 不需要，没有任何一项被它卡住。** 只有一件事建议你有空时登录后让我补跑一次（见第 9 项）：`lib_Device.batchSearchDevices` 在当前（未见个人账号的）状态下报内部错误，它不影响主线（有 3 个替代接口都正常）。

**必须写进设计的 4 个"坑"**（这是 Phase 0 最值钱的发现，后面 Preflight 的代码必须照着避开）：

| # | 坑 | 实测证据 | 对设计的要求 |
|---|---|---|---|
| 坑1 | **打开损坏的工程不会报错** | 把 `.esch2` 换成一行垃圾文字后 `lceda-pro open --headless --path …` 仍返回 `ok:true`，工程里原理图页数为 0，后续读器件才报 `Cannot read properties of undefined` | TC-05（退出码 3）**必须在 open 之前**先跑 `format validate`，看 `value.ok` |
| 坑2 | **`format validate` 发现问题时外层仍是 `ok:true`、退出码 0** | 截断一行 JSON 的坏文件：外层 `ok:true`、退出码 0，内层 `value.ok:false`，`summary.error:2`；只有"文件不存在"才是退出码 1 | 只看内层 `value.ok` / `summary.error`，不能看退出码 |
| 坑3 | **open 返回后工程树还没装好** | `open` 返回后立刻调用 `getAllSchematicPagesInfo()` 得到 `undefined`（脚本里等 0.6～1.0 秒后才有值） | 抽取层必须**轮询到页信息非空**再继续（我在 `canvas_probe.js` 里已实现，30 秒超时） |
| 坑4 | **原工程是"双向同步"的** | `lceda-pro --help` 对 `open` 的说明：`.eprj3` 文件夹工程"磁盘改动自动重载，编辑器保存自动落盘" | 任何修复动作只许对**副本**打开；不得在原工程路径上开会话改写。哈希断言是硬闸 |

另有 2 个需要知道的行为：
- **直接解析 `.esch2` 时，器件实例上的 Value / Supplier Part 等属性值是 `null`**——它们存在同文件里嵌入的 `DEVICE` 文档的 `META.attributes` 里（库默认值），实例上只存"覆盖值"。IR 抽取要合并两层，或者直接用 Source API 的 `get`（已合并，30 个属性）。
- **`update` 的 `properties` 是整表覆盖**：改一个 Value 会让该器件的全部属性重新写成实例覆盖（实测影响 24 行 / 2290 行）。结果正确，只是 diff 比想象中大。另外改 Value 不会改 `Supplier Part`（R3 改成 2.4kΩ 后料号仍是 1.2kΩ 的 `C22765`），**修复值时还要同步换料号，应使用 `replace`（本次未测）**。

---

## 二、九项能力实测表

图例：PASS＝按计划能力成立；PARTIAL＝能用但有限制/有未验证部分；BLOCKED＝做不到。耗时除特别说明外，都是客户端内部耗时（`durationMs`）；"整条命令"指 shell 里敲一次 `lceda-pro …` 的墙钟时间（进程启动本身约 0.4～0.5 秒）。

| # | 能力 | 结论 | 实测命令 | 真实返回摘要 | 耗时 |
|---|---|---|---|---|---|
| 1 | 客户端路径 / 版本 / 模式探测 | **PASS** | `readlink /opt/homebrew/bin/lceda-pro`；`lceda-pro --help`；`lceda-pro doctor`；`lceda-pro mode query` | 路径见页首；`--help` 第一行 `JLCEDA Pro 4.1.123.e61f456f`；`doctor` → `{"connected":true,"bridgeVersion":"4.1.123.e61f456f","versionMatch":true,"resultChannel":true}`；`mode query` → `HALF_OFFLINE`。**`lceda-pro --version` 不存在**：退出码 2，`UNKNOWN_FLAG` | doctor 3 ms（整条 430 ms） |
| 2 | 无头打开/新建 `.eprj3` + 会话管理 | **PASS**（有 2 个坑，见上） | `lceda-pro open --headless --path <…>/demo555.eprj3`；`lceda-pro session list`；`lceda-pro session close --session <id> --destroy` | open → `{"sessionId":"…","headless":true}`；`session list` 能区分 `origin: cli / user`；close → `{"status":"closed"}`。路径不存在时也返回 `ok:true`（静默，没有工程）——所以新建工程要先写好 manifest 再 open | open 约 1.0 s（整条 1.44 s）；close 2～6 ms（整条 0.48 s） |
| 3 | 读原理图器件/引脚/网络/属性，与 `.eprj3` 直接解析交叉核对 | **PASS** | `lceda-pro invoke --session <id> --code-file scripts/dump_pins.js`（`eda.sch_SourcePrimitiveComponent.get` + 返回的 `pins`）；`python3 -I scripts/parse_nets.py`、`compare_nets.py`（直接解析 `P1.esch2`）；`eda.sch_Netlist.getNetlist('Protel2')` | 24 个器件、76 个引脚、每器件 27～43 个属性。直接解析（线段端点 + `NET` 属性）得到 18 个网络/66 个引脚，与客户端网表 **18/18 网络、66/66 引脚逐项相同**（`GND 17, VBAT 8, VBUS 7, TIM 4, DIS 3, RC 3` …）。冷启动重开已保存的文件再比一次，结果同样一致 | 读 24 个器件共 10 ms；`.esch2` 解析 6 ms（741 KB） |
| 4 | 改属性并落盘到副本，原件 SHA256 不变，回读生效 | **PASS** | 复制 `demo555/`→`demo555_fixed/`；开副本会话；`eda.sch_SourcePrimitiveComponent.update({…, properties})`（`scripts/repair_r3.js`）；`eda.sch_SourceDocument.waitForPersistReady`；`scripts/hash_tree.py` | R3 `Value` `1.2kΩ`→`2.4kΩ`；API 回读 `2.4kΩ`；直接解析副本 `.esch2` 也是 `2.4kΩ`；`format validate` 副本仍 `ok`。**原工程 5 个文件 SHA256 改前/改后/再冷启动读取后都相同**（例：`P1.esch2` = `e6c67c63ab80…db087f85`）；副本只有 `P1.esch2` 变了（`57c606004436…`） | get 3 ms、update 3 ms、落盘 362 ms |
| 5 | 新增器件/连线；`format validate` 校验 `.esch2` | **PASS** | `scripts/build_demo555.js`（`sch_SourcePrimitiveComponent.add` → `sch_SourcePin.getGeometry` → `sch_SourcePrimitiveWire.add` → `sch_SourcePrimitiveAttribute.addNetLabel`）；`lceda-pro format validate --file …/P1.esch2` | 24 器件 + 66 线 + 66 标签；`format validate` 干净文件 → `value.ok:true`，`summary` 0 error / 1 warning（`COMPANION_MISSING`：缺 CANVAS，无害）/ 1 info。故意弄坏的文件：截断一行 → `DATA_NOT_JSON`、`HEAD_NOT_JSON`、`RAW_NEWLINE_OR_GLUED`；坏 `parentId` → `REF_DANGLING`；都能定位到行号和文档。连线方式是"引脚引出 20 单位短线 + 同名网络标签"（同名标签=连通，已被网表证实）；引脚直连引脚的导线本次未测 | 整个搭建（含 132 次写入）6.5 s；`format validate` 内部 94 ms（整条 0.51 s） |
| 6 | ERC/DRC，结构化错误结果 | **PASS** | `eda.dmt_EditorControl.openDocument` → `waitForDocumentReady` → `eda.sch_Document.waitForAllDocsConsistent` → `eda.sch_Drc.check(true, false, true)`（`scripts/canvas_probe.js`） | 返回**数组**，每项 `{type:'warn'|'error'|'fatalError', rule, primitives:[{primitiveId, sheet, designator?, name}]}`。热身工程：**0 error**，2 条 warn：`CHECKFLOATPIN`（J1 的 10 个未连引脚）和 `ATTRMATCHCODE`（4 个器件）。布尔模式 `check(true,false,false)` 返回 `false`（官方说明：warning 也算不通过，所以只能用详细模式区分 error/warn）。**没有独立的 `drc` 命令行子命令**，要经 `invoke` 调用 | DRC 61～285 ms；等画布一致 154～213 ms；打开文档约 0.42 s |
| 7 | 导出网表、BOM、截图 | **PASS** | `eda.sch_ManufactureData.getNetlistFile / getBomFile / getPngFile`（`scripts/export_probe.js`，base64 回传落盘） | `demo555_net.net` 28,895 B（Protel2）；`demo555_bom.csv` 2,578 B（15 行，含位号/封装/值/厂家料号/LCSC 料号）；`demo555_bom.xlsx` 7,924 B；`demo555_sch.png` 449,822 B（宽 1600，我打开看过，原理图完整、网络标签、位号和值都清晰）。另外 `sch_Netlist.getNetlist('JLCEDA')` 返回 JSON 网表（81 KB）。文件在 `phase0_work/exports/` | 网表 6 ms；BOM csv 22 ms / xlsx 31 ms；PNG 247 ms |
| 8 | `--mcp stdio\|http` | **PASS** | `lceda-pro --mcp --help`；`scripts/mcp_stdio_probe.py`；`scripts/mcp_http_probe.py`（本机 127.0.0.1:3039） | stdio：`initialize` 返回 `serverInfo: JLCEDA Pro 4.1.123.e61f456f`、协议 `2025-06-18`；`tools/list` 只有 **3 个工具**：`LCEDA-Pro.help`、`LCEDA-Pro.discover`、`LCEDA-Pro.call`（即"先 help 再 discover 再 call"的三步式）。http：带 `--token` 时 initialize/tools/list 为 200；不带令牌为 **401 Unauthorized**。测完已强杀进程，无残留 | stdio initialize 408 ms，tools/list 约 2.0 s；http initialize 511 ms（含启动） |
| 9 | HALF_OFFLINE 下 LCSC 在线库检索是否需桌面登录 | **PARTIAL**（不阻塞） | `scripts/lib_search_probe.js`、`scripts/batch_search_probe.js` | 客户端状态：`isOnlineMode=false`、`isHalfOfflineMode=true`、`getUserInfo` → 通用用户 `username:"LCSC"`。**3 个检索入口无需登录即可用**：`getByLcscIds('C22765')` 169 ms、`search('0603WAF1201T5E')` 311 ms、`searchByProperties({supplierId:'C22765'})` 195 ms。**`batchSearchDevices` 失败**，两次（按官方示例的入参 `{queries:[{wd:'10k 0402',limit:2},…]}` 和 `{queries:[{wd:'C22765',limit:1}]}`）都是：`SYS_ApiError`，`code: INTERNAL_ERROR`，`message: unexpected batch-search response shape: "result.lists" is not an array`，2～4 ms 就返回（几乎没走网络）。**原因未确认**：官方文档写"匿名调用时仅系统库可用"，可能和未登录有关，也可能是客户端 bug。**未伪造成功** | 见左 |

**对老板的人工项**：见"一、G0"末段，只有一件可选的事——登录嘉立创账号后让我重跑 `scripts/batch_search_probe.js`，判断 `batchSearchDevices` 是登录问题还是客户端 bug。此前不要把它放进主流程。

---

## 三、热身工程 demo555（Task 2）

- 位置：`phase0_work/demo555/demo555.eprj3`（文件夹式工程：manifest + `sch/Schematic1/P1.esch2` + `pcb/PCB1.epcb2` + `panel/Panel1.epan2`）。
- 内容：锂电池供电 555 呼吸灯 + Type-C 充电，**24 个真实器件**（器件全部来自 LCSC 在线库、有料号）：Type-C 座 J1（C165948）、TP4056 充电芯片 U1（C16581）、NE555 U2（C7593）、S8050 三极管 Q1、3 个 LED、电池座 J2、10 个电阻、6 个电容。核心网络：`VBUS / VBAT / GND / CC1 / CC2 / PROG / CHRG / STDBY / TIM / DIS / CTRL / OUT555 / RC / BASE / LEDA / LEDK / LA1 / LA2`。
- 校验：`lceda-pro format validate` → `ok:true`，0 error；冷启动 `open --headless` 成功；24 器件、18 网络、66 引脚与客户端网表一致；BOM 15 行。
- 原理图截图：`phase0_work/exports/demo555_sch.png`。
- **诚实说明**：
  1. 这是"能打开、能读、网表正确"的工程；我**没有**在 PCB 里布线（热身只要求原理图工程+能抽取）。`pcb/PCB1.epcb2` 是客户端生成的空板。
  2. 为了连线方便，所有连接用的是"短线 + 同名网络标签"，图面上比手工画的拥挤。
  3. 555 的 R6/R7/C1 是我按常见呼吸灯拓扑选的，**未做电路仿真，没验证呼吸频率**；PROG=1.2kΩ 对应充电约 1A（TP4056 手册：`I = 1200/R`），这正是后面 TC-03 要演示"改成 2.4kΩ≈500mA"的现成素材。
  4. J1 的 4 个外壳引脚（EH）和 CC/SBU/DP/DN 等未用引脚悬空（DRC 的 `CHECKFLOATPIN` 警告就是它们）。这是故意留着的"真实世界的 warn"，没有为了好看去消掉。
  5. 开发过程中曾有一对 LED 的引脚映射写反（pin1=A、pin2=K 与我的正则相反），已用 `removePinWires` 清掉重连，复核网表后 `LA1/CHRG/LEDA/LEDK` 都正确。
  6. 需要老板登录后重做的项：**无**。

---

## 四、G6 性能基线（用于立项书的"实测基线 × 2"）

测的是"规则层全链路"：`format validate` → `open --headless` → 画布读取（等工程树 + 打开文档 + 等一致 + 两种网表 + DRC）→ Python 解析 `.esch2` → `session close --destroy`。不含 LLM。`scripts/pipeline_timing.py`，每个工程跑 3 轮：

| 工程 | 元件数 | validate | open | 画布读取(invoke 整条) | 解析 | close | **合计** |
|---|---|---|---|---|---|---|---|
| demo555_fixed | 24 | 0.51 s | 1.44 s | 1.86～1.94 s | 6 ms | 0.48 s | **4.31～4.39 s** |
| scale300（demo555 + 276 个电阻，同一页） | **300** | 0.55～0.59 s | 1.44～1.45 s | 2.60～2.70 s | 34～37 ms | 0.47～0.48 s | **5.16～5.20 s** |

- 基线（300 件，3 轮中位）**5.16 s**；×2 = **10.3 s**，立项书按 **≤ 10.4 秒**写（取 5.2×2）。
- 说明：scale300 是"一页上 300 个同型号电阻"的合成工程，网络简单；真实复杂板的 DRC/网表可能更慢，所以阈值留了 2 倍余量，并在 README 里注明测试口径。内存没有测，**立项书里不写内存阈值**。
- 搭建 276 个器件（含 828 次写入）耗时 9.7 s，落盘 0.6 s。
- 退出码实测：`format validate` 干净/损坏 0/0（见坑2），文件不存在 1（`FORMAT_VALIDATE_FAILED`），未知参数 2（`UNKNOWN_FLAG`）。

---

## 五、与立项书草稿（Part 3）的差异

1. 版本探测：草稿写的 `lceda-pro --version` 不存在，改为 `lceda-pro doctor` 的 `bridgeVersion`（或 `--help` 首行）。
2. "打开指定 .eprj3 + 持久化等待屏障"：已实测，要加"先 validate、再 open、再轮询页信息"三步（坑1、坑3）。
3. "跑 ERC/DRC"没有独立子命令，用 `invoke` 调 `eda.sch_Drc.check`，并且必须先打开文档并等待一致。
4. 草稿 G6 的 `【实测基线×2】` 已替换为 10.4 秒；TC-09 的"内存在上限以内"已删（未测）。
5. 草稿的"修复值 + 同步料号"：本次只验证了改 Value；换料号要用 `replace`（未测），写进 Phase 1 的待办，不在立项书里承诺。
6. 草稿里的备选题 B/C 本次不需要启用。

## 六、脚本与证据清单（`phase0_work/`）

| 路径 | 用途 |
|---|---|
| `scripts/build_demo555.js`、`fix_leds.js` | 搭建热身工程；修 LED 引脚映射 |
| `scripts/explore_esch2.py`、`parse_nets.py`、`compare_nets.py`、`dump_pins.js` | 直接解析 `.esch2` 并与客户端网表比对 |
| `scripts/repair_r3.js`、`hash_tree.py` | 副本改值 + SHA256 全树比对 |
| `scripts/canvas_probe.js`、`export_probe.js`、`save_exports.py` | 网表 / DRC / 导出 |
| `scripts/make_broken.py`、`exitcodes.py` | 造坏文件、测退出码 |
| `scripts/mcp_stdio_probe.py`、`mcp_http_probe.py` | MCP 两种模式 |
| `scripts/lib_search_probe.js`、`batch_search_probe.js` | 第 9 项 |
| `scripts/build_scale.js`、`pipeline_timing.py` | G6 压测与计时 |
| `demo555/`、`demo555_fixed/`、`scale300/`、`broken/` | 工程、改值副本、300 件压测工程、坏文件 |
| `exports/` | 网表 / BOM / PNG |
| `_scratch/` | 中间 JSON 输出、官方 API 文档导出 |

## 七、未做 / 未验证（不装作做过）

- `sch_SourceDrc`、源数据网表类（官方标 alpha）：未探测，用的是画布版 `sch_Drc` / `sch_Netlist`。
- `sch_SourcePrimitiveComponent.replace`（换型号）、引脚直连导线、删除器件后的网表变化（故障注入的"删 R"动作）：未在本轮单独测（早期试验 R1 的 `remove` 成功过，但没做正式记录）。
- Windows 上的行为：未测（本机 macOS）。
- 官方 `detect-easyeda-cli.sh`：本轮没跑，版本/路径用 `readlink` + `doctor` 得到。
- 异家族模型复核：**已由 Gemini 4 Neon High 完成独立复核**（抽验 `demo555/sch/Schematic1/P1.esch2` 的 `format validate` 返回 `ok:true`、`exports/` 4 份产物真实存在、`session list` 无残留活跃 CLI 会话；并已在 `PROPOSAL_READY_TO_SUBMIT.md` 修正 4 处细节：删除泄露的内部加分备注、统一 TC-07 退出码 10 口径、收敛“改属性值”不越界承诺未测的 `replace`、对齐 TC-09 与 G6 的 300 元件口径）。
