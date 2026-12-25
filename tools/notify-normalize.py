#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""notify-normalize.py — 把任意推送文本规范成统一格式（2026-12-10 主公令；2026-12-24 三分类）

三分类（2026-12-24 主公令）：
  alert  🚨 警报（真故障，1-5 级图标；走 webhook）
  maint  🔧 维护（计划内动作：重启/备份/升级/清理/巡检）
  report 📢 播报（报告/简报/日结/日程/完工；绝不出现 🚨 或 ⚠️）
旧调用方（不带 class）走 legacy 推断：只对显式以 🚨/告警｜开头的文本按 alert，其余按 report。
"""
import sys, re, datetime

ICONS = ('🚨','⚠️','✅','📊','📋','📦','💡','🧾','❓','⏰','📌','🔧','📢')
_ICON_STRIP = '🚨⚠️✅📊📋📦💡🧾❓⏰📌🔴🟠🟡🟢🔵⚪⚫❌❗🔧📢 '

RULES_ALERT = [
    (re.compile(r'告警|故障|失败|错误|异常|掉线|不可用|风险|中断|超时|down|fail', re.I), '🚨', '告警'),
    (re.compile(r'简报|汇总|日报|周报|月报'), '📋', '简报'),
    (re.compile(r'待拍板|请决定|二选一'), '❓', '待拍板'),
    (re.compile(r'提醒|即将|倒计时'), '⏰', '提醒'),
    (re.compile(r'解除|恢复|已修复|完成|收口|成功|通过|已发布'), '✅', '完成'),
    (re.compile(r'建议|发现|候选|可以更'), '💡', '发现'),
]
RULES_MAINT = [
    (re.compile(r'失败|错误|异常|中断|超时|down|fail', re.I), '🔧', '维护'),
    (re.compile(r'简报|汇总|日报|周报|月报'), '📋', '简报'),
    (re.compile(r'待拍板|请决定|二选一'), '❓', '待拍板'),
    (re.compile(r'提醒|即将|倒计时'), '⏰', '提醒'),
    (re.compile(r'解除|恢复|已修复|完成|收口|成功|通过|已发布'), '✅', '完成'),
    (re.compile(r'建议|发现|候选|可以更'), '💡', '发现'),
]
RULES_REPORT = [
    (re.compile(r'待拍板|请决定|二选一'), '❓', '待拍板'),
    (re.compile(r'提醒|即将|倒计时'), '⏰', '提醒'),
    (re.compile(r'解除|恢复|已修复|完成|收口|成功|通过|已发布'), '✅', '完成'),
    (re.compile(r'建议|发现|候选|可以更'), '💡', '发现'),
    (re.compile(r'简报|汇总|日报|周报|月报|报告'), '📋', '简报'),
]

def _strip_icon(s):
    s = s.lstrip(_ICON_STRIP).strip()
    s = re.sub(r'^【(告警|警告|提醒|通知|简报|状态|完成|维护|播报)】\s*', '', s)
    s = re.sub(r'^(告警|警告|维护|播报|简报|完成)\s*[｜|]\s*', '', s)
    return s.strip()

def normalize(text, source='自动脚本', owner='未标注', cls=None):
    text = (text or '').strip('\n')
    if not text:
        return text
    stamp = datetime.datetime.now().strftime('%m-%d %H:%M')
    has_footer = '—来源' in text or '—— 出处：' in text
    # legacy：按旧规矩推断
    if cls not in ('alert', 'maint', 'report'):
        cls = 'alert' if text.lstrip().startswith(('🚨', '❗')) or '告警｜' in text[:20] else 'report'
    lead = text.lstrip()
    already = any(lead.startswith(i) for i in ICONS) or lead.startswith('▍')
    if already:
        # 非 alert 类禁止带 🚨/⚠️ 前缀：剥掉重新归类
        if cls != 'alert' and lead.startswith(('🚨', '⚠️', '🔴', '❗', '❌')):
            text = lead.lstrip('🚨⚠️🔴❗❌ ').strip()
        elif has_footer:
            return text
        else:
            return text.rstrip('\n') + '\n—来源 ' + source + '｜归属 ' + owner + '｜' + stamp
    raw = text.split('\n')
    nonempty = [l.rstrip() for l in raw if l.strip()]
    head = nonempty[0]
    icon = name = None
    _lead = head.lstrip()[:1]
    if cls == 'alert':
        if _lead in ('🔴', '❗', '❌'):
            icon, name = '🚨', '告警'
        elif _lead == '🟡':
            icon, name = '⚠️', '注意'
        elif _lead == '🟢':
            icon, name = '✅', '完成'
        rules, default = RULES_ALERT, ('🚨', '告警')
        for rx, ic, nm in ([] if icon else rules):
            if rx.search(head):
                icon, name = ic, nm
                break
        if icon is None:
            for rx, ic, nm in rules:
                if nm == '告警' and rx.search(text[:200]):
                    icon, name = ic, nm
                    break
    elif cls == 'maint':
        if _lead == '🟢':
            icon, name = '✅', '完成'
        rules, default = RULES_MAINT, ('🔧', '维护')
        for rx, ic, nm in rules:
            if rx.search(head):
                icon, name = ic, nm
                break
    else:  # report
        if _lead == '🟢':
            icon, name = '✅', '完成'
        rules, default = RULES_REPORT, ('📢', '播报')
        for rx, ic, nm in rules:
            if rx.search(head):
                icon, name = ic, nm
                break
    if icon is None:
        icon, name = default
    title = _strip_icon(head)
    if name == '简报' and '简报' in title:
        _t = title.split('简报', 1)[1].lstrip('｜|:： ').strip()
        title = _t or title
    if len(title) > 40:
        title = title[:40] + '…'
    structured = len(nonempty) >= 6
    body = []
    for l in raw[1:]:
        if l.startswith('—来源') or l.startswith('—— 出处'):
            continue
        if not l.strip():
            if structured:
                body.append('')
            continue
        if structured:
            # 报告正文不保留告警图标开头（只治标题，正文保留原文）
            body.append(l.rstrip())
        else:
            body.append(l if l[0] in '·-—' else '· ' + l)
    while body and body[-1] == '':
        body.pop()
    out = [icon + ' ' + name + '｜' + title] + body + ['—来源 ' + source + '｜归属 ' + owner + '｜' + stamp]
    return '\n'.join(out)

# 2026-12-24 主公截图：飞书把正文里裸 HH:MM 识别成「时间实体」，深色模式字色发黑看不清
#（截图证据：19:41 变灰黑；12-24 19:39 这类带日期的不受影响）。
# 出站前在时间冒号后插零宽空格（肉眼无差），打断实体识别；不动 IP/URL（前面是数字、点、斜杠时不匹配）。
_ZWSP = '\u200b'
_TIME_RX = re.compile(r'(?<![\d:/.])((?:[01]?\d|2[0-3])):([0-5]\d)(?::([0-5]\d))?(?!\d)')

def defuse_times(s):
    # 2026-12-25 四修：U+200B 不管用（飞书仍把 18:40 识别成实体、深色变黑），改用全角冒号打断识别
    def _rep(m):
        return m.group(0).replace(':', '：')
    return _TIME_RX.sub(_rep, s)

if __name__ == '__main__':
    src = sys.argv[1] if len(sys.argv) > 1 else '自动脚本'
    own = sys.argv[2] if len(sys.argv) > 2 else '未标注'
    cls = sys.argv[3] if len(sys.argv) > 3 else None
    sys.stdout.write(defuse_times(normalize(sys.stdin.read(), src, own, cls)))
