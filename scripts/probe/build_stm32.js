// STM32F103 最小系统（蓝图 §2.5） —— 参考工程真机建图脚本（B 包脚手架）
// 用法：1) 新建一个空白工程副本并 open；2) lceda-pro invoke --session <id> --code-file scripts/probe/build_stm32.js --timeout 300000
//       先加 --args '{"dryRun":true}' 可以只看计划、不写任何东西。
// 画法硬规（照抄 demo555 已验证的做法）：每个引脚引出 20 单位短线 + 线端同名网络标签；电源网只许 VBUS/VBAT/3V3/5V/GND。
// 核实状态：VERIFIED_DEMO555 = 料号和引脚名能在 fixtures/demo555 真工程里读到（测试会逐条对）；
//           VERIFIED_DUMP    = 已用 dump_pins_batch.js 真机实测并写进 fixtures/<name>/PINMAP.md；
//           TODO_VERIFY      = 只是猜测/候选，没上过真机。
// !!! TODO_VERIFY：本文件还有 7 个器件没核实，脚本默认拒绝建图（TODO_VERIFY_BLOCK）。清单：
//   - TODO_VERIFY U2 C6186 AMS1117-3.3 LDO：蓝图给的候选料号；引脚名按数据手册猜的，库里符号实际叫什么要 dump。SOT-223 的散热片脚（4 脚）通常也是 VOUT，符号里有没有、叫什么要 dump
//   - TODO_VERIFY U1 C8734 STM32F103C8T6（LQFP-48）：蓝图给的候选料号；引脚名按数据手册猜的，库里符号实际叫什么要 dump。电源脚很可能叫 VDD_1/VSS_1（蓝图 §2.5 风险项）；芯片的 VBAT 脚按常规接到 3V3 网络；BOOT1(PB2) 蓝图没列，留空
//   - TODO_VERIFY C7 C15849 1uF：料号凭记忆给的候选，蓝图里没有；dump 后以真机返回的名称/值为准
//   - TODO_VERIFY Y1 C12674 8MHz 晶振：料号凭记忆给的候选，蓝图里没有；dump 后以真机返回的名称/值为准；若实际是 4 脚晶振，引脚映射要重写
//   - TODO_VERIFY C9 C1648 20pF：料号凭记忆给的候选，蓝图里没有；dump 后以真机返回的名称/值为准
//   - TODO_VERIFY C10 C1648 20pF：料号凭记忆给的候选，蓝图里没有；dump 后以真机返回的名称/值为准
//   - TODO_VERIFY H1 C492404 5P 排针 2.54mm（SWD）：料号凭记忆给的候选，蓝图里没有；dump 后以真机返回的名称/值为准
// 核实办法：跑 dump_pins_batch.js → 对照真实引脚名改下面 CONFIG → 把状态改成 VERIFIED_DUMP 并补 PINMAP.md。

