const info = await eda.dmt_Project.getCurrentProjectInfo().catch(e => 'ERR ' + e.message);
const schs = await eda.dmt_Schematic.getAllSchematicsInfo().catch(e => 'ERR ' + e.message);
let comp = null;
try {
  const s = schs[0];
  comp = await eda.sch_SourcePrimitiveComponent.get({ projectId: info.uuid, schematicName: s.name, pageName: s.page[0].name, designator: 'R3' });
} catch (e) { comp = 'ERR ' + e.message; }
return { info: info && info.name ? info.name : info, schs: JSON.stringify(schs).slice(0, 300), comp: JSON.stringify(comp).slice(0, 300) };
