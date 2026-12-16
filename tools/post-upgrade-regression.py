#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""post-upgrade-regression.py — 升级后/每日回归体检器（零 token）

设计目的（主公 2026-12-16 19:25 反馈）：升级不能只验收“服务活着”，
要按影响面把相关能力都真跑一遍；平时也要定时主动测，而不是等出事。

用法:
  python3 tools/post-upgrade-regression.py --scope daily       # 每日轻量
  python3 tools/post-upgrade-regression.py --scope openclaw    # OpenClaw 升级后
  python3 tools/post-upgrade-regression.py --scope ollama      # ollama 升级后
  python3 tools/post-upgrade-regression.py --scope pkg         # 软件包升级后
  python3 tools/post-upgrade-regression.py --scope all
  python3 tools/post-upgrade-regression.py --list

输出:
  state/regression/last-<scope>.json  最近一次结果
  state/regression/history.jsonl      历史（追加）
  state/regression/latest.md          最近一次可读报告
退出码: 0 全绿 / 1 有 FAIL（可接告警）
"""
import argparse, datetime, json, os, subprocess, sys, time, urllib.request

W = "/home/j/.openclaw/workspace"
OUT = os.path.join(W, "state/regression")
os.makedirs(OUT, exist_ok=True)


def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def tail(s, n=220):
    s = " ".join((s or "").split())
    return s[-n:] if len(s) > n else s


def run_raw(cmd, timeout, shell=True):
    t0 = time.time()
    try:
        p = subprocess.run(cmd, shell=shell, cwd=W, capture_output=True, text=True, timeout=timeout)
        out = (p.stdout or "") + (p.stderr or "")
        return p.returncode, out, round(time.time() - t0, 1)
    except subprocess.TimeoutExpired as e:
        out = ((e.stdout or "") if isinstance(e.stdout, str) else "") + ((e.stderr or "") if isinstance(e.stderr, str) else "")
        return 124, ("TIMEOUT after %ss\n" % timeout) + out, round(time.time() - t0, 1)
    except Exception as e:
        return 125, "ERROR %r" % (e,), round(time.time() - t0, 1)


def chk_agents():
    """39 个管家工作区 + AGENTS.md 都还在"""
    try:
        c = json.load(open("/home/j/.openclaw/openclaw.json"))
        e = c.get("agents", {}).get("entries", {})
        bad = []
        for k, v in e.items():
            w = v.get("workspace")
            if w and (not os.path.isdir(w) or not os.path.exists(os.path.join(w, "AGENTS.md"))):
                bad.append(k)
        return (1 if bad else 0), "agents=%d bad=%d %s" % (len(e), len(bad), bad[:5])
    except Exception as ex:
        return 1, "ERR %r" % (ex,)


def chk_ollama_proxy():
    """A 机本地 ollama 代理（→B 机）能列模型"""
    try:
        base = os.environ.get("OLLAMA_PROXY_BASE", "http://127.0.0.1:11434").rstrip("/")
        with urllib.request.urlopen(base + "/api/tags", timeout=10) as r:
            d = json.loads(r.read().decode())
        n = len(d.get("models", []))
        return (0 if n > 0 else 1), "proxy models=%d" % n
    except Exception as ex:
        return 1, "ERR %r" % (ex,)


# 每项: (id, kind, cmd_or_func, timeout)
def scope_checks(scope):
    core = [
        ("gateway-active", "cmd", "systemctl --user is-active openclaw-gateway", 15),
        ("gateway-health", "cmd", "curl -sf -m 10 -o /dev/null http://127.0.0.1:18789/health", 15),
        ("config-validate", "cmd", "timeout 40 openclaw config validate", 45),
        ("schedule-audit", "cmd", "python3 tools/schedule-audit.py", 60),
        ("agents-workspaces", "fn", chk_agents, 10),
    ]
    openclaw = [
        ("upgrade-acceptance", "cmd", "SKIP_DOCTOR=1 bash tools/upgrade-acceptance.sh", 180),
        ("modelchain-check", "cmd", "python3 tools/modelchain-check.py", 90),
        ("notify-guard-selftest", "cmd", "bash tools/notify-guard-selftest.sh", 120),
    ]
    ollama = [
        ("ollama-rocm-check", "cmd", "python3 tools/ollama-rocm-check.py", 120),
        ("ollama-proxy-tags", "fn", chk_ollama_proxy, 15),
    ]
    pkg = [
        ("component-status", "cmd", "python3 tools/component-status.py", 180),
        ("upgrade-report", "cmd", "python3 tools/upgrade-report.py", 90),
    ]
    daily = [
        ("verify-queue", "cmd", "python3 tools/verify-queue.py check", 90),
        ("feishu-channel-cfg", "cmd", "o=$(bash tools/channel-check.sh feishu); echo \"$o\" | tail -4; echo \"$o\" | grep -q '❌' && exit 1 || exit 0", 60),
    ]
    butlers = [
        ("agents-workspaces", "fn", chk_agents, 10),
    ]
    butlers_live = [
        ("butler-smoke", "cmd", "python3 tools/butler-smoke.py", 900),
    ]
    m = {
        "core": core,
        "daily": core + daily,
        "openclaw": core + openclaw,
        "ollama": core + ollama,
        "pkg": core + pkg,
        "butlers": butlers,
        "butlers-live": butlers_live,
        "all": core + daily + openclaw + ollama + pkg + butlers_live,
    }
    if scope not in m:
        print("unknown scope: %s" % scope); sys.exit(2)
    return m[scope]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scope", default="daily", choices=["core", "daily", "openclaw", "ollama", "pkg", "butlers", "butlers-live", "all"])
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    if a.list:
        print("scopes: core daily openclaw ollama pkg butlers butlers-live all"); return 0
    checks = scope_checks(a.scope)
    rows = []; bad = 0
    for cid, kind, target, to in checks:
        if kind == "cmd":
            rc, out, sec = run_raw(target, to)
        else:
            t0 = time.time(); rc, out = target(); sec = round(time.time() - t0, 1)
        rows.append({"id": cid, "rc": rc, "sec": sec, "tail": tail(out, 260)})
        if rc != 0: bad += 1
    res = {"at": now(), "scope": a.scope, "pass": len(rows) - bad, "fail": bad, "rows": rows}
    json.dump(res, open(os.path.join(OUT, "last-%s.json" % a.scope), "w"), ensure_ascii=False, indent=1)
    with open(os.path.join(OUT, "history.jsonl"), "a") as f:
        f.write(json.dumps({"at": res["at"], "scope": a.scope, "pass": res["pass"], "fail": bad,
                            "failed": [r["id"] for r in rows if r["rc"] != 0]}, ensure_ascii=False) + "\n")
    md = ["# 回归体检 · %s · scope=%s" % (now(), a.scope), ""]
    for r in rows:
        mark = "PASS" if r["rc"] == 0 else "FAIL"
        md.append("- %s %s (%.1fs) %s" % (mark, r["id"], r["sec"], ("· " + r["tail"]) if r["rc"] else ""))
    md.append("")
    md.append("结论：PASS %d / FAIL %d" % (res["pass"], bad))
    open(os.path.join(OUT, "latest.md"), "w").write("\n".join(md) + "\n")
    print("\n".join(md))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