// ==== CONFIG_BEGIN（严格 JSON：不许写注释/尾逗号，测试会直接解析这一段）====
const CONFIG = {
  "fixture": "stm32",
  "stub": 20,
  "powerNets": [
    "VBUS",
    "VBAT",
    "3V3",
    "5V",
    "GND"
  ],
  "nets": [
    "VBUS",
    "3V3",
    "GND",
    "CC1",
    "CC2",
    "NRST",
    "BOOT0",
    "OSC_IN",
    "OSC_OUT",
    "SWDIO",
    "SWCLK",
    "PC13",
    "LA1"
  ],
  "parts": [
    {"ref": "J1", "lcsc": "C165948", "lcscStatus": "VERIFIED_DEMO555", "pinStatus": "VERIFIED_DEMO555", "desc": "Type-C 16P 座", "x": 150, "y": 1100, "pins": [["name", "VBUS", "VBUS"], ["name", "GND", "GND"], ["name", "CC1", "CC1"], ["name", "CC2", "CC2"]]},
    {"ref": "R1", "lcsc": "C23186", "lcscStatus": "VERIFIED_DEMO555", "pinStatus": "VERIFIED_DEMO555", "desc": "5.1kΩ", "x": 400, "y": 1160, "pins": [["num", "1", "CC1"], ["num", "2", "GND"]]},
    {"ref": "R2", "lcsc": "C23186", "lcscStatus": "VERIFIED_DEMO555", "pinStatus": "VERIFIED_DEMO555", "desc": "5.1kΩ", "x": 540, "y": 1160, "pins": [["num", "1", "CC2"], ["num", "2", "GND"]]},
    {"ref": "U2", "lcsc": "C6186", "lcscStatus": "TODO_VERIFY", "pinStatus": "TODO_VERIFY", "desc": "AMS1117-3.3 LDO", "x": 150, "y": 800, "pins": [["name~", "^(VIN|IN|INPUT)$", "VBUS", ["VIN"]], ["name~", "^(VOUT|OUT|OUTPUT)$", "3V3", ["VOUT"]], ["name~", "^(GND|ADJ|GND/ADJ|ADJ/GND)$", "GND", ["GND"]]], "note": "蓝图给的候选料号；引脚名按数据手册猜的，库里符号实际叫什么要 dump。SOT-223 的散热片脚（4 脚）通常也是 VOUT，符号里有没有、叫什么要 dump"},
    {"ref": "C1", "lcsc": "C19702", "lcscStatus": "VERIFIED_DEMO555", "pinStatus": "VERIFIED_DEMO555", "desc": "10uF", "x": 400, "y": 800, "pins": [["num", "1", "VBUS"], ["num", "2", "GND"]]},
    {"ref": "C2", "lcsc": "C19702", "lcscStatus": "VERIFIED_DEMO555", "pinStatus": "VERIFIED_DEMO555", "desc": "10uF", "x": 540, "y": 800, "pins": [["num", "1", "3V3"], ["num", "2", "GND"]]},
    {"ref": "U1", "lcsc": "C8734", "lcscStatus": "TODO_VERIFY", "pinStatus": "TODO_VERIFY", "desc": "STM32F103C8T6（LQFP-48）", "x": 1000, "y": 700, "pins": [["name~", "^VDD(_\\d+)?$", "3V3", ["VDD_1", "VDD_2", "VDD_3"]], ["name~", "^VSS(_\\d+)?$", "GND", ["VSS_1", "VSS_2", "VSS_3"]], ["name~", "^VDDA$", "3V3", ["VDDA"]], ["name~", "^VSSA$", "GND", ["VSSA"]], ["name~", "^VBAT$", "3V3", ["VBAT"]], ["name~", "^NRST$", "NRST", ["NRST"]], ["name~", "^BOOT0$", "BOOT0", ["BOOT0"]], ["name~", "OSC_?IN", "OSC_IN", ["PD0-OSC_IN"]], ["name~", "OSC_?OUT", "OSC_OUT", ["PD1-OSC_OUT"]], ["name~", "^PA13(\\W|$)", "SWDIO", ["PA13"]], ["name~", "^PA14(\\W|$)", "SWCLK", ["PA14"]], ["name~", "^PC13(\\W|$)", "PC13", ["PC13-TAMPER-RTC"]]], "note": "蓝图给的候选料号；引脚名按数据手册猜的，库里符号实际叫什么要 dump。电源脚很可能叫 VDD_1/VSS_1（蓝图 §2.5 风险项）；芯片的 VBAT 脚按常规接到 3V3 网络；BOOT1(PB2) 蓝图没列，留空"},
    {"ref": "C3", "lcsc": "C14663", "lcscStatus": "VERIFIED_DEMO555", "pinStatus": "VERIFIED_DEMO555", "desc": "100nF", "x": 1500, "y": 1000, "pins": [["num", "1", "3V3"], ["num", "2", "GND"]]},
    {"ref": "C4", "lcsc": "C14663", "lcscStatus": "VERIFIED_DEMO555", "pinStatus": "VERIFIED_DEMO555", "desc": "100nF", "x": 1640, "y": 1000, "pins": [["num", "1", "3V3"], ["num", "2", "GND"]]},
    {"ref": "C5", "lcsc": "C14663", "lcscStatus": "VERIFIED_DEMO555", "pinStatus": "VERIFIED_DEMO555", "desc": "100nF", "x": 1780, "y": 1000, "pins": [["num", "1", "3V3"], ["num", "2", "GND"]]},
    {"ref": "C6", "lcsc": "C14663", "lcscStatus": "VERIFIED_DEMO555", "pinStatus": "VERIFIED_DEMO555", "desc": "100nF", "x": 1500, "y": 880, "pins": [["num", "1", "3V3"], ["num", "2", "GND"]]},
    {"ref": "C7", "lcsc": "C15849", "lcscStatus": "TODO_VERIFY", "pinStatus": "TODO_VERIFY", "desc": "1uF", "x": 1640, "y": 880, "pins": [["num", "1", "3V3"], ["num", "2", "GND"]], "note": "料号凭记忆给的候选，蓝图里没有；dump 后以真机返回的名称/值为准"},
    {"ref": "C8", "lcsc": "C14663", "lcscStatus": "VERIFIED_DEMO555", "pinStatus": "VERIFIED_DEMO555", "desc": "100nF", "x": 1500, "y": 760, "pins": [["num", "1", "NRST"], ["num", "2", "GND"]]},
    {"ref": "R3", "lcsc": "C25804", "lcscStatus": "VERIFIED_DEMO555", "pinStatus": "VERIFIED_DEMO555", "desc": "10kΩ", "x": 1640, "y": 760, "pins": [["num", "1", "BOOT0"], ["num", "2", "GND"]]},
    {"ref": "Y1", "lcsc": "C12674", "lcscStatus": "TODO_VERIFY", "pinStatus": "TODO_VERIFY", "desc": "8MHz 晶振", "x": 1500, "y": 640, "pins": [["num", "1", "OSC_IN"], ["num", "2", "OSC_OUT"]], "note": "料号凭记忆给的候选，蓝图里没有；dump 后以真机返回的名称/值为准；若实际是 4 脚晶振，引脚映射要重写"},
    {"ref": "C9", "lcsc": "C1648", "lcscStatus": "TODO_VERIFY", "pinStatus": "TODO_VERIFY", "desc": "20pF", "x": 1640, "y": 640, "pins": [["num", "1", "OSC_IN"], ["num", "2", "GND"]], "note": "料号凭记忆给的候选，蓝图里没有；dump 后以真机返回的名称/值为准"},
    {"ref": "C10", "lcsc": "C1648", "lcscStatus": "TODO_VERIFY", "pinStatus": "TODO_VERIFY", "desc": "20pF", "x": 1780, "y": 640, "pins": [["num", "1", "OSC_OUT"], ["num", "2", "GND"]], "note": "料号凭记忆给的候选，蓝图里没有；dump 后以真机返回的名称/值为准"},
    {"ref": "R4", "lcsc": "C21190", "lcscStatus": "VERIFIED_DEMO555", "pinStatus": "VERIFIED_DEMO555", "desc": "1kΩ", "x": 1500, "y": 520, "pins": [["num", "1", "3V3"], ["num", "2", "LA1"]]},
    {"ref": "D1", "lcsc": "C2286", "lcscStatus": "VERIFIED_DEMO555", "pinStatus": "VERIFIED_DEMO555", "desc": "LED", "x": 1640, "y": 520, "pins": [["name", "A", "LA1"], ["name", "K", "PC13"]]},
    {"ref": "H1", "lcsc": "C492404", "lcscStatus": "TODO_VERIFY", "pinStatus": "TODO_VERIFY", "desc": "5P 排针 2.54mm（SWD）", "x": 1000, "y": 200, "pins": [["num", "1", "3V3"], ["num", "2", "SWDIO"], ["num", "3", "SWCLK"], ["num", "4", "NRST"], ["num", "5", "GND"]], "note": "料号凭记忆给的候选，蓝图里没有；dump 后以真机返回的名称/值为准"}
  ]
};
// ==== CONFIG_END ====

