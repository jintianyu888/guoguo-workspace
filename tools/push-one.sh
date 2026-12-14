#!/bin/bash
# push-one.sh v3 —— 单实例推送一份归档到「新群晖」CIFS 挂载点（2026-11-02 老 NAS 退役改造）
# 变更点：ssh 推送改为本地 CIFS 写（新 NAS 未开 SSH）。
# 双审要点已落实（2026-11-02 20:44 zhipu+minimax，两家均判"需修改"）：
#   1) cp 后先 sync 落盘再复读校验，避免命中本地 page cache 造成假成功
#   2) sidecar 写入同样 sync + 校验，写失败不得记成功
#   3) 空间余量由 1GiB 提到 5GiB；df 解析改用 -Pk 稳定格式
set -uo pipefail
# SRC/DST 可被环境变量覆盖（仅用于自测，生产默认值不变）
SRC=${SRC:-/mnt/d/openclaw-backups}
DST=${DST:-/mnt/nas/archive/jinyu/openclaw-archives}
WS=/home/j/.openclaw/workspace
LOG=$WS/state/work/nas-push.log
MARGIN_KB=$((5*1024*1024))   # 5GiB 余量
mkdir -p "$WS/state/work"
say(){ printf '%s %s\n' "$(date '+%F %T')" "$*" >> "$LOG"; }

N=${1:?用法: push-one.sh <文件名>}
F="$SRC/$N"
[ -f "$F" ] || { say "源不存在 $F"; exit 2; }

# 目标挂载健康检查（CIFS 掉挂时写目录会假成功，必须先探测可写）
[ -d "$DST" ] || { say "❌ 目标目录不存在 $DST"; exit 7; }
PROBE="$DST/.write-probe.$$"
if ! ( : > "$PROBE" ) 2>/dev/null; then say "❌ 目标不可写（挂载掉线？）$DST"; exit 7; fi
rm -f "$PROBE" 2>/dev/null

exec 9>"$WS/state/work/nas-push.lock"; flock -n 9 || { say "已有推送在跑，跳过 $N"; exit 0; }

