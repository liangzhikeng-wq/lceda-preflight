"""对 lceda-pro --mcp stdio 做真实握手：initialize → tools/list，计时；全程 15 秒封顶后强杀。"""
import subprocess, json, time, threading, sys
t0 = time.time()
p = subprocess.Popen(['lceda-pro', '--mcp', 'stdio'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
lines = []
def rd():
    for ln in p.stdout:
        lines.append((int((time.time() - t0) * 1000), ln.strip()))
threading.Thread(target=rd, daemon=True).start()
def send(o):
    p.stdin.write(json.dumps(o) + '\n'); p.stdin.flush()
send({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2024-11-05', 'capabilities': {}, 'clientInfo': {'name': 'probe', 'version': '0'}}})
time.sleep(2)
send({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
send({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'})
deadline = time.time() + 12
while time.time() < deadline and not any('"id":2' in l or '"id": 2' in l for _, l in lines):
    time.sleep(0.2)
p.kill()
err = p.stderr.read()[:300]
for ms, l in lines:
    try:
        j = json.loads(l)
        if j.get('id') == 1:
            print(ms, 'initialize ->', json.dumps(j.get('result', j.get('error')), ensure_ascii=False)[:300])
        elif j.get('id') == 2:
            tools = j.get('result', {}).get('tools', [])
            print(ms, 'tools/list ->', len(tools), 'tools:', [t['name'] for t in tools][:30])
        else:
            print(ms, l[:200])
    except Exception:
        print(ms, 'RAW', l[:200])
print('stderr:', err)
