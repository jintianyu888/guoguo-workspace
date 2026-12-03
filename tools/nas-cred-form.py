import http.server, os, secrets, socket, sys, urllib.parse, pathlib
TOKEN = secrets.token_urlsafe(12)
OUT = pathlib.Path("/home/j/.nas-creds-ggbackup")
PORT = 18889
HTML = """<!doctype html><meta charset=utf-8><title>NAS 凭据录入</title>
<body style="font-family:system-ui;background:#111;color:#eee;display:flex;justify-content:center;padding-top:12vh">
<form method=POST action="/save?t=%s" style="background:#1b1b1b;padding:28px;border-radius:12px;width:360px">
<h3 style="margin:0 0 6px">群晖 NAS 凭据（一次性）</h3>
<p style="font-size:12px;color:#888;margin:0 0 16px">填 ggbackup 账号，提交后写入本机 600 文件并自动关闭窗口服务</p>
<input name=u value=ggbackup style="width:100%%;padding:9px;margin-bottom:10px;background:#0d0d0d;color:#eee;border:1px solid #333;border-radius:6px">
<input name=p type=password autocomplete=new-password placeholder="密码" required style="width:100%%;padding:9px;margin-bottom:16px;background:#0d0d0d;color:#eee;border:1px solid #333;border-radius:6px">
<button style="width:100%%;padding:11px;background:#c0392b;color:#fff;border:0;border-radius:6px;font-size:15px">保存</button>
</form></body>"""
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, body):
        b = body.encode(); self.send_response(code); self.send_header("Content-Type","text/html; charset=utf-8"); self.send_header("Content-Length",str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        self._send(200, HTML % TOKEN)
    def do_POST(self):
        if urllib.parse.urlparse(self.path).query != "t=" + TOKEN:
            return self._send(403, "token 无效")
        n = int(self.headers.get("Content-Length","0")); raw = self.rfile.read(n).decode()
        q = urllib.parse.parse_qs(raw); u = q.get("u",[""])[0]; p = q.get("p",[""])[0]
        if not p: return self._send(400, "密码为空")
        OUT.write_text(f"username={u}\npassword={p}\n"); os.chmod(OUT, 0o600)
        print("SAVED", u, len(p), flush=True)
        self._send(200, "<meta charset=utf-8><body style=\"font-family:system-ui;background:#111;color:#eee;padding-top:15vh;text-align:center\">✅ 已保存，窗口可关闭</body>")
        import threading; threading.Timer(3, lambda: os._exit(0)).start()
s = http.server.HTTPServer(("0.0.0.0", PORT), H)
open("/home/j/.openclaw/workspace/state/work/nas-cred-url.txt","w").write("http://192.168.1.108:%d/?t=%s" % (PORT, TOKEN)); print("READY", flush=True)
s.serve_forever()
