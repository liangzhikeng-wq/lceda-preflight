// L3 副本自动修复执行桥（只可在副本会话上运行！严禁对原工程调用）
// 支持动作：
//   - set_value: 跨全部图页定位目标器件，修改 Value（剔除 reserved_keys），强断言回读值等于目标值
//   - add_part_and_wire: 跨全部图页定位目标连接器所在页，从 LCSC 放件 + 20 单位短线 + 网络标签；缺引脚/未知方向必报错
// 最后强制调用 waitForPersistReady 确认落盘。
const args = (typeof __CLI__ !== 'undefined' && __CLI__.args) || {};
const actions = Array.isArray(args.actions) ? args.actions : [];
const reserved = Array.isArray(args.reservedKeys) ? args.reservedKeys : [
  'Symbol', 'SymbolName', 'Device', 'DeviceName', 'Devices',
  'Footprint', 'FootprintName', 'Footprints', 'Unique ID'
];
const sabotage = args.sabotage === true;
const STUB = 20;
const dirOf = { left: [-1, 0], right: [1, 0], top: [0, 1], bottom: [0, -1] };
const rotOf = { right: 0, left: 180, top: 90, bottom: 270 };

const chk = (res, what) => {
  if (!res || !res.ok) {
    throw new Error('FIX_API_FAILED (' + what + '): ' + JSON.stringify(res && res.error));
  }
  return res.value;
};

const T = {};
const t0 = Date.now();
await eda.dmt_Project.waitForReady();
let pages;
const limit = args.pollMs || 30000;
while (Date.now() - t0 < limit) {
  pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
  if (Array.isArray(pages) && pages.length) break;
  await new Promise(r => setTimeout(r, 100));
}
T.pollPages = Date.now() - t0;
if (!Array.isArray(pages) || !pages.length) {
  throw new Error('PAGES_EMPTY: 工程树未出现原理图页');
}

const info = await eda.dmt_Project.getCurrentProjectInfo();
const projectId = info.uuid;
const schs = await eda.dmt_Schematic.getAllSchematicsInfo();
const allPages = [];
for (const sch of (schs || [])) {
  for (const pg of (sch.page || [])) {
    allPages.push({ projectId, schematicName: sch.name, pageName: pg.name });
  }
}
if (!allPages.length) {
  throw new Error('NO_SCHEMATIC_PAGES');
}

const findComponentAcrossPages = async (designator) => {
  for (const pid of allPages) {
    const res = await eda.sch_SourcePrimitiveComponent.get({ ...pid, designator });
    if (res && res.ok && res.value) {
      return { id: pid, comp: res.value };
    }
  }
  throw new Error('COMPONENT_NOT_FOUND_ANY_PAGE: ' + designator);
};

const pageCursor = {};
const getPageCursor = async (pid) => {
  const key = pid.schematicName + '/' + pid.pageName;
  if (pageCursor[key]) return pageCursor[key];
  const BIG = 10000000;
  let nextAddX = 1100;
  let nextAddY = 700;
  try {
    const elems = await eda.sch_Document.getElementsInRegion({
      ...pid,
      region: { minX: -BIG, minY: -BIG, maxX: BIG, maxY: BIG },
      types: ['Component', 'Wire', 'NetLabel'],
    });
    if (elems && elems.ok && Array.isArray(elems.value) && elems.value.length) {
      let maxX = -BIG;
      let sumY = 0;
      let cntY = 0;
      for (const e of elems.value) {
        if (typeof e.x === 'number') maxX = Math.max(maxX, e.x);
        if (typeof e.y === 'number') { sumY += e.y; cntY++; }
        if (Array.isArray(e.line)) {
          for (const pt of e.line) {
            if (Array.isArray(pt) && typeof pt[0] === 'number') maxX = Math.max(maxX, pt[0]);
          }
        }
      }
      if (maxX > -BIG) nextAddX = Math.ceil(maxX / 20) * 20 + 180;
      if (cntY > 0) nextAddY = Math.round((sumY / cntY) / 20) * 20;
    }
  } catch (_e) {
    // fallback default empty area
  }
  pageCursor[key] = { x: nextAddX, y: nextAddY };
  return pageCursor[key];
};

const applied = [];

