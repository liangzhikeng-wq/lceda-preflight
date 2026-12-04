const t0 = Date.now();
const log = [];
const wr = await eda.dmt_Project.waitForReady().catch(e => 'ERR ' + e.message);
log.push(['waitForReady', wr, Date.now() - t0]);
for (let i = 0; i < 20; i++) {
  const p = await eda.dmt_Schematic.getAllSchematicPagesInfo();
  log.push([i, Array.isArray(p) ? p.length : String(p), Date.now() - t0]);
  if (Array.isArray(p) && p.length) break;
  await new Promise(r => setTimeout(r, 250));
}
const s = await eda.dmt_Schematic.getAllSchematicsInfo();
log.push(['schematics', JSON.stringify(s).slice(0, 200)]);
return log;
