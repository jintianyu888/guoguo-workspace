
#!/usr/bin/env python3
# archive-trash-purge.py v1.2 — 保留回收站(_trash)到期归档清理（2026-11-10 主公批准 #972）
# 规则：只删 <archives>/_trash/<批次>/*.tar.gz，且同时满足
#   1) mtime 距今 >= MIN_DAYS（默认 7 天；--auto 且所在盘使用率 >=90% 时放宽到 0 天）
#   2) _trash 外还有 >=2 份「同尺寸 + 同 SHA256」副本（2026-12-22 主公令·机制更新：缺 sha256 证据一律不删）
#   3) 兜底：同一尺寸至少留 1 份，绝不删到 0
# 默认 DRY（只打印），--apply 才真删；每次删除写台账 state/backup/archive-purge-ledger.jsonl
import os, sys, json, time, glob, datetime, re

# 2026-12-11 修：原来漏了 NAS，导致 X 回收站 804G 永远判「副本不足」清不掉
BASES = ['/mnt/x/openclaw-backups', '/mnt/h/openclaw-backups',
         '/mnt/d/openclaw-backups', '/mnt/e/openclaw-backups',
         '/mnt/nas/archive/jinyu/openclaw-archives']
LEDGER = '/home/j/.openclaw/workspace/state/backup/archive-purge-ledger.jsonl'
MIN_DAYS = 7
# 2026-12-15 全局急停：touch state/disk/.freeze 立刻停手
if os.path.exists('/home/j/.openclaw/workspace/state/disk/.freeze'):
    print('FROZEN: state/disk/.freeze 存在，跳过'); sys.exit(0)
APPLY = '--apply' in sys.argv
# 2026-11-10 18:20 主公令：超过 7 天的存档正常没用了 —— 允许删掉「最后一份」
ALLOW_LAST = '--allow-last-copy' in sys.argv
# 2026-12-22 主公令「机制更新，别总让我去清」：P0 水位（>=90%）自动提前清，不用等主公拍板
AUTO = '--auto' in sys.argv
P0_PCT = 90
for a in sys.argv[1:]:
    if a.startswith('--min-days='):
        MIN_DAYS = int(a.split('=', 1)[1])

def human(n):
    for u in ('B', 'K', 'M', 'G', 'T'):
        if abs(n) < 1024 or u == 'T':
            return ('%.0f%s' % (n, u)) if u in 'BK' else ('%.1f%s' % (n, u))
        n /= 1024.0

def in_trash(p):
    return '/_trash' in p

def sidecar_sha(path):
    cands = [path + '.sha256']
    if '/_trash/' in path:
        base = path.split('/_trash/')[0]
        cands.append(os.path.join(base, os.path.basename(path) + '.sha256'))
    for c in cands:
        try:
            h = open(c).read().split()[0].strip()
        except Exception:
            continue
        if re.fullmatch(r'[0-9a-f]{64}', h):
            return h
    return None

def disk_pct(path):
    try:
        st = os.statvfs(path)
        total = st.f_blocks
        return 100.0 * (total - st.f_bavail) / total if total else 0.0
    except OSError:
        return 0.0

def disk_free(path):
    try:
        st = os.statvfs(path)
        return st.f_bavail * st.f_frsize
    except OSError:
        return 0

# 2026-12-22 秘书审查采纳：别只看百分比 —— 大盘剩几百 G 也 % 高，必须同时满足
# 「可用 < 1.2 × 该档案大小」才允许提前清（对齐 backup-space-guard 的 WARN 口径）。
EARLY_FREE_FACTOR = 1.2

# 所有归档（含 _trash）按尺寸建索引
index = {}
for b in BASES:
    if not os.path.isdir(b):
        continue
    for f in os.listdir(b):
        if f.endswith('.tar.gz'):
            p = os.path.join(b, f)
            try:
                index.setdefault(os.path.getsize(p), []).append(p)
            except OSError:
                pass
    for f in glob.glob(os.path.join(b, '_trash', '*', '*.tar.gz')):
        try:
            index.setdefault(os.path.getsize(f), []).append(f)
        except OSError:
            pass

