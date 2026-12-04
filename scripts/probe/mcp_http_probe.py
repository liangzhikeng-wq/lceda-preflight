"""lceda-pro --mcp http：本机 127.0.0.1:3039 + token，验证 401 与 initialize/tools/list；用完强杀。"""
import subprocess, time, json, urllib.request, urllib.error
t0 = time.time()
p = subprocess.Popen(['lceda-pro', '--mcp', 'http', '--host', '127.0.0.1', '--port', '3039', '--token', 'probe-token'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
def post(body, token):
    req = urllib.request.Request('http://127.0.0.1:3039/mcp', data=json.dumps(body).encode(), method='POST')
    req.add_header('Content-Type', 'application/json')
    req.add_header('Accept', 'application/json, text/event-stream')
    if token:
        req.add_header('Authorization', 'Bearer ' + token)
    try:
        r = urllib.request.urlopen(req, timeout=8)
        return r.status, r.read().decode()[:400]
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:200]
    except Exception as e:
        return None, repr(e)[:200]
res = {}
for _ in range(30):
    time.sleep(0.5)
    s, b = post({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'probe', 'version': '0'}}}, 'probe-token')
    if s is not None:
        res['init_with_token'] = (s, b, int((time.time() - t0) * 1000))
        break
res['no_token'] = post({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'}, None)
res['tools_list'] = post({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/list'}, 'probe-token')
p.kill()
for k, v in res.items():
    print(k, v)
