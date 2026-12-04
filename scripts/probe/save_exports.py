import json, base64, os
base = '/Users/yaopulife/项目分析/jlceda-ai-contest-2026/phase0_work'
d = json.load(open(base + '/_scratch/export_out.json'))['value']
os.makedirs(base + '/exports', exist_ok=True)
for k, x in d.items():
    if k == 'timingsMs' or 'b64' not in x:
        continue
    p = base + '/exports/' + x['name']
    open(p, 'wb').write(base64.b64decode(x['b64']))
    print(p, os.path.getsize(p))
