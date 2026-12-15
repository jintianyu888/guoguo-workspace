#!/usr/bin/env python3
# space-policy.py v1 (2026-12-15) — 空间规则执行器（读 state/disk/policy.json 唯一真源）
# 默认 dry（只列候选）；--apply 才删。看门狗保护：state/disk/.freeze 存在立即停手。
# 台账：state/disk/reclaim-ledger.jsonl（先记后删）
import os, sys, json, time, re, fnmatch, shutil
from datetime import datetime, date
from pathlib import Path

W = Path('/home/j/.openclaw/workspace')
POLICY = W / 'state/disk/policy.json'
FREEZE = W / 'state/disk/.freeze'
LEDGER = W / 'state/disk/reclaim-ledger.jsonl'
APPLY = '--apply' in sys.argv
DRY_RUN_FAIL = False

def human(n):
    f = float(n)
    for u in ('B','K','M','G','T'):
        if abs(f) < 1024 or u == 'T':
            return ('%.1f%s' % (f, u)) if u not in 'BK' else ('%d%s' % (int(f), u))
        f /= 1024.0

def load_policy():
    try:
        p = json.loads(POLICY.read_text())
    except Exception as e:
        print('ERR policy.json 不可读:', e); sys.exit(2)
    if 'disks' not in p or 'rules' not in p:
        print('ERR policy.json 缺 disks/rules'); sys.exit(2)
    return p

def disk_pct(path):
    try:
        u = shutil.disk_usage(path)
        return round(u.used * 100.0 / u.total, 1), u.free
    except Exception:
        return None, None

def anchored(root, p):
    """realpath 必须仍在 root 之下，且非符号链接"""
    try:
        rp = os.path.realpath(p)
        rr = os.path.realpath(root)
        if os.path.islink(p):
            return False
        return rp.startswith(rr.rstrip('/') + '/')
    except Exception:
        return False

def size_of(p):
    try:
        st = os.stat(p)
        if os.path.isdir(p):
            t = 0
            for r, ds, fs in os.walk(p):
                for f in fs:
                    try: t += os.path.getsize(os.path.join(r, f))
                    except OSError: pass
            return t
        return st.st_size
    except OSError:
        return 0

def scan_rule(rule, now):
    root = rule.get('path')
    match = rule.get('match', '*')
    kind = rule.get('kind')
    cands = []
    if not root or not os.path.isdir(root):
        return cands, 'root_missing'
    try:
        if not os.listdir(root):
            return cands, 'root_empty'
    except OSError:
        return cands, 'root_unreadable'
    entries = [e for e in Path(root).iterdir() if fnmatch.fnmatch(e.name, match)]
    entries.sort(key=lambda e: e.stat().st_mtime, reverse=True)
    if kind == 'retention':
        keep = int(rule.get('keep', 1))
        for e in entries[keep:]:
            cands.append((e, int((now - e.stat().st_mtime) / 86400)))
    elif kind == 'trash':
        days = float(rule.get('max_age_days', 30))
        for e in entries:
            age = (now - e.stat().st_mtime) / 86400.0
            if age >= days:
                cands.append((e, int(age)))
    elif kind == 'tier':
        # 同日多次重跑只留最新一组；同 ts 有 .gpg 时明文 tar.gz 不留（只留最近 1 份由 keep_plain 控制）
        from collections import defaultdict
        groups = defaultdict(list)
        for e in entries:
            m = re.search(r'(\d{8}-\d{4})', e.name)
            if m:
                groups[m.group(1)].append(e)
        by_day = defaultdict(list)
        for ts, fs in groups.items():
            by_day[ts.split('-')[0]].append(ts)
        keep_ts = set()
        for day, tss in by_day.items():
            keep_ts.add(max(tss))
        keep_plain = int(rule.get('keep_plain', 1))
        plain_left = 0
        for e in sorted(entries, key=lambda x: x.stat().st_mtime, reverse=True):
            m = re.search(r'(\d{8}-\d{4})', e.name)
            ts = m.group(1) if m else None
            if e.name.endswith('.sha256') or e.name == 'SHA256SUMS':
                continue
            if ts and ts not in keep_ts:
                cands.append((e, int((now - e.stat().st_mtime) / 86400)))
                continue
            if e.name.endswith('.tar.gz'):
                # 同 ts 有 gpg 则明文可删；否则只保留最近 keep_plain 份明文
                sib = e.with_name(e.name + '.gpg')
                if sib.exists():
                    cands.append((e, int((now - e.stat().st_mtime) / 86400))); continue
                if plain_left >= keep_plain:
                    cands.append((e, int((now - e.stat().st_mtime) / 86400))); continue
                plain_left += 1
    elif kind == 'db-snap':
        days = int(rule.get('keep_days', 14))
        seen_day_prefix = set()
        for e in entries:
            st = e.stat()
            if now - st.st_mtime < 86400:
                continue
            m = re.search(r'(\d{8})', e.name)
            prefix = e.name.split('-')[0]
            day = m.group(1) if m else datetime.fromtimestamp(st.st_mtime).strftime('%Y%m%d')
            age_d = (now - st.st_mtime) / 86400.0
            key = (prefix, day)
            if age_d <= days and key not in seen_day_prefix:
                seen_day_prefix.add(key); continue
            cands.append((e, int(age_d)))
    else:
        return cands, 'kind_skip'
    return cands, 'ok'

