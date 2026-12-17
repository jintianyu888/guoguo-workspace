#!/usr/bin/env python3
# 日程冲突日检（零 token）：读 events.db（经 calctl list --json），查未来 30 天同一 owner 的时间冲突
import json, subprocess, sys, os, datetime, collections

WS = '/home/j/.openclaw/workspace'
CALCTL = os.path.join(WS, 'tools/calctl.py')
today = datetime.date.today()
until = today + datetime.timedelta(days=31)

def load():
    r = subprocess.run(['python3', CALCTL, 'list', '--json', '--since', str(today), '--until', str(until)], capture_output=True, text=True)
    try:
        return json.loads(r.stdout or '[]')
    except Exception:
        return []

def dt(s):
    for f in ('%Y-%m-%dT%H:%M', '%Y-%m-%d'):
        try:
            return datetime.datetime.strptime(s[:16] if 'T' in s else s[:10], f)
        except Exception:
            pass
    return None

ev = load()
by_owner = collections.defaultdict(list)
for e in ev:
    if e.get('status') not in (None, 'active'):
        continue
    s, t = dt(e.get('ts_start', '')), dt(e.get('ts_end', ''))
    if not s:
        continue
    if not t or t <= s:
        t = s + datetime.timedelta(minutes=30)
    by_owner[e.get('owner') or '未标注'].append((s, t, e))

conf = []
for owner, lst in by_owner.items():
    lst.sort(key=lambda x: x[0])
    for i in range(len(lst)):
        for k in range(i + 1, len(lst)):
            a, b = lst[i], lst[k]
            if b[0] >= a[1]:
                break
            conf.append((owner, a, b))

if conf:
    lines = ['【日程冲突】未来 30 天发现 %d 处' % len(conf)]
    for owner, a, b in conf:
        lines.append('- %s：%s（#%s）与 %s（#%s）重叠' % (
            owner, a[0].strftime('%m-%d %H:%M'), a[2].get('id'), b[0].strftime('%m-%d %H:%M'), b[2].get('id')))
    msg = chr(10).join(lines)
    print(msg)
    _env = dict(os.environ); _env["NOTIFY_IMPORTANT"] = "1"  # 日程冲突属重要提醒
    subprocess.run([os.path.join(WS, 'tools/notify.sh'), msg], capture_output=True, env=_env)
    sys.exit(1)
print('OK 未来 30 天无时间冲突（%d 条日程，%d 位 owner）' % (len(ev), len(by_owner)))
