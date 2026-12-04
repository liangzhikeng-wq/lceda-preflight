const out = {};
const run = async (k, f) => {
  const t = Date.now();
  try { const v = await f(); out[k] = { ok: true, ms: Date.now() - t, groups: Array.isArray(v) ? v.length : null, brief: JSON.stringify(v).slice(0, 260) }; }
  catch (e) { out[k] = { ok: false, ms: Date.now() - t, code: e.code, name: e.name, message: String(e.message).slice(0, 300) }; }
};
await run('batch_documented_shape', () => eda.lib_Device.batchSearchDevices({ queries: [{ wd: '10k 0402', limit: 2 }, { wd: '100nF 0603', limit: 2 }] }));
await run('batch_lcsc_id', () => eda.lib_Device.batchSearchDevices({ queries: [{ wd: 'C22765', limit: 1 }] }));
return out;
