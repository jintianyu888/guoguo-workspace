#!/usr/bin/env bash
# r25-l3-window.sh —— R25：L3 重活必须落在 00:30-07:30 固定窗内
set -u
export TZ=Asia/Shanghai   # 2026-12-26：豁免到期/审计时间都按北京时间，不依赖宿主 TZ
cd /home/j/.openclaw/workspace || exit 9
python3 - "$@" <<'PY'
import json, subprocess, sqlite3, os, sys, time
DRY = '--dry-run' in sys.argv
SELF = '--self-test' in sys.argv

# 2026-12-26 主公令（12-25 令文：日审A 12:00 / 日审B 18:00；12-26 晨令：周末 09:00 加审）
# 精确名 + 令文时段 + 星期 + 时区 + 到期日 校验；改名/改时段/过期即不再豁免（宁红勿漏）
# expire_at：到期后自动失效并转红，需重新确认令文后续期（防一次性令变永久豁免）
ALLOW_EXACT = {
    '日审A（12:00 上午轮）': {'hour': 12, 'weekday': None, 'expire_at': '2027-03-31'},
    '日审B（18:00 晚轮）': {'hour': 18, 'weekday': None, 'expire_at': '2027-03-31'},
    '日审W（周末 09:00 晨间加审）': {'hour': 9, 'weekday': {0, 6}, 'expire_at': '2027-03-31'},
}

def _parse(expr):
    p = expr.split()
    if len(p) < 5: return None
    hours = [int(x) for x in p[1].replace(',',' ').split() if x.isdigit()]
    mins = [int(x) for x in p[0].replace(',',' ').split() if x.isdigit()] or [0]
    wd_raw = p[4]
    if wd_raw in ('*', '?'):
        wds = None
    else:
        wds = set()
        for part in wd_raw.split(','):
            part = part.split('/')[0]
            if part.isdigit(): wds.add(int(part) % 7)
    return hours, mins, wds

def exact_exempt(n, expr, tz='', today=None):
    spec = ALLOW_EXACT.get(n)
    if not spec: return False
    if today is None: today = time.strftime('%F')
    if spec.get('expire_at') and today > spec['expire_at']: return False   # 到期自动失效
    if tz != 'Asia/Shanghai': return False           # 必须显式 Asia/Shanghai；缺失/他区一律不豁免
    pr = _parse(expr)
    if not pr: return False                          # expr 缺失/异常 → 不豁免（降级判红）
    hours, mins, wds = pr
    if not hours or set(hours) != {spec['hour']}: return False   # 只认单一令文 hour（多时段/跨零点不豁免）
    if spec['weekday'] is not None:
        if not wds or not wds.issubset(spec['weekday']): return False
    return True

if SELF:
    # weekday 编号＝cron 约定（0/7=周日、6=周六，与 cron 表达式同源，不做 datetime.weekday 换算）
    TZ = 'Asia/Shanghai'
    cases = [
        ('日审A（12:00 上午轮）', '0 12 * * *', TZ, True),
        ('日审B（18:00 晚轮）', '0 18 * * *', TZ, True),
        ('日审W（周末 09:00 晨间加审）', '0 9 * * 6,0', TZ, True),
        ('日审W（周末 09:00 晨间加审）', '0 9 * * 0', TZ, True),   # 周日
        ('日审W（周末 09:00 晨间加审）', '0 9 * * 6', TZ, True),   # 周六
        ('日审W（周末 09:00 晨间加审）', '0 9 * * 1', TZ, False),  # 周一 → 不放行
        ('日审W（周末 09:00 晨间加审）', '0 9 * * *', TZ, False),  # 全周 → 不放行
        ('日审判处理', '0 12 * * *', TZ, False),
        ('日审A（12:00 上午轮）', '0 15 * * *', TZ, False),        # 改时段
        ('日审A（12:00 上午轮）', '0 12 * * * ', TZ, True),        # 尾随空格不影响
        (' 日审A（12:00 上午轮）', '0 12 * * *', TZ, False),       # 首空格=名字不符
        ('日审A(12:00 上午轮)', '0 12 * * *', TZ, False),          # 半角括号=名字不符
        ('日审A备份', '0 12 * * *', TZ, False),                     # 前缀撞名
        ('日审A（12:00 上午轮）', '', TZ, False),                    # expr 缺失
        ('日审A（12:00 上午轮）', '0 12 * *', TZ, False),            # expr 只有 4 段
        ('日审W（周末 09:00 晨间加审）', '0 */4 * * 6,0', TZ, False),# 步长表达式不豁免
        ('日审A（12:00 上午轮）', '0 2,13 * * *', TZ, False),        # 多时段不豁免
        ('日审A（12:00 上午轮）', '0 12 * * *', '', False),          # tz 缺失不豁免
        ('日审A（12:00 上午轮）', '0 12 * * *', 'UTC', False),       # 他区不豁免
        ('日审W（周末 09:00 晨间加审）', '0 9 * * 7', TZ, True),    # 7=周日（cron 约定）
    ]
    # 过期失效（模拟 2027-04-01 之后）
    _exp = [('日审A（12:00 上午轮）', '0 12 * * *', TZ, '2027-04-01', False),
            ('日审A（12:00 上午轮）', '0 12 * * *', TZ, '2027-03-31', True)]
    nbad = 0
    total = 0
    for nm, ex, tz, want in cases:
        total += 1
        got = exact_exempt(nm, ex, tz)
        print(('OK   ' if got == want else 'FAIL ') + nm + ' | ' + ex + ' -> ' + str(got))
        nbad += (got != want)
    for nm, ex, tz, td, want in _exp:
        total += 1
        got = exact_exempt(nm, ex, tz, td)
        print(('OK   ' if got == want else 'FAIL ') + nm + ' | ' + ex + ' today=' + td + ' -> ' + str(got))
        nbad += (got != want)
    print('自测 %d 例，%s' % (total, '通过' if not nbad else ('失败 %d 项' % nbad)))
    sys.exit(1 if nbad else 0)

