#!/usr/bin/env python3
"""清除 H 盘遗留的未完成备份残包（*.part）。

前置：同名完整归档已在 NAS 存在（本脚本逐条核对，缺一条就不删）。
台账：state/trash-ledger.jsonl 追加 JSON 行（不是走回收站——H 只剩 29G，
      把 170G 移到同盘回收站不会释放空间，等于没清理）。
"""
import json, os, time

H = "/mnt/h/openclaw-backups"
NAS = "/mnt/nas/archive/jinyu/openclaw-archives"
LEDGER = "/home/j/.openclaw/workspace/state/trash-ledger.jsonl"
DRY = os.environ.get("DRY", "1") == "1"

rows, total = [], 0
for name in sorted(os.listdir(H)):
    if not name.endswith(".part"):
        continue
    path = os.path.join(H, name)
    st = os.stat(path)
    base = name[:-5]  # 去掉 .part
    src = os.path.join(NAS, base)
    ok = os.path.isfile(src)
    src_size = os.path.getsize(src) if ok else 0
    rows.append({"name": name, "size": st.st_size, "mtime": time.strftime("%F %T", time.localtime(st.st_mtime)),
                 "nas_copy": ok, "nas_size": src_size})
    if ok:
        total += st.st_size

for r in rows:
    print("%-64s %8.1f GB  nas=%s" % (r["name"][:64], r["size"] / 2**30, "yes" if r["nas_copy"] else "NO"))

missing = [r for r in rows if not r["nas_copy"]]
if missing:
    print("SKIP: 以下残包 NAS 无同名完整件，保留不动：")
    for m in missing:
        print("  ", m["name"])
rows = [r for r in rows if r["nas_copy"]]

print("可释放合计 %.1f GB（DRY=%s）" % (total / 2**30, DRY))
if DRY:
    raise SystemExit(0)

with open(LEDGER, "a", encoding="utf-8") as lf:
    for r in rows:
        os.remove(os.path.join(H, r["name"]))
        lf.write(json.dumps({
            "at": time.strftime("%FT%T"), "kind": "delete", "target": os.path.join(H, r["name"]),
            "bytes": r["size"], "reason": "未完成备份残包(.part)，NAS 有同名完整件",
            "verified": {"name": r["name"], "size": r["size"], "nas_copy_size": r["nas_size"]},
            "recycle": False, "note": "H 盘 100%，同盘回收站无法释放空间，按例外硬删",
        }, ensure_ascii=False) + "\n")
print("DELETED %d 项，释放 %.1f GB" % (len(rows), total / 2**30))
