#!/usr/bin/env python3
"""butler-rollover.py — 夜间上下文轮换：记忆存档 → 重置会话 → 投递"先读记忆"
用法: --dry-run [--agents a,b] | --run [--agents a,b]
零 token：只读会话轨迹与本地文件，不做 LLM 总结。
"""
import json, os, re, subprocess, sys, time
W = "/home/j/.openclaw/workspace"
R = W + "/state/rollover"
LOG = W + "/state/work/butler-rollover.log"
CLI = "/home/j/.npm-global/bin/openclaw"  # systemd 下 PATH 不含 ~/.npm-global/bin（2026-12-06 空跑根因）

LAST_ERR = [""]
def sh(cmd, t=120):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t)
        if not p.stdout and p.stderr:
            LAST_ERR[0] = p.stderr.strip()[:300]
        return p.stdout or ""
    except Exception as e:
        LAST_ERR[0] = type(e).__name__ + ": " + str(e)[:200]
        return ""

def agents():
    out = sh(CLI + " sessions --all-agents --json --limit all", 180)
    latest = {}
    try:
        for s in json.loads(out).get("sessions", []):
            k = s.get("key") or ""
            p = k.split(":")
            if len(p) > 2 and p[0] == "agent":
                ag, ts = p[1], s.get("updatedAt") or 0
                if ag not in latest or ts > latest[ag][1]:
                    latest[ag] = (k, ts)
    except Exception:
        pass
    return latest

SKIP_DIRS = {".git", "node_modules", "venv", ".venv", "venvs", "__pycache__", ".versions", ".history", "inbox", "rollover", "cache", "tmp", "_trash", "quarantine"}

def today_outputs(agent, limit=10):
    """当日产出：按文件 mtime 扫今天落盘的文档，补会话轨迹抓不到的（后台推送/脚本产出）。"""
    roots = ["/home/j/openclaw-workspaces/" + agent, "/home/j/.openclaw/workspaces/" + agent,
             "/home/j/.openclaw/workspace-" + agent]
    if agent == "main":
        roots.append("/home/j/.openclaw/workspace")
    midnight = time.mktime(time.strptime(time.strftime("%F"), "%Y-%m-%d"))
    hits = []
    for root in roots:
        if not os.path.isdir(root):
            continue
        base_depth = root.rstrip("/").count("/")
        for dp, dns, fns in os.walk(root):
            if dp.count("/") - base_depth >= 5:
                dns[:] = []
                continue
            dns[:] = [d for d in dns if d not in SKIP_DIRS and not d.startswith(".")]
            for fn in fns:
                if not fn.lower().endswith((".md", ".json")):
                    continue
                if fn.endswith("-latest.md"):
                    continue
                fp = os.path.join(dp, fn)
                try:
                    mt = os.path.getmtime(fp)
                except OSError:
                    continue
                if mt < midnight:
                    continue
                rel = os.path.relpath(fp, root)
                if rel.startswith("state/") and not (rel.startswith("state/work/") and fn.endswith(".md")):
                    continue
                hits.append((mt, rel, root.split("/")[-1]))
    hits.sort(reverse=True)
    seen = set()
    out = []
    for mt, rel, which in hits:
        if rel in seen:
            continue
        seen.add(rel)
        out.append("- " + time.strftime("%H:%M", time.localtime(mt)) + " " + rel)
        if len(out) >= limit:
            break
    return out

def digest(agent, key, ts):
    tail = sh(CLI + " sessions tail --agent " + agent + " 2>/dev/null | tail -400", 120)
    acts = []
    for line in tail.splitlines():
        m = re.search(r"tool\.call\s+\S+\s+(\w+)\s+(.*)$", line)
        if m:
            tool, blob = m.group(1), m.group(2)
            title = ""
            tm = re.search(r"\"title\":\"([^\"]{1,60})\"", blob)
            if tm:
                title = tm.group(1)
            cmd = re.sub(r"\s+", " ", blob)[:140]
            acts.append("- " + tool + " " + (title or cmd))
    acts = acts[-18:]
    inbox = []
    for base in ("/home/j/openclaw-workspaces/" + agent + "/inbox", "/home/j/.openclaw/workspaces/" + agent + "/inbox", "/home/j/.openclaw/workspace-" + agent + "/inbox"):
        if os.path.isdir(base):
            for f in sorted(os.listdir(base))[:10]:
                if f.endswith(".md") and not f.startswith("_"):
                    inbox.append(base + "/" + f)
    when = time.strftime("%F %H:%M", time.localtime(ts / 1000)) if ts else "未知"
    L = ["# " + agent + " 记忆存档（" + time.strftime("%F %H:%M") + " 生成）", "",
         "- 上次会话：" + key, "- 最后活动：" + when, "",
         "## 开工前必读", "- 自己的 AGENTS.md（职责/红线/验收口径）",
         "- 本文档「最近动作」确认上次做到哪一步", "- 待办与收件箱见下", "",
         "## 最近动作（来自会话轨迹，最新在前）"]
    L += (acts or ["- （无工具调用记录）"])
    outs = today_outputs(agent)
    L += ["", "## 当日产出（按文件 mtime，补后台推送/脚本产物）"] + (outs or ["- （今天没有新落盘文档）"])
    L += ["", "## 收件箱未读"] + (["- " + p for p in inbox] or ["- 无"])
    L += ["", "## 接续规则", "1. 先读本文件再动手", "2. 有未完成事项先查任务账本", "3. 不重复造轮子，先 skill-gate 搜", ""]
    return "".join(x + "\n" for x in L), len(acts)