// ==== ENGINE_BEGIN（四个 build_*.js 的这一段必须逐字节相同，tests/test_fixture_scaffold.py 会比对；改一处要同步四处）====
// 调用参数（--args JSON）：
//   dryRun:true          只校验 CONFIG 并返回计划，不碰 eda（任何时候都安全）
//   allowUnverified:true 明知 CONFIG 里还有 TODO_VERIFY 也要建（只许在草稿副本上试，产物不得当 fixture 入库）
const args = (typeof __CLI__ !== 'undefined' && __CLI__.args) || {};
const t0 = Date.now();
const POWER_ALLOWED = ['VBUS', 'VBAT', '3V3', '5V', 'GND'];
const POWER_LIKE = /(^|[_+])\d+(V\d*|\.\d+V)($|_)|^\+|^V(CC|DD|SS|EE|IN|OUT|BUS|BAT|SYS|PULL|REF)|GND|PWR/i;
const STATUS = ['VERIFIED_DEMO555', 'VERIFIED_DUMP', 'TODO_VERIFY'];
const STUB = 20;
const fail = (code, msg, detail) => {
  const e = new Error(code + ': ' + msg + (detail === undefined ? '' : ' ' + JSON.stringify(detail)));
  e.code = code;
  throw e;
};
const chk = (res, what) => {
  if (!res || !res.ok) fail('SOURCE_API_FAILED', what, res && res.error);
  return res.value;
};

