#!/usr/bin/env python3
"""source-audit.py — 同一事实多处来源冲突检查（零 token）
理念：每个数字/状态只能有一个真源，其它地方是渲染副本，必须可追溯且一致。
检查项：
 1 DeepSeek 余额：官方 API（实时） vs balances.json.available vs page_available（网页抓取）
 2 任务数：state/tasks/tasks.db vs 渲染副本 state/tasks/tasks.json
 3 版本：openclaw CLI 自报 vs 安装包 package.json
 4 备份最新：backups.db 最近成功 vs X 盘最新归档文件
 5 调度：cron 启用数 vs 调度总表真源（调用 r26 脚本）
用法: python3 tools/source-audit.py [--json]
退出: 0 全一致 / 1 有冲突
"""
import json, os, subprocess, sys, glob

W = '/home/j/.openclaw/workspace'
E = f'{W}/state/model-econ'
rows = []


def add(name, a, b, ok, note=''):
    rows.append({'item': name, 'a': a, 'b': b, 'ok': bool(ok), 'note': note})


def run(cmd, t=60):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t).stdout.strip()
    except Exception:
        return ''


def num(x):
    try:
        return float(str(x).replace('¥', '').replace(',', '').strip())
    except Exception:
        return None


# 1 余额
bal = {}
try:
    bal = json.load(open(f'{E}/balances.json'))
except Exception:
    pass
ds = (bal.get('providers') or {}).get('deepseek') or {}
norm = ds.get('norm') or {}
live = num(run('bash tools/ds-balance.sh 2>/dev/null | head -1').split('(')[0])
api_val = num(ds.get('available'))
page_val = num(norm.get('page_available'))
ok = True
detail = []
for label, v in (('API实时', live), ('balances.available', api_val), ('网页抓取', page_val)):
    detail.append(f'{label}={v}')
if live is not None and api_val is not None and abs(live - api_val) > 0.01:
    ok = False
# 网页抓取值允许与 API 不同（页面口径可能只算充值余额），但必须在展示层标注/不并列
page_note = ''
if live is not None and page_val is not None and abs(live - page_val) > max(1.0, live * 0.01):
    page_note = f'页面值 {page_val} 与 API 差 {abs(live-page_val):.2f}（口径不同，展示只准用 API）'
add('DeepSeek 余额', ' / '.join(detail), '真源=官方 API', ok, page_note)

# 2 任务数
db_line = run("python3 tools/tasks-db.py 2>/dev/null")
import re as _re
_m = _re.search(r'未结\s*(\d+)', db_line)
db_open = int(_m.group(1)) if _m else None
js_open = None
try:
    tj = json.load(open(f'{W}/state/tasks/tasks.json'))
    items = tj.get('items') if isinstance(tj, dict) else tj
    if isinstance(items, list):
        js_open = sum(1 for t in items if str(t.get('status')) in ('pending', 'in_progress', 'paused'))
except Exception:
    pass
add('待办任务数', f'db={db_open}', f'tasks.json={js_open}',
    db_open == js_open, 'tasks.json 只是渲染副本，不一致表示导出未跟上' if db_open != js_open else '')

# 3 版本
cli = run('openclaw --version 2>/dev/null').split()[1] if run('openclaw --version 2>/dev/null') else ''
pkg = ''
try:
    pkg = json.load(open('/home/j/.npm-global/lib/node_modules/openclaw/package.json'))['version']
except Exception:
    pass
add('OpenClaw 版本', f'CLI={cli}', f'package.json={pkg}', cli == pkg and cli != '',
    'CLI 与磁盘包不一致说明 PATH 指向旧副本' if cli != pkg else '')

# 4 备份最新
db_last = ''
out = run("python3 tools/backup-ledger.py runs 2>/dev/null | head -6")
for line in out.splitlines():
    if '| ok |' in line:
        db_last = line.strip()[:100]
        break
disk_last = ''
try:
    cands = sorted(glob.glob('/mnt/x/openclaw-backups/*openclaw-backup.tar.gz'))
    if cands:
        st = os.stat(cands[-1])
        import time
        disk_last = f"{os.path.basename(cands[-1])} {st.st_size/2**30:.0f}G {time.strftime('%m-%d %H:%M', time.localtime(st.st_mtime))}"
except Exception:
    pass
add('最新备份', db_last or '未取到', disk_last or '未取到', bool(db_last) and bool(disk_last),
    '两者需能对应到同一个包' if db_last and disk_last else '至少一侧未取到')

# 5 调度
r26 = run('bash tools/r26-single-schedule-source.sh 2>&1', 90)
ok26 = ('通过' in r26) or r26.startswith('OK')
add('调度单一真源', 'r26 检查', (r26.splitlines()[-1][:80] if r26 else '无输出'),
    ok26, '' if ok26 else r26[:120])

# 6 技能数：共享目录 vs 索引
sk_set = set()
if os.path.isdir('/home/j/.openclaw/shared-skills'):
    sk_set = {x for x in os.listdir('/home/j/.openclaw/shared-skills')
              if os.path.isdir(f'/home/j/.openclaw/shared-skills/{x}') and not x.startswith('.')}
sk_idx_set = set()
try:
    with open(f'{W}/state/skills/registry.jsonl') as f:
        for l in f:
            if l.strip():
                sk_idx_set.add(json.loads(l).get('skill'))
except Exception:
    pass
# 2026-12-19 修：skill-id.py 自 12-10 起写 registry.json（旧 registry.jsonl 已停更），两处并读
try:
    _rj = json.load(open(f'{W}/state/skills/registry.json'))
    for it in (_rj.get('items') or []):
        if isinstance(it, dict) and it.get('name'):
            sk_idx_set.add(it['name'])
except Exception:
    pass
missing = sorted(sk_set - sk_idx_set)
add('技能数量', f'目录={len(sk_set)}', f'索引覆盖={len(sk_idx_set & sk_set)}/{len(sk_set)}',
    not missing, ('未收录：' + ', '.join(missing[:5])) if missing else '')

bad = [r for r in rows if not r['ok']]
if '--json' in sys.argv:
    print(json.dumps({'rows': rows, 'conflicts': len(bad)}, ensure_ascii=False, indent=1))
else:
    print(f'== 单一真源审计：{len(rows)} 项，冲突 {len(bad)} ==')
    for r in rows:
        mark = 'OK ' if r['ok'] else 'RED'
        print(f'{mark} {r["item"]}: {r["a"]} | {r["b"]}' + (f'  ← {r["note"]}' if r['note'] else ''))
sys.exit(0 if not bad else 1)
