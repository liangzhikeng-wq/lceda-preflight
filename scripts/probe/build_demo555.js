// 在已打开 demo555.eprj3 的会话里用 Source API 搭建「锂电池供电 555 呼吸灯 + Type-C 充电」原理图
// 用法: lceda-pro invoke --session <id> --code-file scripts/build_demo555.js --timeout 300000
const t0 = Date.now();
const projectId = (await eda.dmt_Project.getCurrentProjectInfo()).uuid;
const sch = (await eda.dmt_Schematic.getAllSchematicsInfo())[0];
const id = { projectId, schematicName: sch.name, pageName: sch.page[0].name };
const log = [];
const chk = (res, what) => {
  if (!res || !res.ok) throw new Error(what + ' => ' + JSON.stringify(res && res.error));
  return res.value;
};

// 清理试验期放置的 R1（若存在）
try {
  const old = await eda.sch_SourcePrimitiveComponent.get({ ...id, designator: 'R1' });
  if (old.ok) {
    const rm = await eda.sch_SourcePrimitiveComponent.remove({ ...id, primitiveId: old.value.primitiveId });
    log.push('removed old R1: ' + JSON.stringify(rm.ok));
  }
} catch (e) { log.push('cleanup err ' + e.message); }

// nets: [[匹配(引脚号或引脚名, 以 / 开头表示正则), 网络名], ...]
const R = (ref, lcsc, x, y, n1, n2) => ({ ref, lcsc, x, y, nets: [['1', n1], ['2', n2]] });
const parts = [
  { ref: 'J1', lcsc: 'C165948', x: 150, y: 700, nets: [['/^(VBUS|A4B9|B4A9|A9B4|B9A4)/i', 'VBUS'], ['/^(GND|A1B12|B12A1|A12B1|B1A12)/i', 'GND'], ['/^(CC1|A5)$/i', 'CC1'], ['/^(CC2|B5)$/i', 'CC2'], ['/SHELL|SH|SHIELD/i', 'GND']] },
  { ref: 'U1', lcsc: 'C16581', x: 400, y: 700, nets: [['/TEMP/i', 'GND'], ['/PROG/i', 'PROG'], ['/^GND$/i', 'GND'], ['/^VCC$/i', 'VBUS'], ['/^BAT$/i', 'VBAT'], ['/STDBY/i', 'STDBY'], ['/CHRG/i', 'CHRG'], ['/^CE$/i', 'VBUS'], ['/EP|PAD/i', 'GND']] },
  R('R1', 'C23186', 620, 740, 'CC1', 'GND'),
  R('R2', 'C23186', 760, 740, 'CC2', 'GND'),
  R('R3', 'C22765', 900, 740, 'PROG', 'GND'),
  R('C5', 'C19702', 620, 640, 'VBUS', 'GND'),
  R('C6', 'C19702', 760, 640, 'VBAT', 'GND'),
  R('R4', 'C21190', 150, 540, 'VBUS', 'LA1'),
  { ref: 'D1', lcsc: 'C2286', x: 290, y: 540, nets: [['/^(A|2|\\+)$/i', 'LA1'], ['/^(K|1|-)$/i', 'CHRG']] },
  R('R5', 'C21190', 430, 540, 'VBUS', 'LA2'),
  { ref: 'D2', lcsc: 'C72043', x: 570, y: 540, nets: [['/^(A|2|\\+)$/i', 'LA2'], ['/^(K|1|-)$/i', 'STDBY']] },
  { ref: 'J2', lcsc: 'C173752', x: 720, y: 540, nets: [['1', 'VBAT'], ['2', 'GND']] },
  { ref: 'U2', lcsc: 'C7593', x: 200, y: 380, nets: [['/GND/i', 'GND'], ['/TRIG/i', 'TIM'], ['/OUT/i', 'OUT555'], ['/RESET|RST/i', 'VBAT'], ['/CONT|CTRL/i', 'CTRL'], ['/THR/i', 'TIM'], ['/DIS/i', 'DIS'], ['/VCC|VDD/i', 'VBAT']] },
  R('R6', 'C25804', 380, 380, 'VBAT', 'DIS'),
  R('R7', 'C25803', 520, 380, 'DIS', 'TIM'),
  R('C1', 'C19702', 660, 380, 'TIM', 'GND'),
  R('C2', 'C14663', 800, 380, 'CTRL', 'GND'),
  R('C3', 'C14663', 940, 380, 'VBAT', 'GND'),
  R('R8', 'C25803', 150, 200, 'OUT555', 'RC'),
  R('C4', 'C19702', 290, 200, 'RC', 'GND'),
  R('R9', 'C25804', 430, 200, 'RC', 'BASE'),
  { ref: 'Q1', lcsc: 'C2146', x: 580, y: 200, nets: [['/^(B|1)$/i', 'BASE'], ['/^(C|3)$/i', 'LEDK'], ['/^(E|2)$/i', 'GND']] },
  R('R10', 'C23138', 720, 200, 'VBAT', 'LEDA'),
  { ref: 'D3', lcsc: 'C2286', x: 860, y: 200, nets: [['/^(A|2|\\+)$/i', 'LEDA'], ['/^(K|1|-)$/i', 'LEDK']] },
];

const dirOf = { left: [-1, 0], right: [1, 0], top: [0, 1], bottom: [0, -1], unknown: [1, 0] };
const rotOf = { right: 0, left: 180, top: 90, bottom: 270, unknown: 0 };
const matches = (m, pin) => {
  if (m.startsWith('/')) {
    const i = m.lastIndexOf('/');
    const re = new RegExp(m.slice(1, i), m.slice(i + 1));
    return re.test(pin.pinName) || re.test(pin.pinNumber);
  }
  return pin.pinNumber === m || pin.pinName === m;
};

const placed = {};
for (const p of parts) {
  const d = await eda.lib_Device.getByLcscIds(p.lcsc);
  if (!d) throw new Error('device not found ' + p.lcsc);
  const add = chk(await eda.sch_SourcePrimitiveComponent.add({ ...id, libraryUuid: d.libraryUuid, name: d.name, x: p.x, y: p.y, designator: p.ref }), 'add ' + p.ref);
  const geo = chk(await eda.sch_SourcePin.getGeometry({ ...id, primitiveId: add.primitiveId }), 'geo ' + p.ref);
  const pinLog = [];
  for (const pin of geo) {
    const hit = p.nets.find(([m]) => matches(m, pin));
    pinLog.push(`${pin.pinNumber}/${pin.pinName}@${pin.side}->${hit ? hit[1] : '(NC)'}`);
    if (!hit) continue;
    const net = hit[1];
    const [dx, dy] = dirOf[pin.side] || dirOf.unknown;
    const ex = pin.x + dx * 20, ey = pin.y + dy * 20;
    chk(await eda.sch_SourcePrimitiveWire.add({ ...id, line: [[pin.x, pin.y], [ex, ey]], net }), 'wire ' + p.ref + '.' + pin.pinNumber);
    chk(await eda.sch_SourcePrimitiveAttribute.addNetLabel({ ...id, net, x: ex, y: ey, rotation: rotOf[pin.side] || 0 }), 'label ' + p.ref + '.' + pin.pinNumber);
  }
  placed[p.ref] = { primitiveId: add.primitiveId, lcsc: p.lcsc, name: d.name, pins: pinLog };
}
const persisted = await eda.sch_SourceDocument.waitForPersistReady({ projectId, timeoutMs: 60000 });
return { ms: Date.now() - t0, id, log, persisted, placed };
