// 打开原理图页 → 等画布一致 → 网表(JLCEDA/Protel2) + DRC 详细模式，逐项计时
const T = {};
const tick = async (k, f) => { const t = Date.now(); let v, err; try { v = await f(); } catch (e) { err = (e.code || '') + ' ' + (e.message || String(e)); } T[k] = Date.now() - t; return { v, err }; };
const wr = await tick('projectWaitForReady', () => eda.dmt_Project.waitForReady());
// 实测：open 返回后工程树可能还没装好（getAllSchematicPagesInfo 会返回 undefined），须轮询
let pages;
const tp = Date.now();
while (Date.now() - tp < 30000) {
  pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
  if (Array.isArray(pages) && pages.length) break;
  await new Promise(r => setTimeout(r, 100));
}
T.pollPagesInfo = Date.now() - tp;
const out = { pages: pages.map(p => ({ name: p.name, uuid: p.uuid })) };
const tab = await tick('openDocument', () => eda.dmt_EditorControl.openDocument(pages[0].uuid));
out.tab = tab.v || tab.err;
const rdy = await tick('waitForDocumentReady', () => eda.dmt_EditorControl.waitForDocumentReady(tab.v));
out.ready = rdy.v || rdy.err;
const cons = await tick('waitForAllDocsConsistent', () => eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 }));
out.consistent = cons.v === undefined ? cons.err : cons.v;
const nl1 = await tick('getNetlist_JLCEDA', () => eda.sch_Netlist.getNetlist('JLCEDA'));
const nl2 = await tick('getNetlist_Protel2', () => eda.sch_Netlist.getNetlist('Protel2'));
out.netlistJLCEDA = nl1.v === undefined ? nl1.err : nl1.v;
out.netlistProtel2 = nl2.v === undefined ? nl2.err : nl2.v;
const drc = await tick('drc_verbose', () => eda.sch_Drc.check(true, false, true));
out.drc = drc.v === undefined ? drc.err : drc.v;
const drcb = await tick('drc_bool', () => eda.sch_Drc.check(true, false, false));
out.drcBool = drcb.v === undefined ? drcb.err : drcb.v;
out.timingsMs = T;
return out;
