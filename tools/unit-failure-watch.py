#!/usr/bin/env python3
"""unit-failure-watch.py — 零 token 监视 systemd --user 失败单元与 OOM。
每 5 分钟由 oc-unit-failure-watch.timer 触发。
- 首次 --init 记录基线，不报警
- 新失败单元立即 notify.sh --alert；已报过 6 小时内不重复
- 单元恢复后从状态中移除
"""
import json
import os
import subprocess
import sys
import time

W = "/home/j/.openclaw/workspace"
STATE = os.path.join(W, "state", "work", "unit-failure-watch.json")
IGNORE = os.path.join(W, "state", "work", "heartbeat-ignore.txt")
LOG = os.path.join(W, "state", "work", "unit-failure-watch.log")
NOTIFY = os.path.join(W, "tools", "notify.sh")
REALERT_SEC = 21600


def log(msg):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")


def failed_units():
    p = subprocess.run(
        ["systemctl", "--user", "list-units", "--state=failed", "--plain", "--no-legend", "--no-pager"],
        capture_output=True, text=True, timeout=20,
    )
    out = []
    for line in p.stdout.splitlines():
        parts = line.split()
        if parts:
            u = parts[0].lstrip("●")
            if u:
                out.append(u)
    return out


def ignored():
    try:
        with open(IGNORE) as f:
            return {ln.strip() for ln in f if ln.strip() and not ln.strip().startswith("#")}
    except FileNotFoundError:
        return set()


def unit_result(unit):
    try:
        p = subprocess.run(
            ["systemctl", "--user", "show", unit, "-p", "Result", "-p", "Description"],
            capture_output=True, text=True, timeout=10,
        )
        vals = {}
        for line in p.stdout.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                vals[k] = v
        return vals.get("Result", "unknown"), vals.get("Description", "")
    except Exception:
        return "unknown", ""


def load():
    try:
        with open(STATE) as f:
            return json.load(f)
    except Exception:
        return {}


def save(d):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)


def main():
    init = "--init" in sys.argv
    failed = failed_units()
    state = load()
    now = time.time()
    ignore = ignored()
    changed = False
    for u in failed:
        if u in ignore:
            continue
        if u not in state:
            if init:
                state[u] = {"first": int(now), "last_alert": int(now), "baseline": True}
                changed = True
                continue
            res, desc = unit_result(u)
            state[u] = {"first": int(now), "last_alert": int(now)}
            changed = True
            msg = f"【告警】失败单元 {u}：Result={res}｜{desc or '无描述'}｜每 5 分钟复查，修复后本告警自动消失"
            log("ALERT " + msg)
            try:
                subprocess.run(["bash", NOTIFY, "--alert", msg], timeout=45)
            except Exception as e:
                log("notify failed: %r" % (e,))
        else:
            last = state[u].get("last_alert", 0)
            if not state[u].get("baseline") and now - last >= REALERT_SEC:
                res, desc = unit_result(u)
                state[u]["last_alert"] = int(now)
                changed = True
                msg = f"【告警】失败单元仍存在 {u}：Result={res}｜已持续 {int((now-state[u].get('first',now))/3600)} 小时"
                log("REALERT " + msg)
                try:
                    subprocess.run(["bash", NOTIFY, "--alert", msg], timeout=45)
                except Exception as e:
                    log("notify failed: %r" % (e,))
    for u in list(state.keys()):
        if u not in failed:
            state.pop(u, None)
            changed = True
            log("RECOVERED " + u)
    if changed:
        save(state)
    print("failed=%d tracked=%d baseline=%s" % (len(failed), len(state), init))


if __name__ == "__main__":
    main()