// ---- 1. 静态校验 CONFIG（不碰 eda）----
if (CONFIG.stub !== STUB) fail('CONFIG_INVALID', '短线长度必须是 20 单位（demo555 已验证的唯一画法）');
if (JSON.stringify(CONFIG.powerNets) !== JSON.stringify(POWER_ALLOWED)) fail('CONFIG_INVALID', 'powerNets 必须是 VBUS/VBAT/3V3/5V/GND');
const seenRef = new Set();
const todo = [];
for (const p of CONFIG.parts) {
  if (!/^[A-Z]+\d+$/.test(p.ref) || seenRef.has(p.ref)) fail('CONFIG_INVALID', '位号非法或重复', p.ref);
  seenRef.add(p.ref);
  if (!/^C\d+$/.test(p.lcsc)) fail('CONFIG_INVALID', 'LCSC 料号格式不对', [p.ref, p.lcsc]);
  if (!STATUS.includes(p.lcscStatus) || !STATUS.includes(p.pinStatus)) fail('CONFIG_INVALID', '核实状态非法', p.ref);
  if (!Array.isArray(p.pins) || !p.pins.length) fail('CONFIG_INVALID', '器件没有引脚映射', p.ref);
  for (const m of p.pins) {
    if (!['num', 'name', 'name~'].includes(m[0]) || typeof m[1] !== 'string' || !m[1]) fail('CONFIG_INVALID', '引脚匹配器非法', [p.ref, m]);
    if (!CONFIG.nets.includes(m[2])) fail('CONFIG_INVALID', '网络名不在 CONFIG.nets 里', [p.ref, m[2]]);
  }
  if (p.lcscStatus === 'TODO_VERIFY') todo.push(p.ref + '(' + p.lcsc + '): 料号待核实');
  if (p.pinStatus === 'TODO_VERIFY') todo.push(p.ref + '(' + p.lcsc + '): 引脚名待核实');
}
for (const n of CONFIG.nets) {
  if (POWER_LIKE.test(n) && !POWER_ALLOWED.includes(n)) fail('CONFIG_INVALID', '电源网络只许用 VBUS/VBAT/3V3/5V/GND', n);
}
if (args.dryRun) {
  return { dryRun: true, fixture: CONFIG.fixture, parts: CONFIG.parts.length, nets: CONFIG.nets, todoVerify: todo, blocked: todo.length > 0 };
}
if (todo.length && args.allowUnverified !== true) {
  fail('TODO_VERIFY_BLOCK', '还有未实测确认的料号/引脚名，拒绝建图。先跑 dump_pins_batch.js 核实并改 CONFIG', todo);
}

