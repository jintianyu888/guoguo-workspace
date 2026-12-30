#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cap_lib.py — 能力台账的唯一计数口径（2026-12-06 主公指出「3D 打印管家账本不准」后统一）
规则：
  工具数 = <workspace>/tools 下的普通文件，排除 _ 或 . 开头、*.bak*、*.pyc、__pycache__
  cron 数 = openclaw cron list --json 里 effectiveAgentId/agentId == 该管家 的任务条数
任何脚本要用这两个数，只准调这里，不准自己再写一套。
"""
import json, os, subprocess

CLI = "/home/j/.npm-global/bin/openclaw"


def tool_files(ws):
    """返回 [(relpath, mtime)]，口径见模块注释"""
    d = os.path.join(ws, "tools")
    out = []
    if not os.path.isdir(d):
        return out
    for root, dirs, fs in os.walk(d):
        dirs[:] = [x for x in dirs if not x.startswith(("_", "."))
                   and x not in ("__pycache__", "node_modules", "lo", "models", "py-tts")
                   and "venv" not in x and "site-packages" not in x]
        for f in fs:
            if f.startswith(("_", ".")) or f.endswith(".pyc") or ".bak" in f:
                continue
            p = os.path.join(root, f)
            try:
                out.append((os.path.relpath(p, d), os.path.getmtime(p)))
            except OSError:
                pass
    return out


def count_tools(ws):
    return len(tool_files(ws))


def cron_jobs():
    raw = subprocess.run("python3 /home/j/.openclaw/workspace/tools/cron-list-effective.py", shell=True, capture_output=True, text=True, timeout=180).stdout or ""
    try:
        d = json.loads(raw)
        return d if isinstance(d, list) else (d.get("jobs") or d.get("automations") or [])
    except Exception:
        return []


def cron_counts():
    c = {}
    for j in cron_jobs():
        a = j.get("effectiveAgentId") or j.get("agentId") or j.get("agent") or "-"
        c[a] = c.get(a, 0) + 1
    return c


def agent_workspaces():
    cfg = json.load(open("/home/j/.openclaw/openclaw.json"))
    return {k: ((v or {}).get("workspace") or "") for k, v in ((cfg.get("agents") or {}).get("entries") or {}).items()}
