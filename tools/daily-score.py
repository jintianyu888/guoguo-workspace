#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""daily-score.py —— 每日综合评分（主公 2026-12-26 令）
把现有各类评分配套成 0-100 的每日总分，日审每天出分并推送；每日对比昨日涨跌。
组成：版本更新/系统健康 25 + 管家机制 35 + 管家周记分 20 + 日审治理 20；
另有当日加扣分（修复/优化/完善加分；日审红项/未处理信号等扣分），封顶 +2 / -8。
用法：
  python3 tools/daily-score.py run       # 计算今日总分，写 state/score/daily-YYYY-MM-DD.json + history.jsonl
  python3 tools/daily-score.py show      # 看今日评分与昨日对比
  python3 tools/daily-score.py check     # R86 稽核：最新评分存在且 30h 内
  python3 tools/daily-score.py adjust --delta -2 --reason "..." --evidence "..."
"""
import argparse, datetime, glob, json, os, re, sys

W = '/home/j/.openclaw/workspace'
SC = os.path.join(W, 'state/score')
DAILY = os.path.join(SC, 'daily')
HIST = os.path.join(SC, 'history.jsonl')
ADJ = os.path.join(SC, 'adjustments.jsonl')
CFG = os.path.join(SC, 'config.json')

DEFAULT_CFG = {
    'weights': {'upgrade': 25, 'mechanism': 35, 'team': 20, 'governance': 20},
    'caps': {'bonus': 2.0, 'penalty': 8.0},
    'notes': '版本更新=最新升级健康分；机制=管家机制评分文档最新分；团队=管家周记分均值；治理=日审红项扣分'
}


def now():
    return datetime.datetime.now()


def today():
    return now().strftime('%Y-%m-%d')


def load_cfg():
    if os.path.exists(CFG):
        try:
            d = json.load(open(CFG, encoding='utf-8'))
            if 'weights' in d and 'caps' in d:
                return d
        except Exception:
            pass
    return DEFAULT_CFG


def clamp(x, lo=0.0, hi=100.0):
    return max(lo, min(hi, x))


def read_jsonl_tail(path, n=1):
    if not os.path.exists(path):
        return []
    out = []
    for line in open(path, encoding='utf-8', errors='replace'):
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out[-n:] if n else out


def comp_upgrade():
    rows = read_jsonl_tail(os.path.join(W, 'state/upgrade/score-history.jsonl'), 1)
    if not rows:
        return 95.0, '无升级记录（按 95 兜底）'
    r = rows[-1]
    hs = r.get('health_score')
    if hs is None:
        hs = 100 if r.get('result') == 'ok' else 60
    return clamp(float(hs)), '升级 %s→%s %s｜H %s｜版本总分 %s' % (
        r.get('from', '?'), r.get('to', '?'), r.get('result', '?'), hs, r.get('total', '?'))


def comp_mechanism():
    files = sorted(glob.glob(os.path.join(W, 'docs/管家机制评分-*.md')))
    score, note = None, ''
    for f in reversed(files):
        t = open(f, encoding='utf-8', errors='replace').read()
        m = re.search(r'(?:基线分|复评分|综合分|总分)[:：]\s*(\d+(?:\.\d+)?)\s*/\s*100', t)
        if m:
            score = float(m.group(1))
            note = os.path.basename(f)
            break
    if score is None:
        score, note = 70.0, '无评分文档（按 70 基线）'
    return clamp(score), '来源 %s' % note


def comp_team():
    files = sorted(glob.glob(os.path.join(W, 'state/plan/butler-score-*.md')))
    if not files:
        return 85.0, '无周记分文件（按 85 兜底）'
    f = files[-1]
    t = open(f, encoding='utf-8', errors='replace').read()
    vals = [float(x) for x in re.findall(r'^##\s+.*?[:：]\s*\*\*(\d+(?:\.\d+)?)\s*分\*\*', t, re.M)]
    if not vals:
        return 85.0, '周记分解析失败（按 85 兜底）'
    avg = sum(vals) / len(vals)
    return clamp(avg), '%s 均分（%d 家）' % (os.path.basename(f), len(vals))


def comp_governance():
    d = today()
    p = os.path.join(W, 'state/work/daily-review-%s.json' % d.replace('-', ''))
    if not os.path.exists(p):
        cand = sorted(glob.glob(os.path.join(W, 'state/work/daily-review-*.json')))
        p = cand[-1] if cand else None
    if not p:
        return 90.0, '无日审结果（按 90 兜底）', 0
    try:
        rows = json.load(open(p, encoding='utf-8')).get('rows', [])
    except Exception:
        return 90.0, '日审 JSON 读失败', 0
    bad = [r for r in rows if r.get('bad')]
    s = clamp(100.0 - 4.0 * len(bad))
    return s, '%s 红 %d/%d' % (os.path.basename(p), len(bad), len(rows)), len(bad)


def comp_events():
    d = today()
    bonus = 0.0
    pen = 0.0
    notes_b, notes_p = [], []
    # 日审红项（每项 -1）
    dp = os.path.join(W, 'state/work/daily-review-%s.json' % d.replace('-', ''))
    if os.path.exists(dp):
        try:
            rows = json.load(open(dp, encoding='utf-8')).get('rows', [])
            bads = [r.get('title', r.get('key', '?')) for r in rows if r.get('bad')]
            if bads:
                pen += 1.0 * len(bads)
                notes_p.append('日审红项 %d：%s' % (len(bads), '、'.join(b[:24] for b in bads[:4])))
        except Exception:
            pass
    # ops 未处理信号（今日，每条 -0.5，最多 -3）
    up = os.path.join(W, 'state/ops/unhandled.jsonl')
    if os.path.exists(up):
        cnt = 0
        for line in open(up, encoding='utf-8', errors='replace'):
            try:
                x = json.loads(line)
            except Exception:
                continue
            if str(x.get('at', '')).startswith(d):
                cnt += 1
        if cnt:
            dec = min(3.0, 0.5 * cnt)
            pen += dec
            notes_p.append('ops 未处理信号 %d 条（-%.1f）' % (cnt, dec))
    # 今日工作日志：有证据的修复/优化/完善类动作加分
    wl = os.path.join(W, 'state/log/worklog.jsonl')
    if os.path.exists(wl):
        fixes = changes = verifies = 0
        for line in open(wl, encoding='utf-8', errors='replace'):
            try:
                x = json.loads(line)
            except Exception:
                continue
            if not str(x.get('ts', '')).startswith(d):
                continue
            ev = bool(str(x.get('evidence', '')).strip())
            rb = bool(str(x.get('rollback', '')).strip())
            cat = str(x.get('cat', ''))
            txt = (str(x.get('summary', '')) + ' ' + str(x.get('target', '')))
            if cat == 'fix' and ev:
                fixes += 1
            elif cat in ('change', 'deploy') and ev and re.search(r'优化|提升|完善|闭环|修复|新增|落地|建成', txt):
                changes += 1
            elif cat == 'verify' and ev:
                verifies += 1
        fb = min(1.2, 0.2 * fixes)
        cb = min(1.0, 0.15 * changes)
        vb = min(0.3, 0.1 * verifies)
        if fb:
            bonus += fb; notes_b.append('修复 %d（+%.1f）' % (fixes, fb))
        if cb:
            bonus += cb; notes_b.append('优化/完善 %d（+%.1f）' % (changes, cb))
        if vb:
            bonus += vb; notes_b.append('验收 %d（+%.1f）' % (verifies, vb))
    # 人工加减分（日审发现重大加分/扣分时写入）
    if os.path.exists(ADJ):
        for line in open(ADJ, encoding='utf-8', errors='replace'):
            try:
                x = json.loads(line)
            except Exception:
                continue
            if x.get('date') == d:
                v = float(x.get('delta', 0))
                if v > 0:
                    bonus += v; notes_b.append('人工加 %.1f：%s' % (v, str(x.get('reason', ''))[:40]))
                elif v < 0:
                    pen += -v; notes_p.append('人工扣 %.1f：%s' % (-v, str(x.get('reason', ''))[:40]))
    return bonus, pen, notes_b, notes_p, fixes if 'fixes' in locals() else 0, changes if 'changes' in locals() else 0, verifies if 'verifies' in locals() else 0


def compute():
    cfg = load_cfg()
    w = cfg['weights']; caps = cfg['caps']
    up, up_note = comp_upgrade()
    me, me_note = comp_mechanism()
    te, te_note = comp_team()
    go, go_note, badn = comp_governance()
    base = (w['upgrade'] * up + w['mechanism'] * me + w['team'] * te + w['governance'] * go) / 100.0
    bonus, pen, nb, np, fixes, changes, verifies = comp_events()
    bonus = min(bonus, float(caps.get('bonus', 2.0)))
    pen = min(pen, float(caps.get('penalty', 8.0)))
    total = round(clamp(base + bonus - pen), 1)
    d = today()
    prev = None
    prevp = os.path.join(DAILY, 'prev.tmp')
    files = sorted(glob.glob(os.path.join(DAILY, '*.json')))
    for f in reversed(files):
        if os.path.basename(f)[:-5] != d:
            try:
                prev = json.load(open(f, encoding='utf-8')); break
            except Exception:
                pass
    delta = None if prev is None else round(total - float(prev.get('score', total)), 1)
    rec = {
        'date': d, 'at': now().strftime('%F %T'), 'score': total,
        'delta': delta, 'prev_date': prev.get('date') if prev else None,
        'base': round(base, 2), 'bonus': round(bonus, 2), 'penalty': round(pen, 2),
        'components': {
            'upgrade': {'score': round(up, 1), 'weight': w['upgrade'], 'note': up_note},
            'mechanism': {'score': round(me, 1), 'weight': w['mechanism'], 'note': me_note},
            'team': {'score': round(te, 1), 'weight': w['team'], 'note': te_note},
            'governance': {'score': round(go, 1), 'weight': w['governance'], 'note': go_note},
        },
        'events': {'fixes': fixes, 'changes': changes, 'verifies': verifies, 'bad_reviews': badn},
        'bonus_notes': nb, 'penalty_notes': np,
    }
    return rec


def run(quiet=False):
    os.makedirs(DAILY, exist_ok=True)
    rec = compute()
    p = os.path.join(DAILY, rec['date'] + '.json')
    json.dump(rec, open(p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    # 重写 history（每天一条，按日期排序）
    hist = []
    for f in sorted(glob.glob(os.path.join(DAILY, '*.json'))):
        try:
            x = json.load(open(f, encoding='utf-8'))
            hist.append(x)
        except Exception:
            pass
    with open(HIST, 'w', encoding='utf-8') as fh:
        for x in hist:
            fh.write(json.dumps(x, ensure_ascii=False) + '\n')
    block = render(rec)
    if not quiet:
        print(block)
    return rec, block


def render(r):
    L = []
    d = r['delta']
    if d is None:
        dt = '首日基线'
    else:
        dt = '较昨日 %s%.1f' % ('+' if d >= 0 else '', d)
    L.append('▍每日评分 %s｜%.1f 分（%s）' % (r['date'], r['score'], dt))
    c = r['components']
    L.append('- 组成：版本更新 %.1f/%.1f｜机制 %.1f/%.1f｜团队 %.1f/%.1f｜治理 %.1f/%.1f' % (
        c['upgrade']['score'], c['upgrade']['weight'], c['mechanism']['score'], c['mechanism']['weight'],
        c['team']['score'], c['team']['weight'], c['governance']['score'], c['governance']['weight']))
    L.append('- 今日加 +%.1f：%s' % (r['bonus'], '；'.join(r['bonus_notes']) if r['bonus_notes'] else '无'))
    L.append('- 今日扣 -%.1f：%s' % (r['penalty'], '；'.join(r['penalty_notes']) if r['penalty_notes'] else '无'))
    return '\n'.join(L)


def cmd_check():
    files = sorted(glob.glob(os.path.join(DAILY, '*.json')))
    if not files:
        print('FAIL 无每日评分记录'); return 1
    latest = json.load(open(files[-1], encoding='utf-8'))
    try:
        t = datetime.datetime.strptime(latest['at'], '%Y-%m-%d %H:%M:%S')
    except Exception:
        t = datetime.datetime.fromtimestamp(os.path.getmtime(files[-1]))
    age = (now() - t).total_seconds() / 3600.0
    if age > 30:
        print('FAIL 最新评分 %.1fh 前（>30h）%s' % (age, os.path.basename(files[-1]))); return 1
    if 'delta' not in latest or 'components' not in latest:
        print('FAIL 评分记录缺 delta/components'); return 1
    print('PASS 最新评分 %s %.1f 分（%.1fh 前，delta=%s）' % (latest['date'], latest['score'], age, latest.get('delta')))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['run', 'show', 'check', 'adjust'])
    ap.add_argument('--delta', type=float)
    ap.add_argument('--reason', default='')
    ap.add_argument('--evidence', default='')
    a = ap.parse_args()
    if a.cmd == 'check':
        return cmd_check()
    if a.cmd == 'adjust':
        if a.delta is None:
            print('需 --delta'); return 2
        os.makedirs(SC, exist_ok=True)
        rec = {'ts': now().strftime('%F %T'), 'date': today(), 'delta': a.delta,
               'reason': a.reason, 'evidence': a.evidence, 'actor': '果果'}
        with open(ADJ, 'a', encoding='utf-8') as f:
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        run()
        return 0
    if a.cmd == 'show':
        files = sorted(glob.glob(os.path.join(DAILY, '*.json')))
        if not files:
            print('无评分记录'); return 1
        print(render(json.load(open(files[-1], encoding='utf-8')))); return 0
    run(); return 0


if __name__ == '__main__':
    sys.exit(main())
