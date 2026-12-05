#!/usr/bin/env python3
"""waste-check.py — 废件（隔离包/临时大文件/回收站残留）滞留检查与清理
用法:
  python3 tools/waste-check.py --days 3        # 超期即报（rc=1）
  python3 tools/waste-check.py --purge --days 7 # 删除超期废件并留记录（rc=0）
零 token。只处理明确的废件目录，不碰正式备份与用户数据。
"""
import argparse, os, time, json, sys, glob

W = '/home/j/.openclaw/workspace'
SCAN = [
    '/mnt/d/openclaw-backups/_quarantine',
    '/mnt/e/openclaw-backups/_quarantine',
    '/mnt/x/openclaw-backups/_quarantine',
    '/mnt/h/openclaw-backups/_quarantine',
    '/mnt/nas/openclaw-backups/_quarantine',
    os.path.join(W, 'state/trash'),
    os.path.join(W, 'state/work/isolate'),
]
BIG_SUFFIX = ('.part', '.tmp', '.incomplete')
BIG_BYTES = 100 * 1024 * 1024  # 100MB：小废件不纳入本规则（走 state/trash 90 天清理）


def collect(older_than_days, in_all=False):
    now = time.time()
    out = []
    for root in SCAN:
        if not root or not os.path.isdir(root):
            continue
        for dirpath, _dirs, files in os.walk(root):
            for fn in files:
                p = os.path.join(dirpath, fn)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                age_d = (now - st.st_mtime) / 86400.0
                is_big_tmp = fn.endswith(BIG_SUFFIX)
                in_quar = ('_quarantine' in dirpath) or ('/isolate' in dirpath)
                big = st.st_size >= BIG_BYTES
                if not big and not in_quar and not in_all:
                    continue
                if age_d >= older_than_days or (is_big_tmp and age_d >= 1):
                    out.append({'path': p, 'bytes': st.st_size, 'age_days': round(age_d, 1),
                                'tmp': is_big_tmp, 'quarantine': in_quar})
    return sorted(out, key=lambda x: -x['bytes'])


def human(n):
    for u in ('B', 'K', 'M', 'G', 'T'):
        if n < 1024 or u == 'T':
            return f'{n:.0f}{u}' if u == 'B' else f'{n:.1f}{u}'
        n /= 1024.0
    return f'{n:.1f}T'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--days', type=float, default=3)
    ap.add_argument('--purge', action='store_true')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--all', action='store_true', help='包含小文件（默认只看 >=100MB 与隔离区）')
    a = ap.parse_args()
    items = collect(a.days, a.all)
    total = sum(i['bytes'] for i in items)
    if a.json:
        print(json.dumps({'items': items, 'total_bytes': total}, ensure_ascii=False, indent=1))
    if not items:
        if not a.json:
            print(f'OK 无超期废件（阈值 {a.days} 天）')
        return 0
    head = f"{'删除' if a.purge else '超期'}废件 {len(items)} 项，共 {human(total)}："
    rec = [f'# 废件清理记录 {time.strftime("%F %T")}', '', head, '']
    freed = 0
    for i in items:
        line = f"- {i['path']} | {human(i['bytes'])} | 滞留 {i['age_days']} 天"
        if not a.json:
            print(line)
        rec.append(line)
        if a.purge:
            try:
                os.remove(i['path'])
                freed += i['bytes']
            except OSError as e:
                rec.append(f'  !! 删除失败: {e}')
    if a.purge:
        rec += ['', f'释放合计: {human(freed)}']
        os.makedirs(os.path.join(W, 'state/work'), exist_ok=True)
        fn = os.path.join(W, f"state/work/waste-purge-{time.strftime('%Y%m%d')}.md")
        with open(fn, 'a') as f:
            f.write('\n'.join(rec) + '\n\n')
        if not a.json:
            print(f'已清理，释放 {human(freed)}，记录 {fn}')
        return 0
    return 1


if __name__ == '__main__':
    sys.exit(main())
