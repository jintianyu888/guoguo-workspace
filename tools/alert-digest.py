#!/usr/bin/env python3
# alert-digest.py v2.0 (2026-12-09 主公令) —— 只报说得清的事：
#   每条必须写清「什么坏了 / 影响什么 / 我下一步做什么」；
#   已自动恢复的合并成一句；解析不出来的直接丢弃，不往主公面前倒生数据。
# 用法: python3 tools/alert-digest.py [--dry-run]
import json, os, re, subprocess, sys, datetime

WS = '/home/j/.openclaw/workspace'
Q = WS + '/state/alerts/digest.jsonl'
today = datetime.date.today().isoformat()

# 已知噪声：长期停用 / 误报，不占主公时间
MUTE = {
    'qwen4基准回传-1': '任务已被手动停用，属正常状态，不是故障',
}

TRANSLATE = [
    (r'\[wait-idle\][^｜|]*', '在等空闲窗口，属正常排队（脚本误当失败）'),
    (r'command error with no output.*', '脚本没有输出，看不出失败原因'),
    (r'Cron job disabled by operator.*', '任务被手动停用'),
]
BENIGN = ('正常排队',)


def clean_tail(t):
    t = re.sub(r'\n?—— 出处：.*$', '', t or '')
    t = re.sub(r'\n?—来源 .*$', '', t)
    return t.strip()


def parse_bullets(text):
    out = []
    for ln in (text or '').split('\n'):
        ln = ln.strip()
        m = re.match(r'^🔴\s*(.+?)[：:]\s*(.*)$', ln)
        if not m:
            continue
        name, rest = m.group(1).strip(), m.group(2).strip()
        reason = ''
        if '｜' in rest:
            reason = rest.split('｜', 1)[1].strip()
        elif '|' in rest:
            reason = rest.split('|', 1)[1].strip()
        else:
            reason = rest
        fails = ''
        mf = re.search(r'连续失败\s*(\d+)\s*次', rest)
        if mf:
            fails = mf.group(1)
        for pat, rep in TRANSLATE:
            reason = re.sub(pat, rep, reason)
        out.append({'name': name, 'fails': fails, 'reason': reason[:120]})
    return out


def main():
    dry = '--dry-run' in sys.argv
    rows = []
    if os.path.exists(Q):
        for line in open(Q):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if (r.get('ts') or '')[:10] == today:
                rows.append(r)
    if not rows:
        print('今日没有需要报的告警')
        return 0

    action, recovered, stalled, other = [], 0, [], []
    job_fail = {}
    for r in rows:
        text = clean_tail(r.get('text'))
        head = text.split('\n')[0]
        if head.startswith('✅'):
            recovered += 1
            continue
        if '定时任务异常' in head:
            for b in parse_bullets(text):
                if b['name'] in MUTE:
                    job_fail.setdefault(b['name'], {'mute': True, 'n': 0})
                    continue
                cur = job_fail.setdefault(b['name'], {'mute': False, 'fails': b['fails'], 'reason': b['reason']})
                cur['fails'] = b['fails'] or cur.get('fails')
                cur['reason'] = b['reason'] or cur.get('reason')
                cur['benign'] = any(k in (cur['reason'] or '') for k in BENIGN)
            continue
        m = re.search(r'可能空转[：:]\s*([^\s(（]+)\s*[(（]([\d.]+)\s*h', text)
        if '卡住检测' in head:
            if m:
                stalled.append((m.group(1), m.group(2)))
            continue
        if 'doctor' in head.lower() or '体检' in head:
            m2 = re.search(r'问题\s*(\d+)\s*条', text)
            if m2:
                other.append(('体检', '发现 %s 个问题' % m2.group(1)))
            continue
        # 其它：只保留首行 + 第二行，且必须是完整句子
        body = [l.strip() for l in text.split('\n')[1:] if l.strip()]
        if body:
            other.append((head.lstrip('⚠️🔴 '), body[0][:100]))

    lines = []
    if job_fail:
        real = {k: v for k, v in job_fail.items() if not v.get('mute') and not v.get('benign')}
        fake = [k for k, v in job_fail.items() if v.get('benign')]
        if real or fake:
            lines.append('一、定时任务没跑成（要处理）')
        for k in fake:
            lines.append('- %s：其实没坏，是脚本把「等空闲」误判成失败，我去改判据' % k)
        if real:
            for name, v in real.items():
                fails = ('连续 %s 次' % v['fails']) if v.get('fails') else '失败'
                lines.append('- %s：%s，原因 %s' % (name, fails, v.get('reason') or '未记录'))
        muted = [k for k, v in job_fail.items() if v.get('mute')]
        if muted:
            lines.append('- 另有 %s 是你早先停用的任务，属正常，我没算故障' % '、'.join(muted))
    if stalled:
        if lines:
            lines.append('')
        lines.append('二、管家可能空转')
        for who, hrs in stalled:
            lines.append('- %s 已经 %s 小时没有产出，今天我会去看它在等什么' % (who, hrs))
    if other:
        if lines:
            lines.append('')
        lines.append('三、体检类')
        for k, v in other[:5]:
            lines.append('- %s：%s' % (k, v))
    if recovered:
        if lines:
            lines.append('')
        lines.append('已自行恢复、无需你管的：%d 条（多为定时任务告警的解除通知，重复报没意义）' % recovered)
    if not lines:
        lines.append('今日告警全是自动恢复或已停用任务，没有需要你处理的事。')

    msg = '📋 今日告警（看得懂版）\n' + '\n'.join(lines)
    print(msg)
    if dry:
        return 0
    r = subprocess.run(['bash', WS + '/tools/notify.sh', msg], capture_output=True, text=True, timeout=120)
    if r.returncode == 3:
        # 2026-12-13：投递失败（专码 3）不该阻断归档——摘要内容必须留档，否则次日重复汇总
        print('⚠ 投递未确认（rc=3），仍归档:', (r.stderr or r.stdout)[:160].replace(chr(10), ' '))
    elif r.returncode != 0:
        print('发送失败:', (r.stderr or r.stdout)[:200])
        return 1
    arch = WS + '/state/alerts/digest-archive-%s.jsonl' % today.replace('-', '')
    with open(arch, 'a') as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
    open(Q, 'w').close()
    print('已发并归档 %d 条' % len(rows))
    return 0


if __name__ == '__main__':
    sys.exit(main())
