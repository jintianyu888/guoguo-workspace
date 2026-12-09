#!/usr/bin/env python3
# desktop-policy-check.py - 桌面纪律（R72/R73）
#  A 机：桌面 .lnk 只允许「果盘.lnk」一个
#  B 机：桌面 .lnk 必须是 allowlist 的子集（多出来就红）
import json, os, sys

WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALLOW = os.path.join(WS, 'state/desktop/allowlist.json')
SNAP = os.path.join(WS, 'state/desktop/snapshot.json')
A_DESK = '/mnt/c/Users/J/Desktop'

def lnks(d):
    try:
        return sorted(n for n in os.listdir(d) if n.lower().endswith(('.lnk', '.url')))
    except Exception:
        return []


def main():
    rc = 0
    allow = {}
    if os.path.exists(ALLOW):
        allow = json.load(open(ALLOW, encoding='utf-8'))

    if os.path.isdir(A_DESK):
        a = lnks(A_DESK)
        extra = [n for n in a if n not in ('果盘.lnk',)]
        if extra:
            print('DESKTOP_CHECK_FAIL A 桌面多了图标:', ', '.join(extra))
            rc = 1
        elif '果盘.lnk' not in a:
            print('DESKTOP_CHECK_FAIL A 桌面缺「果盘」入口')
            rc = 1
        else:
            print('DESKTOP_CHECK_OK A 桌面只有果盘')

    if os.path.exists(SNAP):
        snap = json.load(open(SNAP, encoding='utf-8'))
        for host, items in snap.items():
            allowed = set(allow.get(host, []))
            bad = [it for it in items if it not in allowed]
            if bad:
                print('DESKTOP_CHECK_FAIL %s 桌面多出未登记项: %s' % (host, ', '.join(bad)))
                rc = 1
    if rc == 0:
        print('DESKTOP_CHECK_OK 桌面清单与 allowlist 一致')
    return rc

if __name__ == '__main__':
    sys.exit(main())