SZ=$(stat -c%s "$F")
MT=$(stat -c%Y "$F" 2>/dev/null || echo 0)
# 2026-12-12 修（双审后版）：/mnt/d 9p 偶发读错/超时会让 sha256sum 输出空，旧版不校验直接比较，
# 必然判「校验不符」并留 .part（12-11 连续 4 次 3600s 假失败就是这么来的）。
# 现：sidecar 复用（哈希+尺寸+mtime 三项全等且格式合法才认）→ 否则重算（带 timeout，超时不重试）→ 都失败则明确报错退出。
H=""
SC="$F.sha256"
SCVALID=0
if [ -f "$SC" ]; then
  read -r SH SS SM _ < "$SC" 2>/dev/null || true
  case "${SH:-}" in *[!0-9a-f]*) SH="";; esac
  if [ ${#SH} -eq 64 ] && [ "${SS:-}" = "$SZ" ] && [ "${SM:-}" = "$MT" ]; then H=$SH; SCVALID=1; fi
fi
if [ -z "$H" ]; then
  for i in 1 2; do
    # 2026-12-12：直接 sha256sum 大文件走 9p 会 "Cannot allocate memory"（160G 实测必炸），
    # 改用 dd 分块(8M)管道喂 sha256sum，读侧内存可控。
    ERR=/tmp/.push-dd.$$; rm -f "$ERR"
    H=$(timeout 3000 dd if="$F" bs=8M iflag=fullblock 2>"$ERR" | sha256sum 2>/dev/null | awk '{print $1}'); rc=$?
    # 2026-12-12 加硬断言：dd 静默短读/读错时哈希会「看似正常但内容不对」（实测踩过），
    # 必须核对 dd 自报的字节数 == 文件大小，否则判失败。
    NBR=$(grep -oE '[0-9]+ bytes' "$ERR" 2>/dev/null | tail -1 | awk '{print $1}')
    rm -f "$ERR"
    if [ $rc -eq 124 ] || [ $rc -eq 137 ]; then say "❌ 源哈希计算超时(rc=$rc)，本轮不推 $N"; exit 8; fi
    if [ -n "${NBR:-}" ] && [ "$NBR" != "$SZ" ]; then say "❌ 源哈希字节数不符（读到 ${NBR} / 应有 $SZ），本轮不推 $N"; exit 8; fi
    [ -n "$H" ] && break
    say "⚠️ 源哈希读取失败，第 $i 次重试 $N"; sleep 5
  done
fi
[ -n "$H" ] || { say "❌ 源文件哈希读取失败，终止 $N（不推，留待下次）"; exit 8; }
if [ "$SCVALID" = 0 ]; then
  printf '%s  %s  %s  %s\n' "$H" "$SZ" "$MT" "$N" > "$SC.tmp.$$" 2>/dev/null && sync "$SC.tmp.$$" 2>/dev/null
  mv -f "$SC.tmp.$$" "$SC" 2>/dev/null || rm -f "$SC.tmp.$$" 2>/dev/null
fi

# 远端已一致（sidecar 哈希 + 大小）→ 跳过
if [ -f "$DST/$N" ]; then
  RH=$(awk '{print $1}' "$DST/$N.sha256" 2>/dev/null)
  RS=$(stat -c%s "$DST/$N" 2>/dev/null)
  if [ "${RH:-}" = "$H" ] && [ "${RS:-0}" = "$SZ" ]; then say "⏩ 远端已一致，跳过 $N"; exit 0; fi
fi

# 2026-12-14：远端有文件但缺 sidecar → 只读算一次远端哈希并回填，避免每晚整份重推
if [ -f "$DST/$N" ] && [ ! -f "$DST/$N.sha256" ]; then
  RS=$(stat -c%s "$DST/$N" 2>/dev/null)
  if [ "${RS:-0}" = "$SZ" ]; then
    ERR2=/tmp/.push-r.$$; rm -f "$ERR2"
    RH=$(timeout 3000 dd if="$DST/$N" bs=8M iflag=fullblock 2>"$ERR2" | sha256sum 2>/dev/null | awk '{print $1}')
    rc2=$?
    if [ "${rc2:-1}" != "124" ] && [ "${rc2:-1}" != "137" ] && [ "${RH:-}" = "$H" ]; then
      printf '%s  %s\n' "$H" "$N" > "$DST/$N.sha256.tmp" && sync "$DST/$N.sha256.tmp" 2>/dev/null
      if [ "$(awk '{print $1}' "$DST/$N.sha256.tmp" 2>/dev/null)" = "$H" ]; then
        mv -f "$DST/$N.sha256.tmp" "$DST/$N.sha256"; sync "$DST" 2>/dev/null || true
        say "⏩ 远端已一致（补旁证），跳过 $N"; exit 0
      fi
    fi
    say "远端缺旁证且哈希不符或读取超时，按重推处理 $N"
  fi
fi

# 空间预检
AV=$(df -Pk "$DST" 2>/dev/null | awk 'NR==2{print $4}')
case "${AV:-}" in ''|*[!0-9]*) say "❌ 取目标可用空间失败"; exit 3;; esac
if [ "$AV" -le $((SZ/1024+MARGIN_KB)) ]; then
  say "❌ 新群晖空间不足 可用 ${AV}KB 需要 $((SZ/1024+MARGIN_KB))KB"; exit 3
fi

say "=== 推送 $N ($SZ 字节) → 新NAS ==="
PSZ=$(stat -c%s "$DST/$N.part" 2>/dev/null || echo 0)
if [ "$PSZ" = "$SZ" ]; then
  say "已有满尺寸 .part，直接校验 $N"
elif [ "$PSZ" -gt 0 ] && [ "$PSZ" -lt "$SZ" ]; then
  say "续传已有 .part：$PSZ / $SZ $N"
  rsync -a --append-verify --inplace "$F" "$DST/$N.part" >>"$LOG" 2>&1 || { say "❌ 续传失败 $N"; exit 4; }
else
  if ! cp --sparse=always "$F" "$DST/$N.part"; then say "❌ 复制失败 $N"; rm -f "$DST/$N.part"; exit 4; fi
fi
# 关键：先把脏页刷到 NAS，再复读校验（否则哈希读的是本机缓存，等于自证）
sync "$DST/$N.part" 2>/dev/null || sync
# 2026-12-14：大文件直读会 Cannot allocate memory，改 dd 管道；读错/超时不认
EHPV=/tmp/.push-v.$$; rm -f "$EHPV"
LH=$(timeout 5400 dd if="$DST/$N.part" bs=8M iflag=fullblock 2>"$EHPV" | sha256sum 2>/dev/null | awk '{print $1}')
LSZ=$(stat -c%s "$DST/$N.part" 2>/dev/null)
if grep -qi 'error\|cannot\|No space' "$EHPV" 2>/dev/null; then say "❌ 校验读出错 $N"; exit 4; fi
if [ "$LH" = "$H" ] && [ "$LSZ" = "$SZ" ]; then
  mv -f "$DST/$N.part" "$DST/$N" || { say "❌ 改名失败（保留 .part）"; exit 5; }
  printf '%s  %s\n' "$H" "$N" > "$DST/$N.sha256.tmp" || { say "❌ sidecar 写入失败 $N"; exit 6; }
  sync "$DST/$N.sha256.tmp" 2>/dev/null || sync
  if [ "$(awk '{print $1}' "$DST/$N.sha256.tmp" 2>/dev/null)" = "$H" ]; then
    mv -f "$DST/$N.sha256.tmp" "$DST/$N.sha256"
  else
    say "❌ sidecar 复读不符 $N"; exit 6
  fi
  sync "$DST" 2>/dev/null || true
  say "✅ 校验一致已落位 $N"
else
  say "❌ 校验不符 本地=$H/$SZ 目标=${LH:-空}/${LSZ:-空}（保留 .part）"; exit 6
fi