// ---- 2. 工程护栏：只许建在空白的新工程副本上 ----
const info = await eda.dmt_Project.getCurrentProjectInfo();
if (!info || !info.uuid) fail('NO_PROJECT', '当前会话没有打开工程');
const projectId = info.uuid;
if (/demo555/i.test([info.friendlyName, info.name].filter(Boolean).join(' '))) fail('WRONG_PROJECT', '当前工程是 demo555，禁止在基线工程上建图');
const sch = (await eda.dmt_Schematic.getAllSchematicsInfo())[0];
if (!sch || !sch.page || !sch.page.length) fail('NO_PROJECT', '工程里没有原理图页');
const id = { projectId, schematicName: sch.name, pageName: sch.page[0].name };
// 空白检查：用官方区域查询一次取回全页的器件/导线/网络标签/网络符号；查不了或结果看不懂 = 无法确认空白 = 不建。
// 注意：getElementsInRegion 是照官方文档写的，本仓还没在真机上验证过；它要求工程已在前端打开。
const BIG = 10000000;
let elems;
try {
  elems = await eda.sch_Document.getElementsInRegion({ ...id, region: { minX: -BIG, minY: -BIG, maxX: BIG, maxY: BIG }, types: ['Component', 'Wire', 'NetLabel', 'NetFlag'] });
} catch (e) { elems = { ok: false, error: { code: 'THROWN', message: String(e && e.message) } }; }
if (!elems || elems.ok !== true || !Array.isArray(elems.value)) fail('EMPTY_CHECK_FAILED', '无法确认图页是空白的，拒绝建图', elems && elems.error);
if (elems.value.length) {
  fail('NOT_EMPTY', '图页不是空白的（已有器件/导线/标签），拒绝建图，请换一个空白工程副本', elems.value.slice(0, 10).map(e => e.type + ':' + (e.designator || e.net || e.primitiveId)));
}

// ---- 3. 先把全部料号查到（只读），缺一个就不动手 ----
const devices = {};
const missing = [];
for (const p of CONFIG.parts) {
  if (devices[p.lcsc]) continue;
  const d = await eda.lib_Device.getByLcscIds(p.lcsc);
  if (!d || !d.libraryUuid || !d.name) missing.push(p.lcsc); else devices[p.lcsc] = d;
}
if (missing.length) fail('DEVICE_NOT_FOUND', '器件库里查不到这些料号（一个器件都还没放）', missing);

