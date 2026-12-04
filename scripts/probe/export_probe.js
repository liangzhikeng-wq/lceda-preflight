// 导出网表文件 / BOM(csv+xlsx) / PNG，以 base64 回传，由外部脚本落盘；逐项计时
const T = {};
const b64 = async (file) => {
  const buf = new Uint8Array(await file.arrayBuffer());
  let s = ''; for (let i = 0; i < buf.length; i += 0x8000) s += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
  return btoa(s);
};
const out = {};
const run = async (k, f) => {
  const t = Date.now();
  try { const file = await f(); out[k] = file ? { name: file.name, size: file.size, b64: await b64(file) } : { empty: true }; }
  catch (e) { out[k] = { error: (e.code || '') + ' ' + (e.message || String(e)) }; }
  T[k] = Date.now() - t;
};
await run('netlist_protel2', () => eda.sch_ManufactureData.getNetlistFile('demo555_net', 'Protel2'));
await run('bom_csv', () => eda.sch_ManufactureData.getBomFile('demo555_bom', 'csv'));
await run('bom_xlsx', () => eda.sch_ManufactureData.getBomFile('demo555_bom', 'xlsx'));
await run('png', () => eda.sch_ManufactureData.getPngFile('demo555_sch', { width: 1600 }));
out.timingsMs = T;
return out;
