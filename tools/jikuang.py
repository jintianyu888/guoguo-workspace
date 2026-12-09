#!/usr/bin/env python3
# jikuang.py - 机况：多机硬件状态看板（A/B/C/D）
import json, os, time, threading, http.server, socketserver, urllib.parse

PORT = int(os.environ.get('JIKUANG_PORT', '18892'))
STATE = os.path.expanduser('~/.openclaw/workspace/state/jikuang/state.json')
KEY = os.environ.get('JIKUANG_KEY', '')
LOCK = threading.Lock()
STALE = 120

os.makedirs(os.path.dirname(STATE), exist_ok=True)
DATA = {}
try:
    with open(STATE) as f: DATA = json.load(f)
except Exception: DATA = {}

def save():
    try:
        tmp = STATE + '.tmp'
        with open(tmp, 'w') as f: json.dump(DATA, f, ensure_ascii=False)
        os.replace(tmp, STATE)
    except Exception: pass

PAGE = r"""<!doctype html><html lang=zh-CN><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>机况</title>
<style>
:root{--bg:#0d1117;--card:#161b22;--line:#243040;--text:#e6edf3;--sub:#8b98a5;--ok:#3fb950;--warn:#d29922;--bad:#f85149;--bar:#1f6feb}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:14px/1.5 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:18px 16px 40px}
h1{font-size:20px;margin:0 0 2px}
.sub{color:var(--sub);font-size:12px;margin-bottom:14px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px}
.card.off{opacity:.55}
.hd{display:flex;align-items:center;gap:8px;margin-bottom:10px}
.name{font-size:17px;font-weight:600}
.host{color:var(--sub);font-size:12px}
.dot{width:9px;height:9px;border-radius:50%;background:var(--bad)}
.dot.on{background:var(--ok)}
.sp{flex:1}
.st{font-size:12px;color:var(--sub)}
.row{margin:7px 0}
.lbl{display:flex;justify-content:space-between;font-size:12.5px;color:var(--sub);margin-bottom:3px}
.val{color:var(--text)}
.bar{height:7px;background:#0b1220;border-radius:99px;overflow:hidden}
.bar i{display:block;height:100%;background:var(--bar);width:0}
.bar i.w{background:var(--warn)}.bar i.b{background:var(--bad)}
.tile{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:10px}
.tile div{background:#0b1220;border:1px solid var(--line);border-radius:10px;padding:7px 9px}
.tile b{display:block;font-size:15px;font-weight:600}
.tile span{font-size:11px;color:var(--sub)}
.none{color:var(--sub);font-size:12.5px;margin-top:8px}
</style></head><body><div class=wrap>
<h1>机况</h1><div class=sub id=sum>读取中…</div>
<div class=grid id=grid></div></div>
<script>
var LBL={A:'A 机 · 果果主机',B:'B 机 · 台式机',C:'C 机 · 库房',D:'D 机 · 笔记本',E:'E 机 · 老机'};
function pct(x){return (x==null||isNaN(x))?'—':(Math.round(x*10)/10)+'%'}
function gb(b){return (b/1073741824).toFixed(1)+'G'}
function cls(p){return p>=90?'b':(p>=70?'w':'')}
function bar(p){return '<div class=bar><i class="'+cls(p)+'" style="width:'+Math.max(0,Math.min(100,p||0))+'%"></i></div>'}
function render(d){
  var g=document.getElementById('grid');g.innerHTML='';
  var order=['A','B','C','D','E'];
  var keys=Object.keys(d.machines||{});
  var names=order.filter(function(k){return k!=='E'||keys.indexOf(k)>=0});
  keys.forEach(function(k){if(names.indexOf(k)<0)names.push(k)});
  var on=0;
  names.forEach(function(k){
    var m=d.machines[k]||{}, alive=m.alive;
    if(alive)on++;
    var c=document.createElement('div');c.className='card'+(alive?'':' off');
    var h='<div class=hd><span class="dot'+(alive?' on':'')+'"></span><div><div class=name>'+(LBL[k]||k)+'</div><div class=host>'+(m.host||'')+(m.ip?' · '+m.ip:'')+'</div></div><div class=sp></div><div class=st>'+(alive?'在线':'未上报')+'</div></div>';
    if(!alive){h+='<div class=none>这台没开机或没装采集器，不出数据。</div>'}
    else{
      var cpu=m.cpu||{},mem=m.mem||{},disks=m.disk||[],gpus=m.gpu||[],temps=m.temps||{};
      h+='<div class=row><div class=lbl><span>CPU</span><span class=val>'+pct(cpu.pct)+(cpu.cores?(' · '+cpu.cores+' 核'):'')+'</span></div>'+bar(cpu.pct)+'</div>';
      var mp=mem.total?100*(mem.used/mem.total):0;
      h+='<div class=row><div class=lbl><span>内存</span><span class=val>'+(mem.total?(gb(mem.used)+' / '+gb(mem.total)):'—')+'</span></div>'+bar(mp)+'</div>';
      if(disks.length){h+='<div class=row><div class=lbl><span>磁盘</span><span class=val>'+disks.map(function(x){return (x.mount||'')+' '+(x.total?(gb(x.free)+' 可用 / '+gb(x.total)):'—')}).join(' · ')+'</span></div></div>'}
      if(gpus.length){gpus.forEach(function(gp){h+='<div class=row><div class=lbl><span>GPU '+(gp.name||'')+'</span><span class=val>'+(gp.util!=null?pct(gp.util):'—')+(gp.memTotal?(' · '+gb(gp.memUsed||0)+' / '+gb(gp.memTotal)):'')+'</span></div>'+(gp.util!=null?bar(gp.util):'')+'</div>'});}else{h+='<div class=row><div class=lbl><span>GPU</span><span class=val>未采集</span></div></div>'}
      h+='<div class=tile><div><b>'+(temps.cpu!=null?(Math.round(temps.cpu)+'°C'):'—')+'</b><span>CPU 温度</span></div><div><b>'+(temps.gpu!=null?(Math.round(temps.gpu)+'°C'):'—')+'</b><span>GPU 温度</span></div></div>';
    }
    c.innerHTML=h;g.appendChild(c);
  });
  document.getElementById('sum').textContent='在线 '+on+' / '+names.length+' 台 · 更新 '+new Date().toLocaleTimeString();
}
function tick(){fetch('api/state',{cache:'no-store'}).then(function(r){return r.json()}).then(render).catch(function(){document.getElementById('sum').textContent='连不上机况服务'})}
tick();setInterval(tick,3000);
</script></body></html>"""

