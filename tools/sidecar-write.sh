#!/bin/bash
# sidecar-write.sh v1.0 (2026-12-14) —— 给归档补/写 .sha256 旁证
# 用法: sidecar-write.sh <目录> <文件名...>           只补缺失的
#       sidecar-write.sh <目录> --force <文件名...>   覆盖重写
#       sidecar-write.sh <目录> --check <文件名...>   只核对首列是否等于重算值
# 安全: 只写/读 .sha256，不动归档本体；哈希走 dd bs=8M 管道，核对读取字节数；写后复读校验。
set -uo pipefail
LOG=${LOG:-/home/j/.openclaw/workspace/state/work/sidecar-write.log}
say(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }
hash_of(){
  local f="$1" s r e h
  s=$(stat -c%s "$f" 2>/dev/null) || return 1
  e=/tmp/.sc.$$; rm -f "$e"
  h=$(timeout 5400 dd if="$f" bs=8M iflag=fullblock 2>"$e" | sha256sum 2>/dev/null | cut -d" " -f1)
  r=$(stat -c%s "$f" 2>/dev/null || echo 0)
  [ "${h:-}" = "" ] && return 1
  case "$h" in *[!0-9a-f]*|"") return 1;; esac
  [ "$r" = "$s" ] || return 1
  echo "$h"
}
DIR=${1:?用法: sidecar-write.sh 目录 [--force|--check] 文件名...}; shift
MODE=write
if [ "${1:-}" = "--force" ]; then MODE=force; shift; fi
if [ "${1:-}" = "--check" ]; then MODE=check; shift; fi
[ "$#" -gt 0 ] || { echo "未给文件名"; exit 2; }
rc=0
for N in "$@"; do
  F="$DIR/$N"
  [ -f "$F" ] || { say "❌ 不存在 $F"; rc=1; continue; }
  if [ "$MODE" = check ]; then
    [ -f "$F.sha256" ] || { say "❌ $N 无 sidecar"; rc=1; continue; }
    got=$(awk '{print $1}' "$F.sha256")
    want=$(hash_of "$F") || { say "❌ $N 重算失败"; rc=1; continue; }
    if [ "$got" = "$want" ]; then say "✅ $N sidecar 与文件一致"; else say "❌ $N 不一致 sidecar=$got 实算=$want"; rc=1; fi
    continue
  fi
  if [ -f "$F.sha256" ] && [ "$MODE" != force ]; then say "⏩ $N 已有 sidecar，跳过（要重写加 --force）"; continue; fi
  # 2026-12-16 防 9p 静默读错（H 12-14 两次飘出假哈希）：两次全量读一致还不行，
  # 还要与「别处已落盘的 sidecar」真值比对；无参照则读第三次取二选一多数；
  # 任何互不一致 → 拒绝落盘（rc=1）。双审：qwen4/glm 均要求「不能只靠双读一致」。
  H=$(hash_of "$F") || { say "❌ $N 哈希计算失败（读错或超时）"; rc=1; continue; }
  H2=$(hash_of "$F") || { say "❌ $N 第二次哈希计算失败"; rc=1; continue; }
  REF=""
  for rd in /mnt/x/openclaw-backups /mnt/d/openclaw-backups /mnt/e/openclaw-backups /mnt/h/openclaw-backups /mnt/nas/archive/jinyu/openclaw-archives; do
    [ "$rd" = "$DIR" ] && continue
    [ -f "$rd/$N.sha256" ] && { r=$(awk '{print $1}' "$rd/$N.sha256" 2>/dev/null); [ -n "$r" ] && REF="$r" && break; }
  done
  if [ "$H2" != "$H" ]; then
    say "⚠️ $N 两次哈希不一致（$H vs $H2），再读第三次"
    H3=$(hash_of "$F") || { say "❌ $N 第三次哈希计算失败"; rc=1; continue; }
    if [ "$H3" = "$H" ]; then :
    elif [ "$H3" = "$H2" ]; then H=$H2
    else say "❌ $N 三次哈希互不相同（$H / $H2 / $H3），拒绝写 sidecar"; rc=1; continue; fi
  elif [ -n "$REF" ] && [ "$REF" != "$H" ]; then
    say "⚠️ $N 两次读到 $H 但与别处 sidecar $REF 不符，再读第三次"
    H3=$(hash_of "$F") || { say "❌ $N 第三次哈希计算失败"; rc=1; continue; }
    if [ "$H3" = "$REF" ]; then H=$REF
    elif [ "$H3" = "$H" ]; then say "⚠️ $N 第三读同 $H（仍不等别处真值 $REF），拒写"; rc=1; continue
    else say "❌ $N 三读($H/$H3)与参照 $REF 均不一致，拒绝写 sidecar"; rc=1; continue; fi
  fi
  printf '%s  %s\n' "$H" "$N" > "$F.sha256.tmp" || { say "❌ $N 写 tmp 失败"; rc=1; continue; }
  sync "$F.sha256.tmp" 2>/dev/null
  if [ "$(awk '{print $1}' "$F.sha256.tmp" 2>/dev/null)" = "$H" ]; then
    mv -f "$F.sha256.tmp" "$F.sha256" && sync "$DIR" 2>/dev/null
    say "✅ $N sidecar 已写"
  else
    rm -f "$F.sha256.tmp"; say "❌ $N 复读不符，未写"; rc=1
  fi
done
exit $rc
