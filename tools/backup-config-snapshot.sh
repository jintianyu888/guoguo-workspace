#!/bin/bash
# backup-config-snapshot.sh v1.0 (2026-12-05) —— 夜间独立小包：配置/脚本/文档快照
# 背景：openclaw backup create 只打 .openclaw 状态，workspace 不在其中（洞#2，第二次栽）
# 设计：不打 138G 全量（会顶爆内存），单独 tar.gz ≤100MB，失败只告警不影响主链路
# 用法：bash tools/backup-config-snapshot.sh [--no-push]
set -uo pipefail
. /home/j/.openclaw/workspace/tools/nas-config.sh 2>/dev/null || true
WS=/home/j/.openclaw/workspace
OUT=/mnt/x/openclaw-backups
DEST="${NAS_ARCHIVES:-/mnt/nas/archive/jinyu/openclaw-archives}"
LOG=$WS/state/work/config-snapshot.log
TS=$(date +%Y%m%d-%H%M)
PKG=$OUT/config-$TS.tar.gz
KEEP=7
say(){ printf '%s %s\n' "$(date '+%F %T')" "$*" | tee -a "$LOG"; }
mkdir -p "$OUT"

ITEMS=()
for p in "$WS/tools" "$WS/docs"; do [ -e "$p" ] && ITEMS+=("${p#/}"); done
while IFS= read -r f; do ITEMS+=("${f#/}"); done < <(ls "$WS"/*.md 2>/dev/null)
while IFS= read -r f; do ITEMS+=("${f#/}"); done < <(ls /home/j/.openclaw/agents/*/AGENTS.md /home/j/openclaw-workspaces/*/AGENTS.md 2>/dev/null)
if [ ${#ITEMS[@]} -eq 0 ]; then say "❌ 无可打包路径"; exit 1; fi

tar czf "$PKG" \
  --exclude='*/asr-venv/*' --exclude='*/ocr-venv/*' --exclude='*/dashscope-venv/*' \
  --exclude='*-venv/*' --exclude='*/embed-venv/*' --exclude='*/py-tts/*' \
  --exclude='*/models/*' --exclude='*/lo/LibreOffice_*/*' --exclude='*/__pycache__/*' \
  --exclude='*/.git/*' --exclude='*.pyc' --exclude='*.log' --exclude='*.deb' \
  -C / "${ITEMS[@]}" 2>>"$LOG"
RC=$?
[ "$RC" -ne 0 ] && { say "❌ tar 失败 rc=$RC"; exit 1; }
SZ=$(stat -c%s "$PKG")
( cd "$OUT" && sha256sum "$(basename "$PKG")" > "$(basename "$PKG").sha256" )
say "✅ 本地快照 $PKG ($SZ 字节)"
if [ "$SZ" -gt 104857600 ]; then say "⚠️ 超过 100MB 预期（$SZ），请检查排除规则"; fi

if [ "${1:-}" != "--no-push" ] && [ -d "$DEST" ]; then
  B=$(basename "$PKG")
  if cp -f "$PKG" "$DEST/$B.part" && mv -f "$DEST/$B.part" "$DEST/$B"; then
    RSZ=$(stat -c%s "$DEST/$B" 2>/dev/null || echo 0)
    LS=$(cut -d' ' -f1 "$OUT/$B.sha256")
    RS=$(sha256sum "$DEST/$B" 2>/dev/null | cut -d' ' -f1)
    if [ "$RSZ" = "$SZ" ] && [ "$RS" = "$LS" ]; then
      cp -f "$OUT/$B.sha256" "$DEST/$B.sha256" 2>/dev/null
      say "✅ 已推 NAS 并校验 sha256 一致: $B"
    else
      say "❌ NAS 校验失败 本地=$LS 远端=${RS:-无} 大小 $SZ/$RSZ"
      rm -f "$DEST/$B.part" 2>/dev/null
      exit 1
    fi
  else
    say "❌ 推送 NAS 失败（cp）"; rm -f "$DEST/$B.part" 2>/dev/null; exit 1
  fi
else
  say "跳过推送（--no-push 或 NAS 未挂载: $DEST）"
fi

# 保留最近 KEEP 份
OLD=$(ls -t "$OUT"/config-*.tar.gz 2>/dev/null | tail -n +$((KEEP+1)))
[ -n "$OLD" ] && echo "$OLD" | while read -r f; do rm -f "$f" "$f.sha256"; say "清理旧快照 $(basename "$f")"; done
if [ -d "$DEST" ]; then
  OLDN=$(ls -t "$DEST"/config-*.tar.gz 2>/dev/null | tail -n +$((KEEP+1)))
  [ -n "$OLDN" ] && echo "$OLDN" | while read -r f; do rm -f "$f" "$f.sha256"; done
fi
say "=== config snapshot end ==="
exit 0
