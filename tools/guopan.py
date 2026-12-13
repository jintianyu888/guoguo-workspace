#!/usr/bin/env python3
# guopan.py - 果盘：应用中心 + 局域网文件盘
import hashlib
import hmac
import http.server
import ipaddress
import json
import mimetypes
import os
import re
import shutil
import socketserver
import subprocess
import sys
import time
import urllib.parse
import uuid
import zipfile

ROOT = os.path.abspath(os.environ.get('GUOPAN_ROOT', '/mnt/d/果盘'))
PORT = int(os.environ.get('GUOPAN_PORT', '18080'))
APPS_DIR = os.path.join(ROOT, '应用')
ICON_DIR = os.path.join(APPS_DIR, 'icons')
INSTALL_ROOT = os.path.abspath(os.environ.get('GUOPAN_APPS', '/mnt/d/果盘应用'))
RECYCLE = os.path.join(ROOT, '.recycle')
CHUNK = 4 * 1024 * 1024
CMD = os.environ.get('GUOPAN_CMD') or (r'C:\Windows\System32\cmd.exe' if os.name == 'nt' else '/mnt/c/Windows/System32/cmd.exe')
PS = os.environ.get('GUOPAN_PS') or (r'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe' if os.name == 'nt' else '/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe')
RAISE_PS = os.environ.get('GUOPAN_RAISE_PS') or r'C:\Users\J\AppData\Local\GuoguoPanel\build\raise-window.ps1'
for d in (ROOT, RECYCLE, APPS_DIR, INSTALL_ROOT):
    os.makedirs(d, exist_ok=True)


def safe_rel(raw):
    raw = urllib.parse.unquote(raw or '').replace('\\', '/')
    parts = [p for p in raw.split('/') if p not in ('', '.')]
    if any(p == '..' or p == '.recycle' for p in parts):
        raise ValueError('bad path')
    clean = []
    for p in parts:
        p = re.sub(r'[<>:"|?*]', '_', p).strip().rstrip('.')
        if p:
            clean.append(p)
    return '/'.join(clean)


def safe_path(raw):
    rel = safe_rel(raw)
    p = os.path.abspath(os.path.join(ROOT, *rel.split('/'))) if rel else ROOT
    if p != ROOT and not p.startswith(ROOT + os.sep):
        raise ValueError('bad path')
    return p, rel


def win_path(p):
    # Translate /mnt/d/xx to a Windows drive path for launching native apps.
    m = re.match(r'^/mnt/([a-zA-Z])(/.*)?$', p)
    if not m:
        return p
    return m.group(1).upper() + ':' + (m.group(2) or '').replace('/', '\\')


def json_out(h, obj, code=200):
    data = json.dumps(obj, ensure_ascii=False).encode('utf-8')
    h.send_response(code)
    h.send_header('Content-Type', 'application/json; charset=utf-8')
    h.send_header('Content-Length', str(len(data)))
    h.send_header('Cache-Control', 'no-store')
    h.end_headers()
    h.wfile.write(data)


def read_json(h):
    n = int(h.headers.get('Content-Length', '0') or 0)
    if n <= 0 or n > 1024 * 1024:
        raise ValueError('bad body')
    return json.loads(h.rfile.read(n).decode('utf-8'))


def recycle(p, rel):
    stamp = time.strftime('%Y%m%d-%H%M%S')
    dst = os.path.join(RECYCLE, stamp, *rel.split('/')) if rel else os.path.join(RECYCLE, stamp, os.path.basename(p))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.move(p, dst)
    return dst


# ---------------- app catalog / install ----------------

def load_catalog():
    p = os.path.join(APPS_DIR, 'catalog.json')
    try:
        with open(p, encoding='utf-8') as f:
            d = json.load(f)
        apps = d.get('apps') or []
        apps.sort(key=lambda a: (a.get('order', 99), a.get('name', '')))
        return d, apps
    except Exception:
        return {'apps': []}, []


def find_app(app_id):
    _, apps = load_catalog()
    for a in apps:
        if a.get('id') == app_id:
            return a
    return None


def meta_path(app_id):
    return os.path.join(INSTALL_ROOT, app_id, '.guopan.json')


