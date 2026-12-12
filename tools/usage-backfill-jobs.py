#!/usr/bin/env python3
# usage-backfill-jobs.py v1.0 (2026-12-12) —— 给历史 ledger 行补 jobId（只补空的，绝不覆盖已有）
# 用法: python3 tools/usage-backfill-jobs.py [--days 3] [--apply]
# 默认空跑；--apply 才写（先备份 ledger.jsonl.bak-时间戳）
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

W = '/home/j/.openclaw/workspace'
LEDGER = f'{W}/state/usage-meter/ledger.jsonl'

import importlib.util
spec = importlib.util.spec_from_file_location('um', f'{W}/tools/usage-meter.py')
um = importlib.util.module_from_spec(spec)
spec.loader.exec_module(um)
from datetime import datetime


def main():
    args = sys.argv[1:]
    days = int(args[args.index('--days') + 1]) if '--days' in args else 3
    apply = '--apply' in args
    idx = um.load_job_runs(days)
    n = hit = 0
    out = []
    for line in open(LEDGER, encoding='utf-8', errors='ignore'):
        line = line.rstrip('\n')
        if not line.strip():
            continue
        n += 1
        try:
            d = json.loads(line)
        except Exception:
            out.append(line)
            continue
        if d.get('jobId') or not d.get('ts'):
            out.append(line)
            continue
        try:
            ts = int(datetime.strptime(d['ts'], '%Y-%m-%d %H:%M:%S').replace(tzinfo=um.TZ).timestamp() * 1000)
        except Exception:
            out.append(line)
            continue
        agent = d.get('agentId') or d.get('agent') or ''
        m = None
        best = None
        for s0, e0, jid, jname, receipt in idx.get(agent, ()):
            if e0 - s0 > 600000:      # 历史回填更保守：跳过 >10 分钟的长窗口，防吞对话
                continue
            if s0 - 30000 <= ts <= e0 + 120000:
                key = (e0 - s0, abs(ts - s0))
                if best is None or key < best[0]:
                    best = (key, jid, jname, receipt)
        if best:
            m = (best[0][1], best[1], best[2], best[3])
        if m:
            d['agentId'] = d.get('agent')
            d['jobId'], d['jobName'], d['runId'] = m[1], m[2], m[3]
            hit += 1
            out.append(json.dumps(d, ensure_ascii=False))
        else:
            out.append(line)
    print(f'共 {n} 行，补上 jobId {hit} 行（{hit/max(n,1)*100:.1f}%）')
    if not apply:
        print('（空跑，未写入；加 --apply 生效）')
        return
    bak = f'{LEDGER}.bak-{time.strftime("%Y%m%d-%H%M%S")}'
    os.link(LEDGER, bak)
    tmp = LEDGER + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write('\n'.join(out) + '\n')
    os.replace(tmp, LEDGER)
    print(f'已写入，备份 {bak}')


if __name__ == '__main__':
    main()