class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, body, ctype='application/json; charset=utf-8'):
        if isinstance(body, str): body = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        try: self.wfile.write(body)
        except Exception: pass
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path in ('/', '/index.html'):
            return self._send(200, PAGE, 'text/html; charset=utf-8')
        if u.path == '/api/state':
            now = time.time()
            out = {'now': now, 'machines': {}}
            with LOCK:
                for k, v in DATA.items():
                    v = dict(v)
                    v['alive'] = (now - float(v.get('ts', 0))) < STALE
                    out['machines'][k] = v
            return self._send(200, json.dumps(out, ensure_ascii=False))
        return self._send(404, '{"ok":false}')
    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        if u.path != '/report': return self._send(404, '{"ok":false}')
        if KEY:
            if self.headers.get('X-Jikuang-Key', '') != KEY:
                return self._send(403, '{"ok":false,"error":"bad key"}')
        try:
            n = int(self.headers.get('Content-Length', '0') or 0)
            if n <= 0 or n > 65536: raise ValueError('bad body')
            d = json.loads(self.rfile.read(n).decode('utf-8'))
        except Exception as e:
            return self._send(400, json.dumps({'ok': False, 'error': str(e)}))
        mid = str(d.get('machine') or '').strip().upper()[:2]
        if not mid: return self._send(400, '{"ok":false,"error":"no machine"}')
        d['machine'] = mid
        d['ts'] = time.time()
        d['ip'] = self.client_address[0]
        with LOCK:
            DATA[mid] = d
            save()
        return self._send(200, '{"ok":true}')

class S(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

if __name__ == '__main__':
    print('jikuang on :%d' % PORT, flush=True)
    S(('0.0.0.0', PORT), H).serve_forever()
