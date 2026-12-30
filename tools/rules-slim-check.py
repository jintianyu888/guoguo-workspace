#!/usr/bin/env python3
"""rules-slim-check.py — 规则文件精简周审体检（零 token）
用法: python3 tools/rules-slim-check.py [--root PATH] [--redlines PATH] [--json]
检查：主区 AGENTS/USER/MEMORY 体积、红线关键词、COMMON/NEW-SESSION 注入块、其他管家超 8KB 数量。
退出码：0=通过（可带 WARN），1=失败。"""
import argparse, hashlib, json, os, sys
from datetime import datetime
from pathlib import Path

WS = Path('/home/j/.openclaw/workspace')
LIMITS = {'AGENTS.md': 8192, 'USER.md': 4096, 'MEMORY.md': 8192}
BLOCKS = {'COMMON': '<!-- COMMON:BEGIN', 'NEW-SESSION': '<!-- NEW-SESSION-RULE:v1 BEGIN'}

def norm(s):
    return ''.join(s.split())

def agent_files():
    out = {str(WS / 'AGENTS.md')}
    cfg = Path('/home/j/.openclaw/openclaw.json')
    if cfg.is_file():
        try:
            d = json.loads(cfg.read_text(encoding='utf-8'))
            for v in ((d.get('agents') or {}).get('entries') or {}).values():
                p = (v or {}).get('workspace')
                if p:
                    out.add(str(Path(p) / 'AGENTS.md'))
        except Exception:
            pass
    return sorted(p for p in out if Path(p).is_file())

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default=str(WS))
    ap.add_argument('--redlines', default=str(WS / 'state/rules/redlines.txt'))
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args()
    root = Path(a.root)
    files = {n: (root / n).read_text(encoding='utf-8') for n in LIMITS}
    sizes = {n: len(v.encode('utf-8')) for n, v in files.items()}
    oversize = [f'{n} {sizes[n]}>{LIMITS[n]}' for n in LIMITS if sizes[n] > LIMITS[n]]

    blob = norm('\n'.join(files.values()))
    rd = Path(a.redlines)
    need = [x.strip() for x in rd.read_text(encoding='utf-8').splitlines() if x.strip()] if rd.is_file() else []
    miss = [x for x in need if norm(x) not in blob]

    block_bad = []
    over_agents = []
    afiles = agent_files()
    for f in afiles:
        s = Path(f).read_text(encoding='utf-8', errors='replace')
        for name, marker in BLOCKS.items():
            c = s.count(marker)
            if c != 1:
                block_bad.append(f'{f}: {name} x{c}')
        if Path(f) != root / 'AGENTS.md':
            b = len(s.encode('utf-8'))
            if b > 8192:
                over_agents.append((b, f))

    main_block_bad = [x for x in block_bad if x.startswith(str(root / 'AGENTS.md'))]
    fails = []
    if oversize: fails.append('主区超限: ' + '; '.join(oversize))
    if miss: fails.append('红线缺失: ' + '; '.join(miss))
    if block_bad: fails.append('注入块异常: ' + '; '.join(block_bad[:8]))
    if not afiles: fails.append('未找到管家 AGENTS.md')
    if not rd.is_file(): fails.append(f'红线清单不存在: {rd}')
    warns = []
    if over_agents: warns.append(f'其他管家 AGENTS >8192 共 {len(over_agents)} 个')
    status = 'PASS' if not fails else 'FAIL'

    if a.json:
        print(json.dumps({
            'status': status, 'sizes': sizes, 'limits': LIMITS,
            'redlines': len(need), 'redlines_missing': miss,
            'blocks_bad': block_bad[:20], 'block_bad_count': len(block_bad),
            'agents_files': len(afiles), 'agents_over8k': len(over_agents),
            'warns': warns, 'fails': fails,
            'redlines_sha256': hashlib.sha256(rd.read_bytes()).hexdigest() if rd.is_file() else None,
        }, ensure_ascii=False, indent=1))
    else:
        print('规则文件精简体检 ·', datetime.now().strftime('%F %T'))
        print('主区：' + '｜'.join(f'{n}={sizes[n]}/{LIMITS[n]}' for n in LIMITS))
        print(f'红线：{len(need)} 项｜缺失：{len(miss)}' + (f'｜缺 {miss}' if miss else ''))
        print(f'注入块：管家 {len(afiles)} 个｜异常 {len(block_bad)} 处')
        if over_agents:
            top = sorted(over_agents, reverse=True)[:5]
            print(f'其他管家 >8KB：{len(over_agents)} 个｜最大 {top[0][0]}B（{Path(top[0][1]).parent.name}）')
        for w in warns: print('WARN:', w)
        for f in fails: print('FAIL:', f)
        print('RESULT', status)
    return 0 if status == 'PASS' else 1

if __name__ == '__main__':
    raise SystemExit(main())
