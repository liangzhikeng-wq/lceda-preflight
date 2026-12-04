// 用 Source API 读全部 24 个器件，返回 R3 与 U2 的完整对象、耗时
const projectId = (await eda.dmt_Project.getCurrentProjectInfo()).uuid;
const sch = (await eda.dmt_Schematic.getAllSchematicsInfo())[0];
const id = { projectId, schematicName: sch.name, pageName: sch.page[0].name };
const t0 = Date.now();
const refs = ['J1','U1','R1','R2','R3','C5','C6','R4','D1','R5','D2','J2','U2','R6','R7','C1','C2','C3','R8','C4','R9','Q1','R10','D3'];
const out = {};
for (const r of refs) {
  const g = await eda.sch_SourcePrimitiveComponent.get({ ...id, designator: r });
  out[r] = g.ok ? g.value : g.error;
}
const ms = Date.now() - t0;
const slim = {};
for (const r of refs) {
  const v = out[r];
  slim[r] = { pid: v.primitiveId, name: v.name, pins: (v.pins || []).length, props: v.properties ? Object.keys(v.properties).length : null };
}
return { ms, n: refs.length, R3: out['R3'], slim };
