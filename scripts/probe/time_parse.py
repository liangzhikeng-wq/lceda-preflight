import time, subprocess, sys
B = '/Users/yaopulife/项目分析/jlceda-ai-contest-2026/phase0_work/'
ts = []
for _ in range(5):
    t = time.time()
    subprocess.run(['python3', '-I', B + 'scripts/compare_nets.py', B + 'demo555/sch/Schematic1/P1.esch2', B + '_scratch/canvas_out2.json', B + '_scratch/pins_dump.json'], capture_output=True)
    ts.append(int((time.time() - t) * 1000))
print('python parse+nets+compare wall ms (incl. interpreter start):', ts)
sys.path.insert(0, B + 'scripts')
from explore_esch2 import parse
ts = []
for _ in range(5):
    t = time.time()
    parse(B + 'demo555/sch/Schematic1/P1.esch2')
    ts.append(round((time.time() - t) * 1000))
print('parse() only ms:', ts)
