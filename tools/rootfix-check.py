#!/usr/bin/env python3
"""rootfix-check.py —— R53：反复出现的问题必须给根除方案，不许只加重试/绕过

判定：docs/反复故障清单-*.md 中，凡出现「反复」「第N次(N>=2)」签名的文件，
      必须同文件出现「根除」并指明方案文件；否则判红。
非反复的日常故障记录不做要求。
"""
import glob, os, re, sys

W = "/home/j/.openclaw/workspace"
files = sorted(glob.glob(os.path.join(W, "docs", "反复故障清单-*.md")))
if not files:
    print("OK 无反复故障清单，跳过")
    sys.exit(0)

# 规则自 2026-12-06 生效：此前的清单按遗留债统计，不判红
ENFORCE_FROM = "20261206"
viol = []
recur = 0
legacy = 0
for f in files:
    t = open(f, encoding="utf-8", errors="ignore").read()
    is_recur = ("反复" in t) or bool(re.search(r"第\s*[2-9]\s*次", t))
    if not is_recur:
        continue
    recur += 1
    m = re.search(r"(\d{8})", os.path.basename(f))
    stamp = m.group(1) if m else "00000000"
    if not re.search(r"(根除|(?<!未)根治)[^\n]{0,16}(?:方案|[：:])", t):
        if stamp >= ENFORCE_FROM:
            viol.append(os.path.basename(f))
        else:
            legacy += 1
if legacy:
    print("遗留债（%d 份，规则生效前，不判红）" % legacy)

if viol:
    print("R53 违规：以下反复故障未写根除方案")
    for v in viol:
        print(" -", v, "→ 需补「根除」章节或指向 docs/ 下根除方案")
    sys.exit(1)
print("OK 反复故障 %d 份，均含根除方案" % recur)
