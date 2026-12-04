// 修 D1/D3 引脚映射错误：先删引脚走线，再按引脚"名称"重接（A=阳极, K=阴极）
const projectId = (await eda.dmt_Project.getCurrentProjectInfo()).uuid;
const sch = (await eda.dmt_Schematic.getAllSchematicsInfo())[0];
const id = { projectId, schematicName: sch.name, pageName: sch.page[0].name };
const out = [];
const dirOf = { left: [-1, 0], right: [1, 0], top: [0, 1], bottom: [0, -1], unknown: [1, 0] };
const rotOf = { right: 0, left: 180, top: 90, bottom: 270, unknown: 0 };
const fix = { D1: { A: 'LA1', K: 'CHRG' }, D3: { A: 'LEDA', K: 'LEDK' } };
for (const ref of Object.keys(fix)) {
  const g = await eda.sch_SourcePrimitiveComponent.get({ ...id, designator: ref });
  if (!g.ok) { out.push(ref + ' get fail ' + JSON.stringify(g.error)); continue; }
  const cid = g.value.primitiveId;
  for (const p of g.value.pins || []) {
    const r = await eda.sch_SourcePrimitiveWire.removePinWires({ ...id, primitiveId: cid, pinId: p.pinId });
    out.push(ref + ' removePinWires ' + p.pinId + ' -> ' + JSON.stringify(r));
  }
  const geo = await eda.sch_SourcePin.getGeometry({ ...id, primitiveId: cid });
  for (const pin of geo.value) {
    const net = fix[ref][pin.pinName];
    out.push(ref + ' pin ' + pin.pinNumber + '/' + pin.pinName + ' -> ' + net);
    if (!net) continue;
    const [dx, dy] = dirOf[pin.side] || dirOf.unknown;
    const ex = pin.x + dx * 20, ey = pin.y + dy * 20;
    const w = await eda.sch_SourcePrimitiveWire.add({ ...id, line: [[pin.x, pin.y], [ex, ey]], net });
    const l = await eda.sch_SourcePrimitiveAttribute.addNetLabel({ ...id, net, x: ex, y: ey, rotation: rotOf[pin.side] || 0 });
    out.push('  wire ' + JSON.stringify(w.ok) + ' label ' + JSON.stringify(l.ok));
  }
}
const persisted = await eda.sch_SourceDocument.waitForPersistReady({ projectId, timeoutMs: 60000 });
return { out, persisted };
