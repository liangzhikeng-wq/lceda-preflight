"""规则层全链路计时：validate → open → (canvas: open doc+一致+网表+DRC) → 解析 → close。
用法: pipeline_timing.py <项目目录> ；每个项目跑 3 轮。只读（在复制目录上）。"""
import subprocess, time, json, sys, os
sys.path.insert(0, '/Users/yaopulife/项目分析/jlceda-ai-contest-2026/phase0_work/scripts')
from explore_esch2 import parse
B = '/Users/yaopulife/项目分析/jlceda-ai-contest-2026/phase0_work/'
proj = sys.argv[1]
js = B + 'scripts/canvas_probe.js'
esch = proj + '/sch/Schematic1/P1.esch2'

def run(a):
    t = time.time()
    p = subprocess.run(['lceda-pro'] + a, capture_output=True, text=True)
    return json.loads(p.stdout), int((time.time() - t) * 1000)

for rnd in range(3):
    T = {}
    v, T['validate'] = run(['format', 'validate', '--file', esch])
    o, T['open'] = run(['open', '--headless', '--path', proj + '/demo555.eprj3'])
    sid = o['value']['sessionId']
    c, T['canvas_invoke'] = run(['invoke', '--session', sid, '--code-file', js, '--timeout', '300000'])
    t = time.time(); docs = parse(esch); T['py_parse'] = int((time.time() - t) * 1000)
    _, T['close'] = run(['session', 'close', '--session', sid, '--destroy'])
    if 'value' not in c:
        print('INVOKE FAILED', json.dumps(c, ensure_ascii=False)[:500])
        run(['session', 'close', '--session', sid, '--destroy'])
        sys.exit(1)
    cv = c['value']
    n_comp = len(json.loads(cv['netlistJLCEDA'])['components'])
    T['total'] = sum(T.values())
    print(os.path.basename(proj), 'round', rnd + 1, 'components', n_comp, 'valid', v['value']['ok'], 'drc_items', len(cv['drc']), 'inner', cv['timingsMs'], 'wall_ms', T)
