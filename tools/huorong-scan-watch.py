#!/usr/bin/env python3
"""Watch Huorong log.db for a completed custom scan and save the result."""
import argparse, datetime, json, os, shutil, sqlite3, sys, tempfile, time

SRC = '/mnt/c/ProgramData/Huorong/Sysdiag'

def now():
    return datetime.datetime.now().isoformat(timespec='seconds')

def latest_scan(baseline):
    with tempfile.TemporaryDirectory() as td:
        for name in ('log.db', 'log.db-wal', 'log.db-shm'):
            src = os.path.join(SRC, name)
            if os.path.exists(src):
                shutil.copy2(src, os.path.join(td, name))
        db = os.path.join(td, 'log.db')
        if not os.path.exists(db):
            return None
        con = sqlite3.connect(db)
        con.row_factory = sqlite3.Row
        row = con.execute("select id,fname,ts,detail from HrLogV3_60 where id > ? and fname='scan' order by id desc limit 1", (baseline,)).fetchone()
        con.close()
        return dict(row) if row else None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--baseline', type=int, required=True)
    ap.add_argument('--out', default='/home/j/.openclaw/workspace/state/work/security/av-scan-result-20261227.json')
    ap.add_argument('--timeout', type=int, default=14400)
    ap.add_argument('--interval', type=int, default=30)
    args = ap.parse_args()
    start = time.time()
    while time.time() - start < args.timeout:
        row = latest_scan(args.baseline)
        if row:
            detail = {}
            try:
                detail = json.loads(row.get('detail') or '{}')
            except Exception:
                pass
            result = {
                'finished_at': now(),
                'scan_id': row['id'],
                'scan_ts': row['ts'],
                'scan_time': datetime.datetime.fromtimestamp(row['ts']).isoformat(timespec='seconds') if row['ts'] else '',
                'raw_detail': detail,
            }
            os.makedirs(os.path.dirname(args.out), exist_ok=True)
            with open(args.out, 'w', encoding='utf-8') as f:
                json.dump(result, f, ensure_ascii=False, indent=2)
            print('RESULT_WRITTEN', args.out, 'scan_id=', row['id'], flush=True)
            return 0
        time.sleep(args.interval)
    print('TIMEOUT waiting for scan', args.timeout, flush=True)
    return 2

if __name__ == '__main__':
    sys.exit(main())
