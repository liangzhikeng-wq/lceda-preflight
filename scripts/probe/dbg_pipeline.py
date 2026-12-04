import subprocess, json, sys
B = '/Users/yaopulife/项目分析/jlceda-ai-contest-2026/phase0_work/'
def run(a):
    p = subprocess.run(['lceda-pro'] + a, capture_output=True, text=True)
    return json.loads(p.stdout)
proj = B + 'demo555_fixed'
for variant in ('plain', 'timeout'):
    o = run(['open', '--headless', '--path', proj + '/demo555.eprj3'])
    sid = o['value']['sessionId']
    a = ['invoke', '--session', sid, '--code-file', B + 'scripts/canvas_probe.js']
    if variant == 'timeout':
        a += ['--timeout', '300000']
    c = run(a)
    print(variant, c.get('ok'), json.dumps(c.get('error'))[:200])
    run(['session', 'close', '--session', sid, '--destroy'])
