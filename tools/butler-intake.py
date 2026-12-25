#!/usr/bin/env python3
"""butler-intake.py —— 所有管家上报 + 每日统一审核入口（2026-12-25 主公令，零 token）

用法:
  butler-intake.py report --agent <id> --kind good|bad|opt --text "..." [--evidence "文件/命令"]
  butler-intake.py digest [--days 1]            # 生成 state/reports/butler-intake-YYYYMMDD.md
  butler-intake.py list [--days 1]

上报落 state/reports/butler-intake.jsonl（追加）。
digest 自动采集（近 N 天）：
  - 各管家 state/self-review/ 与 state/self-review-*.md
  - 各管家 state/work/scan/*.jsonl（优化候选）
  - 各管家 state/log/worklog.jsonl
  - 任务账本 tasks.db 当日 done（按 agent）
  - 显式上报（jsonl）
产出三类：好经验 / 坏问题 / 优化候选 + 未上报管家名单。
"""
import argparse, datetime, glob, json, os, sqlite3, shutil, sys, tempfile

W = '/home/j/.openclaw/workspace'
STORE = os.path.join(W, 'state/reports/butler-intake.jsonl')
OUTDIR = os.path.join(W, 'state/reports')
TASKS = os.path.join(W, 'state/tasks/tasks.db')


def now():
    return datetime.datetime.now()


def cutoff(days):
    return (now() - datetime.timedelta(days=days)).timestamp()


def isodate(days=0):
    return (now() - datetime.timedelta(days=days)).strftime('%Y-%m-%d')


def agent_dirs():
    m = {}
    for p in sorted(glob.glob('/home/j/openclaw-workspaces/*')):
        name = os.path.basename(p)
        if name == 'main':
            continue
        m[name] = p
    m['main'] = '/home/j/.openclaw/workspace'
    m['model'] = '/home/j/.openclaw/workspace-model'
    m['backup'] = '/home/j/.openclaw/workspace-backup'
    return m


def read_reviews(ws, cut):
    out = []
    pats = [os.path.join(ws, 'state/self-review/*.md'), os.path.join(ws, 'state/self-review-*.md'),
            os.path.join(ws, 'state/reports/self-review*.md')]
    for pat in pats:
        for f in glob.glob(pat):
            try:
                if os.path.getmtime(f) < cut:
                    continue
                txt = open(f, encoding='utf-8', errors='replace').read()
            except Exception:
                continue
            lines = [l.strip() for l in txt.splitlines() if l.strip() and not l.startswith('#')]
            head = lines[0][:160] if lines else ''
            out.append({'file': f.replace(W + '/', ''), 'date': os.path.basename(f), 'head': head, 'chars': len(txt)})
    return out


def read_scans(ws, cut):
    out = []
    for pat in (os.path.join(ws, 'state/work/scan/*.jsonl'), os.path.join(ws, 'state/scan/*.jsonl')):
        for f in glob.glob(pat):
            try:
                for line in open(f, encoding='utf-8', errors='replace'):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    at = (d.get('at') or '').replace('Z', '+00:00')
                    try:
                        ts = datetime.datetime.fromisoformat(at).timestamp()
                    except Exception:
                        ts = os.path.getmtime(f)
                    if ts >= cut:
                        out.append({'file': os.path.basename(f), 'candidate': (d.get('candidate') or '')[:120],
                                    'verdict': d.get('verdict', ''), 'action': (d.get('action') or '')[:120]})
            except Exception:
                continue
    return out


def read_worklogs(ws, cut):
    f = os.path.join(ws, 'state/log/worklog.jsonl')
    items = []
    if not os.path.isfile(f):
        return items
    try:
        for line in open(f, encoding='utf-8', errors='replace'):
            try:
                d = json.loads(line)
            except Exception:
                continue
            ts = d.get('ts') or ''
            try:
                t = datetime.datetime.fromisoformat(ts).timestamp()
            except Exception:
                continue
            if t >= cut:
                items.append(d)
    except Exception:
        pass
    return items


def read_done_tasks(cut):
    tmp = tempfile.mktemp(suffix='.db')
    res = {}
    try:
        shutil.copy(TASKS, tmp)
        c = sqlite3.connect(tmp)
        for row in c.execute("select no, agent, title, status, updated from tasks where status='done' and updated >= ?", (datetime.datetime.fromtimestamp(cut).strftime('%Y-%m-%d %H:%M'),)):
            res.setdefault(row[1] or 'main', []).append({'no': row[0], 'title': (row[2] or '')[:100]})
        c.close()
    except Exception:
        pass
    finally:
        try:
            os.unlink(tmp)
        except Exception:
            pass
    return res


def read_reports(cut):
    rows = []
    if os.path.isfile(STORE):
        for line in open(STORE, encoding='utf-8', errors='replace'):
            try:
                d = json.loads(line)
            except Exception:
                continue
            try:
                t = datetime.datetime.fromisoformat(d.get('at', '')).timestamp()
            except Exception:
                t = 0
            if t >= cut:
                rows.append(d)
    return rows


