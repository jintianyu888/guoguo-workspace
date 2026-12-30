#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""skill-id.py — 技能包编号与版本台账（2026-12-10 主公令）

每个技能包必须有唯一编号（S001…），更新必须升版本号。
用法：
  python3 tools/skill-id.py assign     # 给缺编号的技能补编号，写台账
  python3 tools/skill-id.py next       # 打印下一个可用编号
  python3 tools/skill-id.py sync       # 从 SKILL.md 同步版本/日期到台账
  python3 tools/skill-id.py check      # 校验编号唯一且与台账一致（rc=1 不合格）
  python3 tools/skill-id.py show <name>
"""
import os, re, sys, json, datetime

SHARED = '/home/j/.openclaw/shared-skills'
REG = '/home/j/.openclaw/workspace/state/skills/registry.json'

def load():
    try:
        return json.load(open(REG, encoding='utf-8'))
    except Exception:
        return {'updated': '', 'next': 1, 'items': []}

def save(d):
    d['updated'] = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
    os.makedirs(os.path.dirname(REG), exist_ok=True)
    json.dump(d, open(REG, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

def skills():
    out = []
    for n in sorted(os.listdir(SHARED)):
        p = os.path.join(SHARED, n, 'SKILL.md')
        if n.startswith('.') or not os.path.isfile(p):
            continue
        out.append((n, p))
    return out

def field(text, key):
    m = re.search(r'^' + key + r':\s*(.+)$', text, re.M)
    return m.group(1).strip() if m else ''

def ensure_field(path, key, value):
    s = open(path, encoding='utf-8').read()
    if re.search(r'^' + key + r':', s, re.M):
        return False
    m = re.search(r'^name:.*$', s, re.M)
    if m:
        pos = m.end()
        s = s[:pos] + '\n' + key + ': ' + value + s[pos:]
    else:
        s = s.replace('---\n', '---\n' + key + ': ' + value + '\n', 1)
    open(path, 'w', encoding='utf-8').write(s)
    return True

def set_field(path, key, value):
    """写字段：已有就替换，没有就插入（撞号重发时必须覆盖旧 id）。"""
    s = open(path, encoding='utf-8').read()
    if re.search(r'^' + key + r':', s, re.M):
        s2 = re.sub(r'^' + key + r':.*$', key + ': ' + value, s, count=1, flags=re.M)
        if s2 != s:
            open(path, 'w', encoding='utf-8').write(s2)
            return True
        return False
    return ensure_field(path, key, value)

def id_num(sid):
    m = re.match(r'^S(\d+)$', str(sid or ''))
    return int(m.group(1)) if m else None


def tidy():
    order = ['name', 'description', 'id', 'version', 'updated', 'tags', 'platforms', 'related_skills']
    fixed = 0
    for n, p in skills():
        s = open(p, encoding='utf-8').read()
        m = re.match(r'^---\n(.*?)\n---\n', s, re.S)
        if not m:
            continue
        lines = m.group(1).split('\n')
        keys = {}
        rest = []
        for l in lines:
            mm = re.match(r'^([A-Za-z_]+):\s*(.*)$', l)
            if mm and mm.group(1) in order:
                keys[mm.group(1)] = mm.group(2)
            elif l.strip():
                rest.append(l)
        new = ['%s: %s' % (k, keys[k]) for k in order if k in keys] + rest
        body = '---\n' + '\n'.join(new) + '\n---\n' + s[m.end():]
        if body != s:
            open(p, 'w', encoding='utf-8').write(body)
            fixed += 1
    print('TIDY %d' % fixed)

def assign():
    d = load()
    by_name = {i['name']: i for i in d['items']}
    used = {i['id'] for i in d['items']}
    nxt = max([n for n in (id_num(i.get('id')) for i in d['items']) if n is not None], default=0) + 1
    todo = [(n, p) for n, p in skills() if n not in by_name]
    todo.sort(key=lambda x: os.path.getmtime(x[1]))
    added = 0
    for n, p in todo:
        s = open(p, encoding='utf-8').read()
        sid = field(s, 'id')
        if not sid or sid in used or id_num(sid) is None:
            while ('S%03d' % nxt) in used:
                nxt += 1
            sid = 'S%03d' % nxt
            nxt += 1
            set_field(p, 'id', sid)
        else:
            nxt = max(nxt, id_num(sid) + 1)
        used.add(sid)
        d['items'].append({'id': sid, 'name': n, 'version': field(s, 'version') or '1.0.0',
                           'updated': field(s, 'updated'), 'desc': field(s, 'description')[:80]})
        added += 1
    d['next'] = max([n for n in (id_num(i.get('id')) for i in d['items']) if n is not None], default=0) + 1
    save(d)
    print('ASSIGNED %d, total %d, next S%03d' % (added, len(d['items']), nxt))

def backfill():
    fixed = 0
    for n, p in skills():
        s = open(p, encoding='utf-8').read()
        ch = False
        v = field(s, 'version')
        if v and re.match(r'^\d+$', v):
            s2 = re.sub(r'^version:.*$', 'version: ' + v + '.0.0', s, count=1, flags=re.M)
            open(p, 'w', encoding='utf-8').write(s2); ch = True
        elif not v:
            ensure_field(p, 'version', '1.0.0'); ch = True
        if not field(s, 'updated'):
            mt = datetime.datetime.fromtimestamp(os.path.getmtime(p)).strftime('%Y-%m-%d')
            ensure_field(p, 'updated', mt); ch = True
        if ch:
            fixed += 1
            print('backfill', n)
    print('BACKFILL %d' % fixed)


def sync():
    d = load()
    by_name = {i['name']: i for i in d['items']}
    ch = 0
    for n, p in skills():
        s = open(p, encoding='utf-8').read()
        it = by_name.get(n)
        if not it:
            continue
        v, u = field(s, 'version') or '1.0.0', field(s, 'updated')
        if it.get('version') != v or it.get('updated') != u:
            it['version'], it['updated'] = v, u
            ch += 1
    save(d)
    print('SYNC %d changed' % ch)

def check():
    d = load()
    ids = [i['id'] for i in d['items']]
    names = {n for n, _ in skills()}
    reg = {i['name']: i for i in d['items']}
    bad = []
    if len(ids) != len(set(ids)):
        bad.append('编号重复')
    nums = [n for n in (id_num(i.get('id')) for i in d['items']) if n is not None]
    invalid = [i.get('name', '?') for i in d['items'] if id_num(i.get('id')) is None]
    if invalid:
        bad.append('编号格式异常 %d: %s' % (len(invalid), ','.join(invalid[:5])))
    maxn = max(nums, default=0)
    nxt = d.get('next')
    if not isinstance(nxt, int) or nxt <= maxn:
        bad.append('next=%r 未大于最大编号 S%03d' % (nxt, maxn))
    miss = names - set(reg)
    if miss:
        bad.append('未入台账 %d: %s' % (len(miss), ','.join(sorted(miss)[:5])))
    for n, p in skills():
        s = open(p, encoding='utf-8').read()
        if not field(s, 'id'):
            bad.append('缺 id: ' + n)
        elif reg.get(n) and field(s, 'id') != reg[n].get('id'):
            bad.append('台账与文件编号不一致: %s (%s != %s)' % (n, reg[n].get('id'), field(s, 'id')))
        if not field(s, 'version'):
            bad.append('缺 version: ' + n)
    if bad:
        print('SKILL_ID_FAIL'); [print(' -', b) for b in bad[:10]]
        return 1
    print('SKILL_ID_OK %d' % len(names))
    return 0

def nextid():
    d = load()
    nxt = max([int(i['id'][1:]) for i in d['items']], default=0) + 1
    print('S%03d' % nxt)

if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'assign': assign()
    elif cmd == 'tidy': tidy()
    elif cmd == 'backfill': backfill()
    elif cmd == 'sync': sync()
    elif cmd == 'check': sys.exit(check())
    elif cmd == 'next': nextid()
    elif cmd == 'show':
        d = load(); n = sys.argv[2]
        for i in d['items']:
            if i['name'] == n: print(i['id'], i['version'], i['updated'])
    else:
        print(__doc__)