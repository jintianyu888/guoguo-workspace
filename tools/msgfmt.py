#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""msgfmt.py — 全局统一消息格式渲染器（2026-12-10 主公令）

用途：所有对主公的告警/状态/简报/完成回执，统一走这里渲染，保证图标与结构一致。
用法：
  python3 tools/msgfmt.py alert "标题" "第一行" "第二行" --source "python3·node-flap-check" --owner main
  python3 tools/msgfmt.py status "12:50 管家自审" "在办 3 条" --source cron
Python 调用：
  from msgfmt import render
  render("alert","标题",["行1","行2"],source="...",owner="main")
"""
import sys, argparse, datetime

ICONS = {'alert':'🚨','warn':'⚠️','done':'✅','status':'📊','task':'📦','idea':'💡','log':'🧾','ask':'❓','remind':'⏰','report':'📋'}
NAMES = {'alert':'告警','warn':'注意','done':'完成','status':'状态','task':'任务','idea':'发现','log':'记录','ask':'待拍板','remind':'提醒','report':'简报'}

def render(kind, title, lines=None, source='自动', owner='未标注', when=None):
    icon = ICONS.get(kind, '📌'); name = NAMES.get(kind, kind)
    head = f'{icon} {name}｜{title}'
    body = []
    for l in (lines or []):
        l = str(l).rstrip()
        if not l: continue
        body.append(l if l[0] in '·-—' else '· ' + l)
    stamp = when or datetime.datetime.now().strftime('%m-%d %H:%M')
    foot = f'—来源 {source}｜归属 {owner}｜{stamp}'
    return head + (('\n' + '\n'.join(body)) if body else '') + '\n' + foot

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('kind', help='alert/warn/done/status/task/idea/log/ask/remind/report')
    ap.add_argument('title')
    ap.add_argument('lines', nargs='*')
    ap.add_argument('--source', default='自动')
    ap.add_argument('--owner', default='未标注')
    ap.add_argument('--when', default=None)
    a = ap.parse_args()
    print(render(a.kind, a.title, a.lines, a.source, a.owner, a.when))

if __name__ == '__main__':
    main()