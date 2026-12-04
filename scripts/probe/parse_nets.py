"""直接解析 .esch2：输出 {designator: {part, props}} 与 net -> [引脚坐标数]；校验 NET 属性是否都有存活的父级。"""
import json, sys, collections
sys.path.insert(0, '/Users/yaopulife/项目分析/jlceda-ai-contest-2026/phase0_work/scripts')
from explore_esch2 import parse

docs = parse(sys.argv[1])
page = [d for d in docs if d['head'].get('docType') == 'SCH_PAGE'][0]
state = {}  # id -> (header, body) 最后一条为准（后写覆盖；{} 为墓碑）
for h, b in page['recs']:
    state[(h['type'], h['id'])] = (h, b)
live = {k: v for k, v in state.items() if v[1]}
comps = {k[1]: v[1] for k, v in live.items() if k[0] == 'COMPONENT'}
wires = {k[1]: v[1] for k, v in live.items() if k[0] == 'WIRE'}
attrs = [v[1] for k, v in live.items() if k[0] == 'ATTR']
res = {}
for cid, c in comps.items():
    a = {x['key']: x.get('value') for x in attrs if x.get('parentId') == cid and x.get('key')}
    d = a.get('Designator')
    res[d] = {'partId': c.get('partId'), 'x': c.get('x'), 'y': c.get('y'),
              'Value': a.get('Value'), 'Supplier Part': a.get('Supplier Part'), 'Device': a.get('Device')}
nets = collections.Counter()
orphan = 0
for x in attrs:
    if x.get('key') == 'NET':
        if x.get('parentId') in wires:
            nets[x['value']] += 1
        else:
            orphan += 1
out = {'components': res, 'net_attr_counts': dict(nets), 'orphan_net_attrs': orphan,
       'live_wires': len(wires), 'live_components': len(comps)}
print(json.dumps(out, ensure_ascii=False, indent=1))
