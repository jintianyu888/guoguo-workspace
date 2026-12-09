#!/usr/bin/env bash
# skills-publish-all.sh —— 把所有管家工作区里的技能收进共享库 + 记共享账本
# 用法: bash tools/skills-publish-all.sh [--dry] [--quiet]
# 规则: 同名内容一致→跳过；源更新→旧版备份进 .history 后覆盖；含疑似凭据→不发布只告警
# 2026-12-09 主公令：管家自己出的经验包/技能要自动上传，一个管家进步带动所有管家。
set -u
SHARED=/home/j/.openclaw/shared-skills
REG=/home/j/.openclaw/workspace/state/skills/registry.jsonl
LOG=/home/j/.openclaw/workspace/state/skills/publish.log
DRY=0; QUIET=0
for a in "$@"; do
  [ "$a" = "--dry" ] && DRY=1
  [ "$a" = "--quiet" ] && QUIET=1
done
mkdir -p "$SHARED/.history" "$(dirname "$REG")" "$(dirname "$LOG")"
ts=$(date +%Y%m%d-%H%M%S)
now=$(date +%Y-%m-%dT%H:%M:%S)
OUT=$(mktemp)
pub=0; upd=0; skip=0; warn=0
changelog=""

scan_dirs() {
  # 管家自建技能：workshop 技能 + 各工作区 skills/ + 旧工作区路径
  for base in /home/j/.openclaw/agents/*/agent/workshop-skills \
              /home/j/.openclaw/workspace*/skills \
              /home/j/.openclaw/workspace*/agent/workshop-skills \
              /home/j/openclaw-workspaces/*/skills; do
    [ -d "$base" ] || continue
    for d in "$base"/*; do
      [ -d "$d" ] || continue
      [ -f "$d/SKILL.md" ] && printf '%s\n' "$d"
    done
  done
}

valid() {
  local f=$1 desc
  desc=$(awk -F': *' '/^description:/{print $2; exit}' "$f" 2>/dev/null)
  [ -n "$desc" ] || return 1
  [ "$(printf '%s' "$desc" | wc -m)" -ge 20 ] || return 1
  grep -q '^name:' "$f" || return 1
  return 0
}

while IFS= read -r src; do
  name=$(basename "$src")
  sm="$src/SKILL.md"; dst="$SHARED/$name"
  if grep -qiE "(api[_-]?key|secret|token|password)['\"[:space:]:=]+[A-Za-z0-9_-]{16,}" "$sm" 2>/dev/null; then
    echo "WARN    疑似凭据，跳过 $name  ($src)" >> "$OUT"; warn=$((warn+1)); continue
  fi
  if ! valid "$sm"; then
    echo "WARN    结构不合格（缺 name/description 或 <20 字），跳过 $name  ($src)" >> "$OUT"; warn=$((warn+1)); continue
  fi
  sh_src=$(sha256sum "$sm" | cut -c1-16)
  if [ -f "$dst/SKILL.md" ]; then
    sh_dst=$(sha256sum "$dst/SKILL.md" | cut -c1-16)
    if [ "$sh_src" = "$sh_dst" ]; then skip=$((skip+1)); continue; fi
    # 共享库版本更新则保留，防止旧副本覆盖新版；源比共享新才更新
    if [ "$sm" -nt "$dst/SKILL.md" ]; then
      if [ $DRY -eq 0 ]; then
        mkdir -p "$SHARED/.history/$name-$ts" && cp -f "$dst/SKILL.md" "$SHARED/.history/$name-$ts/" 2>/dev/null
        cp -rf "$src/." "$dst/" 2>/dev/null
        printf '{"skill":"%s","action":"update","source":"%s","sha":"%s","ts":"%s"}\n' "$name" "$src" "$sh_src" "$now" >> "$REG"
      fi
      echo "UPDATE  $name  <- $src" >> "$OUT"; upd=$((upd+1)); changelog+="更新 $name（$src）; "
    else
      echo "KEEP    共享库版本更新，保留 $name" >> "$OUT"; skip=$((skip+1))
    fi
  else
    if [ $DRY -eq 0 ]; then
      cp -rf "$src" "$dst"
      printf '{"skill":"%s","action":"publish","source":"%s","sha":"%s","ts":"%s"}\n' "$name" "$src" "$sh_src" "$now" >> "$REG"
    fi
    echo "PUBLISH $name  <- $src" >> "$OUT"; pub=$((pub+1)); changelog+="新增 $name（$src）; "
  fi
done < <(scan_dirs | sort -u)

cat "$OUT" >> "$LOG"; rm -f "$OUT"
echo "----"
echo "publish=$pub update=$upd skip=$skip warn=$warn dry=$DRY"
[ $DRY -eq 0 ] && echo "registry: $REG ($(wc -l < "$REG") 条)"
if [ $DRY -eq 0 ] && [ $((pub+upd)) -gt 0 ] && [ $QUIET -eq 0 ]; then
  msg="🧩 技能共享｜自动收进共享库：$changelog"
  bash /home/j/.openclaw/workspace/tools/notify.sh "$msg" >/dev/null 2>&1 || true
fi
exit 0
