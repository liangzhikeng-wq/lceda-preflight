// 只删我自己建的种子工程 "Preflight Probe Seed"（uuid 精确匹配），不碰其它任何工程
const SEED = '7dcde13bf550531e43961b372cb6d49d5a1bd258ff535eb7a8f0d6d1401ccade';
const out = {};
try { const all = await eda.dmt_Project.getAllProjectsUuid(); out.before = all.length; out.hasSeed = all.includes(SEED); } catch (e) { out.listErr = String(e.message).slice(0, 200); }
if (out.hasSeed) {
  try { out.deleted = await eda.dmt_Project.deleteProject(SEED); } catch (e) { out.delErr = String(e.message).slice(0, 200); }
  try { const all = await eda.dmt_Project.getAllProjectsUuid(); out.after = all.length; out.stillThere = all.includes(SEED); } catch (e) {}
}
return out;
