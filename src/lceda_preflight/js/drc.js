// 只读校验：打开原理图页 → 等待一致 → 运行客户端自带 DRC + 导出 Protel2 网表
const args = (typeof __CLI__ !== 'undefined' && __CLI__.args) || {};
const t0 = Date.now();
await eda.dmt_Project.waitForReady();
let pages;
const limit = args.pollMs || 30000;
while (Date.now() - t0 < limit) {
  pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
  if (Array.isArray(pages) && pages.length) break;
  await new Promise(r => setTimeout(r, 100));
}
if (!Array.isArray(pages) || !pages.length) {
  throw new Error('PAGES_EMPTY');
}
const tab = await eda.dmt_EditorControl.openDocument(pages[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab);
const cons = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
if (cons === false || (cons && typeof cons === 'object' && cons.ok === false)) {
  throw new Error('DOCS_NOT_CONSISTENT: ' + JSON.stringify(cons));
}
const drc = await eda.sch_Drc.check(true, false, true);
const netlistProtel2 = await eda.sch_Netlist.getNetlist('Protel2');
return {
  pages: pages.map(p => ({ name: p.name, uuid: p.uuid })),
  drc,
  netlistProtel2,
  elapsedMs: Date.now() - t0,
};
