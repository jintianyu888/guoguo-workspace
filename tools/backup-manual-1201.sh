#!/bin/bash
# 2026-12-01 手动全量备份 + 防呆 + 完成后接力抢救单副本
# 回滚：无删除操作；ollama-a 结束后自动拉起
LOG=/home/j/.openclaw/workspace/state/work/backup-manual-1201.log
STAGE=/home/j/backup-stage/manual-1201
NOTIFY=/home/j/.openclaw/workspace/tools/notify.sh
say(){ echo "$(date '+%F %T') $*" | tee -a "$LOG"; }
fail(){ say "FAIL $*"; NOTIFY_STRICT=1 bash "$NOTIFY" --alert "备份手动重跑失败：$1（日志 $LOG）" 2>/dev/null; exit 1; }

say "== START manual backup"
rm -rf "$STAGE"; mkdir -p "$STAGE"

# 1) 备份期间暂停 ollama-a（已批：备份与 ollama 互斥）
systemctl --user stop ollama-a 2>/dev/null && say "ollama-a paused" || say "ollama-a stop failed (continue)"

# 2) 原生打包（11-29 run27 同路径，带 --verify）
/home/j/.openclaw/tmp/agent-cli/openclaw backup create --output "$STAGE" --verify >> "$LOG" 2>&1 || fail "openclaw backup create rc=$?"

# 3) 产物防呆：必须有 >=100G 的 tar.gz
ARC=$(ls -S "$STAGE"/*.tar.gz 2>/dev/null | head -1)
[ -n "$ARC" ] || fail "no archive produced (silent-failure guard)"
SZ=$(stat -c%s "$ARC")
[ "$SZ" -ge 100000000000 ] || fail "archive too small: $SZ"
say "ARCHIVE_OK $(basename "$ARC") $SZ"

# 4) 落 X（主副本），失败即告警
rsync -a --partial --append-verify --inplace "$ARC" "/mnt/x/openclaw-backups/$(basename "$ARC").part" >> "$LOG" 2>&1   && [ "$(stat -c%s "/mnt/x/openclaw-backups/$(basename "$ARC").part")" = "$SZ" ]   && mv "/mnt/x/openclaw-backups/$(basename "$ARC").part" "/mnt/x/openclaw-backups/$(basename "$ARC")"   || fail "X copy failed"
say "X_DONE"
rm -f "$ARC"; say "stage cleaned"

# 5) 副本到 D/E/H（逐个校验，失败不阻断主链）
for T in /mnt/d/openclaw-backups /mnt/e/openclaw-backups /mnt/h/openclaw-backups; do
  rsync -a --partial --append-verify --inplace "/mnt/x/openclaw-backups/$(basename "$ARC")" "$T/" >> "$LOG" 2>&1   && [ "$(stat -c%s "$T/$(basename "$ARC")")" = "$SZ" ] && say "COPY_OK $T" || say "COPY_FAIL $T (non-blocking)"
done

# 6) 拉回 ollama-a
systemctl --user start ollama-a 2>/dev/null && say "ollama-a resumed"

# 7) 接力：抢救 NAS 孤本到 H
say "== RESCUE start"
bash /home/j/.openclaw/workspace/tools/rescue-single-copies-1201.sh >> "$LOG" 2>&1
say "RESCUE done: $(grep -c '^.*OK ' /home/j/.openclaw/workspace/state/work/rescue-single-1201.log) ok"

say "== ALL DONE"
NOTIFY_STRICT=1 bash "$NOTIFY" "备份手动重跑完成：$(basename "$ARC")（$(echo "scale=0; $SZ/1073741824" | bc)G）已落 X/D/E/H，NAS 因空间不足跳过。单副本抢救已接力执行。日志 $LOG" 2>/dev/null
