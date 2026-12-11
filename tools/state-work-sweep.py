#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""state-work-sweep.py — state/work 顶层陈旧大文件清点/归档（默认只看不动）

背景：state/work 已 676MB，其中 30 天以上的临时文件 968 个 / 434MB（drill-list.* 23 个 371MB、
arc-list.txt 55MB、ollama-proxy.err 44MB 等），各管家的 state/work 同样在长。现有
oc-cache-janitor / storage-cleanup-night 都不管 state/work 顶层。

用法:
  python3 tools/state-work-sweep.py                 # 只清点（dry-run）
  python3 tools/state-work-sweep.py --min-mb 5 --days 30
  python3 tools/state-work-sweep.py --apply --reason "state/work 30天前临时文件归档"
  python3 tools/state-work-sweep.py --workspace /home/j/openclaw-workspaces/work --dry

安全：
  - 只处理顶层普通文件（不进子目录、不跟符号链接）
  - 保护名单：*.jsonl 账本、*.md、*.json、*.db、*.sha256、AGENTS.md/手册类
  - --apply 一律走 tools/trash-add.sh（move 进回收站 + manifest 记账），绝不 rm
  - 每个文件先算 sha256 写进台账 state/work/state-work-sweep.jsonl
"""
import argparse, hashlib, json, os, subprocess, sys, time

WS_DEFAULT = "/home/j/.openclaw/workspace"
TRASH_ADD = os.path.join(WS_DEFAULT, "tools/trash-add.sh")
PROTECT_EXT = {".jsonl", ".md", ".json", ".db", ".sha256", ".py", ".sh", ".txt"}
PROTECT_PREFIX = ("AGENTS", "README", "manifest")


def sha256(p, limit=256 * 1024 * 1024):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", default=WS_DEFAULT)
    ap.add_argument("--dir", default="state/work")
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--min-mb", type=float, default=5.0)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--reason", default="")
    a = ap.parse_args()

    root = os.path.join(a.workspace, a.dir)
    if not os.path.isdir(root):
        print("目录不存在: %s" % root)
        return 2
    cutoff = time.time() - a.days * 86400
    minb = a.min_mb * 1024 * 1024

    cand, keep = [], 0
    for name in sorted(os.listdir(root)):
        p = os.path.join(root, name)
        if os.path.islink(p) or not os.path.isfile(p):
            continue
        st = os.stat(p)
        ext = os.path.splitext(name)[1].lower()
        if ext in PROTECT_EXT or name.startswith(PROTECT_PREFIX):
            keep += 1
            continue
        if st.st_mtime > cutoff or st.st_size < minb:
            keep += 1
            continue
        cand.append((st.st_size, st.st_mtime, p))

    total = sum(s for s, _, _ in cand)
    print("工作区: %s" % root)
    print("判据: 顶层普通文件, mtime > %d 天, 体积 >= %.1f MB, 非账本/文档类" % (a.days, a.min_mb))
    print("命中: %d 个 / %.1f MB；保留: %d 个" % (len(cand), total / 1048576, keep))
    for s, m, p in sorted(cand, reverse=True)[:15]:
        print("  %8.1f MB  %s  %s" % (s / 1048576, time.strftime("%F", time.localtime(m)), os.path.basename(p)))
    if len(cand) > 15:
        print("  ... 其余 %d 个" % (len(cand) - 15))

    if not a.apply:
        print("\n[dry-run] 未移动任何文件。加 --apply --reason \"...\" 才会移入回收站。")
        return 0
    if not a.reason:
        print("--apply 必须带 --reason", file=sys.stderr)
        return 2

    led = os.path.join(a.workspace, "state/work/state-work-sweep.jsonl")
    ok = fail = 0
    for s, m, p in cand:
        try:
            h = sha256(p)
            r = subprocess.run(["bash", TRASH_ADD, p, "--reason", a.reason, "--type", "file",
                                "--source", p, "--agent", "main"],
                               capture_output=True, text=True, timeout=120)
            rec = {"at": time.strftime("%FT%T"), "path": p, "bytes": s, "sha256": h,
                   "rc": r.returncode, "out": (r.stdout or r.stderr).strip()[-300:]}
            ok += 1 if r.returncode == 0 else 0
            fail += 0 if r.returncode == 0 else 1
        except Exception as e:
            rec = {"at": time.strftime("%FT%T"), "path": p, "error": str(e)[:200]}
            fail += 1
        with open(led, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print("已归档 %d 个，失败 %d 个；台账 %s" % (ok, fail, led))
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
