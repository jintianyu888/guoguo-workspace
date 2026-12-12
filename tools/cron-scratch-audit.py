#!/usr/bin/env python3
# cron-scratch-audit.py v1.0 (2026-12-12) —— 只读审计：skipIfScratchEmpty + scratch 存在性
# 背景：scratch 缺失时 skipIfScratchEmpty 不生效，agentTurn 会照跑（白烧模型）。
# 用法: python3 tools/cron-scratch-audit.py [--json]
import json, subprocess, sys

def cron_list():
    out = subprocess.run(['openclaw', 'cron', 'list', '--json'], capture_output=True, timeout=60).stdout
    return (json.loads(out.decode('utf-8', 'ignore') or '{}').get('jobs') or [])

def scratch(job_id):
    try:
        out = subprocess.run(['openclaw', 'cron', 'scratch', job_id, '--json'],
                             capture_output=True, timeout=25).stdout
        d = json.loads(out.decode('utf-8', 'ignore') or '{}')
        cur = d.get('currentRevision')
        sc = d.get('scratch')
        content = (sc or {}).get('content') if isinstance(sc, dict) else None
        return cur, content
    except Exception as e:
        return None, None

def main():
    jobs = cron_list()
    rows = []
    for j in jobs:
        pl = j.get('payload') or {}
        if pl.get('kind') != 'agentTurn' or not j.get('enabled'):
            continue
        skip = bool(pl.get('skipIfScratchEmpty'))
        rev, content = (None, None)
        if skip:
            rev, content = scratch(j.get('id'))
        rows.append({
            'id': j.get('id'), 'name': j.get('name'), 'agent': j.get('agentId'),
            'expr': (j.get('schedule') or {}).get('expr') or ('every %.0fmin' % ((j.get('schedule') or {}).get('everyMs', 0) / 60000)),
            'skip': skip, 'rev': rev,
            'scratch_len': len(content or ''),
        })
    risk = [r for r in rows if r['skip'] and (r['rev'] is None or r['rev'] == 0)]
    dead = [r for r in rows if r['scratch_len'] > 0]
    print('启用 agentTurn: %d，其中 skipIfScratchEmpty: %d' % (len(rows), sum(1 for r in rows if r['skip'])))
    print('')
    print('## 风险：带 skip 但 scratch 不存在（等于每次都跑）')
    if not risk:
        print('- 无')
    for r in risk:
        print('- %s | %s | %s | rev=%s' % (r['name'], r['agent'], r['expr'], r['rev']))
    print('')
    print('## 反向：scratch 非空（写了活）')
    if not dead:
        print('- 无')
    for r in dead:
        print('- %s | %s | %s | %d 字' % (r['name'], r['agent'], r['expr'], r['scratch_len']))
    if '--json' in sys.argv:
        print('')
        print(json.dumps(rows, ensure_ascii=False, indent=1))

if __name__ == '__main__':
    main()
