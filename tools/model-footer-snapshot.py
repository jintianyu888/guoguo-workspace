#!/usr/bin/env python3
# model-footer-snapshot.py — 冻结一份余额快照，供所有管家页脚只读
# 目的：解决「每个管家显示的余额/时间不一样」。所有页脚读同一份 footer/snapshot.json，
# 由本脚本每 5 分钟统一刷新；任何会话都不允许各自直采。
import json, os, shutil, time

E = '/home/j/.openclaw/workspace/state/model-econ'
OUT = os.path.join(E, 'footer')
os.makedirs(OUT, exist_ok=True)


def load(name):
    p = os.path.join(E, name)
    try:
        return json.load(open(p, encoding='utf-8'))
    except Exception:
        return None


def main():
    now = time.strftime('%Y-%m-%d %H:%M:%S')
    balances = load('balances.json') or {}
    quotas = load('quotas.json') or {}
    meta = {
        'snapshot_at': now,
        'source': 'state/model-econ/balances.json + quotas.json',
        'balances_updated_at': balances.get('updated_at'),
        'quotas_captured_at': quotas.get('captured_at'),
        'providers': sorted((balances.get('providers') or {}).keys()),
        'note': '所有管家页脚只读本快照；刷新由 oc-model-footer-snapshot.timer 统一执行',
    }
    for name, obj in (('balances.json', balances), ('quotas.json', quotas)):
        tmp = os.path.join(OUT, name + '.tmp')
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
        os.replace(tmp, os.path.join(OUT, name))
    tmp = os.path.join(OUT, 'snapshot.json.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    os.replace(tmp, os.path.join(OUT, 'snapshot.json'))
    print(now, 'ok', ','.join(meta['providers']))


if __name__ == '__main__':
    main()
