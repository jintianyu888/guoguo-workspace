#!/usr/bin/env python3
# guopan.py - 果盘：局域网文件盘（浏览器上传/下载 + 目录浏览）
import http.server
import json
import mimetypes
import os
import re
import shutil
import socketserver
import sys
import time
import urllib.parse
import uuid

ROOT = os.path.abspath(os.environ.get('GUOPAN_ROOT', '/mnt/d/果盘'))
PORT = int(os.environ.get('GUOPAN_PORT', '18080'))
RECYCLE = os.path.join(ROOT, '.recycle')
CHUNK = 4 * 1024 * 1024
os.makedirs(ROOT, exist_ok=True)
os.makedirs(RECYCLE, exist_ok=True)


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


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *args):
        sys.stdout.write('%s %s\n' % (time.strftime('%H:%M:%S'), fmt % args))
        sys.stdout.flush()

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        path = u.path
        if path in ('/', '/index.html'):
            self.send_html()
        elif path == '/health':
            json_out(self, {'ok': True, 'root': ROOT, 'port': PORT})
        elif path in ('/favicon.ico', '/icon-192.png', '/icon-512.png'):
            fn = {'/favicon.ico': 'guopan.ico', '/icon-192.png': 'guopan-192.png', '/icon-512.png': 'guopan-512.png'}[path]
            self.asset(os.path.join(os.path.dirname(os.path.abspath(__file__)), fn))
        elif path == '/api/list':
            self.list_dir(u)
        elif path == '/api/catalog':
            self.app_catalog()
        elif path.startswith('/d/'):
            self.download(path[len('/d/'):])
        else:
            self.send_error(404)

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
        try:
            if u.path == '/api/upload':
                self.upload(u)
            elif u.path == '/api/mkdir':
                self.mkdir()
            elif u.path == '/api/delete':
                self.delete()
            elif u.path == '/api/rename':
                self.rename()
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
        ctype = 'image/x-icon' if p.endswith('.ico') else 'image/png'
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'max-age=86400')
        self.end_headers()
        self.wfile.write(data)

    def app_catalog(self):
        p = os.path.join(ROOT, '应用', 'catalog.json')
        try:
            with open(p, encoding='utf-8') as f:
                data = json.load(f)
        except Exception as e:
            json_out(self, {'ok': False, 'error': 'catalog unavailable: %s' % e}, 404)
            return
        json_out(self, data)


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
        self.send_header('Content-Disposition', "inline; filename*=UTF-8''" + urllib.parse.quote(os.path.basename(p)))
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
*{box-sizing:border-box}
body{margin:0;background:#0b1724;color:#e8f2f8;font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif}
.wrap{max-width:1080px;margin:0 auto;padding:22px 16px 48px}
header{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:18px}
.brand{display:flex;align-items:center;gap:12px}
.logo{width:52px;height:52px;border-radius:16px;background:linear-gradient(145deg,#0c1a28,#144a6c);border:1px solid rgba(96,196,244,.35);display:grid;place-items:center;font-size:26px;color:#ffd98a;box-shadow:0 8px 24px rgba(0,0,0,.25)}
h1{font-size:23px;margin:0;letter-spacing:2px}
.sub{color:#8fb4c9;font-size:12px;margin-top:2px}
.pill{font-size:12px;color:#8ef0c4;background:rgba(50,200,140,.12);border:1px solid rgba(50,200,140,.3);padding:6px 10px;border-radius:99px;white-space:nowrap}
.card{background:#102235;border:1px solid #1d3a52;border-radius:16px;padding:14px;margin-bottom:14px;box-shadow:0 10px 30px rgba(0,0,0,.18)}
.toolbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
button,.btn{border:1px solid #2a5472;background:#16344c;color:#e8f2f8;border-radius:10px;padding:9px 13px;font-size:14px;cursor:pointer}
button:hover,.btn:hover{background:#1d4564}
.primary{background:#e6a23c;border-color:#e6a23c;color:#231605;font-weight:700}
.primary:hover{background:#f0b45a}
.ghost{background:transparent}
.free{margin-left:auto;color:#8fb4c9;font-size:12px}
.crumb{display:flex;flex-wrap:wrap;gap:4px;align-items:center;margin:14px 0 10px;font-size:14px;color:#b9d3e3}
.crumb span{cursor:pointer;padding:3px 6px;border-radius:6px}
.crumb span:hover{background:#1a3a53}
.crumb b{color:#5c7f96;font-weight:400}
.drop{border:1.5px dashed #2d5978;border-radius:12px;padding:18px;text-align:center;color:#91b8ce;margin:6px 0 12px;transition:.15s}
.drop.hot{border-color:#e6a23c;background:rgba(230,162,60,.08);color:#ffd98a}
.list{display:flex;flex-direction:column;gap:2px}
.row{display:grid;grid-template-columns:28px 1fr 90px 120px 116px;gap:8px;align-items:center;padding:9px 8px;border-radius:9px}
.row:hover{background:#142c42}
.ico{font-size:18px;text-align:center}
.name{min-width:0;color:#e8f2f8;text-decoration:none;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.name.dir{color:#8ed8ff;cursor:pointer}
.meta{color:#7f9fb3;font-size:12px;text-align:right}
.act{display:flex;gap:4px;justify-content:flex-end}
.act button{padding:4px 7px;font-size:12px;background:transparent;white-space:nowrap}
.act button:hover{background:#234a66}
.empty{text-align:center;color:#6f8fa3;padding:28px}
#queuecard h2{font-size:14px;color:#b9d3e3;margin:0 0 8px}
.q{display:grid;grid-template-columns:1fr 160px;gap:8px;align-items:center;padding:5px 0;font-size:13px}
.q .bar{height:6px;background:#1c3a50;border-radius:99px;overflow:hidden}
.q .bar i{display:block;height:100%;width:0;background:linear-gradient(90deg,#e6a23c,#f5d08a)}
.q .st{font-size:11px;color:#8fb4c9;margin-top:3px}
footer{color:#6f8fa3;font-size:12px;line-height:1.8;margin-top:18px}
footer b{color:#9fc6dc}
@media(max-width:620px){.row{grid-template-columns:24px 1fr 74px 62px}.meta.mtime{display:none}.free{width:100%;margin-left:0}}
</style>
</head>
<body>
<div class="wrap">
<header>
  <div class="brand"><div class="logo">盘</div><div><h1>果盘</h1><div class="sub">局域网文件盘 · 上传下载都走这里</div></div></div>
  <div class="pill" id="status">连接中</div>
</header>
<section class="card">
  <div class="toolbar">
    <button class="primary" id="up">上传文件</button>
    <button id="updir">上传文件夹</button>
    <button id="mkdir">新建文件夹</button>
    <button class="ghost" id="refresh">刷新</button>
    <button class="ghost" id="copy">复制地址</button>
    <span class="free" id="free"></span>
  </div>
  <div class="crumb" id="crumb"></div>
  <div class="drop" id="drop">把文件拖到这里，或点「上传文件」</div>
  <div class="list" id="list"></div>
</section>
<section class="card" id="queuecard" style="display:none">
  <h2>上传中 <span id="qsum"></span></h2>
  <div id="queue"></div>
</section>
<footer>
  同一局域网打开 <b id="addr"></b> 就能用。<br>
  大文件/整目录建议走资源管理器：<b>\\192.168.1.108\D\果盘</b>（SMB，2.5G 口）。
</footer>
</div>
<input type="file" id="file" multiple style="display:none">
<input type="file" id="dir" webkitdirectory directory multiple style="display:none">
<script>
var path = '';
var queue = [];
var active = 0;
var done = 0;
var total = 0;
var failed = 0;
var el = function(id){ return document.getElementById(id); };
function human(n){
  if(n === 0) return '0 B';
  var u = ['B','KB','MB','GB','TB']; var i = 0; var x = n;
  while(x >= 1024 && i < u.length - 1){ x = x / 1024; i++; }
  return (i === 0 ? x : x.toFixed(x >= 10 ? 0 : 1)) + ' ' + u[i];
}
function when(t){ var d = new Date(t * 1000); return d.toLocaleString('zh-CN',{hour12:false}); }
function encPath(p){ return encodeURIComponent(p); }
function load(p){
  path = p || '';
  el('status').textContent = '读取中';
  fetch('/api/list?path=' + encPath(path)).then(function(r){ return r.json(); }).then(function(d){
    if(!d.ok) throw new Error(d.error || '读取失败');
    el('status').textContent = '已连接';
    el('free').textContent = '剩余 ' + human(d.free) + ' / ' + human(d.total);
    renderCrumb();
    renderList(d.items);
  }).catch(function(e){ el('status').textContent = '连接失败'; el('list').innerHTML = '<div class="empty">' + e.message + '</div>'; });
}
function renderCrumb(){
  var c = el('crumb'); c.innerHTML = '';
  var root = document.createElement('span'); root.textContent = '果盘'; root.onclick = function(){ load(''); }; c.appendChild(root);
  var parts = path ? path.split('/') : [];
  var acc = '';
  parts.forEach(function(p){
    acc = acc ? acc + '/' + p : p;
    var b = document.createElement('b'); b.textContent = '/'; c.appendChild(b);
    var s = document.createElement('span'); s.textContent = p; var target = acc; s.onclick = function(){ load(target); }; c.appendChild(s);
  });
}
function renderList(items){
  var box = el('list'); box.innerHTML = '';
  if(!items.length){ box.innerHTML = '<div class="empty">空目录，拖文件进来吧</div>'; return; }
  items.forEach(function(it){
    var row = document.createElement('div'); row.className = 'row';
    var ico = document.createElement('div'); ico.className = 'ico'; ico.textContent = it.dir ? '📁' : '📄';
    var a = document.createElement('a'); a.className = 'name' + (it.dir ? ' dir' : ''); a.textContent = it.name;
    if(it.dir){ a.href = '#'; a.onclick = function(e){ e.preventDefault(); load(it.path); }; }
    else { a.href = '/d/' + encPath(it.path); a.download = it.name; }
    var size = document.createElement('div'); size.className = 'meta'; size.textContent = it.dir ? '文件夹' : human(it.size);
    var mtime = document.createElement('div'); mtime.className = 'meta mtime'; mtime.textContent = when(it.mtime);
    var act = document.createElement('div'); act.className = 'act';
    if(!it.dir){ var dl = document.createElement('button'); dl.textContent = '下载'; dl.onclick = function(){ location.href = '/d/' + encPath(it.path); }; act.appendChild(dl); }
    var del = document.createElement('button'); del.textContent = '删除'; del.onclick = function(){ remove(it); }; act.appendChild(del);
    row.appendChild(ico); row.appendChild(a); row.appendChild(size); row.appendChild(mtime); row.appendChild(act);
    box.appendChild(row);
  });
}
function remove(it){
  if(!confirm('把「' + it.name + '」移到回收站？')) return;
  fetch('/api/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({path:it.path})}).then(function(r){ return r.json(); }).then(function(d){ if(!d.ok) alert(d.error || '删除失败'); load(path); });
}
function mkdir(){
  var name = prompt('新文件夹名字');
  if(!name) return;
  fetch('/api/mkdir',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({path:path,name:name})}).then(function(r){ return r.json(); }).then(function(d){ if(!d.ok) alert(d.error || '创建失败'); load(path); });
}
function enqueue(files, relRoot){
  for(var i = 0; i < files.length; i++){
    var f = files[i];
    var rel = f.webkitRelativePath || (relRoot ? relRoot + '/' + f.name : '');
    queue.push({file:f, rel:rel});
  }
  total += files.length;
  el('queuecard').style.display = 'block';
  pump();
}
function pump(){
  while(active < 2 && queue.length){ start(queue.shift()); }
  if(active === 0 && queue.length === 0){
    el('qsum').textContent = '完成 ' + done + ' / ' + total + (failed ? '，失败 ' + failed : '');
  }
}
function start(item){
  active++;
  var f = item.file;
  var q = document.createElement('div'); q.className = 'q';
  var left = document.createElement('div');
  var nm = document.createElement('div'); nm.textContent = item.rel || f.name;
  var bar = document.createElement('div'); bar.className = 'bar'; var fill = document.createElement('i');
  bar.appendChild(fill); left.appendChild(nm); left.appendChild(bar);
  var st = document.createElement('div'); st.className = 'st'; st.textContent = '0%';
  var right = document.createElement('div'); right.appendChild(st);
  q.appendChild(left); q.appendChild(right); el('queue').appendChild(q);
  var xhr = new XMLHttpRequest();
  var url = '/api/upload?path=' + encPath(path) + '&name=' + encPath(f.name) + (item.rel ? '&rel=' + encPath(item.rel) : '');
  xhr.open('POST', url);
  xhr.upload.onprogress = function(e){
    if(e.lengthComputable){ var p = Math.round(e.loaded / e.total * 100); fill.style.width = p + '%'; st.textContent = p + '%'; }
  };
  xhr.onload = function(){
    if(xhr.status >= 200 && xhr.status < 300){ done++; st.textContent = '完成'; fill.style.width = '100%'; }
    else { failed++; st.textContent = '失败'; }
    active--; pump();
    if(active === 0 && queue.length === 0){ setTimeout(function(){ load(path); }, 300); }
  };
  xhr.onerror = function(){ failed++; st.textContent = '网络错误'; active--; pump(); };
  xhr.send(f);
}
el('up').onclick = function(){ el('file').click(); };
el('updir').onclick = function(){ el('dir').click(); };
el('file').onchange = function(){ enqueue(this.files, ''); this.value = ''; };
el('dir').onchange = function(){ enqueue(this.files, ''); this.value = ''; };
el('mkdir').onclick = mkdir;
el('refresh').onclick = function(){ load(path); };
el('copy').onclick = function(){
  var u = location.origin + '/';
  if(navigator.clipboard && navigator.clipboard.writeText){ navigator.clipboard.writeText(u).then(function(){ el('copy').textContent = '已复制'; setTimeout(function(){ el('copy').textContent = '复制地址'; }, 1500); }); }
  else { prompt('复制这个地址：', u); }
};
el('drop').ondragover = function(e){ e.preventDefault(); this.classList.add('hot'); };
el('drop').ondragleave = function(){ this.classList.remove('hot'); };
el('drop').ondrop = function(e){ e.preventDefault(); this.classList.remove('hot'); enqueue(e.dataTransfer.files, ''); };
el('addr').textContent = location.origin;
load('');
</script>
</body>
</html>'''


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == '__main__':
    os.makedirs(ROOT, exist_ok=True)
    print('果盘 serving %s on 0.0.0.0:%d' % (ROOT, PORT), flush=True)
    with Server(('0.0.0.0', PORT), Handler) as s:
        s.serve_forever()