for (const act of actions) {
  if (act.op === 'set_value') {
    const { id, comp: before } = await findComponentAcrossPages(act.ref);
    const props = { ...before.properties };
    for (const k of reserved) delete props[k];
    const oldVal = props['Value'] || '';
    const writeVal = sabotage ? (oldVal || '0.1Ω') : act.new_value;
    props['Value'] = writeVal;
    chk(await eda.sch_SourcePrimitiveComponent.update({
      ...id,
      primitiveId: before.primitiveId,
      properties: props,
    }), 'update ' + act.ref);
    const after = chk(await eda.sch_SourcePrimitiveComponent.get({ ...id, designator: act.ref }), 'readback ' + act.ref);
    const actualVal = after.properties['Value'];
    if (actualVal !== writeVal) {
      throw new Error('VALUE_READBACK_MISMATCH: ' + act.ref + ' expected=' + writeVal + ' actual=' + actualVal);
    }
    applied.push({
      op: 'set_value',
      ref: act.ref,
      page: id.schematicName + '/' + id.pageName,
      old_value: oldVal,
      new_value: actualVal,
      sabotaged: sabotage,
    });
  } else if (act.op === 'add_part_and_wire') {
    if (sabotage) {
      applied.push({ op: 'add_part_and_wire', ref: act.designator, skipped_by_sabotage: true });
      continue;
    }
    let id = allPages[0];
    if (Array.isArray(act.target_refs) && act.target_refs.length) {
      const found = await findComponentAcrossPages(act.target_refs[0]);
      id = found.id;
    }
    if (act.attach_pin && act.attach_pin.ref && act.attach_pin.pin_name && act.attach_pin.net) {
      const { id: tid, comp: targetComp } = await findComponentAcrossPages(act.attach_pin.ref);
      id = tid;
      const tGeo = chk(await eda.sch_SourcePin.getGeometry({ ...id, primitiveId: targetComp.primitiveId }), 'geo ' + act.attach_pin.ref);
      const tPin = tGeo.find(q => String(q.pinName).toUpperCase() === String(act.attach_pin.pin_name).toUpperCase());
      if (!tPin) {
        throw new Error('ATTACH_PIN_NOT_FOUND: ' + act.attach_pin.ref + '.' + act.attach_pin.pin_name);
      }
      const dir = dirOf[tPin.side];
      if (!dir) {
        throw new Error('ATTACH_PIN_SIDE_UNKNOWN: ' + act.attach_pin.ref + '.' + act.attach_pin.pin_name + ' side=' + tPin.side);
      }
      const a = [tPin.x, tPin.y];
      const b = [tPin.x + dir[0] * STUB, tPin.y + dir[1] * STUB];
      chk(await eda.sch_SourcePrimitiveWire.add({ ...id, line: [a, b], net: act.attach_pin.net }), 'attach wire ' + act.attach_pin.ref);
      chk(await eda.sch_SourcePrimitiveAttribute.addNetLabel({
        ...id, net: act.attach_pin.net, x: b[0], y: b[1], rotation: rotOf[tPin.side],
      }), 'attach label ' + act.attach_pin.ref);
    }
    const dev = await eda.lib_Device.getByLcscIds(act.lcsc);
    if (!dev || !dev.libraryUuid || !dev.name) {
      throw new Error('DEVICE_NOT_FOUND: ' + act.lcsc);
    }
    const cur = await getPageCursor(id);
    const px = cur.x;
    const py = cur.y;
    cur.x += 140;
    const added = chk(await eda.sch_SourcePrimitiveComponent.add({
      ...id, libraryUuid: dev.libraryUuid, name: dev.name, x: px, y: py, designator: act.designator,
    }), 'add ' + act.designator);
    const geo = chk(await eda.sch_SourcePin.getGeometry({ ...id, primitiveId: added.primitiveId }), 'geo ' + act.designator);
    if (geo.length < 2) {
      throw new Error('UNEXPECTED_PIN_COUNT: ' + act.designator + ' has ' + geo.length);
    }
    const pinNets = act.pin_nets || {};
    const expectedPins = Object.keys(pinNets);
    const wired = [];
    for (const pin of geo) {
      const net = pinNets[String(pin.pinNumber)] || pinNets[String(pin.pinName)];
      if (!net) continue;
      const dir = dirOf[pin.side];
      if (!dir) throw new Error('SIDE_UNKNOWN: ' + pin.side);
      const a = [pin.x, pin.y];
      const b = [pin.x + dir[0] * STUB, pin.y + dir[1] * STUB];
      chk(await eda.sch_SourcePrimitiveWire.add({ ...id, line: [a, b], net }), 'wire ' + act.designator + '.' + pin.pinNumber);
      chk(await eda.sch_SourcePrimitiveAttribute.addNetLabel({
        ...id, net, x: b[0], y: b[1], rotation: rotOf[pin.side],
      }), 'label ' + act.designator + '.' + pin.pinNumber);
      wired.push({ pin: pin.pinNumber, net });
    }
    if (wired.length < expectedPins.length) {
      throw new Error('PARTIAL_WIRE_MISMATCH: expected ' + expectedPins.length + ' pins wired, got ' + wired.length);
    }
    applied.push({
      op: 'add_part_and_wire',
      ref: act.designator,
      page: id.schematicName + '/' + id.pageName,
      lcsc: act.lcsc,
      x: px,
      y: py,
      wired,
    });
  } else {
    throw new Error('UNSUPPORTED_FIX_OP: ' + act.op);
  }
}

const tp = Date.now();
const persisted = await eda.sch_SourceDocument.waitForPersistReady({ projectId, timeoutMs: 60000 });
T.persist = Date.now() - tp;
if (!persisted || persisted.ok !== true) {
  throw new Error('PERSIST_NOT_CONFIRMED: ' + JSON.stringify(persisted));
}
T.total = Date.now() - t0;
return { ok: true, applied, persisted, timingsMs: T };
