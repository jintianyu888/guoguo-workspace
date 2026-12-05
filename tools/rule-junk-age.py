#!/usr/bin/env python3
"""rule-junk-age.py — 废件是否按时清理（零 token）
判据：
 1) 正式备份目录里的 .part/.tmp/.partial/.bad 文件存活 >72h → 红
 2) _quarantine 下的文件存活 >7 天 → 红
 3) 输出被扫盘与跳过盘（未挂载不算违规，但要写出来）
退出：0 干净 / 1 有废件超期
"""
import os, sys, time, glob

ROOTS = ["/mnt/d/openclaw-backups", "/mnt/e/openclaw-backups",
         "/mnt/x/openclaw-backups", "/mnt/h/openclaw-backups",
         "/mnt/nas/openclaw-backups"]
PART_EXT = (".part", ".tmp", ".partial", ".bad", ".zst.tmp")
now = time.time()
H72 = 72 * 3600
D7 = 7 * 86400
bad, skipped, scanned = [], [], 0

for root in ROOTS:
    if not os.path.isdir(root):
        skipped.append(root)
        continue
    scanned += 1
    for dirpath, dirnames, filenames in os.walk(root):
        in_q = "_quarantine" in dirpath
        for fn in filenames:
            p = os.path.join(dirpath, fn)
            try:
                age = now - os.path.getmtime(p)
            except OSError:
                continue
            n = fn.lower()
            if in_q and age > D7:
                bad.append((p, age, "隔离区超 7 天"))
            elif not in_q and n.endswith(PART_EXT) and age > H72:
                bad.append((p, age, "正式目录废件超 72 小时"))

print(f"扫描备份根 {scanned} 个；跳过未挂载 {len(skipped)} 个")
if skipped:
    print("  跳过: " + ", ".join(skipped))
if not bad:
    print("OK 无超期废件")
    sys.exit(0)
for p, age, why in bad:
    print(f"RED {why} | {age/86400:.1f} 天 | {p}")
print(f"共 {len(bad)} 项超期，处置：移入 _quarantine 或删除并记录 state/work/junk-purge-*.md")
sys.exit(1)
