#!/usr/bin/env python3
"""待办定期审查 v1（2026-12-03 主公令）

做四件事，零 token：
 1) 拉全部未结任务（pending/paused）
 2) 逐条跑它的 verify 验收命令（跳过 HUMAN: 与 wait_user）
 3) 通过的 → 列「待关清单」并附关闭命令（不自动关，防 verify 与标题不符误伤）；命令失效 → 标「验收失效」
 4) 陈旧的（14 天没更新且仍在未结）→ 标「僵尸」

用法：
  python3 tools/todo-audit.py            报告（不写库）
  python3 tools/todo-audit.py --apply    自动关掉验收已通过的
输出：state/work/todo-audit.json + 终端摘要；有动作时才推送（--notify）
"""
import json, os, subprocess, sys, time

W = "/home/j/.openclaw/workspace"
TD = [sys.executable, os.path.join(W, "tools/tasks-db.py")]
OUT = os.path.join(W, "state/work/todo-audit.json")
LOG = os.path.join(W, "state/work/todo-audit.log")

def sh(cmd, timeout=120):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout, cwd=W)
        return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"

def say(s):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + s + "\n")

def list_nos():
    nos = []
    for st in ("pending", "paused"):
        rc, out, _ = sh(" ".join(TD) + " list --status " + st)
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("#"):
                tok = line[1:].split()
                if tok and tok[0].isdigit():
                    nos.append(tok[0])
    seen = []
    for n in nos:
        if n not in seen:
            seen.append(n)
    return seen

def show(no):
    rc, out, _ = sh(" ".join(TD) + " show " + no)
    d = {}
    for line in out.splitlines():
        if not line.strip():
            continue
        k = line.split(None, 1)
        if len(k) == 2:
            d[k[0]] = k[1].strip()
    return d

def main():
    apply = "--apply" in sys.argv
    notify = "--notify" in sys.argv
    now = time.time()
    rows = []
    closed, candidates, human, broken, zombie, failed = [], [], [], [], [], []
    for no in list_nos():
        d = show(no)
        title = d.get("title", "")
        status = d.get("status", "")
        verify = d.get("verify", "")
        wait = str(d.get("wait_user", "0"))
        upd = d.get("updated", "")
        age_d = -1
        try:
            age_d = int((now - time.mktime(time.strptime(upd[:19], "%Y-%m-%dT%H:%M:%S"))) / 86400)
        except Exception:
            age_d = -1
        row = {"no": no, "title": title[:60], "status": status, "age_days": age_d, "verdict": "", "detail": ""}
        if wait in ("1", "true", "True"):
            row.update(verdict="等主公", detail="wait_user=" + wait); human.append(no)
        elif not verify:
            row.update(verdict="无验收", detail="verify 为空")
        elif verify.startswith("HUMAN:"):
            row.update(verdict="人工验收", detail=verify[:60]); human.append(no)
        else:
            rc, out, err = sh(verify, 90)
            tail = (out or err).replace("\n", " ")[:120]
            if rc == 0:
                row.update(verdict="验收通过", detail=tail)
                candidates.append(no)
                # 2026-12-03：不做自动关单。verify 与标题不符时（如 #1085 验的是版本），
                # 自动关会误伤。这里只给带证据的待关清单，关闭由人/主会话确认。
                row["close_cmd"] = "python3 tools/tasks-db.py done %s --by agent --why \"定期审查通过：%s\"" % (no, tail.replace('"', "'"))
            elif rc in (126, 127) or "No such file" in (err + out):
                row.update(verdict="验收失效", detail=tail); broken.append(no)
            else:
                row.update(verdict="未通过(rc=%d)" % rc, detail=tail); failed.append(no)
        if age_d >= 14 and row["verdict"] not in ("已自动关闭",):
            zombie.append(no)
            row["stale"] = True
        rows.append(row)
    rep = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "open": len(rows),
           "closed": closed, "candidates": candidates, "human": human,
           "broken_verify": broken, "zombie_14d": zombie, "failed": failed,
           "items": rows}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(rep, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    say("审查 %d 条：通过 %d / 自动关 %d / 等人 %d / 验收失效 %d / 僵尸 %d / 未通过 %d"
        % (len(rows), len(candidates), len(closed), len(human), len(broken), len(zombie), len(failed)))
    print("未结 %d｜验收通过 %d｜自动关闭 %d｜等主公 %d｜验收失效 %d｜僵尸(≥14天) %d｜未通过 %d"
          % (len(rows), len(candidates), len(closed), len(human), len(broken), len(zombie), len(failed)))
    for r in rows:
        print("  #%-5s %-12s %s" % (r["no"], r["verdict"], r["title"]))
    if notify and (candidates or broken or zombie):
        msg = "【待办审查】待关 %d 条(%s)；验收失效 %s；僵尸 %s" % (
            len(candidates), ",".join(candidates) or "无", ",".join(broken) or "无", ",".join(zombie) or "无")
        sh("NOTIFY_FROM=main NOTIFY_BELONG=main bash " + os.path.join(W, "tools/notify.sh") + " --class report --to-owner \"" + msg.replace('"', "'") + "\"", 60)
    return 0

if __name__ == "__main__":
    sys.exit(main())