def read_meta(app_id):
    try:
        with open(meta_path(app_id), encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def file_sha256(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()


def zip_entry_name(info):
    name = info.filename
    if not (info.flag_bits & 0x800):
        raw = None
        try:
            raw = name.encode('cp437')
        except Exception:
            raw = None
        if raw is not None:
            for enc in ('utf-8', 'gbk'):
                try:
                    name = raw.decode(enc)
                    break
                except Exception:
                    continue
    return name


def extract_zip(pkg, dest):
    wrote = 0
    errors = []
    with zipfile.ZipFile(pkg) as z:
        for info in z.infolist():
            raw = zip_entry_name(info)
            name = raw.replace(chr(92), '/')
            isdir = info.is_dir() or raw.endswith(('/', chr(92)))
            parts = [x for x in name.split('/') if x not in ('', '.')]
            if not parts or any(x == '..' for x in parts):
                continue
            target = os.path.join(dest, *parts)
            if not os.path.abspath(target).startswith(os.path.abspath(dest) + os.sep):
                continue
            if isdir:
                if os.path.isfile(target):
                    try:
                        os.remove(target)
                    except Exception as e:
                        errors.append('%s: %s' % (name, e))
                        continue
                os.makedirs(target, exist_ok=True)
                continue
            if os.path.isdir(target):
                shutil.rmtree(target, ignore_errors=True)
            try:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with z.open(info) as src, open(target, 'wb') as out:
                    shutil.copyfileobj(src, out, 1024 * 1024)
                wrote += 1
            except Exception as e:
                errors.append('%s: %s' % (name, e))
    return wrote, errors


def kill_running(app):
    meta = read_meta(app['id'])
    if not meta:
        return
    exe = os.path.basename(meta.get('entryAbs') or meta.get('entry') or '')
    if not exe.lower().endswith('.exe'):
        return
    try:
        subprocess.run([CMD, '/c', 'taskkill', '/IM', exe, '/F'], capture_output=True, timeout=15)
    except Exception:
        pass


def install_app(app):
    if app.get('kind') == 'link':
        raise ValueError('这是网页应用，直接打开即可')
    pkg = os.path.join(APPS_DIR, os.path.basename(app.get('package', '')))
    if not os.path.isfile(pkg):
        raise ValueError('安装包不存在：%s' % app.get('package'))
    if app.get('sha256'):
        got = file_sha256(pkg)
        if got.lower() != app['sha256'].lower():
            raise ValueError('安装包校验失败（sha256 不一致）')
    dest = os.path.join(INSTALL_ROOT, app['id'])
    os.makedirs(dest, exist_ok=True)
    wrote, errors = extract_zip(pkg, dest)
    entry_rel = app.get('entry') or ''
    entry_abs = os.path.join(dest, *[x for x in entry_rel.replace('\\', '/').split('/') if x])
    if not os.path.isfile(entry_abs):
        raise ValueError('解压后找不到入口 %s（成功 %d 个文件）' % (entry_rel, wrote))
    meta = {
        'id': app['id'],
        'version': app.get('version', ''),
        'entry': entry_rel,
        'entryAbs': entry_abs,
        'installedAt': time.strftime('%Y-%m-%d %H:%M:%S'),
        'files': wrote,
    }
    with open(meta_path(app['id']), 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return meta, errors


def launch_app(app):
    meta = read_meta(app['id'])
    if not meta:
        raise ValueError('还没有安装')
    entry = meta.get('entryAbs') or os.path.join(INSTALL_ROOT, app['id'], app.get('entry', ''))
    if not os.path.isfile(entry):
        raise ValueError('程序文件不见了，请点更新重装')
    # 2026-12-12: 不能继承 WSL 的 cwd（cmd 报 UNC 不支持后落到 C:\Windows，
    # 便携程序按相对路径读 ini 就失败）。固定 cwd=/mnt/c 并显式给工作目录。
    wd = win_path(os.path.dirname(entry))
    subprocess.Popen([PS, '-NoProfile', '-Command',
                      "Start-Process -FilePath '%s' -WorkingDirectory '%s'" % (win_path(entry), wd)],
                     cwd=(os.environ.get('GUOPAN_LAUNCH_CWD') or ('C:\\' if os.name == 'nt' else '/mnt/c')), close_fds=True)
    return entry


def app_state(a):
    if a.get('kind') == 'link':
        return 'link', None
    meta = read_meta(a['id'])
    if not meta:
        return 'new', None
    cur = str(meta.get('version') or '')
    new = str(a.get('version') or '')
    if new and cur != new:
        return 'update', meta
    return 'installed', meta


def _icon_version(name):
    if not name:
        return 0
    try:
        return int(os.path.getmtime(os.path.join(ICON_DIR, os.path.basename(name))))
    except Exception:
        return 0


def apps_payload(h):
    d, apps = load_catalog()
    out = []
    for a in apps:
        st, meta = app_state(a)
        out.append({
            'id': a['id'],
            'name': a.get('name', a['id']),
            'version': a.get('version', ''),
            'desc': a.get('desc', ''),
            'size': a.get('size', 0),
            'icon': (a.get('icon') or ''),
            'iconV': _icon_version(a.get('icon') or ''),
            'accent': a.get('accent') or '#3ba7ff',
            'entry': a.get('entry', ''),
            'package': a.get('package', ''),
            'kind': a.get('kind') or 'portable',
            'url': a.get('url') or '',
            'webUrl': a.get('webUrl') or '',
            'state': st,
            'installedVersion': (meta or {}).get('version'),
            'installedAt': (meta or {}).get('installedAt'),
            'installUrl': '' if (a.get('kind') == 'link') else ('/d/' + urllib.parse.quote('应用/' + os.path.basename(a.get('package', '')))),
        })
    return {'ok': True, 'updated': d.get('updated'), 'apps': out, 'local': is_local(h), 'root': INSTALL_ROOT}


def is_local(h):
    try:
        q = urllib.parse.parse_qs(urllib.parse.urlparse(h.path).query)
        m = (q.get('mode') or [''])[0]
        if m == 'local':
            return True
        if m == 'lan':
            return False
    except Exception:
        pass
    host = ''
    try:
        host = (h.headers.get('Host') or '').rsplit(':', 1)[0].strip('[]').lower()
    except Exception:
        host = ''
    # 2026-12-13：Windows portproxy 把外机来源 IP 全 NAT 成 172.18.240.1，光看来源 IP 会把
    # B/C 机的浏览器误判成本机，导致「点 B 机上的造物，窗口开在 A 机」。
    # 本机动作（安装/启动）额外要求 Host 是回环地址。
    if host and host not in ('127.0.0.1', 'localhost', '::1'):
        return False
    addr = (h.client_address[0] or '').replace('::ffff:', '')
    if addr in ('127.0.0.1', '::1', 'localhost'):
        return True
    # Windows host reaches WSL through the WSL NAT gateway (172.16/12)
    try:
        ip = ipaddress.ip_address(addr)
        return ip.is_loopback or ip in ipaddress.ip_network('172.16.0.0/12')
    except ValueError:
        return False



# ---------------- auth (password unlock) ----------------
AUTH_FILE = os.path.expanduser(os.environ.get('GUOPAN_AUTH', '~/.openclaw/workspace/state/guopan-auth.json'))
# 2026-12-10: 一键免密开关（局域网自用；设置 GUOPAN_NO_AUTH=1 即跳过密码门）
NO_AUTH = (os.environ.get('GUOPAN_NO_AUTH', '') or '').strip().lower() in ('1', 'true', 'yes', 'on')


def _auth_load():
    try:
        with open(AUTH_FILE, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def _auth_save(d):
    os.makedirs(os.path.dirname(AUTH_FILE), exist_ok=True)
    tmp = AUTH_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f)
    os.replace(tmp, AUTH_FILE)


def _hash_pw(pw, salt):
    return hashlib.pbkdf2_hmac('sha256', pw.encode(), bytes.fromhex(salt), 200000).hex()


def _token(auth, days=30):
    exp = int(time.time() + days * 86400)
    sig = hmac.new(auth['secret'].encode(), ('ok|%d' % exp).encode(), hashlib.sha256).hexdigest()
    return '%d.%s' % (exp, sig)


def _token_ok(auth, tok):
    try:
        exp, sig = tok.split('.', 1)
        if int(exp) < time.time():
            return False
        want = hmac.new(auth['secret'].encode(), ('ok|%s' % exp).encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(want, sig)
    except Exception:
        return False


LOGIN_TPL = """<!doctype html><html lang=zh-CN><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>果盘</title>
<style>body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;
background:radial-gradient(900px 500px at 30% 0%,#16202c,#0a0e14);color:#e8eef6;
font:15px/1.6 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
.box{width:320px;background:#131a24;border:1px solid #1e2a38;border-radius:18px;padding:26px 24px}
h1{margin:0 0 4px;font-size:20px}.sub{color:#7d8ea3;font-size:12.5px;margin-bottom:16px}
input{width:100%;box-sizing:border-box;background:#0b1118;border:1px solid #243040;color:#e8eef6;
border-radius:10px;padding:10px 12px;font-size:14px;margin-bottom:10px}
button{width:100%;padding:11px;border:0;border-radius:10px;background:#2f7fe0;color:#fff;font-size:15px;cursor:pointer}
button:hover{background:#3b8df0}.err{color:#ff6b6b;font-size:12.5px;margin-bottom:8px}</style></head>
<body><form class="box" method="post" action="/login" accept-charset="utf-8">
<h1>果盘</h1><div class=sub>{{sub}}</div>{{err}}
<input type=password name=pw placeholder="{{ph}}" autofocus required>
{{extra}}
<button type=submit>{{btn}}</button></form></body></html>"""

class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *args):
        sys.stdout.write('%s %s\n' % (time.strftime('%H:%M:%S'), fmt % args))
        sys.stdout.flush()


    # ---------- auth ----------
    def _cookie(self, name):
        c = self.headers.get('Cookie', '')
        m = re.search(r'(?:^|;\s*)' + name + r'=([^;]+)', c)
        return m.group(1) if m else None

    def _auth_state(self):
        if NO_AUTH:
            return 'ok'
        a = _auth_load()
        if not a:
            return 'setup'
        tok = self._cookie('gp_auth')
        return 'ok' if tok and _token_ok(a, tok) else 'login'

    def login_page(self, state, err=''):
        errh = ('<div class=err>%s</div>' % err) if err else ''
        if state == 'setup':
            html = (LOGIN_TPL.replace('{{sub}}', '第一次使用，先设置一个密码')
                             .replace('{{ph}}', '设置密码（至少 4 位）')
                             .replace('{{extra}}', '<input type=password name=pw2 placeholder="再输一次" required>')
                             .replace('{{btn}}', '设置并进入').replace('{{err}}', errh))
        else:
            html = (LOGIN_TPL.replace('{{sub}}', '输入密码解锁').replace('{{ph}}', '密码')
                             .replace('{{extra}}', '').replace('{{btn}}', '解锁').replace('{{err}}', errh))
        html = html.replace('action="/login"', 'action="/login' + ('?setup=1' if state == 'setup' else '') + '"')
        body = html.encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_login(self, u, q=None):
        if q is None:
            n = int(self.headers.get('Content-Length', '0') or 0)
            raw = self.rfile.read(n).decode('utf-8', 'replace')
            q = urllib.parse.parse_qs(raw)
        pw = (q.get('pw', [''])[0] or '').strip()
        a = _auth_load()
        if not a:
            pw2 = (q.get('pw2', [''])[0] or '').strip()
            if len(pw) < 4:
                return self.login_page('setup', '密码至少 4 位')
            if pw != pw2:
                return self.login_page('setup', '两次输入不一致')
            salt = os.urandom(16).hex()
            a = {'salt': salt, 'hash': _hash_pw(pw, salt), 'secret': os.urandom(24).hex()}
            _auth_save(a)
        else:
            if not pw or _hash_pw(pw, a['salt']) != a['hash']:
                return self.login_page('login', '密码不对')
        tok = _token(a)
        self.send_response(303)
        self.send_header('Set-Cookie', 'gp_auth=%s; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax' % tok)
        self.send_header('Location', '/')
        self.send_header('Content-Length', '0')
        self.end_headers()

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        path = u.path
        if path == '/login':
            if NO_AUTH:
                self.send_response(303)
                self.send_header('Location', '/')
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
            q = urllib.parse.parse_qs(u.query)
            if (q.get('pw', [''])[0] or '').strip():
                return self.handle_login(u, q)
            return self.login_page(self._auth_state(), '')
        if not (path.startswith('/icons/') or path.startswith('/jikuang') or path == '/favicon.ico'):
            st = self._auth_state()
            if st != 'ok':
                return self.login_page(st if st == 'setup' else 'login', '')
        if path in ('/', '/index.html'):
            self.send_html()
        elif path == '/health':
            json_out(self, {'ok': True, 'root': ROOT, 'port': PORT})
        elif path in ('/favicon.ico', '/icon-192.png', '/icon-512.png'):
            fn = {'/favicon.ico': 'guopan.ico', '/icon-192.png': 'guopan-192.png', '/icon-512.png': 'guopan-512.png'}[path]
            self.asset(os.path.join(os.path.dirname(os.path.abspath(__file__)), fn))
        elif path.startswith('/icons/'):
            name = os.path.basename(urllib.parse.unquote(path[len('/icons/'):]))
            self.asset(os.path.join(ICON_DIR, name))
        elif path == '/api/apps':
            json_out(self, apps_payload(self))
        elif path == '/api/catalog':
            self.app_catalog()
        elif path == '/api/list':
            self.list_dir(u)
        elif path.startswith('/d/'):
            self.download(path[len('/d/'):])
        elif path.startswith('/jikuang'):
            self.proxy_jikuang(path)
        else:
            self.send_error(404)

    def proxy_jikuang(self, path):
        import urllib.request
        tgt = 'http://127.0.0.1:18892' + (path[len('/jikuang'):] or '/')
        body = None
        if self.command == 'POST':
            try:
                n = int(self.headers.get('Content-Length', '0') or 0)
                if 0 < n <= 65536:
                    body = self.rfile.read(n)
            except Exception:
                body = None
        req = urllib.request.Request(tgt, data=body, method=self.command)
        ct = self.headers.get('Content-Type')
        if ct:
            req.add_header('Content-Type', ct)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = resp.read()
                self.send_response(resp.status)
                self.send_header('Content-Type', resp.headers.get('Content-Type', 'application/json; charset=utf-8'))
                self.send_header('Content-Length', str(len(data)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(data)
        except Exception as ex:
            json_out(self, {'ok': False, 'error': str(ex)}, 502)

    def do_HEAD(self):
        u = urllib.parse.urlparse(self.path)
        if u.path.startswith('/d/'):
            self.download(u.path[len('/d/'):], head=True)
        elif u.path in ('/', '/index.html'):
            data = HTML.encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
        else:
            self.send_error(404)

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == '/login':
            return self.handle_login(u)
        if not u.path.startswith('/jikuang') and self._auth_state() != 'ok':
            return self.send_error(401)
        try:
            if u.path == '/api/apps/action':
                self.app_action()
            elif u.path == '/api/upload':
                self.upload(u)
            elif u.path == '/api/mkdir':
                self.mkdir()
            elif u.path == '/api/delete':
                self.delete()
            elif u.path == '/api/rename':
                self.rename()
            elif u.path.startswith('/jikuang'):
                self.proxy_jikuang(u.path)
            else:
                self.send_error(404)
        except ValueError as e:
            json_out(self, {'ok': False, 'error': str(e)}, 400)
        except Exception as e:
            json_out(self, {'ok': False, 'error': str(e)}, 500)

    def send_html(self):
        data = HTML.encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def asset(self, p):
        if not os.path.isfile(p):
            self.send_error(404)
            return
        data = open(p, 'rb').read()
        ext = os.path.splitext(p)[1].lower()
        ctype = {'.ico': 'image/x-icon', '.svg': 'image/svg+xml', '.png': 'image/png',
                 '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp',
                 '.gif': 'image/gif'}.get(ext, 'application/octet-stream')
        try:
            mtime = int(os.path.getmtime(p))
        except Exception:
            mtime = 0
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('ETag', '"%d-%d"' % (mtime, len(data)))
        self.end_headers()
        self.wfile.write(data)

    def app_catalog(self):
        p = os.path.join(APPS_DIR, 'catalog.json')
        try:
            with open(p, encoding='utf-8') as f:
                data = json.load(f)
        except Exception as e:
            json_out(self, {'ok': False, 'error': 'catalog unavailable: %s' % e}, 404)
            return
        json_out(self, data)

    def app_action(self):
        if not is_local(self):
            raise ValueError('只有本机可以安装，其他设备请点下载')
        d = read_json(self)
        app = find_app(d.get('id') or '')
        if not app:
            raise ValueError('没有这个应用')
        action = d.get('action') or 'install'
        if action == 'open':
            entry = launch_app(app)
            try:
                pat = app.get('windowTitle') or app.get('name') or ''
                subprocess.Popen([PS, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', RAISE_PS, '-Pattern', pat, '-Exclude', '果盘'], close_fds=True)
            except Exception:
                pass
            json_out(self, {'ok': True, 'launched': win_path(entry)})
            return
        if action in ('install', 'update'):
            kill_running(app)
        meta, errors = install_app(app)
        if action == 'update':
            json_out(self, {'ok': True, 'state': 'installed', 'meta': meta, 'warnings': errors})
            return
        entry = launch_app(app)
        json_out(self, {'ok': True, 'state': 'installed', 'meta': meta, 'launched': win_path(entry), 'warnings': errors})

    def list_dir(self, u):
        q = urllib.parse.parse_qs(u.query)
        rel = q.get('path', [''])[0]
        p, rel = safe_path(rel)
        if not os.path.isdir(p):
            json_out(self, {'ok': False, 'error': 'not a directory'}, 404)
            return
        items = []
        with os.scandir(p) as it:
            for e in it:
                if e.name.startswith('.upload-') or e.name == '.recycle':
                    continue
                try:
                    st = e.stat()
                    isdir = e.is_dir()
                    items.append({
                        'name': e.name,
                        'path': (rel + '/' + e.name).strip('/'),
                        'dir': bool(isdir),
                        'size': 0 if isdir else st.st_size,
                        'mtime': int(st.st_mtime),
                    })
                except OSError:
                    pass
        items.sort(key=lambda x: (0 if x['dir'] else 1, x['name'].lower()))
        try:
            du = shutil.disk_usage(ROOT)
            free, total = du.free, du.total
        except OSError:
            free, total = 0, 0
        json_out(self, {'ok': True, 'path': rel, 'items': items, 'free': free, 'total': total})

    def download(self, raw, head=False):
        p, rel = safe_path(raw)
        if not os.path.isfile(p):
            self.send_error(404)
            return
        size = os.path.getsize(p)
        ctype = mimetypes.guess_type(p)[0] or 'application/octet-stream'
        start, end = 0, size - 1
        rng = self.headers.get('Range', '')
        if rng:
            m = re.match(r'bytes=(\d*)-(\d*)', rng)
            if m:
                if m.group(1):
                    start = int(m.group(1))
                if m.group(2):
                    end = min(int(m.group(2)), size - 1)
                if not m.group(1) and m.group(2):
                    n = int(m.group(2))
                    start = max(0, size - n)
                    end = size - 1
                if start > end or start >= size:
                    self.send_response(416)
                    self.send_header('Content-Range', 'bytes */%d' % size)
                    self.end_headers()
                    return
                self.send_response(206)
                self.send_header('Content-Range', 'bytes %d-%d/%d' % (start, end, size))
        else:
            self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(max(0, end - start + 1)))
        self.send_header('Accept-Ranges', 'bytes')
        disp = 'attachment' if p.lower().endswith(('.zip', '.exe', '.msi', '.7z')) else 'inline'
        self.send_header('Content-Disposition', disp + "; filename*=UTF-8''" + urllib.parse.quote(os.path.basename(p)))
        self.end_headers()
        if head:
            return
        with open(p, 'rb') as f:
            left = end - start + 1
            f.seek(start)
            while left > 0:
                buf = f.read(min(CHUNK, left))
                if not buf:
                    break
                try:
                    self.wfile.write(buf)
                except (BrokenPipeError, ConnectionResetError):
                    return
                left -= len(buf)

    def upload(self, u):
        q = urllib.parse.parse_qs(u.query)
        base = safe_rel(q.get('path', [''])[0])
        name = urllib.parse.unquote(q.get('name', [''])[0]).replace('\\', '/').split('/')[-1]
        relq = q.get('rel', [''])[0]
        if relq:
            rel = safe_rel(relq)
        else:
            rel = (base + '/' + name).strip('/') if name else base
        if not rel:
            raise ValueError('empty filename')
        dst = os.path.join(ROOT, *rel.split('/'))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        n = int(self.headers.get('Content-Length', '0') or 0)
        if n <= 0:
            raise ValueError('empty body')
        tmp = dst + '.upload-' + uuid.uuid4().hex + '.part'
        got = 0
        try:
            with open(tmp, 'wb') as out:
                while got < n:
                    buf = self.rfile.read(min(CHUNK, n - got))
                    if not buf:
                        break
                    out.write(buf)
                    got += len(buf)
            if got != n:
                raise ValueError('short upload')
            if os.path.exists(dst):
                recycle(dst, rel)
            os.replace(tmp, dst)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        json_out(self, {'ok': True, 'path': rel, 'size': got})

    def mkdir(self):
        d = read_json(self)
        p, _ = safe_path(d.get('path', ''))
        name = safe_rel(d.get('name', ''))
        if not name or '/' in name:
            raise ValueError('bad folder name')
        dst = os.path.join(p, name)
        os.makedirs(dst, exist_ok=True)
        json_out(self, {'ok': True, 'path': os.path.relpath(dst, ROOT).replace(os.sep, '/')})

    def delete(self):
        d = read_json(self)
        p, rel = safe_path(d.get('path', ''))
        if p == ROOT:
            raise ValueError('cannot delete root')
        if not os.path.exists(p):
            raise ValueError('not found')
        dst = recycle(p, rel)
        json_out(self, {'ok': True, 'recycled': os.path.relpath(dst, ROOT).replace(os.sep, '/')})

    def rename(self):
        d = read_json(self)
        p, rel = safe_path(d.get('path', ''))
        newname = safe_rel(d.get('name', ''))
        if not newname or '/' in newname or p == ROOT:
            raise ValueError('bad name')
        dst = os.path.join(os.path.dirname(p), newname)
        if os.path.exists(dst):
            raise ValueError('target exists')
        os.rename(p, dst)
        json_out(self, {'ok': True, 'path': os.path.relpath(dst, ROOT).replace(os.sep, '/')})


HTML = r'''<!doctype html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>果盘</title>
<link rel="icon" href="/favicon.ico">
<style>
:root{--bg:#080d16;--card:rgba(19,31,48,.72);--line:rgba(120,170,220,.14);--text:#e9f3ff;--sub:#8ba7c2;--accent:#3ba7ff}
*{box-sizing:border-box}
html,body{margin:0;min-height:100%}
body{background:var(--bg);color:var(--text);font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif;overflow-x:hidden}
body:before,body:after{content:"";position:fixed;border-radius:50%;filter:blur(90px);opacity:.5;pointer-events:none;z-index:0}
body:before{width:620px;height:620px;left:-180px;top:-220px;background:radial-gradient(circle,#12507f,transparent 70%)}
body:after{width:560px;height:560px;right:-160px;top:180px;background:radial-gradient(circle,#3a2470,transparent 70%)}
.wrap{position:relative;z-index:1;max-width:1180px;margin:0 auto;padding:26px 20px 60px}
header{display:flex;align-items:center;gap:14px;margin-bottom:22px}
.logoimg{width:54px;height:54px;border-radius:16px;box-shadow:0 10px 30px rgba(0,80,160,.35)}
h1{font-size:24px;margin:0;letter-spacing:3px}
.sub{color:var(--sub);font-size:12.5px;margin-top:1px}
.right{margin-left:auto;display:flex;align-items:center;gap:10px}
.pill{font-size:12px;padding:7px 12px;border-radius:99px;border:1px solid rgba(80,220,160,.28);background:rgba(50,200,140,.1);color:#8ef0c4;white-space:nowrap}
.pill.lan{border-color:rgba(120,170,220,.3);background:rgba(90,150,220,.1);color:#9fc6e8}
.tabs{display:flex;gap:6px;margin:0 0 20px;padding:5px;border-radius:14px;background:rgba(16,26,40,.7);border:1px solid var(--line);width:max-content}
.tab{border:0;background:transparent;color:var(--sub);padding:8px 20px;border-radius:10px;font-size:14px;cursor:pointer;transition:.18s}
.tab.on{background:linear-gradient(180deg,rgba(59,167,255,.24),rgba(59,167,255,.12));color:#dcefff;box-shadow:0 4px 18px rgba(30,120,220,.22) inset}
.hero{display:flex;align-items:flex-end;gap:16px;margin-bottom:16px}
.hero h2{font-size:17px;margin:0;font-weight:700;letter-spacing:.5px}
.hero p{margin:3px 0 0;color:var(--sub);font-size:12.5px}
.hero .sp{margin-left:auto}
button.btn{border:1px solid var(--line);background:rgba(31,48,70,.8);color:var(--text);border-radius:11px;padding:9px 16px;font-size:13.5px;cursor:pointer;transition:.18s}
button.btn:hover{background:rgba(43,68,98,.9);transform:translateY(-1px)}
button.btn.primary{background:linear-gradient(180deg,#3ba7ff,#2478d6);border-color:transparent;color:#04101f;font-weight:700;box-shadow:0 8px 24px rgba(40,130,230,.32)}
button.btn.primary:hover{filter:brightness(1.08)}
button.btn:disabled{opacity:.4;cursor:default;transform:none}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(270px,1fr));gap:18px}
.card{position:relative;display:flex;flex-direction:column;gap:16px;padding:22px 20px 18px;border-radius:20px;background:linear-gradient(180deg,rgba(24,38,58,.82),rgba(14,23,37,.9));border:1px solid var(--line);cursor:pointer;transition:transform .2s,box-shadow .2s,border-color .2s;overflow:hidden}
.card:before{content:"";position:absolute;inset:-1px;background:radial-gradient(360px 120px at 20% 0,var(--a,#3ba7ff),transparent 70%);opacity:.13;pointer-events:none}
.card:hover{transform:translateY(-4px);border-color:rgba(120,180,240,.35);box-shadow:0 18px 40px rgba(0,0,0,.42)}
.card:active{transform:translateY(-1px)}
.card .top{display:flex;align-items:center;gap:14px}
.iconbox{width:78px;height:78px;border-radius:22px;overflow:hidden;flex:0 0 78px;background:#0c1624;box-shadow:0 10px 24px rgba(0,0,0,.35),inset 0 0 0 1px rgba(255,255,255,.07)}
.iconbox img{width:100%;height:100%;display:block;object-fit:cover}
.card .nm{font-size:19px;font-weight:700;letter-spacing:1px;display:flex;align-items:baseline;gap:8px}
.card .ver{font-size:11px;color:var(--sub);font-weight:500;letter-spacing:0}
.card .ds{color:var(--sub);font-size:12.5px;margin-top:2px;min-height:19px}
.card .bottom{display:flex;align-items:center;gap:8px;padding-top:4px}
.chip{font-size:11.5px;padding:4px 10px;border-radius:99px;border:1px solid rgba(140,160,190,.24);color:#9db4cc;background:rgba(120,150,190,.08)}
.chip.ok{border-color:rgba(70,220,150,.3);background:rgba(50,200,140,.1);color:#84e8bb}
.chip.up{border-color:rgba(240,180,70,.36);background:rgba(240,180,70,.12);color:#f4cd7c}
.card .go{margin-left:auto;font-size:13px;font-weight:700;color:var(--a,#3ba7ff);display:flex;align-items:center;gap:5px}
.card .go .arr{transition:transform .2s}
.card:hover .go .arr{transform:translateX(3px)}
.card.busy{pointer-events:none;opacity:.75}
.card .dl{margin-left:8px;font-size:12px;color:#8fd0ff;text-decoration:none;border:1px solid rgba(110,180,240,.35);padding:3px 9px;border-radius:8px}
.spin{width:14px;height:14px;border:2px solid rgba(255,255,255,.22);border-top-color:var(--a,#3ba7ff);border-radius:50%;animation:sp .8s linear infinite;display:inline-block;vertical-align:-2px}
@keyframes sp{to{transform:rotate(360deg)}}
.empty{color:var(--sub);text-align:center;padding:60px 0}
footer{color:#5f7891;font-size:12px;line-height:1.9;margin-top:34px;border-top:1px solid rgba(90,140,190,.12);padding-top:16px}
footer b{color:#93b4cf;font-weight:600}
/* files */
#filesView .toolbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:12px}
#filesView .free{margin-left:auto;color:var(--sub);font-size:12px}
.crumb{display:flex;flex-wrap:wrap;gap:3px;align-items:center;margin:8px 0 10px;font-size:13.5px;color:#b9d3e3}
.crumb span{cursor:pointer;padding:3px 7px;border-radius:7px}
.crumb span:hover{background:rgba(70,130,190,.18)}
.crumb b{color:#5c7f96;font-weight:400}
.drop{border:1.5px dashed rgba(110,170,230,.35);border-radius:14px;padding:16px;text-align:center;color:#8fb4ce;margin:4px 0 12px;transition:.15s}
.drop.hot{border-color:#3ba7ff;background:rgba(59,167,255,.08);color:#bfe2ff}
.list{display:flex;flex-direction:column;gap:2px}
.row{display:grid;grid-template-columns:28px 1fr 92px 128px 112px;gap:8px;align-items:center;padding:9px 8px;border-radius:9px}
.row:hover{background:rgba(40,70,105,.35)}
.ico{font-size:18px;text-align:center}
.name{min-width:0;color:#e8f2f8;text-decoration:none;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.name.dir{color:#8ed8ff;cursor:pointer}
.meta{color:#7f9fb3;font-size:12px;text-align:right}
.act{display:flex;gap:4px;justify-content:flex-end}
.act button{padding:4px 8px;font-size:12px;background:transparent;border-color:transparent;white-space:nowrap}
.act button:hover{background:rgba(50,100,150,.4)}
#queuecard{margin-top:14px;padding:14px;border:1px solid var(--line);border-radius:14px;display:none}
#queuecard h2{font-size:13px;color:#b9d3e3;margin:0 0 8px}
.q{display:grid;grid-template-columns:1fr 150px;gap:8px;align-items:center;padding:5px 0;font-size:13px}
.q .bar{height:6px;background:#173049;border-radius:99px;overflow:hidden;margin-top:4px}
.q .bar i{display:block;height:100%;width:0;background:linear-gradient(90deg,#3ba7ff,#8ed8ff)}
.q .st{font-size:11px;color:var(--sub)}
#toast{position:fixed;left:50%;bottom:28px;transform:translate(-50%,20px);opacity:0;pointer-events:none;background:rgba(12,24,38,.96);border:1px solid rgba(110,180,240,.35);color:#dcefff;padding:11px 18px;border-radius:12px;font-size:13.5px;box-shadow:0 14px 40px rgba(0,0,0,.45);transition:.25s;z-index:99;max-width:80vw}
#toast.on{opacity:1;transform:translate(-50%,0)}
@media(max-width:640px){.grid{grid-template-columns:1fr}.wrap{padding:18px 14px 44px}h1{font-size:21px}.row{grid-template-columns:24px 1fr 74px 64px}.meta.mtime{display:none}.hero{flex-wrap:wrap}}
#ewrap{position:fixed;inset:0;background:#0b0d10;display:none;z-index:99}
#ewrap.on{display:flex;flex-direction:column}
#ewrap .ebar{height:44px;display:flex;align-items:center;gap:10px;padding:0 14px;background:#12151a;border-bottom:1px solid #232a33;color:#cfd6de;font:14px system-ui}
#ewrap .ebar b{font-weight:600}
#ewrap .ebar span{color:#6d7681;font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:60vw}
#ewrap .ebar button{margin-left:auto;background:#1b2027;border:1px solid #2a323c;color:#cfd6de;border-radius:8px;padding:6px 14px;cursor:pointer}
#ewrap iframe{flex:1;border:0;width:100%;background:#0b0d10}
</style>
</head>
<body>
<div class="wrap">
<header>
  <img class="logoimg" src="/icon-512.png" alt="">
  <div><h1>果盘</h1><div class="sub">点图标就装好 · 自动下载与更新</div></div>
  <div class="right"><button class="btn" id="refresh">刷新</button></div>
</header>

<div class="tabs">
  <button class="tab on" data-view="apps">应用</button>
  <button class="tab" data-view="files">文件盘</button>
</div>

<main id="appsView">
  <div class="hero">
    <div><h2>我的应用</h2><p id="appSum">读取中…</p></div>
    <div class="sp"></div>
  </div>
  <div class="grid" id="grid"></div>
</main>

<main id="filesView" hidden>
  <div class="toolbar">
    <button class="btn primary" id="up">上传文件</button>
    <button class="btn" id="updir">上传文件夹</button>
    <button class="btn" id="mkdir">新建文件夹</button>
    <button class="btn" id="copy">复制地址</button>
    <span class="free" id="free"></span>
  </div>
  <div class="crumb" id="crumb"></div>
  <div class="drop" id="drop">把文件拖到这里，或点「上传文件」</div>
  <div class="list" id="list"></div>
  <div id="queuecard"><h2>上传中 <span id="qsum"></span></h2><div id="queue"></div></div>
</main>

<footer>
  同一局域网打开 <b id="addr"></b> 就能用。<br>
  大文件/整目录走资源管理器更快：<b>\\192.168.1.108\D\果盘</b>
</footer>
</div>
<div id="toast"></div>
<input type="file" id="file" multiple style="display:none">
<input type="file" id="dir" webkitdirectory directory multiple style="display:none">
<script>
var $=function(id){return document.getElementById(id)};
var APPS=[];var LOCAL=false;var HELPER=(location.port==='18890'||location.port==='18891');
var LOCALMODE=/[?&]mode=local(&|$)/.test(location.search)||location.hostname==='127.0.0.1'||location.hostname==='localhost';
var PROBED=null;
function probeLocal(cb){
  var img=new Image(),done=false;
  var fin=function(ok){if(done)return;done=true;cb(ok)};
  var t=setTimeout(function(){fin(false)},1200);
  img.onload=function(){clearTimeout(t);fin(true)};
  img.onerror=function(){clearTimeout(t);fin(false)};
  img.src='http://localhost:18888/icon-192.png?probe='+Date.now();
}
function human(n){if(!n)return '0 B';var u=['B','KB','MB','GB','TB'],i=0,x=n;while(x>=1024&&i<u.length-1){x/=1024;i++}return (i?x.toFixed(x>=10?0:1):x)+' '+u[i]}
function toast(t){var e=$('toast');e.textContent=t;e.classList.add('on');clearTimeout(e._t);e._t=setTimeout(function(){e.classList.remove('on')},2600)}
function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})}

function loadApps(){
  $('appSum').textContent='读取中…';
  fetch('/api/apps'+location.search,{cache:'no-store'}).then(function(r){return r.json()}).then(function(d){
    if(!d.ok) throw new Error(d.error||'读取失败');
    APPS=d.apps||[];LOCAL=HELPER||(!!d.local&&(LOCALMODE||PROBED===true||!/[?&]mode=lan(&|$)/.test(location.search)));
    if(HELPER){
      return fetch('/local/state',{cache:'no-store'}).then(function(r){return r.json()}).then(function(m){
        APPS.forEach(function(a){var v=m[a.id];if(v)a.state=(v===a.version?'installed':'update');});
        renderApps();
      }).catch(function(){renderApps();});
    }
    renderApps();
  }).catch(function(e){$('appSum').textContent='连不上果盘服务：'+e.message;$('grid').innerHTML='';});
}
function qs(o){return Object.keys(o).map(function(k){return k+'='+encodeURIComponent(o[k]==null?'':o[k])}).join('&')}
function act(a,action){
  if(HELPER) return fetch('/local/app?'+qs({id:a.id,url:a.installUrl,entry:a.entry,version:a.version,name:a.name,launch:1}),{cache:'no-store'}).then(function(r){return r.json()});
  return fetch('/api/apps/action'+location.search,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:a.id,action:action})}).then(function(r){return r.json()});
}
function actionLabel(a){
  if(a.webUrl) return '打开';
  if(a.kind==='link') return '打开';
  if(!LOCAL && a.installUrl) return a.state==='new'?'安装并打开':'打开';
  if(a.state==='new') return LOCAL?'安装':'下载';
  if(a.state==='update') return LOCAL?'自动更新':'下载新版';
  return LOCAL?'打开':'下载';
}
function chip(a){
  if(a.kind==='link') return ['网页','ok'];
  if(a.state==='new') return ['未安装',''];
  if(a.state==='update') return ['自动更新到 v'+a.version,'up'];
  return ['已安装','ok'];
}
function renderApps(){
  var g=$('grid');g.innerHTML='';
  var upd=0;
  APPS.forEach(function(a){
    if(a.state==='update') upd++;
    var c=chip(a);
    var card=document.createElement('div');card.className='card';card.dataset.id=a.id;card.style.setProperty('--a',a.accent||'#3ba7ff');
    card.innerHTML='<div class="top"><div class="iconbox"><img src="/icons/'+encodeURIComponent(a.icon||'')+(a.iconV?('?v='+a.iconV):'')+'" onerror="this.style.opacity=0"></div>'+
      '<div><div class="nm">'+esc(a.name)+(a.version?'<span class="ver">v'+esc(a.version)+'</span>':'')+'</div></div></div>'+
      '<div class="bottom"><span class="chip '+c[1]+'">'+esc(c[0])+'</span><span class="go">'+esc(actionLabel(a))+'<span class="arr">›</span></span>'+((LOCAL||a.kind==='link')?'':'<a class="dl" href="'+a.installUrl+'" download>下载</a>')+'</div>';
    card.onclick=function(){ runApp(a,card); };
    g.appendChild(card);
  });
  var n=APPS.length,installed=APPS.filter(function(a){return a.kind!=='link'&&a.state!=='new'}).length;
  $('appSum').textContent=n+' 个应用 · 已安装 '+installed+(upd?' · '+upd+' 个可更新':'')+' · v2';
  var todo=APPS.filter(function(a){return a.id!=='guopan' && a.kind!=='link' && a.state!=='installed'});
  if(LOCAL&&todo.length&&!AUTO){setTimeout(function(){autoUpdate(todo)},HELPER?1500:0)}
}
function openEmbed(a){
  var w=document.getElementById('ewrap');
  if(!w){
    w=document.createElement('div'); w.id='ewrap';
    w.innerHTML='<div class="ebar"><b>'+esc(a.name)+'</b><span></span><button type="button">关闭</button></div><iframe allow="fullscreen"></iframe>';
    document.body.appendChild(w);
    w.querySelector('button').onclick=closeEmbed;
  }
  w.querySelector('.ebar span').textContent=a.webUrl||'';
  w.querySelector('iframe').src=a.webUrl;
  w.classList.add('on');
  return w;
}
function closeEmbed(){var w=document.getElementById('ewrap');if(!w)return;w.classList.remove('on');var f=w.querySelector('iframe');if(f)f.src='about:blank';}
function runApp(a,card){
  if(a.webUrl){openEmbed(a);toast('已打开 '+a.name);return;}
  if(a.kind==='link'){
    window.open(a.url,'_blank','noopener');
    toast('已打开 '+a.name);
    return;
  }
  if(!LOCAL){
    if(!a.installUrl){ toast('这个应用只能在果盘本机打开'); return; }
    var u=location.origin+a.installUrl;
    var link='guopan:open?'+qs({id:a.id,name:a.name||'',url:u,entry:a.entry||''});
    try{ location.href=link; }catch(e){}
    toast('正在本机打开 '+a.name+'（首次会问是否允许，点“允许”）');
    return;
  }
  if(a.state==='installed'){openApp(a,card);return;}
  installApp(a,card);
}
function busy(card,text){
  card.classList.add('busy');
  var go=card.querySelector('.go');if(go)go.innerHTML='<span class="spin"></span> '+text;
}
function openApp(a,card){
  busy(card,'启动中');
  act(a,'open')
   .then(function(d){
     card.classList.remove('busy');
     if(!d.ok) throw new Error(d.error||'启动失败');
     card.querySelector('.go').innerHTML='已启动 <span class="arr">›</span>';
     setTimeout(renderApps,1800);
   }).catch(function(e){card.classList.remove('busy');toast(e.message);renderApps();});
}
function installApp(a,card){
  busy(card,a.state==='new'?'下载安装中':'更新中');
  act(a,'install')
   .then(function(d){
     card.classList.remove('busy');
     if(!d.ok) throw new Error(d.error||'安装失败');
     toast(a.name+' '+(a.state==='new'?'装好了，已启动':'已更新，已启动'));
     loadApps();
   }).catch(function(e){card.classList.remove('busy');toast(e.message);renderApps();});
}
var AUTO=false;
function autoUpdate(list){
  if(AUTO||!LOCAL||!list.length)return;
  AUTO=true;
  var done=0,i=0;
  function next(){
    if(i>=list.length){AUTO=false;if(done&&!HELPER)toast('已自动装好/更新 '+done+' 个应用');loadApps();return;}
    var a=list[i++];
    if(a.id==='guopan'){next();return;}
    act(a,'install')
     .then(function(d){if(d&&d.ok)done++;setTimeout(next,300)})
     .catch(function(){setTimeout(next,300)});
  }
  next();
}
$('refresh').onclick=function(){loadApps();if(!$('filesView').hidden)loadDir(path)};

/* tabs */
document.querySelectorAll('.tab').forEach(function(t){
  t.onclick=function(){
    document.querySelectorAll('.tab').forEach(function(x){x.classList.remove('on')});
    t.classList.add('on');
    var v=t.getAttribute('data-view');
    $('appsView').hidden=(v!=='apps');
    $('filesView').hidden=(v!=='files');
    if(v==='files'&&!path)loadDir('');
  };
});

/* ---------- files ---------- */
var path='';var queue=[];var active=0;var done=0;var total=0;var failed=0;
function when(t){var d=new Date(t*1000);return d.toLocaleString('zh-CN',{hour12:false})}
function encPath(p){return encodeURIComponent(p)}
function loadDir(p){
  path=p||'';
  fetch('/api/list?path='+encPath(path)).then(function(r){return r.json()}).then(function(d){
    if(!d.ok) throw new Error(d.error||'读取失败');
    $('free').textContent='剩余 '+human(d.free)+' / '+human(d.total);
    renderCrumb();renderList(d.items);
  }).catch(function(e){$('list').innerHTML='<div class="empty">'+esc(e.message)+'</div>'});
}
function renderCrumb(){
  var c=$('crumb');c.innerHTML='';
  var root=document.createElement('span');root.textContent='果盘';root.onclick=function(){loadDir('')};c.appendChild(root);
  var parts=path?path.split('/'):[];var acc='';
  parts.forEach(function(p){
    acc=acc?acc+'/'+p:p;
    var b=document.createElement('b');b.textContent='/';c.appendChild(b);
    var s=document.createElement('span');s.textContent=p;var t=acc;s.onclick=function(){loadDir(t)};c.appendChild(s);
  });
}
function renderList(items){
  var box=$('list');box.innerHTML='';
  if(!items.length){box.innerHTML='<div class="empty">空目录，拖文件进来吧</div>';return;}
  items.forEach(function(it){
    var row=document.createElement('div');row.className='row';
    var ico=document.createElement('div');ico.className='ico';ico.textContent=it.dir?'📁':'📄';
    var a=document.createElement('a');a.className='name'+(it.dir?' dir':'');a.textContent=it.name;
    if(it.dir){a.href='#';a.onclick=function(e){e.preventDefault();loadDir(it.path)}}
    else{a.href='/d/'+encPath(it.path);a.download=it.name}
    var size=document.createElement('div');size.className='meta';size.textContent=it.dir?'文件夹':human(it.size);
    var mt=document.createElement('div');mt.className='meta mtime';mt.textContent=when(it.mtime);
    var act=document.createElement('div');act.className='act';
    if(!it.dir){var dl=document.createElement('button');dl.textContent='下载';dl.onclick=function(){location.href='/d/'+encPath(it.path)};act.appendChild(dl)}
    var del=document.createElement('button');del.textContent='删除';del.onclick=function(){removeItem(it)};act.appendChild(del);
    row.appendChild(ico);row.appendChild(a);row.appendChild(size);row.appendChild(mt);row.appendChild(act);
    box.appendChild(row);
  });
}
function removeItem(it){
  if(!confirm('把「'+it.name+'」移到回收站？'))return;
  fetch('/api/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({path:it.path})})
   .then(function(r){return r.json()}).then(function(d){if(!d.ok)alert(d.error||'删除失败');loadDir(path)});
}
function mkdir(){
  var name=prompt('新文件夹名字');if(!name)return;
  fetch('/api/mkdir',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({path:path,name:name})})
   .then(function(r){return r.json()}).then(function(d){if(!d.ok)alert(d.error||'创建失败');loadDir(path)});
}
function enqueue(files){
  for(var i=0;i<files.length;i++){queue.push({file:files[i],rel:files[i].webkitRelativePath||''})}
  total+=files.length;$('queuecard').style.display='block';pump();
}
function pump(){
  while(active<2&&queue.length){start(queue.shift())}
  if(active===0&&queue.length===0){$('qsum').textContent='完成 '+done+' / '+total+(failed?'，失败 '+failed:'')}
}
function start(item){
  active++;var f=item.file;
  var q=document.createElement('div');q.className='q';
  var left=document.createElement('div');
  var nm=document.createElement('div');nm.textContent=item.rel||f.name;
  var bar=document.createElement('div');bar.className='bar';var fill=document.createElement('i');bar.appendChild(fill);
  left.appendChild(nm);left.appendChild(bar);
  var st=document.createElement('div');st.className='st';st.textContent='0%';
  var right=document.createElement('div');right.appendChild(st);
  q.appendChild(left);q.appendChild(right);$('queue').appendChild(q);
  var xhr=new XMLHttpRequest();
  var url='/api/upload?path='+encPath(path)+'&name='+encPath(f.name)+(item.rel?'&rel='+encPath(item.rel):'');
  xhr.open('POST',url);
  xhr.upload.onprogress=function(e){if(e.lengthComputable){var p=Math.round(e.loaded/e.total*100);fill.style.width=p+'%';st.textContent=p+'%'}};
  xhr.onload=function(){
    if(xhr.status>=200&&xhr.status<300){done++;st.textContent='完成';fill.style.width='100%'}else{failed++;st.textContent='失败'}
    active--;pump();if(active===0&&queue.length===0)setTimeout(function(){loadDir(path)},300);
  };
  xhr.onerror=function(){failed++;st.textContent='网络错误';active--;pump()};
  xhr.send(f);
}
$('up').onclick=function(){$('file').click()};
$('updir').onclick=function(){$('dir').click()};
$('file').onchange=function(){enqueue(this.files);this.value=''};
$('dir').onchange=function(){enqueue(this.files);this.value=''};
$('mkdir').onclick=mkdir;
$('copy').onclick=function(){var u=location.origin+'/';if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(u).then(function(){toast('地址已复制')})}else{prompt('复制这个地址：',u)}};
$('drop').ondragover=function(e){e.preventDefault();this.classList.add('hot')};
$('drop').ondragleave=function(){this.classList.remove('hot')};
$('drop').ondrop=function(e){e.preventDefault();this.classList.remove('hot');enqueue(e.dataTransfer.files)};
$('addr').textContent=location.origin;
probeLocal(function(ok){PROBED=ok;loadApps()});
</script>
</body>
</html>'''


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == '__main__':
    print('果盘 serving %s on 0.0.0.0:%d' % (ROOT, PORT), flush=True)
    with Server(('0.0.0.0', PORT), Handler) as s:
        s.serve_forever()
