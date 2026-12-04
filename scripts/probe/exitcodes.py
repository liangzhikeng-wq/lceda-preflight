"""测 lceda-pro 各情形的退出码与耗时（只读/本目录内）。"""
import subprocess, time, json
B = '/Users/yaopulife/项目分析/jlceda-ai-contest-2026/phase0_work/'
cases = {
    'validate_ok': ['format', 'validate', '--file', B + 'demo555/sch/Schematic1/P1.esch2'],
    'validate_broken': ['format', 'validate', '--file', B + 'broken/trunc_line.esch2'],
    'validate_missing_file': ['format', 'validate', '--file', B + 'broken/nope.esch2'],
    'doctor': ['doctor'],
    'mode_query': ['mode', 'query'],
    'session_list': ['session', 'list'],
    'unknown_flag': ['--version'],
    'mcp_help': ['--mcp', '--help'],
}
for k, a in cases.items():
    t = time.time()
    p = subprocess.run(['lceda-pro'] + a, capture_output=True, text=True)
    ms = int((time.time() - t) * 1000)
    out = p.stdout.strip()
    try:
        j = json.loads(out)
        brief = {'ok': j.get('ok'), 'err': (j.get('error') or {}).get('code'), 'inner_ok': (j.get('value') or {}).get('ok') if isinstance(j.get('value'), dict) else None}
    except Exception:
        brief = out[:160].replace('\n', ' ')
    print(k, 'exit=%d' % p.returncode, '%dms' % ms, brief)