// ---- 4. 阶段 A：放器件 + 取真实引脚 + 解析映射；有任何对不上就全部撤掉 ----
const dirOf = { left: [-1, 0], right: [1, 0], top: [0, 1], bottom: [0, -1] };
const rotOf = { right: 0, left: 180, top: 90, bottom: 270 };
const hits = (m, pin) => {
  const num = String(pin.pinNumber), name = String(pin.pinName);
  if (m[0] === 'num') return num === m[1];
  if (m[0] === 'name') return name.toUpperCase() === m[1].toUpperCase();
  return new RegExp(m[1], 'i').test(name); // 'name~' 只比引脚名，绝不比引脚号（demo555 的 LED 接反就是名/号混比造成的）
};
const placed = {};
const plan = [];
const problems = [];
const rollbackAll = async () => {
  const failed = [];
  for (const ref of Object.keys(placed)) {
    try {
      const rm = await eda.sch_SourcePrimitiveComponent.remove({ ...id, primitiveId: placed[ref].primitiveId });
      if (!rm || !rm.ok) failed.push(ref);
    } catch (e) { failed.push(ref); }
  }
  return failed;
};
try {
for (const p of CONFIG.parts) {
  const d = devices[p.lcsc];
  const add = chk(await eda.sch_SourcePrimitiveComponent.add({ ...id, libraryUuid: d.libraryUuid, name: d.name, x: p.x, y: p.y, designator: p.ref }), 'add ' + p.ref);
  placed[p.ref] = { primitiveId: add.primitiveId, lcsc: p.lcsc, name: d.name, pins: [] };
  const geo = chk(await eda.sch_SourcePin.getGeometry({ ...id, primitiveId: add.primitiveId }), 'geo ' + p.ref);
  const actual = geo.map(q => q.pinNumber + '/' + q.pinName);
  const netOf = new Array(geo.length).fill(null);
  for (const m of p.pins) {
    let n = 0;
    geo.forEach((pin, i) => {
      if (!hits(m, pin)) return;
      n++;
      if (netOf[i] !== null && netOf[i] !== m[2]) problems.push({ ref: p.ref, kind: 'PIN_TWO_NETS', pin: actual[i], nets: [netOf[i], m[2]] });
      netOf[i] = m[2];
    });
    if (!n) problems.push({ ref: p.ref, kind: 'MATCHER_MISS', matcher: m.slice(0, 3), actualPins: actual });
  }
  geo.forEach((pin, i) => {
    placed[p.ref].pins.push(actual[i] + '@' + pin.side + '->' + (netOf[i] || '(NC)'));
    if (netOf[i] === null) return;
    const dir = dirOf[pin.side];
    if (!dir) { problems.push({ ref: p.ref, kind: 'SIDE_UNKNOWN', pin: actual[i], side: pin.side }); return; }
    plan.push({ ref: p.ref, pin: actual[i], net: netOf[i], a: [pin.x, pin.y], b: [pin.x + dir[0] * STUB, pin.y + dir[1] * STUB], rot: rotOf[pin.side] });
  });
}
} catch (e) {
  // 放件或读引脚中途出错（接口返回失败或抛异常）：一根线都没画，把已放的器件全部撤回再报错
  const rollbackFailed = await rollbackAll();
  fail('PHASE_A_FAILED', '放器件/读引脚中途出错，一根线都没画，已撤回放置的器件（rollbackFailed 非空则请丢弃这个副本）', { cause: String(e && e.message), rollbackFailed });
}
// 不同网络的短线不许有任何重叠/相交（否则源数据层会把它们并成一个网络）
const span = s => [Math.min(s.a[0], s.b[0]), Math.max(s.a[0], s.b[0]), Math.min(s.a[1], s.b[1]), Math.max(s.a[1], s.b[1])];
for (let i = 0; i < plan.length; i++) {
  for (let j = i + 1; j < plan.length; j++) {
    if (plan[i].net === plan[j].net) continue;
    const p1 = span(plan[i]), p2 = span(plan[j]);
    if (p1[0] <= p2[1] && p2[0] <= p1[1] && p1[2] <= p2[3] && p2[2] <= p1[3]) {
      problems.push({ kind: 'STUB_OVERLAP', a: plan[i].ref + '.' + plan[i].pin + '=' + plan[i].net, b: plan[j].ref + '.' + plan[j].pin + '=' + plan[j].net });
    }
  }
}
if (problems.length) {
  const rollback = await rollbackAll();
  fail('PIN_MATCH_FAILED', '引脚映射和真实器件对不上，一根线都没画，已撤回放置的器件（rollbackFailed 非空则请丢弃这个副本）', { problems, rollbackFailed: rollback });
}

// ---- 5. 阶段 B：每个引脚 20 单位短线 + 线端同名网络标签 ----
for (const s of plan) {
  chk(await eda.sch_SourcePrimitiveWire.add({ ...id, line: [s.a, s.b], net: s.net }), 'wire ' + s.ref + '.' + s.pin + '（已画了一部分，请丢弃这个副本重来）');
  chk(await eda.sch_SourcePrimitiveAttribute.addNetLabel({ ...id, net: s.net, x: s.b[0], y: s.b[1], rotation: s.rot }), 'label ' + s.ref + '.' + s.pin + '（已画了一部分，请丢弃这个副本重来）');
}
const persisted = await eda.sch_SourceDocument.waitForPersistReady({ projectId, timeoutMs: 60000 });
// 官方文档：成功是 { ok: true, ... }；失败码 PERSIST_TIMEOUT（可加大超时重试）/ PERSIST_FAILED / INTERNAL_ERROR
if (!persisted || persisted.ok !== true) fail('PERSIST_NOT_CONFIRMED', '线和标签已画完，但没确认写到磁盘；磁盘上的工程文件可能不是最新，别拿去验收', persisted && persisted.error);
return {
  fixture: CONFIG.fixture, ms: Date.now() - t0, id, persisted,
  counts: { parts: CONFIG.parts.length, wires: plan.length, labels: plan.length },
  unverifiedUsed: todo, // 非空 = 这次是带着未核实项建的草稿，不能当 fixture 入库
  placed,
  nextStep: 'python scripts/probe/verify_fixture.py ' + CONFIG.fixture + ' --update-golden --write-lock', // 首次验收：五步全过才存 golden 和目录锁
};
// ==== ENGINE_END ====
