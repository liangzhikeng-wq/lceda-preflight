"""造三种坏文件（只写到 phase0_work/broken/），用来测 format validate 与 open 的失败行为。"""
import os, shutil
B = '/Users/yaopulife/项目分析/jlceda-ai-contest-2026/phase0_work/'
src = B + 'demo555/sch/Schematic1/P1.esch2'
os.makedirs(B + 'broken', exist_ok=True)
lines = open(src, encoding='utf8').read().splitlines()
# 1) 某行 JSON 被截断
l1 = list(lines)
l1[1500] = l1[1500][:60]
open(B + 'broken/trunc_line.esch2', 'w', encoding='utf8').write('\n'.join(l1) + '\n')
# 2) 引用不存在的 parentId（把某 ATTR 的 parentId 改坏）
l2 = list(lines)
for i, ln in enumerate(l2):
    if '"key":"Designator"' in ln and '"R3"' in ln:
        l2[i] = ln.replace('"parentId":"', '"parentId":"dead', 1)
        break
open(B + 'broken/bad_parent.esch2', 'w', encoding='utf8').write('\n'.join(l2) + '\n')
# 3) 整个工程复制一份并把 .esch2 换成垃圾 → 测 open
dst = B + 'broken/proj_garbage'
if os.path.exists(dst):
    shutil.rmtree(dst)
shutil.copytree(B + 'demo555', dst)
open(dst + '/sch/Schematic1/P1.esch2', 'w').write('this is not a schematic\n')
print('ok')
