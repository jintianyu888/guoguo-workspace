#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""msg-format-check.py — 校验推送消息是否统一格式（R74）

读 state/alerts/alerts.jsonl 最近 N 条（默认 20），首行必须以统一图标开头，
否则输出不合格条目并以 rc=1 退出。只看 START 之后的记录。
"""
import json, sys, os
P='/home/j/.openclaw/workspace/state/alerts/alerts.jsonl'
SINCE='2026-12-10T00:30'
ICONS=('🚨','⚠️','✅','📊','📋','📦','💡','🧾','❓','⏰','📌')
def main():
    n=int(sys.argv[1]) if len(sys.argv)>1 else 20
    if not os.path.exists(P):
        print('MSG_FORMAT_OK (no alerts)'); return 0
    recs=[]
    for line in open(P,encoding='utf-8'):
        try: r=json.loads(line)
        except Exception: continue
        if r.get('ts','')>=SINCE: recs.append(r)
    recs=recs[-n:]
    bad=[r for r in recs if not (r.get('text','') or '').lstrip().startswith(ICONS)]
    if not recs:
        print('MSG_FORMAT_OK (no new records)'); return 0
    if bad:
        print(f'MSG_FORMAT_FAIL {len(bad)}/{len(recs)}')
        for r in bad[:5]:
            print(' -', r.get('ts'), (r.get('text','')[:60]).replace(chr(10),' '))
        return 1
    print(f'MSG_FORMAT_OK {len(recs)}/{len(recs)}')
    return 0
if __name__=='__main__':
    sys.exit(main())