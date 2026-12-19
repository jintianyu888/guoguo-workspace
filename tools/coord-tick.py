#!/usr/bin/env python3
# -*- coding: utf-8 -*-
'''coord-tick.py — 跨管家协调器（2026-12-19 主公批准；双审修订版）

规则：
- 只认带结构化信头 `TYPE:task` 的 agent-msg 信件（不猜关键词）。
- 新 task 信 → state/coord/coord.db 记一条 + tasks.db 建一条（owner=收件人）。
- 收件方 ack（.done / .ack / ACK: 标记）→ coord 状态 acked、停止催办；任务不自动 done（防假闭环）。
- nudge：HIGH 15 分钟 / 普通 2 小时未 ack → 给收件人发一封 TYPE:fyi 催办（整封只催一次）。
- escalate：4 倍阈值仍未 ack → 发一条 L3 告警给 main 协调通道，12h 冷却。
- 锁：flock；心跳：state/coord/heartbeat。
用法：python3 tools/coord-tick.py [--apply] [--dry]
'''
import json, os, re, sqlite3, subprocess, sys, time, fcntl
from datetime import datetime

WS = '/home/j/.openclaw/workspace'
REG = '/home/j/.openclaw/state/agents-registry.json'
CDIR = os.path.join(WS, 'state', 'coord')
DB = os.path.join(CDIR, 'coord.db')
LOCK = os.path.join(CDIR, 'coord-tick.lock')
HEART = os.path.join(CDIR, 'heartbeat')
LOG = os.path.join(CDIR, 'tick.log')
NUDGE_LOG = os.path.join(CDIR, 'nudge.log')
TASKS_JSON = os.path.join(WS, 'state', 'tasks', 'tasks.json')
TASKS_CLI = os.path.join(WS, 'tools', 'tasks-db.py')
MSG_CLI = os.path.join(WS, 'tools', 'agent-msg.sh')
NOTIFY = os.path.join(WS, 'tools', 'notify.sh')

HDR_RE = re.compile(r'^# 来自\s+(\S+)\s+·.*?PRIO:(\S+)\s+·\s+TYPE:(\S+)')

def now():
    return datetime.now().strftime('%Y-%m-%dT%H:%M:%S+08:00')

def log(msg):
    os.makedirs(CDIR, exist_ok=True)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(f"{now()} {msg}\n")

def conn():
    c = sqlite3.connect(DB)
    c.execute('''create table if not exists coord(
      file text primary key, to_agent text, from_agent text, prio text,
      first_seen real, status text default 'open', task_no integer,
      nudged_at real, escalated_at real, acked_at real, last_age real)''')
    os.chmod(DB, 0o600)
    return c

def next_task_no():
    try:
        subprocess.run(['python3', TASKS_CLI, 'export'], capture_output=True, text=True, timeout=20)
        items = json.load(open(TASKS_JSON, encoding='utf-8')).get('items', [])
        return max([x.get('no', 0) for x in items] + [0]) + 1
    except Exception:
        return 1100 + int(time.time()) % 10000

def is_acked(ws, f):
    d = os.path.join(ws, 'inbox')
    if os.path.exists(os.path.join(d, '.done', f)):
        return True
    if os.path.exists(os.path.join(d, '.ack', f + '.ack')):
        return True
    try:
        head = open(os.path.join(d, f), 'rb').read(400)
        return b'ACK:' in head or b'<!-- ACK' in head
    except OSError:
        return False

def parse_header(p):
    try:
        first = open(p, encoding='utf-8', errors='ignore').readline().strip()
    except OSError:
        return None
    m = HDR_RE.match(first)
    if not m:
        return None
    return {'from': m.group(1), 'prio': m.group(2), 'type': m.group(3)}

