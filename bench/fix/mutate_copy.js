// 仅用于 bench/run_fix_bench.py 在临时副本上构造经官方 API 合法落盘的故障工程（绝不碰原 fixture）
const args = (typeof __CLI__ !== 'undefined' && __CLI__.args) || {};
const mutations = Array.isArray(args.mutations) ? args.mutations : [];
const reserved = [
  'Symbol', 'SymbolName', 'Device', 'DeviceName', 'Devices',
  'Footprint', 'FootprintName', 'Footprints', 'Unique ID'
];

await eda.dmt_Project.waitForReady();
let schs;
for (let i = 0; i < 150; i++) {
  schs = await eda.dmt_Schematic.getAllSchematicsInfo();
  if (Array.isArray(schs) && schs.length) break;
  await new Promise(r => setTimeout(r, 100));
}
if (!Array.isArray(schs) || !schs.length) throw new Error('SCH_EMPTY');
const info = await eda.dmt_Project.getCurrentProjectInfo();
const sch = schs[0];
const id = { projectId: info.uuid, schematicName: sch.name, pageName: sch.page[0].name };

for (const m of mutations) {
  const c = await eda.sch_SourcePrimitiveComponent.get({ ...id, designator: m.ref });
  if (!c || !c.ok) throw new Error('MUTATE_GET_FAIL ' + m.ref);
  if (m.op === 'remove') {
    const r = await eda.sch_SourcePrimitiveComponent.remove({ ...id, primitiveId: c.value.primitiveId });
    if (!r || !r.ok) throw new Error('MUTATE_REMOVE_FAIL ' + m.ref);
  } else if (m.op === 'set_value') {
    const props = { ...c.value.properties };
    for (const k of reserved) delete props[k];
    props['Value'] = m.value;
    const u = await eda.sch_SourcePrimitiveComponent.update({ ...id, primitiveId: c.value.primitiveId, properties: props });
    if (!u || !u.ok) throw new Error('MUTATE_UPDATE_FAIL ' + m.ref);
  } else {
    throw new Error('UNKNOWN_MUTATION ' + m.op);
  }
}
const p = await eda.sch_SourceDocument.waitForPersistReady({ projectId: info.uuid, timeoutMs: 60000 });
if (!p || !p.ok) throw new Error('MUTATE_PERSIST_FAIL');
return { ok: true, count: mutations.length };