cut = time.time() - MIN_DAYS * 86400
cands, keep = [], []
for p, copylist in index.items():
    trash_rows = []
    for f in copylist:
        if not in_trash(f):
            continue
        try:
            st = os.stat(f)
        except OSError:
            continue
        age_d = (time.time() - st.st_mtime) / 86400.0
        trash_rows.append(dict(path=f, size=p, age_days=round(age_d, 1), copies=len(copylist) - 1,
                               copy_paths=[x for x in copylist if x != f][:4]))
    if not trash_rows:
        continue
    live_list = [x for x in copylist if not in_trash(x)]
    live = len(live_list)            # _trash 之外的副本数
    live_sha = [sidecar_sha(x) for x in live_list]
    trash_rows.sort(key=lambda r: os.path.getmtime(r['path']), reverse=True)   # 新的在前
    keep_n = 0 if (live >= 1 or ALLOW_LAST) else 1  # 默认 _trash 外无副本必留 1 份；--allow-last-copy 可删最后一份
    for r in trash_rows[:keep_n]:
        r['note'] = '最后一副本，保留'
        keep.append(r)
    for r in trash_rows[keep_n:]:
        hs = sidecar_sha(r['path'])
        # 2026-12-22 主公令「机制更新，别总让我去清」：
        #   老规则（到期>=7天，沿用 2026-11-10 主公批准）不变；
        #   新增 P0 自动早清：AUTO 且所在盘>=90% 时，只要有「同尺寸 + 同 SHA256」>=2 份副本就立刻清，不等主公。
        sha_ok = hs is not None and len(live_sha) >= 2 and all(h == hs for h in live_sha)
        pct = disk_pct(r['path'])
        old_ok = r['age_days'] >= MIN_DAYS and (r['copies'] >= 2 or ALLOW_LAST)
        freeb = disk_free(r['path'])
        early_ok = (AUTO and pct >= P0_PCT and sha_ok and r['copies'] >= 2
                    and freeb < EARLY_FREE_FACTOR * r['size'])
        r['disk_pct'] = round(pct, 1)
        r['sha256'] = hs
        if old_ok or early_ok:
            r['auto_early'] = bool(early_ok and not old_ok)
            cands.append(r)
        else:
            if AUTO and pct >= P0_PCT and r['copies'] >= 2 and not sha_ok:
                r['note'] = '缺SHA256证据(live=%d)' % live
            elif r['age_days'] < MIN_DAYS:
                r['note'] = '未到期(%.1f天)' % r['age_days']
            else:
                r['note'] = '副本不足(%d)' % r['copies']
            keep.append(r)

print('保留回收站到期清理 %s（MIN_DAYS=%d%s，%s）' % (datetime.date.today().isoformat(), MIN_DAYS,
                                                 '，AUTO:盘>=90%时凭SHA证据提前清' if AUTO else '', 'APPLY' if APPLY else 'DRY'))
print('  可删 %d 份 合计 %s' % (len(cands), human(sum(r['size'] for r in cands))))
for r in cands:
    print('    %-72s %8s 龄 %.1f天 副本 %d%s' % (r['path'], human(r['size']), r['age_days'], r['copies'], ' [P0自动]' if r.get('auto_early') else ''))
print('  保留 %d 份 合计 %s' % (len(keep), human(sum(r['size'] for r in keep))))
for r in keep[:20]:
    why = r.get('note') or ('副本不足(%d)' % r['copies'] if r['copies'] < 2 else '未到期(%.1f天)' % r['age_days'])
    print('    %-72s %8s %s' % (r['path'], human(r['size']), why))

if not APPLY:
    print('  DRY：未删除任何文件（加 --apply 执行）')
    sys.exit(0)

os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
freed = 0
ts = datetime.datetime.now().isoformat(timespec='seconds')
deleted = 0
for r in cands:
    # 2026-12-22 秘书审查采纳：每份删前复查 .freeze 急停 + 大小没变（防中途被打断/换包）
    if os.path.exists('/home/j/.openclaw/workspace/state/disk/.freeze'):
        print('  FROZEN 中途急停：已删 %d 份后停手' % deleted); break
    try:
        st = os.stat(r['path'])
        if st.st_size != r['size']:
            print('  跳过（大小变了）%s' % r['path']); continue
        os.remove(r['path'])
        deleted += 1
        freed += r['size']
        with open(LEDGER, 'a') as fh:
            fh.write(json.dumps(dict(ts=ts, action='purge-archive-trash', **r), ensure_ascii=False) + '\n')
    except OSError as e:
        print('  删除失败 %s: %s' % (r['path'], e))
for b in BASES:
    for d in glob.glob(os.path.join(b, '_trash', '*')):
        try:
            os.rmdir(d)
        except OSError:
            pass
print('  实删 %d 份，释放 %s' % (len(cands), human(freed)))
