#!/usr/bin/env python3
"""backup-scope-audit.py — 每日「需要备份的文件」审核（2026-12-25 主公令）

三件事：
1) 审核：量备份源（~/.openclaw 与 ~/openclaw-workspaces）里各目录占用，对照 rules 判 EXCLUDE / REVIEW / KEEP
2) 剔除：对 rules 里 auto=true 的目录，挪到 /home/j/backup-excluded/<原路径> 并在原地留软链
   （openclaw backup 只记软链、不打包目标内容；本机照常能用，恢复时按文档重装即可）
3) 报告：state/backup/scope-audit-YYYYMMDD.md + state/backup/scope-audit-history.jsonl
   未归类且 > unmatched_threshold_gb 的目录会被点名（等下一次审核处理）

用法：
  python3 tools/backup-scope-audit.py           # 只审核（默认，不动文件）
  python3 tools/backup-scope-audit.py --apply   # 审核 + 执行 auto 剔除
"""
import json, os, subprocess, sys, time, glob, fnmatch, re

W = "/home/j/.openclaw/workspace"
BDIR = os.path.join(W, "state/backup")
RULES_P = os.path.join(BDIR, "scope-rules.json")
LEDGER = os.path.join(BDIR, "scope-ledger.jsonl")
HIST = os.path.join(BDIR, "scope-audit-history.jsonl")
STORE = "/home/j/backup-excluded"
APPLY = "--apply" in sys.argv

def now(): return time.strftime("%F %T")
def human(n):
    for u in ("B","K","M","G","T"):
        if n < 1024: return "%.1f%s" % (n, u)
        n /= 1024.0
    return "%.1fP" % n

def du_bytes(p):
    try:
        out = subprocess.run(["du", "-sb", p], capture_output=True, text=True, timeout=120).stdout.split()
        return int(out[0])
    except Exception:
        return 0

def load(p, default):
    try: return json.load(open(p, encoding="utf-8"))
    except Exception: return default

def append_jsonl(p, obj):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")

def latest_archive():
    fs = []
    for d in ("/mnt/d/openclaw-backups", "/mnt/x/openclaw-backups"):
        fs += [x for x in glob.glob(os.path.join(d, "*.tar.*")) if not x.endswith((".sha256", ".meta"))]
    if not fs: return None, 0
    f = max(fs, key=os.path.getmtime)
    return f, os.path.getsize(f)

PROTECTED = []

def prot_conflict(p, protected):
    p = os.path.abspath(p)
    for c in protected:
        c = os.path.abspath(c)
        if p == c or p.startswith(c + "/") or c.startswith(p + "/"):
            return c
    return None

def apply_rule(r):
    p = r["path"]
    pc = prot_conflict(p, PROTECTED)
    if pc:
        return "protected_refused:" + pc
    if os.path.islink(p):
        return "already_symlink"
    if not os.path.isdir(p):
        return "missing"
    dest = os.path.join(STORE, p.lstrip("/"))
    if os.path.exists(dest):
        return "dest_exists"
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if os.stat(os.path.dirname(p)).st_dev != os.stat(os.path.dirname(dest)).st_dev:
        return "cross_fs_refused"
    os.rename(p, dest)
    os.symlink(dest, p)
    append_jsonl(LEDGER, {"ts": now(), "action": "exclude_symlink", "path": p, "dest": dest,
                          "bytes": du_bytes(dest), "reason": r.get("reason", "")})
    return "excluded"

def rollback():
    n = 0
    for line in open(LEDGER, encoding="utf-8"):
        try: e = json.loads(line)
        except Exception: continue
        if e.get("action") != "exclude_symlink": continue
        p, dest = e.get("path", ""), e.get("dest", "")
        if os.path.islink(p) and os.path.isdir(dest):
            os.unlink(p); os.rename(dest, p); n += 1
            append_jsonl(LEDGER, {"ts": now(), "action": "rollback", "path": p, "dest": dest})
    print("rollback restored", n)
    return 0

def brief():
    rules = load(RULES_P, {})
    prot = rules.get("protected", [])
    badprot = [c for c in prot if (not os.path.exists(c)) or os.path.islink(c)]
    if not os.path.exists(HIST):
        print("⚠️ 无备份范围审核记录"); return 1
    age = time.time() - os.path.getmtime(HIST)
    last = {}
    try:
        for line in open(HIST, encoding="utf-8"):
            if line.strip(): last = json.loads(line)
    except Exception:
        pass
    um = last.get("unmatched_top") or []
    flags = []
    if age > 36 * 3600: flags.append("审核记录超 36h 未更新")
    if um: flags.append("未归类大目录 %d 个" % len(um))
    if badprot: flags.append("受保护项缺失/被软链: %s" % ",".join(badprot[:3]))
    print("%s 备份范围审核：已剔除 %.1fG，待复核 %.1fG，未归类 %d 个，受保护项 %d/%d 完好（%s）；记录 %.1fh 前" % (
        "⚠️" if flags else "✅", last.get("excluded_bytes", 0) / 2**30,
        last.get("review_bytes", 0) / 2**30, len(um), len(prot) - len(badprot), len(prot),
        "; ".join(flags) or "无", age / 3600))
    return 1 if flags else 0

