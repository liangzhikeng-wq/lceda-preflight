"""G1 预演：直接解析 .esch2 得到的网络表 vs 客户端 sch_Netlist(Protel2) 的网表，比对 net → {REF-PIN}。
raw 侧：线段端点 + NET 属性；引脚坐标取自 Source API(getGeometry) 的 pins_dump.json。"""
import json, sys, re, collections
sys.path.insert(0, '/Users/yaopulife/项目分析/jlceda-ai-contest-2026/phase0_work/scripts')
from explore_esch2 import parse

esch, canvas_json, pins_json = sys.argv[1:4]
docs = parse(esch)
page = [d for d in docs if d['head'].get('docType') == 'SCH_PAGE'][0]
state = {}
for h, b in page['recs']:
    state[(h['type'], h['id'])] = b
wires_net = {}
for (t, i), b in state.items():
    if t == 'ATTR' and b and b.get('key') == 'NET':
        wires_net[b['parentId']] = b['value']
ends = collections.defaultdict(set)  # (x,y) -> {net}
for (t, i), b in state.items():
    if t == 'LINE' and b and b.get('lineGroup') in wires_net:
        n = wires_net[b['lineGroup']]
        ends[(b['startX'], b['startY'])].add(n)
        ends[(b['endX'], b['endY'])].add(n)
pins = json.load(open(pins_json))  # {ref: [{pinNumber,x,y}]}
raw = collections.defaultdict(set)
for ref, pl in pins.items():
    for p in pl:
        for n in ends.get((p['x'], p['y']), ()):
            raw[n].add('%s-%s' % (ref, p['pinNumber']))

txt = json.load(open(canvas_json))['value']['netlistProtel2']
cli = collections.defaultdict(set)
for m in re.finditer(r'\(\r?\n([^\r\n]+)\r?\n((?:[^\r\n]+\r?\n)+?)\)', txt):
    name = m.group(1).strip()
    for ln in m.group(2).splitlines():
        ln = ln.strip()
        if ln:
            cli[name].add(ln.split()[0])
# 比对
ok = True
allnets = sorted(set(raw) | set(cli))
rows = []
for n in allnets:
    r, c = raw.get(n, set()), cli.get(n, set())
    same = (r == c)
    ok &= same
    rows.append((n, len(r), len(c), 'OK' if same else 'DIFF raw-only=%s cli-only=%s' % (sorted(r - c), sorted(c - r))))
for r in rows:
    print(*r)
print('NETS raw=%d cli=%d  ALL_CONSISTENT=%s' % (len(raw), len(cli), ok))
print('PINS raw=%d cli=%d' % (sum(len(v) for v in raw.values()), sum(len(v) for v in cli.values())))
