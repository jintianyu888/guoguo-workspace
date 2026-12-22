#!/bin/bash
# state-db-backup.sh —— state 库分钟级快照 + 小时级异盘复制（2026-11-26 立）
# 用法：state-db-backup.sh [--push]
# 2026-12-13 v2：push 段重写（唯一 tmp + 大小/sha256/integrity 三重校验 + flock + 重试），
#                修「cp 中途失败 → dest 缺失 → 误报大小不一致 + .tmp 残留」。
set -uo pipefail
export PATH=/usr/bin:/bin:/home/j/.npm-global/bin
W=/home/j/.openclaw/workspace
LOG="$W/state/work/state-backup.log"
LOCAL=/home/j/.openclaw/state/backups
DEST=/mnt/d/oc-state-backups
KEEP_LOCAL=16  # 2026-12-22 主公令「削」：96→16（每类 96 份≈24h → 16 份≈4h），state/backups 14G→~2.3G
KEEP_DEST=168
MODE=local
if [ $# -gt 0 ] && [ "$1" = "--push" ]; then MODE=push; fi

mkdir -p "$LOCAL" "$DEST" 2>/dev/null
say(){ echo "[$(date '+%F %T')] $*" >> "$LOG"; }

if [ "$MODE" = local ]; then
  STAMP=$(date +%Y%m%d-%H%M)
  python3 - "$LOCAL" "$STAMP" <<'PY'
import sqlite3, sys, os
dest, stamp = sys.argv[1], sys.argv[2]
srcs = [("/home/j/.openclaw/state/openclaw.sqlite", "openclaw"),
        ("/home/j/.openclaw/workspace/state/tasks/tasks.db", "tasks")]
bad = 0
for src, name in srcs:
    if not os.path.exists(src):
        continue
    out = os.path.join(dest, "%s-%s.sqlite" % (name, stamp))
    try:
        c = sqlite3.connect("file:" + src + "?mode=ro", uri=True)
        d = sqlite3.connect(out); c.backup(d); d.close(); c.close()
        q = sqlite3.connect(out).execute("pragma quick_check").fetchone()[0]
        sz = os.path.getsize(out) / 1048576
        if q != "ok" or sz < 0.01:
            print("BAD", name, q, sz); bad += 1
    except Exception as e:
        print("ERR", name, e); bad += 1
sys.exit(1 if bad else 0)
PY
  rc=$?
  if [ "$rc" -ne 0 ]; then
    say "✗ 本地快照失败 rc=$rc"
    timeout 60 bash "$W/tools/notify.sh" --alert "【state 备份失败】15 分钟快照未过校验，见 $LOG" >/dev/null 2>&1 || true
    exit 1
  fi
  date +%s > "$LOCAL/.last-ok"
  for n in openclaw tasks; do
    ls -1t "$LOCAL"/$n-*.sqlite 2>/dev/null | tail -n +$((KEEP_LOCAL+1)) | while read -r f; do rm -f "$f"; done
  done
  say "OK 本地快照 $STAMP 用量 $(du -sh "$LOCAL" 2>/dev/null | cut -f1)"
  exit 0
fi

# ================= 异盘复制 =================
if ! mountpoint -q /mnt/d; then
  say "✗ /mnt/d 未挂载，跳过异盘复制"
  timeout 60 bash "$W/tools/notify.sh" --alert "【state 备份】/mnt/d 未挂载，异盘副本缺失" >/dev/null 2>&1 || true
  exit 1
fi

exec 9>"$W/state/work/.state-push.lock" || exit 1
if ! flock -n 9; then say "✗ 已有 push 在跑，本轮跳过"; exit 0; fi

pick_latest(){ # 取最新且已静置 >=60s 的快照，避免抓到正在写的半截文件
  local f age
  for f in $(ls -1t "$LOCAL"/$1-*.sqlite 2>/dev/null); do
    age=$(( $(date +%s) - $(stat -c %Y "$f" 2>/dev/null || echo 0) ))
    if [ "$age" -ge 60 ]; then echo "$f"; return 0; fi
  done
  return 1
}

copy_one(){ # $1=src；唯一 tmp，通过大小+sha256+integrity 三重校验才原子覆盖旧副本
  local src="$1" b dst tmp sz ssz h1 h2 attempt=1 rc
  b=$(basename "$src"); dst="$DEST/$b"
  sz=$(stat -c %s "$src" 2>/dev/null) || { say "✗ 源不可读 $b"; return 1; }
  while [ "$attempt" -le 3 ]; do
    tmp="$dst.tmp.$$"
    rm -f "$tmp"
    rc=0
    cp -f "$src" "$tmp" 2>>"$LOG" || rc=$?
    if [ "$rc" -eq 0 ]; then
      ssz=$(stat -c %s "$tmp" 2>/dev/null || echo 0)
      if [ "$ssz" = "$sz" ]; then
        h1=$(sha256sum "$src" | cut -d' ' -f1)
        h2=$(sha256sum "$tmp" | cut -d' ' -f1)
        if [ "$h1" = "$h2" ]; then
          if python3 -c "import sqlite3,sys;c=sqlite3.connect(sys.argv[1]);print(c.execute('pragma integrity_check').fetchone()[0]);c.close()" "$tmp" 2>/dev/null | grep -qx ok; then
            mv -f "$tmp" "$dst"; return 0
          fi
          say "✗ 副本完整性校验未过 $b（第 $attempt 次）"
        else
          say "✗ sha256 不一致 $b ${h1:0:8} vs ${h2:0:8}（第 $attempt 次）"
        fi
      else
        say "✗ 复制截断 $b tmp=$ssz 期望=$sz（第 $attempt 次）"
      fi
    else
      say "✗ cp 返回 $rc $b（第 $attempt 次）"
    fi
    rm -f "$tmp"
    attempt=$((attempt+1))
    if [ "$attempt" -le 3 ]; then sleep $((attempt * 2)); fi
  done
  say "✗ $b 三次均失败：保留上一份旧副本，不覆盖"
  return 1
}

LATEST_O=$(pick_latest openclaw) || LATEST_O=""
LATEST_T=$(pick_latest tasks) || LATEST_T=""
if [ -z "$LATEST_O" ]; then say "✗ 无可用 openclaw 本地快照（缺失或仍在写入）"; exit 1; fi
fail=0
for f in "$LATEST_O" "$LATEST_T"; do
  if [ -z "$f" ]; then say "⚠ 跳过 tasks（无可用快照）"; continue; fi
  copy_one "$f" || fail=1
done
for n in openclaw tasks; do
  ls -1t "$DEST"/$n-*.sqlite 2>/dev/null | tail -n +$((KEEP_DEST+1)) | while read -r f; do rm -f "$f"; done
done
if [ "$fail" -ne 0 ]; then
  say "✗ 本轮有库未推送成功（旧副本保留）"
  timeout 60 bash "$W/tools/notify.sh" --alert "【state 备份】异盘副本本轮未成功，详见 $LOG" >/dev/null 2>&1 || true
  exit 1
fi
say "OK 异盘副本 $(basename "$LATEST_O") → $DEST（$(du -sh "$DEST" 2>/dev/null | cut -f1)）"