heavy = {}
try:
    import shutil; shutil.copy('state/ledger/jobs.db','/tmp/j25.db')
    c=sqlite3.connect('/tmp/j25.db')
    for n,avg in c.execute("select name,avg(seconds) from runs where started > datetime('now','-30 days') group by name"):
        heavy[n]=avg or 0
except Exception:
    pass
js=json.loads(subprocess.run(['openclaw','cron','list','--json'],capture_output=True,text=True).stdout)
jobs=js['jobs'] if isinstance(js,dict) else js
# 允许在白天跑的 token 型重活，按名字白名单
# 2026-12-05 干活管家批准：新闻简报与自派工属「按时段交付/调度类，非批处理」，
# 挪到夜间等于交付过期内容 / 失去白天干活意义，R25 豁免。
# 旧名「每日审查」已随 12-25 改名并入 ALLOW_EXACT（精确名+时段+星期）
ALLOW = ('告警双审修正','年结','新闻简报','自派工')
enames = {(j.get('name') or '') for j in jobs if j.get('enabled')}
for nm in ALLOW_EXACT:
    if nm not in enames:
        print('WARN 豁免名未命中任何启用任务（可能已改名/停用）：' + nm)
    _ea = ALLOW_EXACT[nm].get('expire_at')
    if _ea:
        try:
            import datetime as _dt
            _d = (_dt.date.fromisoformat(_ea) - _dt.date.fromisoformat(time.strftime('%F'))).days
            if _d <= 14:
                print('WARN 豁免 %s 将于 %s 到期（剩 %d 天），到期前请复核续期' % (nm, _ea, _d))
        except Exception:
            pass
bad=[]
exempted=[]
for j in jobs:
    if not j.get('enabled'): continue
    n=j.get('name') or ''
    sch=(j.get('schedule') or {})
    e=sch.get('expr') or ''
    tz=sch.get('tz') or ''
    a=heavy.get(n,0)
    if exact_exempt(n, e, tz):
        tag = '精确名+时段'
        if a > 3600: tag += f' ⚠️超3600s({a:.0f}s)建议复核'
        exempted.append(f"{n} ({e}) [{tag}]")
        continue
    if n in ALLOW_EXACT:
        # 豁免名但时段/星期/时区/expression 不符 → 直接判红，不静默跳过
        bad.append(f"{n} ({e}, tz={tz or '?'}) [豁免名但时段/时区/格式不符]")
        continue
    if any(a0 in n for a0 in ALLOW):
        exempted.append(f"{n} ({e}) [ALLOW名]")
        continue
    if a < 600: continue
    p=e.split()
    if len(p)<5: continue
    hours=[int(x) for x in p[1].replace(',',' ').split() if x.isdigit()]
    mins=[int(x) for x in p[0].replace(',',' ').split() if x.isdigit()] or [0]
    for h in hours:
        # 2026-12-19 修：窗=00:30-07:30；原判据把 00:30-00:59 误判为窗外（每周杀毒 40 0 被假红）
        if not any(30 <= h*60+m <= 450 for m in mins):
            bad.append(f"{n} ({e}, 平均 {a:.0f}s)")
            break
try:
    import time as _t, os as _os
    _ap = 'state/work/r25-exempt-audit.jsonl'
    if _os.path.exists(_ap) and _os.path.getsize(_ap) > 2*1024*1024:
        _os.replace(_ap, _ap + '.1')          # 简单轮转：超 2MB 换新，保留上一份
    with open(_ap, 'a') as _f:
        for x in exempted:
            _f.write(json.dumps({'at': _t.strftime('%F %T'), 'exempt': x}, ensure_ascii=False) + '\n')
except Exception:
    pass
if DRY:
    print("R25 dry-run · 豁免清单：")
    for x in exempted: print("  ·", x)
    print("R25 dry-run · 违规清单：")
    for b in sorted(set(bad)): print("  -", b)
if bad:
    print("R25 违规：以下 L3 重活不在 00:30-07:30 窗内")
    for b in sorted(set(bad)): print("  -", b)
    sys.exit(1)
print("R25 通过：所有 L3 重活都在 00:30-07:30 固定窗（豁免 %d 项：%s）" % (len(exempted), "；".join(exempted)))
PY