def main():
    dry = "--dry-run" in sys.argv
    digest_only = "--digest-only" in sys.argv  # 只写摘要不重置（自轮换用，2026-12-06）
    only = None
    for i, a in enumerate(sys.argv):
        if a == "--agents" and i + 1 < len(sys.argv):
            only = set(sys.argv[i + 1].split(","))
    latest = agents()
    if not latest:
        latest = agents()  # 一次重试：夜间偶发 CLI 超时
    if not latest:
        msg = "# rollover " + time.strftime("%F %T") + " ERROR 会话枚举为空，本次什么都没做；stderr=" + (LAST_ERR[0] or "n/a")
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        open(LOG, "a").write(msg + "\n\n")
        print(msg)
        return 2
    targets = [(ag, k, ts) for ag, (k, ts) in sorted(latest.items())
               if ag != "main" and (not only or ag in only)]
    # 果果主会话：只写摘要，不重置（2026-12-06 主公令：/new 后要能自动接上）
    if "main" in latest:
        try:
            mkey, mts = latest["main"]
            mdoc, mn = digest("main", mkey, mts)
            try:
                mdoc += open(R + "/main-goal.md").read()
            except Exception:
                pass
            open(R + "/main-latest.md", "w").write(mdoc)
            print("果果摘要已写 main-latest.md（动作 %d 条，不重置）" % mn)
        except Exception as e:
            print("果果摘要失败：" + str(e)[:120])
    print("管家 %d 个，本次处理 %d 个（main 已排除）" % (len(latest), len(targets)))
    os.makedirs(R + "/archive", exist_ok=True)
    ok = fail = 0
    log = ["# rollover " + time.strftime("%F %T") + " dry=" + str(dry)]
    busy_min = int(os.environ.get("ROLLOVER_BUSY_MIN", "10"))
    now_ms = time.time() * 1000
    for ag, key, ts in targets:
        age_s = (now_ms - float(ts or 0)) / 1000
        doc, n = digest(ag, key, ts)
        if digest_only:
            os.makedirs(R + "/archive/" + ag, exist_ok=True)
            open(R + "/" + ag + "-latest.md", "w").write(doc)
            open(R + "/archive/" + ag + "/" + time.strftime("%Y%m%d") + ".md", "w").write(doc)
            log.append("- " + ag + " DIGEST 动作 " + str(n))
            print("  %-16s DIGEST 动作 %d" % (ag, n))
            continue
        if busy_min > 0 and age_s < busy_min * 60:
            # 正在回话/刚说完：只存档，不重置（2026-12-06 主公令）
            if not dry:
                os.makedirs(R + "/archive/" + ag, exist_ok=True)
                open(R + "/" + ag + "-latest.md", "w").write(doc)
                open(R + "/archive/" + ag + "/" + time.strftime("%Y%m%d") + ".md", "w").write(doc)
                log.append("- " + ag + " SKIP 活跃(" + str(int(age_s)) + "s前) 只存档不重置 动作 " + str(n))
            print("  %-16s SKIP 活跃(%.0fs 前)，只存档不重置" % (ag, age_s))
            continue
        day = time.strftime("%Y%m%d")
        if not dry:
            os.makedirs(R + "/archive/" + ag, exist_ok=True)
            open(R + "/" + ag + "-latest.md", "w").write(doc)
            open(R + "/archive/" + ag + "/" + day + ".md", "w").write(doc)
            p = "{\"key\":\"" + key + "\"}"
            import shlex
            r = sh(CLI + " gateway call sessions.reset --params " + shlex.quote(p) + " --json --timeout 20000", 60)
            good = "\"ok\":true" in r.replace(" ", "") or "is archived" in r  # 已归档会话等同已重置（2026-12-06）
            # 2026-12-08 周审：改成单文件覆盖，别每晚往 inbox 塞一条对方永远无法回执的新消息
            for ws in ("/home/j/openclaw-workspaces/" + ag, "/home/j/.openclaw/workspace-" + ag):
                if os.path.isdir(ws):
                    os.makedirs(ws + "/inbox", exist_ok=True)
                    open(ws + "/inbox/_先读记忆.md", "w").write(
                        "# 上下文已轮换（自动覆盖，不用回执）\n\n先读 " + R + "/" + ag + "-latest.md 再开工，里面有上次动作与收件箱。\n")
                    break
            log.append("- " + ag + (" OK" if good else " FAIL") + " 动作 " + str(n))
            print("  %-16s %s 动作 %d" % (ag, "OK" if good else "FAIL", n))
            ok += 1 if good else 0
            fail += 0 if good else 1
        else:
            print("  [dry] %-16s 动作 %2d 条 -> %s/%s-latest.md" % (ag, n, R, ag))
    if not dry:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        open(LOG, "a").write("\n".join(log) + "\n\n")
    print("完成：成功 %d，失败 %d%s" % (ok, fail, "（dry-run 未落盘）" if dry else ""))
    return 0 if fail == 0 else 1

if __name__ == "__main__":
    sys.exit(main())