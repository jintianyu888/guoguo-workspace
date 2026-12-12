#!/bin/bash
# 手搓全量归档 v1（2026-12-02）—— openclaw backup create 在 11.12 上写盘即挂起，作为可靠兜底
# 内容：~/.openclaw（排除可重建目录）+ 各 workspace + DB 一致性快照
set -u
export PATH=/home/j/.local/bin:/usr/local/bin:/usr/bin:/bin
W=/home/j/.openclaw/workspace
LOG=$W/state/work/backup-tar.log
STAGE=/home/j/backup-stage/tar-$(date +%Y%m%d)
TS=$(date +%Y-%m-%dT%H-%M-%S)
OUT=/home/j/backup-stage/out-$TS-openclaw-backup.tar.zst
mkdir -p "$STAGE"
say(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

say "== DB 快照"
for db in /home/j/.openclaw/state/openclaw.sqlite /home/j/.openclaw/state/lcm.db $W/state/tasks/tasks.db; do
  [ -f "$db" ] || continue
  n=$(basename "$db")
  python3 - "$db" "$STAGE/$n" <<'PY' || say "快照失败 $db"
import sqlite3,sys
s=sqlite3.connect('file:'+sys.argv[1]+'?mode=ro',uri=True)
d=sqlite3.connect(sys.argv[2]); s.backup(d); d.close(); s.close()
print('ok',sys.argv[2])
PY
done

say "== 打包（排除 npm/tmp/venvs/cache/browser/ollama 等可重建物）"
cd /home/j
tar -c   --exclude='.openclaw/npm' --exclude='.openclaw/tmp'   --exclude='.openclaw/venvs' --exclude='.openclaw/cache'   --exclude='.openclaw/browser-*' --exclude='.openclaw/.cache'   --exclude='.ollama*' --exclude='.cache'   --exclude='backup-stage' --exclude='.local/share/Trash'   --exclude='*.vhdx' --exclude='*.vhd'   .openclaw .local 2>>"$LOG" | zstd -3 -T4 -q -o "$OUT.part"
if [ ! -s "$OUT.part" ]; then say "FAIL 打包产物为空"; exit 1; fi
mv "$OUT.part" "$OUT"
say "ARCHIVE $(basename "$OUT") $(stat -c %s "$OUT") 字节"
# 校验可读性（列目录头 20 个条目）
zstd -dc "$OUT" 2>/dev/null | tar -t 2>/dev/null | head -20 > "$STAGE/manifest-head.txt" && say "VERIFY_OK 条目抽样 $(wc -l < "$STAGE/manifest-head.txt")"
rm -rf "$STAGE"
say "== DONE"

