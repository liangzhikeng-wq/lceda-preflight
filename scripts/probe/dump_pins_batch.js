// 按 LCSC 料号批量查真实引脚名，输出 PINMAP 草案（B 包脚手架；W1 开工第一步的阻塞项）。
// 为什么要它：build_ch340/esp32c3/stm32.js 里的引脚名和不少料号只是猜测（TODO_VERIFY），必须先实测。
// 做法：器件库没有"只读看引脚"的已验证接口，所以沿用 demo555 验证过的套路——
//       临时放一颗器件 → sch_SourcePin.getGeometry 读引脚 → sch_SourcePrimitiveComponent.get 读属性 → 再删掉。
// !!! 它会往当前工程写东西（虽然最后删掉），所以只许在「一次性草稿工程副本」上跑，绝不许对 fixtures/ 下的工程跑。
//     两道闸：① 参数必须带 scratch:true；② 工程名必须含 scratch 字样、且不含 demo555/tp4056/ch340/esp32c3/stm32。
// 用法：
//   lceda-pro invoke --session <草稿会话id> --code-file scripts/probe/dump_pins_batch.js --timeout 300000 \
//     --args '{"scratch":true}'                       # 查下面 DEFAULT_LCSC 全部
//     --args '{"scratch":true,"lcsc":["C84681"]}'     # 只查指定料号
//     --args '{"dryRun":true}'                        # 只回显要查哪些料号，不碰 eda
// 返回：{ parts: {料号: {found, name, pins[], props{}}}, notFound[], pinmapMarkdown }
//   pinmapMarkdown 就是 fixtures/<name>/PINMAP.md 的草案；人工核对后再把 build_*.js 里的 TODO_VERIFY 改成 VERIFIED_DUMP。
// 诚实声明：本脚本本身还没在真机上跑过（只过了离线 mock 测试）；用到的 5 个接口都是 build_demo555.js / dump_pins.js 真机跑通过的。

// ==== CONFIG_BEGIN（严格 JSON：测试会解析；必须覆盖四个 build_*.js 里全部 TODO_VERIFY 料号）====
const CONFIG = {
  "DEFAULT_LCSC": [
    {"lcsc": "C84681", "want": "CH340C", "status": "TODO_VERIFY"},
    {"lcsc": "C14267", "want": "CH340G（备选）", "status": "TODO_VERIFY"},
    {"lcsc": "C51118", "want": "AP2112K-3.3", "status": "TODO_VERIFY"},
    {"lcsc": "C2838502", "want": "ESP32-C3-MINI-1", "status": "TODO_VERIFY"},
    {"lcsc": "C8734", "want": "STM32F103C8T6", "status": "TODO_VERIFY"},
    {"lcsc": "C6186", "want": "AMS1117-3.3", "status": "TODO_VERIFY"},
    {"lcsc": "C124378", "want": "4P 排针 2.54mm", "status": "TODO_VERIFY"},
    {"lcsc": "C492404", "want": "5P 排针 2.54mm", "status": "TODO_VERIFY"},
    {"lcsc": "C15849", "want": "1uF 电容", "status": "TODO_VERIFY"},
    {"lcsc": "C318884", "want": "轻触按键", "status": "TODO_VERIFY"},
    {"lcsc": "C23162", "want": "4.7kΩ 电阻", "status": "TODO_VERIFY"},
    {"lcsc": "C12674", "want": "8MHz 晶振", "status": "TODO_VERIFY"},
    {"lcsc": "C1648", "want": "20pF 电容", "status": "TODO_VERIFY"},
    {"lcsc": "C16581", "want": "TP4056（demo555 已验证，作对照）", "status": "VERIFIED_DEMO555"}
  ]
};
// ==== CONFIG_END ====

const args = (typeof __CLI__ !== 'undefined' && __CLI__.args) || {};
const t0 = Date.now();
const fail = (code, msg, detail) => {
  const e = new Error(code + ': ' + msg + (detail === undefined ? '' : ' ' + JSON.stringify(detail)));
  e.code = code;
  throw e;
};
const wantOf = {};
for (const d of CONFIG.DEFAULT_LCSC) wantOf[d.lcsc] = d.want;
const list = Array.isArray(args.lcsc) && args.lcsc.length ? args.lcsc.map(String) : CONFIG.DEFAULT_LCSC.map(d => d.lcsc);
const bad = list.filter(c => !/^C\d+$/.test(c));
if (bad.length) fail('ARGS_INVALID', 'LCSC 料号必须是大写 C 加数字', bad);
if (new Set(list).size !== list.length) fail('ARGS_INVALID', '料号列表有重复', list);
if (args.dryRun) return { dryRun: true, lcsc: list };
if (args.scratch !== true) {
  fail('SCRATCH_REQUIRED', '本脚本会临时放置/删除器件，只许在一次性草稿工程副本上跑；确认后加 --args \'{"scratch":true}\'');
}

