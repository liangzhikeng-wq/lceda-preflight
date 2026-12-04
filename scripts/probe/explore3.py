import json, sys
sys.path.insert(0, '/Users/yaopulife/项目分析/jlceda-ai-contest-2026/phase0_work/scripts')
from explore_esch2 import parse
docs = parse(sys.argv[1])
for d in docs:
    if d['head'].get('docType') == 'DEVICE' and d['head'].get('uuid') == sys.argv[2]:
        print(json.dumps(d['head'], ensure_ascii=False)[:300])
        for h, b in d['recs'][:60]:
            print(h['type'], json.dumps(b, ensure_ascii=False)[:260])
