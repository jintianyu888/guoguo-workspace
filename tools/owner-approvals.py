#!/usr/bin/env python3
"""owner-approvals.py —— 「待主公批准」清单（2026-12-26 主公令）
日审每天用：先自己审一遍，只把真正需要主公拍板的列出来；我能自决的归 B 区，不占主公时间。
来源：state/tasks/tasks.json（kind=decision / 待拍板 / 需主公）+ state/work/pkgup/plan-latest.json（manual 批次）。
口径：升级补丁级（全批 patch）= 低风险可回滚 → 果果自决；低风险小版本（minor）→ 果果自决、执行后报备；大版本(major)/高风险 → 需主公批准。
用法：python3 tools/owner-approvals.py [--write]   # --write 落 state/reports/owner-approvals-YYYYMMDD.md
"""
import datetime, json, os, sys, glob

WS = '/home/j/.openclaw/workspace'
TASKS = os.path.join(WS, 'state/tasks/tasks.json')
PLAN = os.path.join(WS, 'state/work/pkgup/plan-latest.json')
APPLIED = os.path.join(WS, 'state/work/pkgup/applied.jsonl')
REASONS = os.path.join(WS, 'state/pkg-reasons.json')


def tasks_need_owner():
    out = []
    try:
        d = json.load(open(TASKS, encoding='utf-8'))
    except Exception:
        return out
    for i in d.get('items', []):
        if not isinstance(i, dict):
            continue
        if i.get('status') != 'pending':
            continue
        t = str(i.get('title') or '')
        if i.get('kind') == 'decision' or t.startswith('【待拍板】') or '需主公' in t:
            out.append('#%s %s' % (i.get('no'), t[:90]))
    return out


def pkg_items():
    owner, selfdec, skipped = [], [], []
    try:
        p = json.load(open(PLAN, encoding='utf-8'))
    except Exception:
        return owner, selfdec, skipped
    try:
        frozen = {k for k, v in json.load(open(REASONS, encoding='utf-8')).items()
                  if isinstance(v, dict) and v.get('verdict') == 'freeze'}
    except Exception:
        frozen = set()
    # 2026-12-27: 已执行成功的 manual 批次不再算「待批」。
    applied = set()
    gen = str(p.get('generated') or '')
    try:
        for line in open(APPLIED, encoding='utf-8'):
            r = json.loads(line)
            if r.get('result') == 'ok' and (not gen or str(r.get('at') or '') >= gen):
                applied.add((r.get('venv'), r.get('batch')))
    except Exception:
        pass
    for b in p.get('batches', []):
        if b.get('policy') != 'manual':
            continue
        if (b.get('venv'), b.get('name')) in applied:
            skipped.append('%s/%s（已执行成功）' % (b.get('venv'), b.get('name')))
            continue
        items = [x for x in b.get('items', []) if x.get('pkg') not in frozen]
        if not items:
            skipped.append('%s/%s（已冻结不升）' % (b.get('venv'), b.get('name')))
            continue
        kinds = {x.get('kind') for x in items}
        if kinds <= {'patch', 'minor'}:
            selfdec.append('%s/%s：%s' % (b.get('venv'), b.get('name'),
                          ', '.join('%s %s→%s' % (x['pkg'], x['cur'], x['new']) for x in items)))
        else:
            owner.append('%s/%s：%s（含 %s）' % (
                b.get('venv'), b.get('name'),
                ', '.join('%s %s→%s' % (x['pkg'], x['cur'], x['new']) for x in items),
                '/'.join(sorted(k for k in kinds if k != 'patch'))))
    return owner, selfdec, skipped


def build():
    owner_t = tasks_need_owner()
    owner_p, selfdec, skipped = pkg_items()
    d = datetime.date.today().strftime('%Y-%m-%d')
    L = ['# 待主公批准 %s（先审核过，只列真需要您拍板的）' % d]
    L.append('')
    L.append('## A. 需您一句话批准（%d）' % (len(owner_t) + len(owner_p)))
    n = 0
    for x in owner_t:
        n += 1
        L.append('%d. [账本] %s' % (n, x))
    for x in owner_p:
        n += 1
        L.append('%d. [升级·次/大版本] %s' % (n, x))
    if n == 0:
        L.append('（无）')
    L.append('')
    L.append('## B. 我自审自决、不用您批（%d）' % len(selfdec))
    for x in selfdec:
        L.append('- %s' % x)
    if skipped:
        L.append('- 已定不升：' + '；'.join(skipped))
    return '\n'.join(L)


if __name__ == '__main__':
    txt = build()
    if '--write' in sys.argv:
        out = os.path.join(WS, 'state/reports/owner-approvals-%s.md' % datetime.date.today().strftime('%Y%m%d'))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        open(out, 'w', encoding='utf-8').write(txt + '\n')
    print(txt)