def main():
    if "--rollback" in sys.argv:
        return rollback()
    if "--brief" in sys.argv:
        return brief()
    rules = load(RULES_P, {})
    global PROTECTED
    PROTECTED = rules.get("protected", [])
    roots = rules.get("roots", ["/home/j/.openclaw", "/home/j/openclaw-workspaces"])
    excl = rules.get("exclude", [])
    review = rules.get("review", [])
    thr = int(rules.get("unmatched_threshold_gb", 1.0) * 1024**3)
    os.makedirs(BDIR, exist_ok=True)

    actions, total_excl = [], 0
    for r in excl:
        p = r["path"]
        st = "linked" if os.path.islink(p) else ("dir" if os.path.isdir(p) else "missing")
        sz = (du_bytes(os.path.realpath(p)) if st == "linked" else (du_bytes(p) if st == "dir" else 0))
        if APPLY and r.get("auto") and st == "dir" and not os.path.islink(p):
            res = apply_rule(r)
            actions.append({"path": p, "result": res})
            if res == "excluded": st = "linked"; sz = du_bytes(os.path.realpath(p))
        total_excl += sz
        r["_state"] = st; r["_size"] = sz
    # prune：只在保留份数外的旧快照挪走（默认保留最新 N 份）
    prune_moved, prune_bytes = [], 0
    for pr in rules.get("prune", []):
        d, pat, keep = pr["dir"], pr.get("pattern", "*"), int(pr.get("keep_latest", 0))
        if not os.path.isdir(d): continue
        ents = [e for e in os.listdir(d) if fnmatch.fnmatch(e, pat) and not os.path.islink(os.path.join(d, e))]
        groups = {}
        for e in ents:
            g = re.sub(r"-[0-9a-f]{8}-.*$", "", e) if pr.get("per_group") else "_"
            groups.setdefault(g, []).append(e)
        for g, names in groups.items():
            names.sort(key=lambda n: os.path.getmtime(os.path.join(d, n)))
            old = names[:-keep] if keep > 0 else names
            for n in old:
                p = os.path.join(d, n)
                if os.path.islink(p): continue
                if prot_conflict(p, PROTECTED):
                    print("REFUSE protected:", p); continue
                sz = du_bytes(p)
                if APPLY:
                    dest = os.path.join(STORE, p.lstrip("/"))
                    if os.path.exists(dest): continue
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    os.rename(p, dest)
                    append_jsonl(LEDGER, {"ts": now(), "action": "prune_move", "path": p, "dest": dest, "bytes": sz, "reason": pr.get("reason", "")})
                prune_moved.append(p); prune_bytes += sz

    total_review = 0
    for r in review:
        r["_size"] = du_bytes(r["path"]) if os.path.exists(r["path"]) else 0
        total_review += r["_size"]

    root_size = {rt: du_bytes(rt) for rt in roots}
    # 找未归类的大目录（深度<=2）
    covered = [r["path"] for r in excl] + [r["path"] for r in review] + list(rules.get("keep", [])) + [p["dir"] for p in rules.get("prune", [])]
    unmatched = []
    for rt in roots:
        try:
            out = subprocess.run(["du", "-xk", "--max-depth=2", rt], capture_output=True, text=True, timeout=180).stdout
        except Exception:
            continue
        for line in out.splitlines():
            kb, _, path = line.partition("\t")
            if not path or path == rt: continue
            if int(kb) * 1024 < thr: continue
            if any(path == c or path.startswith(c.rstrip("/") + "/") or c.startswith(path.rstrip("/") + "/") for c in covered):
                continue
            unmatched.append({"path": path, "bytes": int(kb) * 1024})
    unmatched.sort(key=lambda x: -x["bytes"])

    arc, arc_sz = latest_archive()
    day = time.strftime("%Y%m%d")
    lines = []
    lines.append("# 备份范围审核 %s" % now())
    lines.append("")
    lines.append("- 最新全量归档：%s（%s）" % (os.path.basename(arc) if arc else "无", human(arc_sz)))
    lines.append("- 备份源合计：%s" % "，".join("%s %s" % (k, human(v)) for k, v in root_size.items()))
    lines.append("- 已剔除（软链出备份源）：%s 个，约 %s" % (sum(1 for r in excl if r.get("_state") == "linked"), human(total_excl)))
    lines.append("- 待复核：%s 个，约 %s" % (len(review), human(total_review)))
    lines.append("- 按保留份数裁掉的旧快照：%s 个，约 %s" % (len(prune_moved), human(prune_bytes)))
    if actions:
        lines.append("- 本次剔除动作：%s" % json.dumps(actions, ensure_ascii=False))
    lines.append("")
    lines.append("## 已剔除清单（不进归档，原路径可用）")
    for r in excl:
        lines.append("- [%s] %s｜%s｜%s" % (r.get("_state"), r["path"], human(r.get("_size", 0)), r.get("reason", "")))
    lines.append("")
    lines.append("## 待复核（可能是冗余，等定规则）")
    for r in review:
        lines.append("- %s｜%s｜%s" % (r["path"], human(r.get("_size", 0)), r.get("reason", "")))
    lines.append("")
    lines.append("## 未归类的大目录（>%s，需补规则）" % human(thr))
    for u in unmatched[:25]:
        lines.append("- %s｜%s" % (u["path"], human(u["bytes"])))
    if not unmatched: lines.append("- 无")
    report = "\n".join(lines) + "\n"
    rp = os.path.join(BDIR, "scope-audit-%s.md" % day)
    open(rp, "w", encoding="utf-8").write(report)
    append_jsonl(HIST, {"ts": now(), "archive_bytes": arc_sz, "excluded_bytes": total_excl,
                        "review_bytes": total_review, "unmatched_top": unmatched[:5], "applied": actions})
    print(report)
    return 0

if __name__ == "__main__":
    sys.exit(main())
