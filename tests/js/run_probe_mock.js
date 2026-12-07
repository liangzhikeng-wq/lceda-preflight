// 离线 mock：把 scripts/probe/*.js（lceda-pro invoke 的函数体）放进假的 eda 里跑，记录它调了哪些写接口。
// 用法：node run_probe_mock.js <script.js> <scenario.json>   →  stdout 一行 JSON：{ok, value|error, calls}
// scenario: { args, project:{friendlyName,name}, existing:[位号], existingElements:[{type,..}], regionMode, pinlib:{料号:[{pinNumber,pinName,side?}]},
//             failRemove, failAddAt, failGeoAt, throwGeoAt, persistFail, props }
// 假接口的形状照抄 build_demo555.js / dump_pins.js 真机跑通过的调用方式；它不能证明真机行为，只能证明脚本自身逻辑。
const fs = require('fs');
const [scriptPath, scenarioPath] = process.argv.slice(2);
const src = fs.readFileSync(scriptPath, 'utf8');
const sc = JSON.parse(fs.readFileSync(scenarioPath, 'utf8'));
const calls = { lookups: [], added: [], removed: [], wires: [], labels: [], persisted: 0, edaTouched: 0 };
const comps = {}; // primitiveId -> {designator, lcsc, x, y, pins}
let seq = 0;
const touch = () => { calls.edaTouched++; };
const find = o => Object.values(comps).find(c => (o.primitiveId ? c.primitiveId === o.primitiveId : c.designator === o.designator));
const SIDES = ['left', 'right'];
const eda = {
  dmt_Project: { getCurrentProjectInfo: async () => { touch(); return sc.project === null ? undefined : { uuid: 'proj-1', friendlyName: 'scratch', name: 'scratch', ...(sc.project || {}) }; } },
  sch_Document: {
    getElementsInRegion: async () => {
      touch();
      if (sc.regionMode === 'throw') throw new Error('region boom');
      if (sc.regionMode === 'error') return { ok: false, error: { code: 'PROJECT_NOT_FOUND' } };
      if (sc.regionMode === 'garbage') return { ok: true };
      return { ok: true, value: [
        ...(sc.existing || []).map(d => ({ type: 'Component', designator: d, primitiveId: 'old-' + d })),
        ...(sc.existingElements || []),
        ...Object.values(comps).map(c => ({ type: 'Component', designator: c.designator, primitiveId: c.primitiveId })),
      ] };
    },
  },
  dmt_Schematic: { getAllSchematicsInfo: async () => { touch(); return [{ name: 'Schematic1', page: [{ name: 'P1' }] }]; } },
  lib_Device: { getByLcscIds: async (lcsc) => { touch(); calls.lookups.push(lcsc); return sc.pinlib[lcsc] ? { libraryUuid: 'lib-1', name: 'DEV_' + lcsc, uuid: 'dev-' + lcsc } : undefined; } },
  sch_SourcePrimitiveComponent: {
    get: async (o) => {
      touch();
      if (o.designator && (sc.existing || []).includes(o.designator)) return { ok: true, value: { primitiveId: 'old-' + o.designator, pins: [], properties: {} } };
      const c = find(o);
      if (!c) return { ok: false, error: { code: 'PRIMITIVE_NOT_FOUND' } };
      return { ok: true, value: { primitiveId: c.primitiveId, pins: c.pins, properties: { 'Supplier Part': c.lcsc, ...((sc.props || {})[c.lcsc] || {}) } } };
    },
    add: async (o) => {
      touch();
      if (sc.failAddAt === o.designator) return { ok: false, error: { code: 'DUPLICATE_DESIGNATOR' } };
      const lcsc = o.name.replace(/^DEV_/, '');
      const primitiveId = 'c' + (++seq);
      // 假几何：引脚左右交替引出，同侧相邻引脚间隔 10
      const pins = sc.pinlib[lcsc].map((p, i) => ({
        pinNumber: p.pinNumber, pinName: p.pinName, side: p.side || SIDES[i % 2], direction: 'unknown',
        x: o.x + (i % 2 ? 30 : -30), y: o.y + 10 * Math.floor(i / 2),
      }));
      comps[primitiveId] = { primitiveId, designator: o.designator, lcsc, x: o.x, y: o.y, pins };
      calls.added.push({ designator: o.designator, lcsc, x: o.x, y: o.y });
      return { ok: true, value: { primitiveId } };
    },
    remove: async (o) => {
      touch();
      if (sc.failRemove) return { ok: false, error: { code: 'BOOM' } };
      const c = find(o);
      if (!c) return { ok: false, error: { code: 'PRIMITIVE_NOT_FOUND' } };
      calls.removed.push(c.designator);
      delete comps[c.primitiveId];
      return { ok: true, value: {} };
    },
  },
  sch_SourcePin: { getGeometry: async (o) => { touch(); const c = find(o); if (c && sc.failGeoAt === c.designator) return { ok: false, error: { code: 'PIN_NOT_FOUND' } }; if (c && sc.throwGeoAt === c.designator) throw new Error('geo boom'); return c ? { ok: true, value: c.pins } : { ok: false, error: { code: 'PRIMITIVE_NOT_FOUND' } }; } },
  sch_SourcePrimitiveWire: { add: async (o) => { touch(); calls.wires.push({ line: o.line, net: o.net }); return { ok: true, value: { primitiveId: 'w' + (++seq) } }; } },
  sch_SourcePrimitiveAttribute: { addNetLabel: async (o) => { touch(); calls.labels.push({ net: o.net, x: o.x, y: o.y, rotation: o.rotation }); return { ok: true, value: {} }; } },
  sch_SourceDocument: { waitForPersistReady: async () => { touch(); calls.persisted++; return sc.persistFail ? { ok: false, error: { code: 'PERSIST_TIMEOUT' } } : { ok: true, value: {} }; } },
};
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
(async () => {
  const out = { calls };
  try {
    const fn = new AsyncFunction('eda', '__CLI__', src);
    out.value = await fn(eda, { args: sc.args || {} });
    out.ok = true;
  } catch (e) {
    out.ok = false;
    out.error = { name: e.name, code: e.code, message: String(e.message) };
  }
  out.remaining = Object.values(comps).map(c => ({ designator: c.designator, lcsc: c.lcsc, pins: c.pins }));
  process.stdout.write(JSON.stringify(out));
})();
