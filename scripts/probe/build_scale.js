// G6 压测：在 demo555 副本上再加 276 个电阻(共 300 件)，每个一端接 N<i>、一端接 GND
const t0 = Date.now();
const projectId = (await eda.dmt_Project.getCurrentProjectInfo()).uuid;
const sch = (await eda.dmt_Schematic.getAllSchematicsInfo())[0];
const id = { projectId, schematicName: sch.name, pageName: sch.page[0].name };
const chk = (r, w) => { if (!r || !r.ok) throw new Error(w + ' ' + JSON.stringify(r && r.error)); return r.value; };
const d = await eda.lib_Device.getByLcscIds('C22765');
const dirOf = { left: [-1, 0], right: [1, 0], top: [0, 1], bottom: [0, -1], unknown: [1, 0] };
const rotOf = { right: 0, left: 180, top: 90, bottom: 270, unknown: 0 };
const N = 276;
for (let i = 0; i < N; i++) {
  const ref = 'RX' + (i + 1);
  const x = 1200 + (i % 20) * 140, y = 100 + Math.floor(i / 20) * 100;
  const add = chk(await eda.sch_SourcePrimitiveComponent.add({ ...id, libraryUuid: d.libraryUuid, name: d.name, x, y, designator: ref }), 'add ' + ref);
  const geo = chk(await eda.sch_SourcePin.getGeometry({ ...id, primitiveId: add.primitiveId }), 'geo ' + ref);
  for (const pin of geo) {
    const net = pin.pinNumber === '1' ? 'N' + (i + 1) : 'GND';
    const [dx, dy] = dirOf[pin.side] || dirOf.unknown;
    const ex = pin.x + dx * 20, ey = pin.y + dy * 20;
    chk(await eda.sch_SourcePrimitiveWire.add({ ...id, line: [[pin.x, pin.y], [ex, ey]], net }), 'wire');
    chk(await eda.sch_SourcePrimitiveAttribute.addNetLabel({ ...id, net, x: ex, y: ey, rotation: rotOf[pin.side] || 0 }), 'label');
  }
}
const buildMs = Date.now() - t0;
const t1 = Date.now();
const persisted = await eda.sch_SourceDocument.waitForPersistReady({ projectId, timeoutMs: 120000 });
return { buildMs, persistMs: Date.now() - t1, persisted };
