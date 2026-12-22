#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""exposure-check.py — 暴露面哨兵（2026-11-12）

查三件事：
1) 我们关心的端口（18789/9443）在 Windows 防火墙里是否仍有"任何 IP"放行
2) portproxy 列表是否多出计划外的转发
3) 网关是否仍在 0.0.0.0 监听（预期，但要有记录）
有变化才推一条（状态变化去重，不重复刷）。
"""
import json, os, subprocess, sys, time

WS = '/home/j/.openclaw/workspace'
STATE = os.path.join(WS, 'state', 'work', 'exposure.json')
PORTS = ('18789', '9443', '8899', '18888', '18899', '7891')  # 2026-11-19 补：面板/文件站/短信回调/代理为计划内
NETSH = '/mnt/c/Windows/System32/netsh.exe'

RETRY_LOG = os.path.join(WS, 'state', 'work', 'exposure-retry.log')
FAIL_DUMP = os.path.join(WS, 'state', 'work', 'exposure-netsh-fail.txt')
NETSH_MIN_RULE_LINES = 3000   # 完整性阈值：2026-12-22 实测健康全量 9074 行，取 1/3 裕度（qwen4 评审：阈值须实测推导）
NETSH_RETRIES = 2             # 首读 + 最多 2 次重试（zhipu/qwen4 双审合议）
NETSH_RETRY_SLEEP = 20        # 重试间隔秒

def _netsh(args):
    """跑 netsh，返回 (rc, text, 耗时秒)。解码兼容 utf-8/gbk（2026-11-13 修）。"""
    t0 = time.time()
    try:
        p = subprocess.run(args, capture_output=True, timeout=60)
        rc, raw = p.returncode, p.stdout
    except Exception:
        rc, raw = -1, b''
    for enc in ('utf-8', 'gbk'):
        try:
            return rc, raw.decode(enc), time.time() - t0
        except Exception:
            continue
    return rc, raw.decode('utf-8', 'ignore'), time.time() - t0

def _retry_note(tag, attempt, rc, lines, dt, outcome, raw=''):
    """读空/恢复都留痕（qwen4 评审：重试成功不得抹证据）：journal stderr + exposure-retry.log；放弃时存原始输出。"""
    verdict = {'recovered': 'DEGRADED-recovered', 'retry': 'read-empty, retrying',
               'giveup': 'read-empty, giving up -> fail-closed'}[outcome]
    msg = '[exposure-check] %s attempt=%d/3 rc=%s lines=%d dt=%.1fs %s' % (
        tag, attempt, rc, lines, dt, verdict)
    print(msg, file=sys.stderr, flush=True)
    try:
        with open(RETRY_LOG, 'a') as f:
            f.write(time.strftime('%F %T') + ' ' + msg + '\n')
        if outcome == 'giveup' and raw:
            with open(FAIL_DUMP, 'w') as f:
                f.write('ts=%s tag=%s\n' % (time.strftime('%F %T'), tag) + raw[:200000])
    except Exception:
        pass

def _read_with_retry(args, min_lines, tag):
    """读 netsh；rc!=0 或行数<min_lines 视为读空（WSL interop 偶发，30 天首例 2026-12-22 07:14），
    间隔重试至多 NETSH_RETRIES 次；返回 (最后一次输出, 是否完整)。失败由下游 fail-closed。"""
    out = ''
    ok = False
    for attempt in range(1, NETSH_RETRIES + 2):
        rc, out, dt = _netsh(args)
        lines = len(out.splitlines())
        if rc == 0 and lines >= min_lines:
            ok = True
            if attempt > 1:
                _retry_note(tag, attempt, rc, lines, dt, 'recovered')
            return out, ok
        _retry_note(tag, attempt, rc, lines, dt,
                    'retry' if attempt <= NETSH_RETRIES else 'giveup', raw=out)
        if attempt <= NETSH_RETRIES:
            time.sleep(NETSH_RETRY_SLEEP)
    return out, ok

def parse_findings(text):
    """挑出"启用+入站+允许+远程IP=任意"的规则，并统计按端口命中的规则条数。"""
    findings = {}
    blocks = text.split('规则名称')
    scanned = max(0, len(blocks) - 1)
    seen = {p: 0 for p in PORTS}
    for block in blocks:
        hit = [p for p in PORTS if p in block]
        for p in hit:
            seen[p] += 1
        if not hit:
            continue
        name = '?'
        for _l in block.splitlines()[:3]:
            _l = _l.strip().lstrip(':').strip()
            if _l:
                name = _l
                break
        remote = direction = action = enabled = ''
        for line in block.splitlines():
            s = line.strip()
            if s.startswith('远程 IP'):
                remote = s.split(':', 1)[-1].strip()
            elif s.startswith('已启用'):
                enabled = s.split(':', 1)[-1].strip()
            elif s.startswith('方向'):
                direction = s.split(':', 1)[-1].strip()
            elif s.startswith('操作'):
                action = s.split(':', 1)[-1].strip()
        # 只有明确读到"任何/Any"才算放行；读不到（空）记为未知，不误报
        if remote not in ('任何', 'Any'):
            continue
        if direction and direction not in ('入', '入站', 'In', 'Inbound'):
            continue
        if action and action not in ('允许', 'Allow'):
            continue
        if enabled and enabled not in ('是', 'Yes'):
            continue
        findings[name] = remote
    return findings, scanned, seen


def firewall_ports():
    out, ok = _read_with_retry([NETSH, 'advfirewall', 'firewall', 'show', 'rule', 'name=all', 'verbose'],
                               NETSH_MIN_RULE_LINES, 'firewall')
    findings, scanned, seen = parse_findings(out)
    return findings, scanned, seen, ok

def portproxy():
    # min_lines=1：当前常态有 2 条计划内 portproxy；真清空时多花 40s 重试一次，语义不变
    out, ok = _read_with_retry([NETSH, 'interface', 'portproxy', 'show', 'v4tov4'], 1, 'portproxy')
    rows = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 4 and parts[1].isdigit():
            rows.append('%s:%s -> %s:%s' % tuple(parts))
    return sorted(rows), ok

def main():
    if '--selftest' in sys.argv:
        return selftest()
    fw, scanned, seen, fw_ok = firewall_ports()
    pp, pp_ok = portproxy()
    cur = {'ts': time.strftime('%Y-%m-%d %H:%M:%S'), 'rules_scanned': scanned,
           'firewall_open_any': fw, 'ports_with_rules': seen, 'portproxy': pp}
    if scanned == 0 or not fw_ok or not pp_ok:
        print('EXPOSURE_UNKNOWN 防火墙/portproxy 重试后仍读不到完整规则（interop 或提权问题），不能当作已受控')
        return 2
    prev = {}
    if os.path.exists(STATE):
        try: prev = json.load(open(STATE))
        except Exception: prev = {}
    problems = []
    if fw:
        problems.append('防火墙仍有任何IP放行：' + '；'.join('%s(远程IP=%s)' % (k, v) for k, v in fw.items()))
    # WSL IP 每次重启都会变，别写死目标 IP；只按"监听 0.0.0.0 + 计划内端口"判断
    extra = [p for p in pp if not any(p.startswith('0.0.0.0:%s -> ' % port) for port in PORTS)]
    if extra:
        problems.append('出现计划外 portproxy：' + '；'.join(extra))
    cur['problems'] = problems
    if problems and problems != prev.get('problems'):
        subprocess.run(['bash', os.path.join(WS, 'tools', 'notify.sh'), '暴露面变化：' + ' / '.join(problems)], timeout=60)
        json.dump(cur, open(STATE, 'w'), ensure_ascii=False, indent=1)
        print('EXPOSURE_WARN ' + ' / '.join(problems))
        return 1
    gaps = ['%s 无专属防火墙规则（现由 svchost 宽口径规则顺带放行）' % p
            for p in PORTS if not seen.get(p)]
    if gaps:
        print('NOTE 已知缺口：' + '；'.join(gaps))
    if not problems:
        print('EXPOSURE_OK %d 条规则已扫，无任何IP放行，portproxy 仅计划内' % scanned)
        return 0
    print('EXPOSURE_KNOWN ' + ' / '.join(problems))
    return 0

SELFTEST_TEXT = """规则名称:                             test-open-any
----------------------------------------------------------------------
已启用:                                 是
方向:                                   入
操作:                                   允许
本地端口:                               18789
远程 IP:                                任何
规则名称:                             oc-9443
----------------------------------------------------------------------
已启用:                                 是
方向:                                   入
操作:                                   允许
本地端口:                               9443
远程 IP:                                100.64.0.0/10
规则名称:                             test-blocked
----------------------------------------------------------------------
已启用:                                 是
方向:                                   入
操作:                                   阻止
本地端口:                               18789
远程 IP:                                任何
"""


def selftest():
    ok = True
    fw, scanned, seen = parse_findings(SELFTEST_TEXT)
    checks = [
        ('扫描到 3 条规则', scanned == 3),
        ('任何IP放行被识别', 'test-open-any' in fw),
        ('tailnet 定向规则不误报', 'oc-9443' not in fw),
        ('阻止规则不误报', 'test-blocked' not in fw),
        ('18789 命中 2 条', seen['18789'] == 2),
        ('9443 命中 1 条', seen['9443'] == 1),
        ('空输出判为未读到', parse_findings('')[1] == 0),
    ]
    # 2026-12-22 加：interop 读空重试 mock（不跑真 netsh；zhipu 补强2 + qwen4 验收固化）
    real_sleep = time.sleep
    time.sleep = lambda s: None
    g = globals()
    orig_netsh, orig_rlog, orig_fdump = g['_netsh'], g.get('RETRY_LOG'), g.get('FAIL_DUMP')
    g['RETRY_LOG'] = '/tmp/exposure-selftest-retry.log'
    g['FAIL_DUMP'] = '/tmp/exposure-selftest-fail.txt'
    try:
        big = chr(10).join(['x'] * (NETSH_MIN_RULE_LINES + 10))
        calls = {'n': 0}
        def flaky(args):
            calls['n'] += 1
            return (0, '', 0.0) if calls['n'] == 1 else (0, big, 0.0)
        g['_netsh'] = flaky
        out1, ok1 = _read_with_retry(['stub'], NETSH_MIN_RULE_LINES, 'selftest')
        checks.append(('读空一次重试恢复(共2次调用)', calls['n'] == 2 and ok1 and len(out1.splitlines()) > NETSH_MIN_RULE_LINES))
        calls['n'] = 0
        def empty(args):
            calls['n'] += 1
            return 0, '', 0.0
        g['_netsh'] = empty
        _o2, ok2 = _read_with_retry(['stub'], NETSH_MIN_RULE_LINES, 'selftest')
        checks.append(('连续读空3次放弃(fail-closed)', calls['n'] == 3 and not ok2))
        calls['n'] = 0
        def trunc(args):
            calls['n'] += 1
            return 0, SELFTEST_TEXT, 0.0
        g['_netsh'] = trunc
        _o3, ok3 = _read_with_retry(['stub'], NETSH_MIN_RULE_LINES, 'selftest')
        checks.append(('截断输出(低于阈值)不算完整', calls['n'] == 3 and not ok3))
        calls['n'] = 0
        def one(args):
            calls['n'] += 1
            return 0, '0.0.0.0 8099 1.2.3.4 8099' + chr(10), 0.0
        g['_netsh'] = one
        rows4, ok4 = portproxy()
        checks.append(('portproxy 正常单行读取', calls['n'] == 1 and ok4 and len(rows4) == 1))
    finally:
        time.sleep = real_sleep
        g['_netsh'] = orig_netsh
        if orig_rlog is not None: g['RETRY_LOG'] = orig_rlog
        if orig_fdump is not None: g['FAIL_DUMP'] = orig_fdump
    for nm, cond in checks:
        if not cond:
            ok = False
            print('SELFTEST_FAIL ' + nm)
    print('SELFTEST_OK' if ok else 'SELFTEST_FAILED')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