def cmd_report(a):
    rec = {'at': now().strftime('%F %T'), 'agent': a.agent, 'kind': a.kind, 'text': a.text, 'evidence': a.evidence or ''}
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    with open(STORE, 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')
    print('REPORTED', rec['agent'], rec['kind'], len(rec['text']), 'chars')


def cmd_list(a):
    cut = cutoff(a.days)
    rows = read_reports(cut)
    for r in rows:
        print(r['at'], r['agent'], r['kind'], r['text'][:120])


def cmd_digest(a):
    cut = cutoff(a.days)
    reps = read_reports(cut)
    done = read_done_tasks(cut)
    dirs = agent_dirs()
    per = {}
    for name, ws in dirs.items():
        if not os.path.isdir(ws):
            continue
        rv = read_reviews(ws, cut)
        sc = read_scans(ws, cut)
        wl = read_worklogs(ws, cut)
        dk = done.get(name, [])
        if rv or sc or wl or dk or any(r['agent'] == name for r in reps):
            per[name] = {'rv': rv, 'sc': sc, 'wl': wl, 'dk': dk,
                         'rep': [r for r in reps if r['agent'] == name]}
    all_good = [r for r in reps if r['kind'] == 'good']
    all_bad = [r for r in reps if r['kind'] in ('bad', 'alert')]
    all_opt = [r for r in reps if r['kind'] == 'opt']
    scans_new = [(n, s) for n, d in per.items() for s in d['sc'] if (s.get('verdict') in ('adopt', 'watch'))]
    silent = sorted(set(dirs) - set(per))

    L = []
    L.append('# 管家统一审核 %s（近 %d 天）' % (isodate(), a.days))
    L.append('')
    L.append('> 由 tools/butler-intake.py 生成；所有管家上报 + 自动采集，供每日审查逐条处置。')
    L.append('- 汇总：活跃管家 %d / %d｜显式上报 %d（好 %d / 坏 %d / 优化 %d）｜autoscan 候选 %d｜task done %d' % (
        len(per), len(dirs), len(reps), len(all_good), len(all_bad), len(all_opt), len(scans_new), sum(len(d['dk']) for d in per.values())))
    L.append('')
    L.append('## 一、好经验（待入库：brain.py / 技能 / facts）')
    if not all_good:
        L.append('- （无显式 good 上报）')
    for r in all_good:
        L.append('- [%s] %s %s' % (r['at'][11:16], r['agent'], r['text'][:300]))
    L.append('')
    L.append('## 二、坏问题（待修 / 建任务 / fail-rca）')
    if not all_bad:
        L.append('- （无显式 bad 上报）')
    for r in all_bad:
        L.append('- [%s] %s %s' % (r['at'][11:16], r['agent'], r['text'][:300]))
    L.append('')
    L.append('## 三、优化候选（待评估：steward-proposals / 落地）')
    if not all_opt and not scans_new:
        L.append('- （无）')
    for r in all_opt:
        L.append('- [上报][%s] %s %s' % (r['at'][11:16], r['agent'], r['text'][:300]))
    for n, s in scans_new:
        L.append('- [scan][%s] %s %s（verdict=%s）' % (n, s['candidate'], s['action'], s['verdict']))
    L.append('')
    L.append('## 四、各管家活动（近 %d 天）' % a.days)
    for n in sorted(per):
        d = per[n]
        L.append('- %s｜自审 %d｜worklog %d｜scan %d｜done %d｜上报 %d' % (
            n, len(d['rv']), len(d['wl']), len(d['sc']), len(d['dk']), len(d['rep'])))
    L.append('')
    L.append('## 五、完全无记录的管家（近 %d 天）' % a.days)
    L.append('- ' + ('、'.join(silent) if silent else '（无）'))
    L.append('')
    txt = '\n'.join(L) + '\n'
    os.makedirs(OUTDIR, exist_ok=True)
    out = os.path.join(OUTDIR, 'butler-intake-%s.md' % now().strftime('%Y%m%d'))
    open(out, 'w', encoding='utf-8').write(txt)
    print('DIGEST', out, 'active=%d/%d rep=%d good=%d bad=%d opt=%d scan=%d done=%d silent=%d' % (
        len(per), len(dirs), len(reps), len(all_good), len(all_bad), len(all_opt), len(scans_new),
        sum(len(d['dk']) for d in per.values()), len(silent)))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('report')
    r.add_argument('--agent', required=True)
    r.add_argument('--kind', required=True, choices=['good', 'bad', 'opt', 'alert'])
    r.add_argument('--text', required=True)
    r.add_argument('--evidence', default='')
    r.set_defaults(fn=cmd_report)
    d = sub.add_parser('digest')
    d.add_argument('--days', type=int, default=1)
    d.set_defaults(fn=cmd_digest)
    l = sub.add_parser('list')
    l.add_argument('--days', type=int, default=1)
    l.set_defaults(fn=cmd_list)
    a = ap.parse_args()
    a.fn(a)


if __name__ == '__main__':
    main()

