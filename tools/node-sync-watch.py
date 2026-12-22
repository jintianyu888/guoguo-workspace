#!/usr/bin/env python3
# node-sync-watch.py — 节点重连自动升级：B/C/D 落后 A 机版本时触发一次升级
# 零 token 检测；只有真的发现旧版本节点才起 agent turn。
import os, sys, json, time, re, fcntl, subprocess, datetime, shutil

WS = "/home/j/.openclaw/workspace"
STATE = os.path.join(WS, "state/node-sync")
TARGETS = {"MyPC-Node", "C-Library", "D-Laptop"}
OPENCLAW = "/home/j/.npm-global/bin/openclaw"
LOCK_TTL = 3600          # 同一节点失败后 60 分钟内不重试
RECENT_MS = 30 * 60_000  # 30 分钟内有心跳才认为在线
DRY = "--dry-run" in sys.argv

def run(cmd, timeout=40):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)

def vt(v):
    m = re.match(r"(\d+)\.(\d+)\.(\d+)", v or "")
    return tuple(map(int, m.groups())) if m else (0, 0, 0)

def a_version():
    out = run(f"{OPENCLAW} --version", 20).stdout
    m = re.search(r"(\d{4}\.\d+\.\d+)", out)
    return m.group(1) if m else None

def nodes():
    out = run(f"{OPENCLAW} nodes list --json", 30).stdout
    try:
        return json.loads(out).get("paired", [])
    except Exception:
        return []

def recent(n):
    ts = n.get("lastSeenAtMs") or n.get("lastConnectedAtMs") or 0
    return ts > 0 and (time.time() * 1000 - ts) <= RECENT_MS


def last_log_version(name):
    """从网关日志读最近一次 client connected 的 version（paired 记录 version 可能滞后）"""
    import glob
    for path in sorted(glob.glob(os.path.expanduser("~/.openclaw/logs/openclaw-*.log")))[-2:][::-1]:
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                tail = f.readlines()[-4000:]
        except Exception:
            continue
        for line in reversed(tail):
            if "client connected" in line and ("name=" + name) in line:
                m = re.search(r"version=(\d{4}\.\d+\.\d+)", line)
                d = re.search(r'"date":"([0-9T:.-]+Z)"', line)
                if not m:
                    continue
                ts = 0.0
                if d:
                    try:
                        ts = datetime.datetime.strptime(d.group(1), "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=datetime.timezone.utc).timestamp()
                    except Exception:
                        ts = 0.0
                return m.group(1), ts
    return None, 0.0

def notify(msg, alert=False):
    try:
        subprocess.run(["bash", "tools/notify.sh"] + (["--alert"] if alert else []) + [msg],
                       cwd=WS, timeout=30)
    except Exception:
        pass

def main():
    os.makedirs(STATE, exist_ok=True)
    # 单实例
    lf = open(os.path.join(STATE, ".run.lock"), "w")
    try:
        fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0
    # 红线/维护/升级中不动作
    for f in (".maintenance", ".upgrade-running", ".watchdog-pause"):
        if os.path.exists(os.path.join(WS, "state/work", f)):
            return 0
    now = datetime.datetime.now()
    hm = now.hour * 60 + now.minute
    if (60 <= hm < 150) or (240 <= hm < 365):
        return 0
    av = a_version()
    if not av:
        return 0
    for n in nodes():
        name = n.get("displayName") or ""
        if name not in TARGETS or not recent(n) or not n.get("connected"):
            continue
        nv = n.get("version") or "0"
        if vt(nv) >= vt(av):
            continue
        lv, lts = last_log_version(name)
        if lv and vt(lv) >= vt(av) and (time.time() - lts) < 30 * 60:
            continue
        slug = re.sub(r"[^A-Za-z0-9_.-]", "_", name)
        lock = os.path.join(STATE, slug + ".lock")
        if os.path.exists(lock):
            if time.time() - os.path.getmtime(lock) < LOCK_TTL:
                continue
            os.remove(lock)
        prompt_path = os.path.join(STATE, slug + ".prompt.md")
        prompt = f"""你是节点自动升级执行器。目标：把 Windows 节点 {name} 从 {nv} 升级到 {av}（A 机当前版本）。

先读共享技能 node-auto-upgrade：/home/j/.openclaw/shared-skills/node-auto-upgrade/SKILL.md（可先 bash tools/skill-gate.sh node-auto-upgrade --agent main）。
严格按技能步骤用 exec host=node 执行，只动 {name}，不动 A 机。
关键约束：
- 全部用 cmd，不要用 powershell。
- 不要杀 18789 LISTENING 的 svchost（SYSTEM 端口代理）；只杀 node.exe。
- 升级脚本走一次性计划任务，装完 schtasks /run "OpenClaw Node"。
- 验证 openclaw nodes list --json 中 {name} 的 version >= {av} 且 lastSeen 在 5 分钟内。
- 失败必须读 %TEMP%/oc-node-update.log 原始报错。
- 不要发飞书；结果写 state/node-sync/{slug}.result.json（ok/fail、from、to、log 摘要、验证命令）。

完成后直接结束。"""
        if DRY:
            print(f"DRY would upgrade {name}: {nv} -> {av}")
            continue
        with open(prompt_path, "w", encoding="utf-8") as f:
            f.write(prompt)
        open(lock, "w").write(f"{name} {nv}->{av} {now.isoformat()}\n")
        notify(f"{name} 上线了，版本 {nv} 比主机旧，我已在后台把它升到 {av}；不用你操作，升完我报一句。")
        log_path = os.path.join(STATE, slug + ".agent.log")
        cmd = [OPENCLAW, "agent", "--agent", "main", "--session-key", "agent:main:node-sync",
               "--model", "fast", "--message-file", prompt_path, "--timeout", "1800", "--json"]
        try:
            with open(log_path, "w", encoding="utf-8") as lf2:
                p = subprocess.run(cmd, cwd=WS, stdout=lf2, stderr=subprocess.STDOUT, timeout=1900)
        except Exception as e:
            p = None
            with open(log_path, "a", encoding="utf-8") as lf2:
                lf2.write(f"\nAGENT_EXCEPTION {e}\n")
        # 复核
        ok = False
        cur = nv
        for _ in range(30):
            time.sleep(10)
            cur_node = next((x for x in nodes() if x.get("displayName") == name), {})
            cur = cur_node.get("version") or nv
            if vt(cur) >= vt(av) and recent(cur_node):
                ok = True
                break
        result = {"name": name, "from": nv, "to": av, "seen": cur, "ok": ok,
                  "agent_rc": (p.returncode if p is not None else None),
                  "ts": datetime.datetime.now().isoformat(),
                  "log": log_path}
        with open(os.path.join(STATE, slug + ".result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        if ok:
            try: os.remove(lock)
            except OSError: pass
            notify(f"节点 {name} 自动升级完成：{nv} → {cur}（A 机 {av}）")
        else:
            notify(f"节点 {name} 自动升级失败：仍是 {cur}（目标 {av}）。日志 {log_path}", alert=True)
        return 0
    return 0

if __name__ == "__main__":
    sys.exit(main())
