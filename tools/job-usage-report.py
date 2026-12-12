#!/usr/bin/env python3
# job-usage-report.py v1.0 (2026-12-12) —— 按定时任务(jobId)分解模型调用
# 数据源：state/usage-meter/ledger.jsonl（带 jobId/jobName 的行）+ state/ledger/jobs.db（运行次数/耗时）
# 用法:
#   python3 tools/job-usage-report.py            # 近 7 天表
#   python3 tools/job-usage-report.py --days 1   # 近 1 天
#   python3 tools/job-usage-report.py --md out.md
#   python3 tools/job-usage-report.py --notify   # 写 md 并推给模型管家
import json, os, sys, sqlite3, collections, datetime

W = '/home/j/.openclaw/workspace'
LEDGER = f'{W}/state/usage-meter/ledger.jsonl'
JOBSDB = f'{W}/state/ledger/jobs.db'
OUT = f'{W}/state/work'


def rows(days):
    cut = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    agg = collections.defaultdict(lambda: {'calls': 0, 'cost': 0.0, 'agent': '', 'name': ''})
    if not os.path.exists(LEDGER):
        return agg
    with open(LEDGER, encoding='utf-8', errors='ignore') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if (d.get('ts') or '')[:10] < cut:
                continue
            jid = d.get('jobId')
            if not jid:
                continue
            a = agg[jid]
            a['calls'] += 1
            a['cost'] += float(d.get('cost_marginal') or 0)
            a['agent'] = d.get('agent') or a['agent']
            a['name'] = d.get('jobName') or a['name']
    return agg


def runs(days):
    per = collections.defaultdict(lambda: {'runs': 0, 'secs': 0.0, 'status_fail': 0})
    if not os.path.exists(JOBSDB):
        return per
    cut = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    try:
        c = sqlite3.connect(f'file:{JOBSDB}?mode=ro', uri=True)
        for jid, secs, st in c.execute(
                'SELECT job_id, seconds, status FROM runs WHERE started >= ?', (cut + ' 00:00:00',)):
            r = per[jid]
            r['runs'] += 1
            r['secs'] += float(secs or 0)
            if st and st not in ('ok',):
                r['status_fail'] += 1
        c.close()
    except Exception as e:
        print(f'WARN runs: {e}', file=sys.stderr)
    return per


def totals(days):
    cut = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    n = cron = excluded = 0
    if not os.path.exists(LEDGER):
        return 0, 0, 0, cut
    with open(LEDGER, encoding='utf-8', errors='ignore') as f:
        for line in f:
            try:
                d = json.loads(line)
            except Exception:
                continue
            if (d.get('ts') or '')[:10] < cut:
                continue
            if d.get('model') == 'delivery-mirror':
                excluded += 1
                continue
            n += 1
            if d.get('jobId'):
                cron += 1
    return n, cron, excluded, cut


def build(days):
    u = rows(days)
    r = runs(days)
    out = []
    for jid, a in u.items():
        rr = r.get(jid, {})
        nrun = rr.get('runs') or 0
        out.append({
            'jobId': jid,
            'name': a['name'] or jid,
            'agent': a['agent'],
            'calls': a['calls'],
            'cost': round(a['cost'], 4),
            'runs': nrun,
            'calls_per_run': round(a['calls'] / nrun, 2) if nrun else None,
            'avg_sec': round(rr.get('secs', 0) / nrun, 1) if nrun else None,
            'cost_per_call': round(a['cost'] / a['calls'], 5) if a['calls'] else None,
        })
    out.sort(key=lambda x: -x['calls'])
    return out


def md(days, data):
    tot_calls = sum(x['calls'] for x in data)
    all_calls, cron_calls, excluded, cut = totals(days)
    tot_cost = sum(x['cost'] for x in data)
    L = [f'# 定时任务模型调用分解（近 {days} 天）', '',
         f'- 生成时间：{datetime.datetime.now().strftime("%F %T")}',
         f'- 汇总：{len(data)} 个任务，{tot_calls} 次调用，边际成本 {tot_cost:.2f}',
         f'- 总量校验：近 {days} 天全量调用 {all_calls} 次，其中 cron 归因 {cron_calls} 次（{(cron_calls/max(all_calls,1))*100:.1f}%），其余为交互/常驻',
         f'- 统计窗口：{cut} 00:00:00 ~ {datetime.datetime.now().strftime("%F %T")}；排除行(delivery-mirror) {excluded}',
         '- 归因窗口提示：历史 jobId 只回填了 3 天，>3 天的 cron 占比会被低估，判断 cron 份额只看 --days 1~3',
         '- 口径：calls=调用次数；cost=边际成本（订阅模型记 0）；calls/run=每次运行平均调用数；cost/call 极低=更像脚本活', '',
         '| 任务 | 管家 | calls | cost | runs | calls/run | 均耗时s | cost/call |',
         '|---|---|---|---|---|---|---|---|']
    for x in data:
        L.append('| {name} | {agent} | {calls} | {cost} | {runs} | {cpr} | {sec} | {cpc} |'.format(
            name=x['name'][:24], agent=x['agent'], calls=x['calls'], cost=x['cost'],
            runs=x['runs'], cpr=x['calls_per_run'], sec=x['avg_sec'], cpc=x['cost_per_call']))
    cheap = [x for x in data if x['cost_per_call'] is not None and x['cost_per_call'] < 0.0003 and x['calls'] >= 20]
    if cheap:
        L += ['', '## 疑似「包了模型壳的脚本」（cost/call < 0.0003 且 calls ≥ 20）']
        for x in cheap:
            L.append(f"- {x['name']}（{x['agent']}）：{x['calls']} 次 / 每次 {x['calls_per_run']} 调用 / cost/call {x['cost_per_call']}")
    return '\n'.join(L)


def main():
    args = sys.argv[1:]
    days = 7
    if '--days' in args:
        days = int(args[args.index('--days') + 1])
    data = build(days)
    text = md(days, data)
    path = None
    if '--md' in args:
        path = args[args.index('--md') + 1]
    elif '--notify' in args:
        path = f'{OUT}/job-usage-report-{datetime.date.today().strftime("%Y%m%d")}.md'
    if path:
        os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
        open(path, 'w', encoding='utf-8').write(text + '\n')
        print(f'写入 {path}')
    print(text)
    if '--notify' in args:
        import subprocess
        msg = text[:6000]
        subprocess.run(['bash', f'{W}/tools/agent-msg.sh', 'send', 'model', msg], check=False)


if __name__ == '__main__':
    main()
