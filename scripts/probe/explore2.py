import json, sys
sys.path.insert(0, '/Users/yaopulife/项目分析/jlceda-ai-contest-2026/phase0_work/scripts')
from explore_esch2 import parse
docs = parse(sys.argv[1])
page = [d for d in docs if d['head'].get('docType') == 'SCH_PAGE'][0]
print(json.dumps(page['head'], ensure_ascii=False)[:400])
n = 0
for h, b in page['recs']:
    if h['type'] == 'ATTR' and b.get('key') == 'NET' and n < 3:
        n += 1
        print('NET', h, json.dumps(b, ensure_ascii=False)[:600])
n = 0
for h, b in page['recs']:
    if h['type'] == 'ATTR' and b.get('key') is None and n < 3:
        n += 1
        print('NONE', h, json.dumps(b, ensure_ascii=False)[:600])
# 一个 COMPONENT 的完整 ATTR 集合
comp_id = None
for h, b in page['recs']:
    if h['type'] == 'ATTR' and b.get('key') == 'Designator' and b.get('value') == 'U2':
        comp_id = b.get('parentId')
print('U2 parent', comp_id)
for h, b in page['recs']:
    if h['type'] == 'COMPONENT' and h['id'] == comp_id:
        print(h, json.dumps(b, ensure_ascii=False)[:700])
    if h['type'] == 'ATTR' and b.get('parentId') == comp_id:
        print('  ATTR', b.get('key'), '=', b.get('value'))
