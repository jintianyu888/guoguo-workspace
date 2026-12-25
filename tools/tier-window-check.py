#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tier-window-check.py —— R22：T1 重活（≥10 分钟或 IO 密集）不得落在主公使用时段 08:00–24:00。
读 cron 列表 + jobs.db 平均耗时；违规即列出并 rc=1。零 token。"""
import json, subprocess, sqlite3, os, sys

W = '/home/j/.openclaw/workspace'
HEAVY_NAMES = ('全量备份','哈希','镜像','恢复演练','T1','T2','杀毒','归档','batch-extract','镜像校验','一致性')
GUARD = ('guard','watchdog','哨兵','保险','sentinel','心跳','heartbeat')
ALLOW = ('告警双审修正','年结','新闻简报','自派工','每日审查','日审')  # 与 r25-l3-window.sh 同白名单（2026-12-05 批准：按交付时段/调度类）
def is_heavy(name, body, avg):
    if any(k in name for k in GUARD): return False
    if avg >= 600: return True
    return avg >= 300 and any(k in (name + body) for k in HEAVY_NAMES)

def main():
    import shutil
    cli = shutil.which('openclaw') or '/home/j/.npm-global/bin/openclaw'
    out = subprocess.run([cli,'cron','list','--json'], capture_output=True, text=True, timeout=120).stdout
    try:
        d = json.loads(out)
    except Exception as e:
        print('R22 取 cron 列表失败：%s' % str(e)[:80]); return 1
    js = (d.get('jobs') if isinstance(d, dict) else d) or []
    if not isinstance(js, list):
        print('R22 cron 列表格式异常'); return 1
    con = sqlite3.connect(os.path.join(W,'state/ledger/jobs.db'))
    bad = []
    for j in js:
        if not isinstance(j, dict): continue
        if not j.get('enabled'): continue
        if any(a0 in (j.get('name') or '') for a0 in ALLOW): continue
        sched = (j.get('schedule') or {}).get('expr','')
        if not sched: continue
        parts = sched.split()
        if len(parts) < 5: continue
        minute, hour = parts[0], parts[1]
        if '/' in hour or ',' in hour or '-' in hour or hour == '*':
            hours = []
            for token in hour.split(','):
                if '-' in token:
                    a,b = token.split('-'); hours += list(range(int(a), int(b)+1))
                elif '/' in token:
                    step = int(token.split('/')[1]); hours += list(range(0,24,step))
                elif token == '*':
                    hours += list(range(0,24))
                else:
                    hours.append(int(token))
        else:
            hours = [int(hour)]
        p = j.get('payload') or {}
        body = str(p.get('argv') or p.get('message') or '')
        r = con.execute("select avg(seconds) from runs where name=? and status='ok'", (j.get('name'),)).fetchone()
        avg = int(r[0] or 0) if r else 0
        if not is_heavy(j.get('name'), body, avg): continue
        for h in hours:
            if 8 <= h < 24:
                bad.append((j.get('name'), sched, avg)); break
    if bad:
        print('R22 违规：T1 重活在 08:00–24:00 触发（%d 项）' % len(bad))
        for n,s,a in bad: print('  - %s %s（均 %d 秒）' % (n, s, a))
        return 1
    print('R22 通过：T1 重活全部落在系统时段')
    return 0

if __name__ == '__main__':
    sys.exit(main())