def main():
    apply = '--apply' in sys.argv
    os.makedirs(CDIR, exist_ok=True)
    lf = open(LOCK, 'w')
    try:
        fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print('SKIP locked'); return 0
    open(HEART, 'w').write(now() + '\n')
    c = conn()
    try:
        reg = json.load(open(REG, encoding='utf-8'))
    except Exception:
        reg = {}
    nowts = time.time()
    created = nudged = escalated = acked = 0
    for agent, ws in sorted(reg.items()):
        inbox = os.path.join(ws, 'inbox')
        if not os.path.isdir(inbox):
            continue
        for f in sorted(os.listdir(inbox)):
            if f.startswith('.') or f.startswith('_'): continue
            p = os.path.join(inbox, f)
            if not os.path.isfile(p): continue
            h = parse_header(p)
            if not h or h['type'] != 'task': continue
            try: st = os.stat(p)
            except OSError: continue
            row = c.execute('select * from coord where file=? and to_agent=?', (f, agent)).fetchone()
            ack = is_acked(ws, f)
            if not row:
                if apply:
                    c.execute('insert or replace into coord(file,to_agent,from_agent,prio,first_seen,status) values(?,?,?,?,?,?)',
                              (f, agent, h['from'], h['prio'], st.st_mtime, 'acked' if ack else 'open'))
                    c.commit()
                row = True; created += 1
            if ack:
                if apply:
                    c.execute("update coord set status='acked', acked_at=coalesce(acked_at,?) where file=? and to_agent=? and status!='acked'", (nowts, f, agent))
                    c.commit()
                acked += 1
                continue
            # still open: create task once
            r = c.execute('select task_no,nudged_at,escalated_at,first_seen,prio from coord where file=? and to_agent=?', (f, agent)).fetchone()
            task_no = r[0] if r and r[0] else None
            first = r[3] if r and r[3] else st.st_mtime
            prio = (r[4] if r else h['prio']) or 'NORMAL'
            age_min = (nowts - first) / 60.0
            if apply and not task_no:
                no = next_task_no()
                try:
                    summary = ' '.join(open(p, encoding='utf-8', errors='ignore').read().splitlines()[2:4])[:80]
                except Exception:
                    summary = f
                title = f"协调件 {h['from']}→{agent}: {summary or f}"
                cmd = ['python3', TASKS_CLI, 'add', str(no), title, 'prio=2' if prio != 'HIGH' else 'prio=1',
                       f'group={agent}', f'verify=coord.db ack+done for {f}', f'note=来自 {f}；ack 后停催，done 需人工/回信']
                try:
                    out = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
                    if out.returncode == 0:
                        task_no = no
                        c.execute('update coord set task_no=? where file=? and to_agent=?', (no, f, agent))
                        c.commit()
                        log(f"TASK #{no} for {f}")
                    else:
                        log(f"TASK_ADD_FAIL {f}: {out.stdout.strip()[:120]} {out.stderr.strip()[:120]}")
                except Exception as e:
                    log(f"TASK_ADD_ERR {f}: {e}")
            thr = 15 if prio == 'HIGH' else 120
            if apply and age_min >= thr and not (r and r[1]):
                try:
                    with open(NUDGE_LOG, 'a', encoding='utf-8') as nf:
                        nf.write(f"{now()} {agent} {f} age={age_min:.0f}m\n")
                    env = dict(os.environ); env['AGENT_ID'] = 'main'
                    subprocess.run(['bash', MSG_CLI, 'send', agent, f"回执催办：{f} 已等 {age_min:.0f} 分钟未 ack（TYPE:task）。请读后 ack 并回执。", '--no-wake', '--type=fyi'], capture_output=True, text=True, timeout=20, env=env)
                    c.execute('update coord set nudged_at=? where file=? and to_agent=?', (nowts, f, agent)); c.commit()
                    nudged += 1
                    log(f"NUDGE {agent} {f} age={age_min:.0f}m")
                except Exception as e:
                    log(f"NUDGE_ERR {f}: {e}")
            if apply and age_min >= thr * 4 and ((not r) or (not r[2]) or (nowts - r[2] > 12 * 3600)):
                try:
                    env = dict(os.environ); env['NOTIFY_LV'] = '3'
                    subprocess.run(['bash', NOTIFY, '--alert', f"协调超时：{agent} 未接单 {f}（已 {age_min:.0f} 分钟，from {h['from']}，task #{task_no or '-'}）"], capture_output=True, text=True, timeout=25, env=env)
                    c.execute('update coord set escalated_at=? where file=? and to_agent=?', (nowts, f, agent)); c.commit()
                    escalated += 1
                    log(f"ESCALATE {agent} {f} age={age_min:.0f}m")
                except Exception as e:
                    log(f"ESCALATE_ERR {f}: {e}")
    # 文件已从 inbox 消失（被 ack 移走/删除）→ 视作 acked，停止催办
    if apply:
        for (f, agent) in c.execute("select file,to_agent from coord where status='open'").fetchall():
            ws = reg.get(agent, '')
            if not os.path.exists(os.path.join(ws, 'inbox', f)):
                c.execute("update coord set status='acked', acked_at=coalesce(acked_at,?) where file=? and to_agent=?", (nowts, f, agent))
                acked += 1
        c.commit()
    c.close()
    print(f"OK created={created} acked={acked} nudged={nudged} escalated={escalated} apply={apply}")
    return 0

if __name__ == '__main__':
    sys.exit(main())
