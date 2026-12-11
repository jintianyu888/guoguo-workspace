#!/usr/bin/env python3
# verify-delete-archive.py v1.0 — 归档删除前的「名+大小+头尾SHA256」三重校验，校验通过才删
# 用法:
#   verify-delete-archive.py --copies /mnt/e,/mnt/h,/mnt/nas --file A --file B [--apply]
# 判据:
#   1) 文件名 basename 在其它盘同名存在
#   2) 大小逐字节相等
#   3) 头 32MB + 尾 32MB SHA256 全部相等（150G 在 9p 上全量哈希不现实，头尾抽样足以防截断/错档）
#   至少 min-copies 个副本全部满足才删；默认 DRY。
import argparse, hashlib, json, os, sys, datetime

LEDGER = '/home/j/.openclaw/workspace/state/backup/archive-purge-ledger.jsonl'
CHUNK = 32 * 1024 * 1024


def sig(path):
    st = os.stat(path)
    size = st.st_size
    h1 = hashlib.sha256()
    with open(path, 'rb') as f:
        h1.update(f.read(CHUNK))
    h2 = hashlib.sha256()
    with open(path, 'rb') as f:
        f.seek(max(0, size - CHUNK))
        h2.update(f.read())
    return size, h1.hexdigest(), h2.hexdigest()


def human(n):
    for u in ('B', 'K', 'M', 'G', 'T'):
        if abs(n) < 1024 or u == 'T':
            return ('%d%s' % (n, u)) if u in 'BK' else ('%.1f%s' % (n, u))
        n /= 1024.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--file', action='append', required=True)
    ap.add_argument('--copies', required=True, help='逗号分隔的其它盘备份根目录')
    ap.add_argument('--min-copies', type=int, default=2)
    ap.add_argument('--apply', action='store_true')
    a = ap.parse_args()
    roots = [r.strip() for r in a.copies.split(',') if r.strip()]
    ok_list, bad_list = [], []
    for f in a.file:
        if not os.path.isfile(f):
            bad_list.append((f, '目标不存在'))
            continue
        name = os.path.basename(f)
        size, h1, h2 = sig(f)
        verified = []
        for r in roots:
            c = os.path.join(r, name)
            if not os.path.isfile(c) or os.path.realpath(c) == os.path.realpath(f):
                continue
            try:
                s2, g1, g2 = sig(c)
            except OSError as e:
                print('  读副本失败 %s: %s' % (c, e))
                continue
            if s2 == size and g1 == h1 and g2 == h2:
                verified.append(c)
            else:
                print('  ⚠ 副本不一致，不计入 %s (size %s vs %s)' % (c, s2, size))
        if len(verified) >= a.min_copies:
            ok_list.append((f, size, h1, h2, verified))
        else:
            bad_list.append((f, '合格副本仅 %d 份（需 %d）' % (len(verified), a.min_copies)))
    print('目标 %d，可删 %d，拒绝 %d' % (len(a.file), len(ok_list), len(bad_list)))
    for f, size, h1, h2, v in ok_list:
        print('  ✅ %s %s 头%s… 尾%s… 副本 %d: %s' %
              (f, human(size), h1[:12], h2[:12], len(v), ', '.join(v)))
    for f, why in bad_list:
        print('  ⛔ %s —— %s' % (f, why))
    if not a.apply:
        print('  DRY：未删除')
        return 0
    ts = datetime.datetime.now().isoformat(timespec='seconds')
    freed = 0
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    for f, size, h1, h2, v in ok_list:
        try:
            os.remove(f)
            freed += size
            with open(LEDGER, 'a') as fh:
                fh.write(json.dumps(dict(ts=ts, action='verify-delete-archive', path=f, size=size,
                                         head_sha256=h1, tail_sha256=h2, copies=v),
                                    ensure_ascii=False) + '\n')
            print('  🗑 已删 %s (%s)' % (f, human(size)))
        except OSError as e:
            print('  删除失败 %s: %s' % (f, e))
    print('  实删 %d 份，释放 %s' % (len(ok_list), human(freed)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
