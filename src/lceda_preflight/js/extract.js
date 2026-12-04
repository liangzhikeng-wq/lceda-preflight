// 只读抽取：等工程树装好 → 打开首个原理图页 → 等画布一致 → 取 Protel2 网表（可选 DRC）。
// 坑3（PROBE_REPORT）：open 返回后 getAllSchematicPagesInfo() 可能还是 undefined，必须轮询到非空。
const args = (typeof __CLI__ !== 'undefined' && __CLI__.args) || {};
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
  throw new Error('PAGES_EMPTY: 工程树在 ' + limit + 'ms 内没有出现原理图页');
}
const out = { pages: pages.map(p => ({ name: p.name, uuid: p.uuid })) };
let t = Date.now();
const tab = await eda.dmt_EditorControl.openDocument(pages[0].uuid);
await eda.dmt_EditorControl.waitForDocumentReady(tab);
await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
T.openAndConsistent = Date.now() - t;
t = Date.now();
out.netlistProtel2 = await eda.sch_Netlist.getNetlist('Protel2');
T.netlist = Date.now() - t;
if (args.drc) {
  t = Date.now();
  out.drc = await eda.sch_Drc.check(true, false, true);
  T.drc = Date.now() - t;
}
out.timingsMs = T;
return out;
