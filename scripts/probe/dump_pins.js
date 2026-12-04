// 导出 24 个器件的引脚坐标 + Supplier Part + Value，供直接解析比对
const projectId = (await eda.dmt_Project.getCurrentProjectInfo()).uuid;
const sch = (await eda.dmt_Schematic.getAllSchematicsInfo())[0];
const id = { projectId, schematicName: sch.name, pageName: sch.page[0].name };
const refs = ['J1','U1','R1','R2','R3','C5','C6','R4','D1','R5','D2','J2','U2','R6','R7','C1','C2','C3','R8','C4','R9','Q1','R10','D3'];
const pins = {}, props = {};
for (const r of refs) {
  const g = (await eda.sch_SourcePrimitiveComponent.get({ ...id, designator: r })).value;
  pins[r] = g.pins.map(p => ({ pinNumber: p.pinNumber, pinName: p.pinName, x: p.x, y: p.y }));
  props[r] = { Value: g.properties['Value'], SupplierPart: g.properties['Supplier Part'], Manufacturer: g.properties['Manufacturer'], primitiveId: g.primitiveId };
}
return { pins, props };
