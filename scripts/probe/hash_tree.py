"""用法: hash_tree.py <dir> [--copy-to <dst>]  输出 {相对路径: sha256}，可选先复制整棵树。"""
import hashlib, json, os, shutil, sys

src = sys.argv[1]
if '--copy-to' in sys.argv:
    dst = sys.argv[sys.argv.index('--copy-to') + 1]
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
res = {}
for root, _, files in os.walk(src):
    for f in sorted(files):
        p = os.path.join(root, f)
        res[os.path.relpath(p, src)] = hashlib.sha256(open(p, 'rb').read()).hexdigest()
print(json.dumps(res, indent=1, sort_keys=True))
