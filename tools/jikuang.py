#!/usr/bin/env python3
# jikuang.py - 机况：多机硬件状态看板（A/B/C/D）
import json, os, time, threading, http.server, socketserver, urllib.parse

PORT = int(os.environ.get('JIKUANG_PORT', '18892'))
STATE = os.path.expanduser('~/.openclaw/workspace/state/jikuang/state.json')
KEY = os.environ.get('JIKUANG_KEY', '')
LOCK = threading.Lock()
STALE = 300

os.makedirs(os.path.dirname(STATE), exist_ok=True)
DATA = {}
WANT = {'at': 0.0}
SEEN = {}
REFRESH_BUDGET = 1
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
:root{--bg:#0a0e14;--line:#1e2a38;--text:#e8eef6;--sub:#7d8ea3;--ok:#3ddc84;--warn:#ffb020;--bad:#ff5d5d}
*{box-sizing:border-box}
body{margin:0;background:radial-gradient(1200px 600px at 20% -10%,#16202c 0%,#0a0e14 60%);color:var(--text);font:14px/1.55 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
.wrap{max-width:1240px;margin:0 auto;padding:26px 18px 60px}
header{display:flex;align-items:baseline;gap:12px;margin-bottom:20px}
h1{font-size:26px;letter-spacing:.5px;margin:0;font-weight:700}
.sum{color:var(--sub);font-size:13px}
.sum b{color:var(--text);font-weight:600}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(500px,1fr));gap:16px}
.card{position:relative;background:linear-gradient(180deg,#141c27,#0f1620);border:1px solid var(--line);border-radius:16px;padding:16px 18px 14px;overflow:hidden}
.card:before{content:'';position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--ac)}
.card.off{opacity:.55}
.hd{display:flex;align-items:center;gap:9px}
.name{font-size:17px;font-weight:650}
.host{color:var(--sub);font-size:12px}
.dot{width:8px;height:8px;border-radius:50%;background:var(--bad);box-shadow:0 0 0 3px rgba(255,93,93,.12)}
.dot.on{background:var(--ok);box-shadow:0 0 0 3px rgba(61,220,132,.14)}
.sp{flex:1}
.st{font-size:12px;color:var(--sub)}
.big{display:flex;gap:18px;margin:14px 0 6px}
.big div{flex:1}
.big b{display:block;font-size:30px;font-weight:700;line-height:1.1;letter-spacing:.5px}
.big b small{font-size:13px;color:var(--sub);font-weight:500;margin-left:2px}
.big span{font-size:11.5px;color:var(--sub);letter-spacing:.4px}
.bar{height:5px;border-radius:99px;background:#0a1118;overflow:hidden;margin-top:6px}
.bar i{display:block;height:100%;background:var(--ac);border-radius:99px}
.bar i.w{background:var(--warn)}.bar i.b{background:var(--bad)}
.rows{margin-top:12px;border-top:1px solid var(--line);padding-top:10px}
.rowh{margin:10px 0 2px;color:var(--sub);font-size:11.5px;letter-spacing:.5px;border-top:1px dashed var(--line);padding-top:8px;white-space:nowrap}
.row{display:flex;justify-content:space-between;align-items:flex-start;gap:10px;font-size:12px;padding:3px 0}
.row em{color:var(--sub);font-style:normal;flex:0 0 auto;white-space:nowrap}
.row span{color:var(--text);text-align:right;word-break:break-word}
.none{color:var(--sub);font-size:12.5px;margin-top:12px;line-height:1.7}
.foot{margin-top:14px;color:#4d5d70;font-size:11.5px;text-align:center}
.ver{color:#4d5d70;font-size:12px}
.rf{background:#1b2735;color:#dce6f2;border:1px solid #2a3a4d;border-radius:9px;padding:6px 16px;font-size:13px;cursor:pointer}
.rf:hover{background:#22354a}
</style></head><body><div class=wrap>
<header><h1>机况</h1><span class=ver>v1.0.4</span><div class=sum id=sum>读取中…</div><div class=sp></div><button id=rf class=rf>刷新</button></header>
<div class=grid id=grid></div>
</div>
<script>
var LBL={A:'A 机 · 果果主机',B:'B 机 · 台式机',C:'C 机 · 库房',D:'D 机 · 笔记本'};
var AC={A:'#4c9aff',B:'#3ddc84',C:'#ffb020',D:'#a371f7'};
function pct(x){return (x==null||isNaN(x))?'—':(Math.round(x*10)/10)}
function gb(b){return b==null?'—':(b/1073741824).toFixed(b>=107374182400?0:1)+'G'}
function cls(p){return p>=90?'b':(p>=70?'w':'')}
function bar(p){return '<div class=bar><i class="'+cls(p||0)+'" style="width:'+Math.max(0,Math.min(100,p||0))+'%"></i></div>'}
function ago(ts){var s=Math.max(0,Math.round(Date.now()/1000-ts));return s<60?s+' 秒前':Math.round(s/60)+' 分钟前'}
function up(sec){if(!sec)return '—';var d=Math.floor(sec/86400);var h=Math.floor(sec%86400/3600);return d?(d+' 天 '+h+' 小时'):(h?(h+' 小时'):(Math.floor(sec/60)+' 分钟'))}
function render(d){
  var g=document.getElementById('grid');g.innerHTML='';
  var order=['A','B','C','D'];var keys=Object.keys(d.machines||{});
  var names=order.filter(function(k){return keys.indexOf(k)>=0});keys.forEach(function(k){if(names.indexOf(k)<0)names.push(k)});
  var on=0;
  names.forEach(function(k){
    var m=d.machines[k]||{},alive=m.alive;if(alive)on++;
    var ac=AC[k]||'#4c9aff';
    var c=document.createElement('div');c.className='card'+(alive?'':' off');c.style.setProperty('--ac',ac);
    var h='<div class=hd><span class="dot'+(alive?' on':'')+'"></span><div><div class=name>'+(LBL[k]||k)+'</div><div class=host>'+((m.host||'')+(m.ip&&m.ip!=='127.0.0.1'&&m.ip!=='::1'?' · '+m.ip:''))+'</div></div><div class=sp></div><div class=st>'+(alive?'在线':'未上报')+'</div></div>';
    if(!alive){var fresh=m.ts&&(Date.now()/1000-m.ts)<900;h+='<div class=none>'+(fresh?'正在采集…':'采集器没有上报数据。')+'<br>上次收到：'+(m.ts?ago(m.ts):'从没收到过')+'</div>'}
    else{
      var cpu=m.cpu||{},mem=m.mem||{},disks=m.disk||[],gpus=m.gpu||[],temps=m.temps||{};
      var mp=mem.total?100*mem.used/mem.total:0;
      h+='<div class=big><div><b>'+pct(cpu.pct)+'<small>%</small></b><span>CPU'+(cpu.cores?' · '+cpu.cores+' 核':'')+'</span>'+bar(cpu.pct)+'</div>'+
         '<div><b>'+pct(mp)+'<small>%</small></b><span>内存 '+gb(mem.used)+' / '+gb(mem.total)+'</span>'+bar(mp)+'</div></div>';
      var rows='';
      var smartRows='';
      var dsm=m.diskSmart||[];var usedLetters={};
      dsm.forEach(function(x){
        var ls=(x.letters?x.letters.split(','):[]).filter(function(q){return q;});
        ls.forEach(function(l){usedLetters[l.replace(':','')]=1;});
        var cap=null,free=0;
        ls.forEach(function(l){disks.forEach(function(v){ if((v.mount||'').replace(':','')===l.replace(':','')){cap=(cap||0)+v.total;free+=(v.free||0);} });});
        var label= ls.length? ls.join(' ') : (x.model? (x.model.length>20? x.model.slice(0,20)+'…':x.model) : (x.bus==='nvme'?'NVMe':'磁盘'));
        var bits=[];
        if(cap) bits.push(gb(free)+' 可用 / '+gb(cap));
        if(x.temp!=null) bits.push(x.temp+'°C');
        if(x.usedPct!=null) bits.push('磨损 '+x.usedPct+'%');
        if(x.hours!=null) bits.push(Math.floor(x.hours/24)+'天通电');
        if(x.realloc!=null&&x.realloc>0) bits.push('⚠ 重映射 '+x.realloc);
        if(x.health) bits.push(x.health==='PASSED'?'健康 OK':'⚠ '+x.health); else bits.push('健康 未知');
        smartRows+='<div class=row><em>'+label+'</em><span>'+bits.join(' · ')+'</span></div>';
      });
      disks.forEach(function(v){ var k=(v.mount||'').replace(':',''); if(!usedLetters[k]) rows+='<div class=row><em>磁盘 '+(v.mount||'')+'</em><span>'+gb(v.free)+' 可用 / '+gb(v.total)+'</span></div>'; });
      if(smartRows) rows+='<div class=rowh>硬盘健康 · SMART</div>'+smartRows;
      gpus.forEach(function(gp){rows+='<div class=row><em>GPU '+(gp.name||'')+'</em><span>'+(gp.util!=null?pct(gp.util)+'%':'\u2014')+(gp.memTotal?(' \u00b7 '+gb(gp.memUsed||0)+' / '+gb(gp.memTotal)):'')+(gp.tempC!=null?(' \u00b7 '+Math.round(gp.tempC)+'\u00b0C'):'')+'</span></div>';});
      if(temps.cpu!=null||temps.gpu!=null){rows+='<div class=row><em>\u6e29\u5ea6</em><span>'+(temps.cpu!=null?('CPU '+Math.round(temps.cpu)+'\u00b0C'):'')+(temps.gpu!=null?((temps.cpu!=null?' \u00b7 ':'')+'GPU '+Math.round(temps.gpu)+'\u00b0C'):'')+'</span></div>';}
      rows+='<div class=row><em>已开机</em><span>'+up(m.upSec)+'</span></div>';
      if(rows)h+='<div class=rows>'+rows+'</div>';
    }
    c.innerHTML=h;g.appendChild(c);
  });
  document.getElementById('sum').innerHTML='<b>'+on+' / '+names.length+'</b> 台在线 · 更新 '+new Date().toLocaleTimeString();
}
function poke(){fetch('api/refresh',{method:'POST',body:''}).catch(function(){})}
function tick(){fetch('api/state',{cache:'no-store'}).then(function(r){return r.json()}).then(render).catch(function(){document.getElementById('sum').textContent='连不上机况服务'})}
function reload(){poke();tick();setTimeout(tick,3000);setTimeout(tick,12000);setTimeout(tick,25000);setTimeout(tick,45000);}
reload();var _b=document.getElementById('rf');if(_b)_b.onclick=reload;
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
            with LOCK:
                WANT['at'] = time.time()
            return self._send(200, PAGE, 'text/html; charset=utf-8')
        if u.path == '/api/want':
            q = urllib.parse.parse_qs(u.query)
            mid = (q.get('machine', [''])[0] or '').strip().upper()[:2]
            with LOCK:
                need = bool(WANT['at']) and float(SEEN.get(mid, 0)) < float(WANT['at'])
                if need:
                    SEEN[mid] = WANT['at']
            return self._send(200, json.dumps({'need': need}))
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
        if u.path == '/api/refresh':
            self.rfile.read(int(self.headers.get('Content-Length', '0') or 0))
            with LOCK:
                WANT['at'] = time.time()
            return self._send(200, '{"ok":true}')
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