def main():
    now = time.time()
    if FREEZE.exists():
        print('FROZEN: state/disk/.freeze 存在，跳过（只读退出）'); return 0
    pol = load_policy()
    levels = {'L1', 'L2'} if not APPLY else None
    # 水位：任一分区 >= warn 才放行 L2
    pcts = {}
    l2 = False
    for m, d in pol['disks'].items():
        pct, free = disk_pct(m if os.path.exists(m) else '/')
        pcts[d.get('label', m)] = pct
        if pct is not None and pct >= d.get('warn', 85):
            l2 = True
    print('空间规则扫描 %s  apply=%s' % (datetime.now().strftime('%F %H:%M'), APPLY))
    print(' 水位: ' + '  '.join('%s %s%%' % (k, v) for k, v in pcts.items() if v is not None))
    print(' L2 放行: %s' % ('是（有盘 ≥85%）' if l2 else '否（全绿，只跑 L1）'))
    allowed = {'L1'} | ({'L2'} if l2 else set())
    # 任一 rule 的 require_sha 文件存在才放行该规则
    total = 0; items = []
    for rule in pol['rules']:
        rid = rule.get('id'); kind = rule.get('kind')
        if kind not in ('retention', 'trash', 'db-snap', 'tier'):
            continue
        lvl = rule.get('level', 'L1')
        if lvl not in allowed:
            continue
        req = rule.get('require_sha')
        if req:
            shaf = Path(rule['path']) / (req + '.sha256')
            if not (shaf.exists() and shaf.stat().st_size > 16):
                print(' SKIP %s: 待 %s.sha256 校验' % (rid, req)); continue
        cands, st = scan_rule(rule, now)
        if st != 'ok':
            print(' SKIP %s: %s' % (rid, st)); continue
        for p, age in cands:
            if not anchored(rule['path'], str(p)):
                print(' REJECT %s: 不在白名单下 %s' % (rid, p)); continue
            sz = size_of(str(p))
            items.append(dict(rule=rid, path=str(p), size=sz, age_d=age, level=lvl))
            total += sz
        if cands:
            print(' %s %s: %d 项 %s  (例 %s)' % (lvl, rid, len(cands), human(sum(size_of(str(p)) for p, _ in cands)), cands[0][0].name))
    print(' 合计候选 %d 项，预计回收 %s' % (len(items), human(total)))

    if not APPLY:
        if items:
            for it in items[:8]:
                print('   [dry] %s %s  %s 龄%d天' % (it['level'], it['rule'], os.path.basename(it['path']), it['age_d']))
        return 0

    # 2026-12-15 单日删除量熔断（双审采纳）：当日 ledger 已删 + 本批 > MAX_DAILY_GB 即中止
    MAX_DAILY_GB = float(os.environ.get('SP_MAX_DAILY_GB', '500'))
    today = datetime.now().strftime('%Y-%m-%d')
    used_today = 0
    if LEDGER.exists():
        for ln in LEDGER.read_text().splitlines():
            try:
                j = json.loads(ln)
                if j.get('ts', '').startswith(today) and j.get('action') == 'delete':
                    used_today += int(j.get('size', 0))
            except Exception:
                pass
    if used_today + total > MAX_DAILY_GB * 1e9:
        print(' 熔断: 今日已删 %.1fG + 本批 %.1fG > 上限 %.0fG，中止' % (used_today/1e9, total/1e9, MAX_DAILY_GB))
        return 3
    done = 0; freed = 0
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    for it in items:
        p = it['path']
        # 在途宽限：mtime 10 分钟内不碰
        try:
            if now - os.stat(p).st_mtime < 600:
                print(' BUSY %s（10 分钟内改动）' % p); continue
        except OSError:
            continue
        rec = dict(ts=datetime.now().isoformat(timespec='seconds'), rule=it['rule'], path=p,
                   size=it['size'], age_d=it['age_d'], action='delete')
        with open(LEDGER, 'a') as f:   # 先记后删
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        try:
            if os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p)
            else:
                os.remove(p)
            done += 1; freed += it['size']
        except Exception as e:
            print(' ERR %s: %s' % (p, e))
    print(' 已删 %d 项，释放 %s' % (done, human(freed)))
    return 0

if __name__ == '__main__':
    sys.exit(main())