const info = await eda.dmt_Project.getCurrentProjectInfo();
if (!info || !info.uuid) fail('NO_PROJECT', '当前会话没有打开工程');
const projectId = info.uuid;
// 只凭 scratch:true 不算数：工程名本身必须带 scratch 字样，且不能是任何参考工程（读不到工程名也一律拒绝）
const projName = [info.friendlyName, info.name].filter(Boolean).join(' ');
if (/demo555|tp4056|ch340|esp32c3|stm32/i.test(projName)) fail('WRONG_PROJECT', '当前工程是参考工程，禁止在上面放/删器件', projName);
if (!/scratch/i.test(projName)) fail('WRONG_PROJECT', '当前工程名里没有 scratch 字样；请先把空白工程另存为 scratch_xxx 再跑', projName);
const sch = (await eda.dmt_Schematic.getAllSchematicsInfo())[0];
if (!sch || !sch.page || !sch.page.length) fail('NO_PROJECT', '工程里没有原理图页');
const id = { projectId, schematicName: sch.name, pageName: sch.page[0].name };

const KEEP_PROPS = /^(Value|Supplier Part|Manufacturer|Manufacturer Part|Footprint|Name|Description)$|volt|supply|current|load cap|frequency/i;
const parts = {};
const notFound = [];
const leftovers = [];
for (let i = 0; i < list.length; i++) {
  const lcsc = list[i];
  const rec = { want: wantOf[lcsc] || '(命令行指定)', found: false };
  parts[lcsc] = rec;
  let d;
  try { d = await eda.lib_Device.getByLcscIds(lcsc); } catch (e) { rec.error = 'getByLcscIds: ' + String(e.message).slice(0, 200); }
  if (!d || !d.libraryUuid || !d.name) { notFound.push(lcsc); continue; }
  rec.found = true;
  rec.name = d.name;
  rec.libraryUuid = d.libraryUuid;
  rec.deviceBrief = JSON.stringify(d).slice(0, 400);
  const designator = 'ZP' + (i + 1);
  // 每颗器件隔 1000 单位放一格，避免和别的器件重叠
  const add = await eda.sch_SourcePrimitiveComponent.add({ ...id, libraryUuid: d.libraryUuid, name: d.name, x: 1000 * (i % 5), y: -1000 * (1 + Math.floor(i / 5)), designator });
  if (!add || !add.ok) { rec.error = 'add: ' + JSON.stringify(add && add.error); continue; }
  const primitiveId = add.value.primitiveId;
  try {
    const geo = await eda.sch_SourcePin.getGeometry({ ...id, primitiveId });
    if (geo && geo.ok) {
      rec.pins = geo.value.map(p => ({ pinNumber: String(p.pinNumber), pinName: String(p.pinName), side: p.side, direction: p.direction }));
    } else {
      rec.error = 'getGeometry: ' + JSON.stringify(geo && geo.error);
    }
    const g = await eda.sch_SourcePrimitiveComponent.get({ ...id, primitiveId });
    if (g && g.ok && g.value && g.value.properties) {
      rec.props = {};
      for (const k of Object.keys(g.value.properties).sort()) {
        if (KEEP_PROPS.test(k)) rec.props[k] = g.value.properties[k];
      }
    }
  } finally {
    if (args.keep !== true) {
      let rm;
      try { rm = await eda.sch_SourcePrimitiveComponent.remove({ ...id, primitiveId }); } catch (e) { rm = null; }
      if (!rm || !rm.ok) leftovers.push(designator);
    }
  }
}
const persisted = await eda.sch_SourceDocument.waitForPersistReady({ projectId, timeoutMs: 60000 });

// PINMAP 草案（Markdown）。"想要的器件"是我们的意图，"库里返回的名称"才是事实，两者不符就是料号错了。
const esc = s => String(s === undefined || s === null ? '' : s).replace(/\|/g, '\\|').replace(/\r?\n/g, ' ');
const md = ['# PINMAP 草案（dump_pins_batch.js 真机实测输出，需人工核对后再用）', '',
  '- 生成时间：' + new Date().toISOString(),
  '- 核对要点：① 库里返回的名称是不是想要的器件；② 引脚名逐个抄进 build_*.js；③ 有没有 `Voltage - Supply` 之类的供电属性（决定 R10 条件题）。', ''];
for (const lcsc of list) {
  const r = parts[lcsc];
  md.push('## ' + lcsc + ' — 想要：' + esc(r.want), '');
  if (!r.found) { md.push('**器件库查不到这个料号**（料号错或库不可用）' + (r.error ? '：' + esc(r.error) : ''), ''); continue; }
  md.push('- 库里返回的名称：`' + esc(r.name) + '`');
  if (r.error) md.push('- **读取出错**：' + esc(r.error));
  const props = r.props || {};
  for (const k of Object.keys(props)) md.push('- ' + esc(k) + '：`' + esc(props[k]) + '`');
  if (!Object.keys(props).some(k => /volt.*supply|supply.*volt/i.test(k))) md.push('- 供电电压属性：**没有**（R10 的 IC 供电检查对它不生效）');
  md.push('', '| 引脚号 | 引脚名 | 所在边 | 电气方向 |', '|---|---|---|---|');
  for (const p of r.pins || []) md.push('| ' + esc(p.pinNumber) + ' | ' + esc(p.pinName) + ' | ' + esc(p.side) + ' | ' + esc(p.direction) + ' |');
  md.push('');
}
return {
  ms: Date.now() - t0, id, persisted,
  persistOk: !!(persisted && persisted.ok === true), // false = 没确认写到磁盘；引脚数据照常可用，但这个草稿工程别再复用
  queried: list.length, notFound,
  leftovers, // 非空 = 有临时器件没删掉（位号 ZPn），这个草稿工程别再当干净工程用
  parts, pinmapMarkdown: md.join('\n'),
};
