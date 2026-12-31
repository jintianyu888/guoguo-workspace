#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cron-list-effective.py — 统一 cron 列表取数（2026-12-30 根治）

问题：backup-with-quiet 会把约 54 个任务 enabled=false；openclaw cron list 默认
只输出启用任务，审计/自检/事实包在静默窗内看到 38（正常 92），造成假少/假绿。
本工具以 openclaw cron list --json --all 为真值，ledger 只做归因：
  * 只有 backup-quiet/state.json 存在时，ledger 里未恢复 pause 的禁用任务才按
    “静默暂停”处理，输出为 enabled=true 并标 _backup_paused=true（有效视图）。
  * state.json 不存在但 ledger 仍有 pending：不恢复、不造假绿，写告警并保留真实状态。
默认：输出 JSON（jobs 只含有效启用任务，另含 _meta）。
--all：输出全部任务（静默暂停项仍带 _backup_paused，正常停用保持 false）。
--raw：原样输出 --all 真值，不做任何恢复（排障用）。
--summary：打印一行摘要（total/enabled/disabled/paused）。
"""
import json, os, shutil, subprocess, sys, time

WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.environ.get("CRON_EFFECTIVE_LEDGER") or os.path.join(WS, "state", "backup-quiet", "ledger.jsonl")
STATE = os.environ.get("CRON_EFFECTIVE_STATE") or os.path.join(WS, "state", "backup-quiet", "state.json")
LOG = os.environ.get("CRON_EFFECTIVE_LOG") or os.path.join(WS, "state", "work", "cron-list-effective.log")
PEAK_STATE = os.environ.get("CRON_EFFECTIVE_PEAK") or os.path.join(WS, "state", "work", "peak-governor.json")


def _log(msg):
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (time.strftime("%F %T"), msg))
    except Exception:
        pass


def fetch_jobs():
    oc = os.environ.get("OPENCLAW_BIN") or shutil.which("openclaw")
    if not oc:
        for _p in (os.path.expanduser("~/.npm-global/bin/openclaw"), "/home/j/.npm-global/bin/openclaw"):
            if os.path.exists(_p):
                oc = _p
                break
    oc = oc or "openclaw"
    last = ""
    for _ in range(2):
        try:
            p = subprocess.run([oc, "cron", "list", "--json", "--all"],
                               capture_output=True, text=True, timeout=120)
        except Exception as e:
            last = repr(e)
            continue
        if p.returncode != 0:
            last = "rc=%d %s" % (p.returncode, (p.stderr or "")[:200])
            continue
        raw = p.stdout or ""
        i = min([x for x in (raw.find("{"), raw.find("[")) if x >= 0], default=-1)
        if i < 0:
            last = "non-json"
            continue
        try:
            d = json.loads(raw[i:])
        except Exception as e:
            last = "json:%s" % e
            continue
        jobs = d if isinstance(d, list) else d.get("jobs", d.get("automations", []))
        if isinstance(jobs, list):
            return jobs
    sys.stderr.write("cron-list-effective: %s\n" % last)
    sys.exit(1)


def pending_from_ledger():
    pending = {}
    if not os.path.exists(LEDGER):
        return pending
    try:
        with open(LEDGER, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                jid = r.get("id")
                if not jid:
                    continue
                if r.get("action") == "pause":
                    if r.get("phase") == "intent" or (r.get("phase") == "done" and r.get("ok")):
                        pending.setdefault(jid, r.get("name", ""))
                    elif r.get("phase") == "done" and r.get("ok") is False:
                        pending.pop(jid, None)
                elif r.get("action") == "resume" and r.get("ok"):
                    pending.pop(jid, None)
    except Exception as e:
        _log("ledger 读取失败: %r" % (e,))
    return pending


def peak_paused_ids():
    try:
        d = json.load(open(PEAK_STATE, encoding="utf-8"))
        return set(d.get("paused") or [])
    except Exception:
        return set()


def main():
    args = set(sys.argv[1:])
    all_mode = "--all" in args
    raw_mode = "--raw" in args
    summary = "--summary" in args
    jobs = fetch_jobs()
    state_exists = os.path.exists(STATE)
    pending = pending_from_ledger()
    peak_paused = peak_paused_ids()
    residue = bool(pending and not state_exists)
    if residue:
        _log("WARN ledger pending=%d 但 state.json 不存在（疑似静默窗中断），不恢复任务" % len(pending))
    out = []
    paused = 0
    mismatch = 0
    for j in jobs:
        if not isinstance(j, dict):
            continue
        jj = dict(j)
        jid = jj.get("id")
        is_pending = jid in pending
        if not raw_mode and is_pending and state_exists and not jj.get("enabled"):
            jj["enabled"] = True
            jj["_backup_paused"] = True
            paused += 1
        elif not raw_mode and is_pending and state_exists and jj.get("enabled"):
            # pause 进行中（intent 已写、disable 尚未生效）或人工恢复：保持 enabled，不标暂停
            if not residue:
                jj["_backup_pause_in_progress"] = True
        if not raw_mode and jid in peak_paused and not jj.get("enabled"):
            jj["enabled"] = True
            jj["_peak_paused"] = True
        if raw_mode or all_mode or jj.get("enabled"):
            out.append(jj)
    peak_n = sum(1 for j in out if j.get("_peak_paused"))
    restored = paused + peak_n
    meta = {
        "source": "cron-list-effective",
        "raw_total": len(jobs),
        "raw_enabled": sum(1 for j in jobs if isinstance(j, dict) and j.get("enabled")),
        "raw_disabled": sum(1 for j in jobs if isinstance(j, dict) and not j.get("enabled")),
        "quiet_state": state_exists,
        "quiet_paused": paused,
        "peak_paused": peak_n,
        "normal_disabled": max(0, sum(1 for j in jobs if isinstance(j, dict) and not j.get("enabled")) - restored),
        "ledger_pending": len(pending),
        "ledger_residue": residue,
        "mismatch": mismatch,
        "effective_enabled": sum(1 for j in out if j.get("enabled")),
    }
    if summary:
        print("total=%d effective_enabled=%d raw_enabled=%d normal_disabled=%d quiet_paused=%d peak_paused=%d quiet=%s residue=%s" % (
            meta["raw_total"], meta["effective_enabled"], meta["raw_enabled"], meta["normal_disabled"],
            paused, peak_n, state_exists, residue))
        return 0
    print(json.dumps({"jobs": out, "_meta": meta}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
