#!/usr/bin/env python3
"""daily-review.py —— 「日审」：每日 12:30/18:30 一键巡检汇总（2026-12-25 主公令，零 token）

调度：cron「每日审查(12:30/18:30)」第一步跑本脚本，再按 verdict 逐条处置。
覆盖：闸门/规则/反复故障/卡住/失败任务/告警/空间/版本/升级/技能/模型/收件箱/上报 digest。
用法：
  python3 tools/daily-review.py run              # 跑全部检查 → state/reports/daily-review-YYYYMMDD.md + .json
  python3 tools/daily-review.py run --only space,upgrade
  python3 tools/daily-review.py list             # 看检查项清单
判定：rc=0 且输出不含 FAIL/红灯 → ✅；rc!=0 或命中 → ⚠️ 需处置（脚本只报告，不乱改）。
"""
import argparse, datetime, json, os, re, subprocess, sys

W = '/home/j/.openclaw/workspace'
OUTDIR = os.path.join(W, 'state/reports')

# (key, 标题, 命令, 超时秒, 关键字：命中即需处置)
CHECKS = [
    ('gate',    '开工闸门 daily-gate',      'python3 tools/daily-gate.py --write', 180, r'❌'),
    ('rules',   '规矩稽核 rules-check',      'python3 tools/rules-check.py', 120, r'❌|违规 [1-9]|违反 [1-9]'),
    ('rootfix', '反复故障根除 rootfix',      'python3 tools/rootfix-check.py', 60, r'FAIL|缺失|红'),
    ('stuck',   '卡住检测 stuck-watch',      'python3 tools/stuck-watch.py', 90, r'🔴'),
    ('jobs',    '定时任务失败 job-ledger',   'python3 tools/job-ledger.py report 24', 90, r'失败 [1-9]|真失败 [1-9]|timeout [1-9]'),
    ('alerts',  '告警摘要 alert-digest',     'bash tools/alert-digest.sh --hours 6', 90, r'🔴'),
    ('space',   '空间体检 space-audit',      'python3 tools/space-audit.py', 60, r'P0|P1'),
    ('version', '两端版本对账',              'bash tools/version-reconcile.sh', 90, r'drift|漂移|behind'),
    ('upgrade', '今日升级状态',              None, 0, r'结果：fail'),
    ('skills',  '技能编号/覆盖',             'python3 tools/skill-id.py check', 60, r'FAIL|ERROR|违规'),
    ('model',   '模型集中度',                'python3 tools/model-pool-model.py', 60, r'越线|rc=2'),
    ('inbox',   '我的未读收件',              "bash tools/agent-msg.sh list main | wc -l", 30, r'^([1-9][0-9]+)$'),
    ('intake',  '管家上报 digest',           'python3 tools/butler-intake.py digest --days 1', 90, r'DIGEST'),
    ('backup_scope', '备份范围审核（瘦身）',   'python3 tools/backup-scope-audit.py --brief', 60, r'⚠️'),
    ('ops_signals', 'ops 信号闭环',            'python3 tools/ops-status.py', 30, r'⚠️|🔴'),
    ('owner_approvals', '待主公批准清单',        'python3 tools/owner-approvals.py --write', 60, r'## A\. 需您一句话批准（[1-9]'),
]


def run_cmd(cmd, timeout):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout, cwd=W)
        out = (r.stdout or '') + (r.stderr or '')
        return r.returncode, out
    except subprocess.TimeoutExpired:
        return 124, 'TIMEOUT %ss' % timeout
    except Exception as e:
        return 1, 'ERR %s' % e


def upgrade_today():
    d = datetime.datetime.now().strftime('%Y-%m-%d')
    hits = []
    for p in ('state/reports/upgrade-report-latest.md',):
        pass
    import glob
    for f in glob.glob(os.path.join(OUTDIR, 'upgrade-report-*.summary.txt')):
        if datetime.datetime.fromtimestamp(os.path.getmtime(f)).strftime('%Y-%m-%d') == d:
            t = open(f, encoding='utf-8', errors='replace').read()
            hits.append((f, t))
    if not hits:
        return 0, '今日无升级报告', ''
    f, t = hits[-1]
    rc = 1 if '结果：fail' in t else 0
    return rc, t.strip().replace('\n', ' ')[:300], os.path.basename(f)


def summarize(out, n=3):
    lines = [l.strip() for l in out.splitlines() if l.strip()]
    if not lines:
        return ''
    return ' / '.join(l[:160] for l in lines[-n:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['run', 'list'])
    ap.add_argument('--only', default='')
    ap.add_argument('--days', type=int, default=1)
    a = ap.parse_args()
    if a.cmd == 'list':
        for c in CHECKS:
            print(c[0], '|', c[1])
        return 0
    only = set(x.strip() for x in a.only.split(',') if x.strip())
    rows = []
    for key, title, cmd, to, kw in CHECKS:
        if only and key not in only:
            continue
        if key == 'upgrade':
            rc, out, extra = upgrade_today()
        else:
            rc, out = run_cmd(cmd, to)
            extra = ''
        hit = bool(re.search(kw, out, re.M)) if kw else False
        bad = rc != 0 or (hit and not (key == 'intake'))
        if key in ('intake', 'inbox', 'alerts', 'owner_approvals'):
            bad = False  # 仅展示信息，不算红
        rows.append({'key': key, 'title': title, 'rc': rc, 'bad': bad, 'hit': hit,
                     'summary': summarize(out), 'extra': extra, 'chars': len(out)})
        print(('⚠️ ' if bad else '✅ ') + title + '｜rc=%s｜%s' % (rc, summarize(out, 2)[:200]))
    stamp = datetime.datetime.now()
    os.makedirs(OUTDIR, exist_ok=True)
    jsonp = os.path.join(W, 'state/work/daily-review-%s.json' % stamp.strftime('%Y%m%d'))
    json.dump({'at': stamp.strftime('%F %T'), 'rows': rows}, open(jsonp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    L = ['# 日审 %s' % stamp.strftime('%F %T'), '']
    bads = [r for r in rows if r['bad']]
    L.append('总额 %d 项｜需处置 %d｜正常 %d' % (len(rows), len(bads), len(rows) - len(bads)))
    L.append('')
    for r in rows:
        L.append('%s %s  rc=%s' % ('⚠️' if r['bad'] else '✅', r['title'], r['rc']))
        if r['bad'] or r['key'] in ('intake', 'upgrade'):
            if r['summary']:
                L.append('   · ' + r['summary'][:400])
    L.append('')
    L.append('明细 JSON: ' + jsonp.replace(W + '/', ''))
    if not only:
        rc_s, out_s = run_cmd('python3 tools/daily-score.py run', 60)
        if out_s.strip():
            L.append('')
            L.append('## 每日评分')
            L.append(out_s.strip())
            print(out_s.strip())
    md = os.path.join(OUTDIR, 'daily-review-%s.md' % stamp.strftime('%Y%m%d'))
    open(md, 'w', encoding='utf-8').write('\n'.join(L) + '\n')
    print('WROTE', md, 'bad=%d/%d' % (len(bads), len(rows)))
    return 0


if __name__ == '__main__':
    sys.exit(main())

