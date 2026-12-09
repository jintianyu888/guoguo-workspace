#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""notify-normalize.py — 把任意推送文本规范成统一格式（2026-12-10 主公令）

输入 stdin 原文，输出：
  <图标> <类别>｜<标题>
  · 要点（或保留原结构）
  —来源 ...｜归属 ...｜时间
已带图标的消息只补页脚；6 行以上的结构化简报保留原排版。
"""
import sys, re, datetime

ICONS = ('🚨','⚠️','✅','📊','📋','📦','💡','🧾','❓','⏰','📌')
RULES = [
    (re.compile(r'告警|故障|失败|错误|异常|掉线|不可用|风险|中断|超时|down|fail', re.I), '🚨', '告警'),
    (re.compile(r'简报|汇总|日报|周报|月报'), '📋', '简报'),
    (re.compile(r'待拍板|请决定|二选一'), '❓', '待拍板'),
    (re.compile(r'提醒|即将|倒计时'), '⏰', '提醒'),
    (re.compile(r'解除|恢复|已修复|完成|收口|成功|通过|已发布'), '✅', '完成'),
    (re.compile(r'建议|发现|候选|可以更'), '💡', '发现'),
]

def _strip_icon(s):
    s = s.lstrip('⚠️🚨✅📊📋📦💡🧾❓⏰📌🔴🟠🟡🟢🔵⚪⚫❌❗ ').strip()
    s = re.sub(r'^【(告警|警告|提醒|通知|简报|状态|完成)】\s*', '', s)
    return s.strip()

def normalize(text, source='自动脚本', owner='未标注'):
    text = (text or '').strip('\n')
    if not text:
        return text
    stamp = datetime.datetime.now().strftime('%m-%d %H:%M')
    has_footer = '—来源' in text or '—— 出处：' in text
    if any(text.lstrip().startswith(i) for i in ICONS) or text.startswith('▍'):
        if has_footer:
            return text
        return text.rstrip('\n') + '\n—来源 ' + source + '｜归属 ' + owner + '｜' + stamp
    raw = text.split('\n')
    nonempty = [l.rstrip() for l in raw if l.strip()]
    head = nonempty[0]
    icon = name = None
    _lead = head.lstrip()[:1]
    if _lead in ('🔴', '❗', '❌'):
        icon, name = '🚨', '告警'
    elif _lead == '🟡':
        icon, name = '⚠️', '注意'
    elif _lead == '🟢':
        icon, name = '✅', '完成'
    for rx, ic, nm in ([] if icon else RULES):
        if rx.search(head):
            icon, name = ic, nm
            break
    if icon is None:
        for rx, ic, nm in RULES:
            if nm == '告警' and rx.search(text[:200]):
                icon, name = ic, nm
                break
    if icon is None:
        icon, name = '📊', '状态'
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
            body.append(l.rstrip())
        else:
            body.append(l if l[0] in '·-—' else '· ' + l)
    while body and body[-1] == '':
        body.pop()
    out = [icon + ' ' + name + '｜' + title] + body + ['—来源 ' + source + '｜归属 ' + owner + '｜' + stamp]
    return '\n'.join(out)

if __name__ == '__main__':
    src = sys.argv[1] if len(sys.argv) > 1 else '自动脚本'
    own = sys.argv[2] if len(sys.argv) > 2 else '未标注'
    sys.stdout.write(normalize(sys.stdin.read(), src, own))