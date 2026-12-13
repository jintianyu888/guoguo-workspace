#!/usr/bin/env python3
"""key-intake-form.py — 一次性本地表单，录入外部 API key（不进聊天、不落明文日志）

用法: python3 tools/key-intake-form.py --name anthropic [--port 18891]
落盘: /home/j/.openclaw/.pending-key-<name>  (600)，录入后 3 秒自关
之后由 agent 用 openclaw models auth paste-api-key 写入 secret store 并删除临时文件。
"""
import argparse, http.server, os, secrets, pathlib, urllib.parse, threading

ap = argparse.ArgumentParser()
ap.add_argument("--name", required=True)
ap.add_argument("--port", type=int, default=18891)
ap.add_argument("--min-len", type=int, default=20)
a = ap.parse_args()
TOKEN = secrets.token_urlsafe(12)
OUT = pathlib.Path("/home/j/.openclaw/.pending-key-" + a.name)
HTML = """<!doctype html><meta charset=utf-8><title>API Key 录入</title>
<body style="font-family:system-ui;background:#111;color:#eee;display:flex;justify-content:center;padding-top:12vh">
<form method=POST action="/save?t=%s" style="background:#1b1b1b;padding:28px;border-radius:12px;width:420px">
<h3 style="margin:0 0 6px">%s API Key（一次性）</h3>
<p style="font-size:12px;color:#888;margin:0 0 16px">粘贴后写入本机 600 权限文件，保存即自动销毁页面；此 key 不会出现在聊天与日志里</p>
<textarea name=k rows=3 required style="width:100%%;padding:9px;background:#0d0d0d;color:#eee;border:1px solid #333;border-radius:6px;font-family:monospace"></textarea>
<button style="width:100%%;margin-top:14px;padding:11px;background:#2e7d32;color:#fff;border:0;border-radius:6px;font-size:15px">保存</button>
</form></body>"""

class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def _s(self, code, body):
        b = body.encode(); self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if urllib.parse.urlparse(self.path).path != "/":
            return self._s(404, "no")
        self._s(200, HTML % (TOKEN, a.name))
    def do_POST(self):
        if urllib.parse.urlparse(self.path).query != "t=" + TOKEN:
            return self._s(403, "token 无效")
        n = int(self.headers.get("Content-Length", "0"))
        k = urllib.parse.parse_qs(self.rfile.read(n).decode()).get("k", [""])[0].strip()
        if len(k) < a.min_len:
            return self._s(400, "key 太短")
        OUT.write_text(k + "\n"); os.chmod(OUT, 0o600)
        print("SAVED", a.name, len(k), flush=True)
        self._s(200, '<meta charset=utf-8><body style="font-family:system-ui;background:#111;color:#eee;padding-top:15vh;text-align:center">✅ 已保存，可关闭窗口</body>')
        threading.Timer(2, lambda: os._exit(0)).start()

s = http.server.HTTPServer(("0.0.0.0", a.port), H)
print("READY http://192.168.1.108:%d/?t=%s" % (a.port, TOKEN), flush=True)
s.serve_forever()
