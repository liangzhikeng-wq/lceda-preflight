// 第 9 项：HALF_OFFLINE 下 LCSC 在线库四个入口，逐个记录结果/耗时/精确报错
const out = {};
const run = async (k, f) => {
  const t = Date.now();
  try { const v = await f(); out[k] = { ok: true, ms: Date.now() - t, brief: JSON.stringify(v).slice(0, 220) }; }
  catch (e) { out[k] = { ok: false, ms: Date.now() - t, code: e.code, name: e.name, message: String(e.message).slice(0, 300) }; }
};
await run('getUserInfo', () => eda.sys_Environment.getUserInfo());
await run('isOnlineMode', () => eda.sys_Environment.isOnlineMode ? eda.sys_Environment.isOnlineMode() : 'n/a');
await run('isHalfOfflineMode', () => eda.sys_Environment.isHalfOfflineMode ? eda.sys_Environment.isHalfOfflineMode() : 'n/a');
await run('getByLcscIds', () => eda.lib_Device.getByLcscIds('C22765'));
await run('search', () => eda.lib_Device.search('0603WAF1201T5E'));
await run('searchByProperties', () => eda.lib_Device.searchByProperties({ supplierId: 'C22765' }));
await run('batchSearchDevices', () => eda.lib_Device.batchSearchDevices(['C22765', 'C25804']));
return out;
