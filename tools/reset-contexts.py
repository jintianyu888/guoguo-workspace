#!/usr/bin/env python3
"""reset-contexts.py — 批量重置管家会话上下文（等价每个管家收到 /new）
用法:
  python3 tools/reset-contexts.py list                 # 每个管家最新会话一览
  python3 tools/reset-contexts.py reset --agent fitness
  python3 tools/reset-contexts.py reset --all --days 7 [--yes]
  python3 tools/reset-contexts.py reset --all --all-sessions --yes
说明:
  - 只重置会话上下文（开启新 session），旧 transcript 仍在 store 里，可查不可续
  - 不动文件、账本、配置、cron
  - 默认跳过 main（避免把当前对话打断），要重置 main 加 --include-main
退出: 0 成功 / 1 有失败 / 2 参数错
"""
import json, subprocess, sys, time

CLI = 'openclaw'


def sh(cmd, t=120):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t)


def sessions():
    out = sh(f'{CLI} sessions --all-agents --json --limit all', 180).stdout
    try:
        return json.loads(out).get('sessions') or []
    except Exception:
        return []


def by_agent(rows):
    m = {}
    for s in rows:
        k = s.get('key') or ''
        parts = k.split(':')
        ag = parts[1] if len(parts) > 2 and parts[0] == 'agent' else 'unknown'
        m.setdefault(ag, []).append(s)
    for ag in m:
        m[ag].sort(key=lambda x: -(x.get('updatedAt') or 0))
    return m


def reset(key):
    p = json.dumps({'key': key})
    r = sh(f"{CLI} gateway call sessions.reset --params '{p}' --json --timeout 20000", 60)
    try:
        d = json.loads(r.stdout)
        return bool(d.get('ok')), (d.get('entry') or {}).get('sessionId') or d.get('error')
    except Exception:
        return False, (r.stderr or r.stdout)[:200]


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ('list', 'reset'):
        print(__doc__)
        return 2
    mode = sys.argv[1]
    args = sys.argv[2:]
    rows = sessions()
    m = by_agent(rows)
    if mode == 'list':
        print(f'共 {len(rows)} 个会话，{len(m)} 个管家')
        for ag in sorted(m):
            s = m[ag][0]
            age = (time.time() * 1000 - (s.get('updatedAt') or 0)) / 3600000
            print(f'  {ag:<16} 会话 {len(m[ag]):>2}  最新 {age:>6.1f}h 前  {s.get("key")}')
        return 0

    # reset
    days = None
    all_sessions = False
    yes = '--yes' in args
    agent = None
    include_main = '--include-main' in args
    for i, a in enumerate(args):
        if a == '--agent' and i + 1 < len(args):
            agent = args[i + 1]
        if a == '--days' and i + 1 < len(args):
            days = float(args[i + 1])
        if a == '--all-sessions':
            all_sessions = True
    if agent:
        targets = [(agent, s) for s in m.get(agent, [])[:1]]
    else:
        cutoff = time.time() * 1000 - (days * 86400000 if days else 7 * 86400000)
        targets = []
        for ag in sorted(m):
            if ag == 'main' and not include_main:
                continue
            pool = m[ag] if all_sessions else m[ag][:1]
            for s in pool:
                if days is None or (s.get('updatedAt') or 0) >= cutoff:
                    targets.append((ag, s))
    if not targets:
        print('没有匹配的会话')
        return 0
    print(f'将重置 {len(targets)} 个会话（每个管家开新 session，旧历史保留）')
    for ag, s in targets[:10]:
        print(f'  {ag}  {(s.get("key") or "")[:70]}')
    if len(targets) > 10:
        print(f'  ... 其余 {len(targets)-10} 个')
    if not yes:
        print('未加 --yes，仅预览。确认后重跑并加 --yes')
        return 0
    ok = fail = 0
    lines = [f'# 上下文重置 {time.strftime("%F %T")}']
    for ag, s in targets:
        good, info = reset(s.get('key'))
        lines.append(f'- {ag} {"OK" if good else "FAIL"} {info}')
        ok += good
        fail += (not good)
        print(f'  {ag:<16} {"OK" if good else "FAIL"} {info}')
    open('/home/j/.openclaw/workspace/state/work/reset-contexts.log', 'a').write('\n'.join(lines) + '\n\n')
    print(f'完成：成功 {ok}，失败 {fail}')
    return 0 if fail == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
