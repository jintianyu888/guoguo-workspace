#!/bin/bash
# nas-push-archive.sh —— A 方案版（2026-10-18 主公拍板）
# 变更：先打包到 WSL 原生 ext4（快），再整文件复制到 Windows 盘（9p 82MB/s），最后推群晖
# 2026-11-02 主公令：老 NAS 断联，改推已挂载的新 NAS（//192.168.1.109/home → /mnt/nas）
# 新 NAS 的 SSH 22 关闭，只能走本地挂载路径；路径真源见 tools/nas-config.sh
. /home/j/.openclaw/workspace/tools/nas-config.sh
export OC_SQLITE_PROBE_TIMEOUT_MS="${OC_SQLITE_PROBE_TIMEOUT_MS:-180000}"
DEST="$NAS_ARCHIVES"
OUT=/mnt/d/openclaw-backups
XD=/mnt/x/openclaw-backups
STAGE=/home/j/backup-stage  # 2026-10-18 修：不可放在 /home/j/.openclaw 内（backup create 禁止写入源路径）
LOG=/home/j/.openclaw/workspace/state/work/bk-run.log
# 2026-11-29 fix #1078: push mode printed only to LOG; callers saw silent no output.
# say(): append to LOG and echo to stderr (same log text).
say() { printf '%s\n' "$*" | tee -a "$LOG" >&2; }
mkdir -p "$OUT" "$STAGE"
# 2026-12-30 #1124：失败现场保留。.failed 隐藏目录不匹配 $STAGE/*.tar.gz，且 backup-retain 不处理 STAGE。
FAILED_ROOT="$STAGE/.failed"
FAILED_LOCK="/home/j/.openclaw/workspace/state/work/backup-failed-evidence.lock"
failed_evidence_cleanup() {
  local keep="${1:-2}" count=0 bn ts now
  [ -n "${STAGE:-}" ] && [ -d "$STAGE" ] && [ -d "$FAILED_ROOT" ] || return 0
  now=$(date +%s)
  while IFS= read -r bn; do
    case "$bn" in 20*-*-*-*) ;; *) continue ;; esac
    ts="${bn#*-*-}"; ts="${ts%%-*}"
    case "$ts" in ""|*[!0-9]*) continue ;; esac
    if [ $((now - ts)) -gt $((7*86400)) ]; then
      if [ -d "$FAILED_ROOT/$bn" ] && [ "$(dirname "$FAILED_ROOT/$bn")" = "$FAILED_ROOT" ]; then
        rm -rf -- "$FAILED_ROOT/$bn"
        echo "=== $(date '+%F %T') 清理超期失败证据 $bn ===" >> "$LOG"
      fi
    fi
  done < <(find "$FAILED_ROOT" -mindepth 1 -maxdepth 1 -type d -printf '%f\n' 2>/dev/null)
  while IFS= read -r bn; do
    count=$((count + 1))
    [ "$count" -le "$keep" ] && continue
    case "$bn" in 20*-*-*-*) ;; *) continue ;; esac
    if [ -d "$FAILED_ROOT/$bn" ] && [ "$(dirname "$FAILED_ROOT/$bn")" = "$FAILED_ROOT" ]; then
      rm -rf -- "$FAILED_ROOT/$bn"
      echo "=== $(date '+%F %T') 滚动清理失败证据 $bn ===" >> "$LOG"
    fi
  done < <(find "$FAILED_ROOT" -mindepth 1 -maxdepth 1 -type d -printf '%f\n' 2>/dev/null | awk -F- 'NF>=4 {print $3" "$0}' | sort -nr | cut -d' ' -f2-)
}
keep_failed_try() (
  set +e
  umask 077
  local try="$1" attempt="$2" rc="$3"
  [ -n "${STAGE:-}" ] && [ -d "$STAGE" ] || { echo "KEEP_STATUS=SKIP_STAGE" >> "$LOG"; return 1; }
  [ -d "$try" ] || return 1
  local tar; tar=$(ls -1 "$try"/*.tar.gz 2>/dev/null | head -1)
  [ -n "$tar" ] || { echo "KEEP_STATUS=SKIP_NO_TAR try=$try" >> "$LOG"; return 1; }
  mkdir -p "$FAILED_ROOT" || return 1
  chmod 700 "$FAILED_ROOT" 2>/dev/null || true
  local dev_try dev_root
  dev_try=$(stat -c %d "$try" 2>/dev/null || echo x)
  dev_root=$(stat -c %d "$FAILED_ROOT" 2>/dev/null || echo y)
  [ "$dev_try" = "$dev_root" ] || { echo "KEEP_STATUS=SKIP_DEV try=$dev_try root=$dev_root" >> "$LOG"; return 1; }
  exec 9>"$FAILED_LOCK" || { echo "KEEP_STATUS=SKIP_LOCK_OPEN" >> "$LOG"; return 1; }
  if ! flock -w 30 9; then echo "KEEP_STATUS=SKIP_LOCK pid=$$" >> "$LOG"; exec 9>&-; return 1; fi
  failed_evidence_cleanup 1
  local size avail need existing
  size=$(stat -c %s "$tar" 2>/dev/null || echo 0)
  existing=$(timeout 5 du -sb "$FAILED_ROOT" 2>/dev/null | awk '{print $1}')
  avail=$(timeout 5 df -Pk "$STAGE" 2>/dev/null | awk 'NR==2{print $4*1024}')
  need=$((size*2 + 50*1024*1024*1024))
  if [ "${avail:-0}" -lt "$need" ]; then
    echo "KEEP_STATUS=SKIP_SPACE avail=${avail:-0} need=$need existing=${existing:-0}" >> "$LOG"
    exec 9>&-; return 1
  fi
  local ts epoch dest
  ts=$(date +%Y%m%d-%H%M%S); epoch=$(date +%s)
  dest="$FAILED_ROOT/${ts}-${epoch}-$$-${attempt}"
  [ -e "$dest" ] && dest="${dest}-$RANDOM"
  {
    echo "keep_status=KEPT"
    echo "time=$(date -Is)"
    echo "attempt=$attempt"
    echo "exit_code=$rc"
    echo "openclaw_version=$(timeout 10 openclaw --version 2>/dev/null | head -1 || echo NA)"
    echo "try=$try"
    echo "tar=$(basename "$tar")"
    echo "tar_size=$size"
    echo "tar_mtime=$(stat -c '%y' "$tar" 2>/dev/null || echo NA)"
    echo "stage_avail_bytes=${avail:-0}"
    echo "existing_failed_bytes=${existing:-0}"
    echo "hostname=$(hostname 2>/dev/null || echo NA)"
    echo "kernel=$(uname -r 2>/dev/null || echo NA)"
    echo "script_sha256=$(sha256sum "$0" 2>/dev/null | awk '{print $1}' || echo NA)"
    echo "PATH=$PATH"
    echo "HOME=$HOME"
    echo "TZ=${TZ:-} LANG=${LANG:-}"
    for f in /home/j/.openclaw/state/openclaw.sqlite /home/j/.openclaw/state/openclaw.sqlite-wal /home/j/.openclaw/state/openclaw.sqlite-shm; do
      echo "stat $f: $(stat -c '%s %y' "$f" 2>/dev/null || echo NA)"
    done
    echo "try_files:"
    find "$try" -maxdepth 1 -mindepth 1 -printf '  %f %s\n' 2>/dev/null
    echo "lsof:"
    if command -v lsof >/dev/null 2>&1; then timeout 5 lsof /home/j/.openclaw/state/openclaw.sqlite 2>/dev/null | head -20 || echo NA; else echo NA; fi
  } > "${try}/meta.txt"
  sync "${try}/meta.txt" 2>/dev/null || true
  echo "=== $(date '+%F %T') 保留失败现场 $(basename "$dest") attempt=$attempt rc=$rc ===" >> "$LOG"
  if ! mv -T -- "$try" "$dest"; then
    echo "KEEP_STATUS=SKIP_RENAME $try -> $dest" >> "$LOG"
    exec 9>&-; return 1
  fi
  sync "$dest" 2>/dev/null || true
  failed_evidence_cleanup 2
  exec 9>&-
  return 0
)
# 2026-11-15 修（#1001）：退出兜底清理暂存——超时/被杀也会执行，前提是 X 盘已有同尺寸副本
cleanup_stage() {
  if [ -n "${BTMP:-}" ]; then rm -rf -- "${BTMP:?}" 2>/dev/null || true; fi
  [ -n "${F:-}" ] || return 0
  case "$F" in "$STAGE"/*) ;; *) return 0 ;; esac
  [ -f "$F" ] || return 0
  local xb="$XD/$(basename "$F")"
  if [ -f "$xb" ] && [ "$(stat -c %s "$xb" 2>/dev/null)" = "${S:-0}" ]; then
    rm -f "$F"
    echo "=== $(date '+%F %T') 兜底清理暂存 $(basename "$F") ===" >> "$LOG"
  fi
}
trap cleanup_stage EXIT
if [ "$1" = "create" ]; then
  # 2026-11-15 修（#1001）：重试去重——今日已有归档（<12h 且 >10G）就不再重新打包
  TODAY=$(date +%Y-%m-%d)
  DUPF=$(ls -t "$XD"/*"$TODAY"*.tar.gz "$OUT"/*"$TODAY"*.tar.gz 2>/dev/null | while read -r cand; do
    [ -f "$cand" ] || continue
    csz=$(stat -c %s "$cand" 2>/dev/null || echo 0)
    cmt=$(stat -c %Y "$cand" 2>/dev/null || echo 0)
    [ "$csz" -gt 10737418240 ] && [ $(( $(date +%s) - cmt )) -lt 43200 ] && { echo "$cand"; break; }
  done | head -1)
  if [ -n "${DUPF:-}" ] && [ "${FORCE_PACK:-0}" != "1" ]; then
    echo "=== $(date '+%F %T') 今日已有归档 $(basename "$DUPF")，跳过重复打包（仍执行落盘/推送） ===" >> "$LOG"
    SKIP=1
  else
    SKIP=0
  fi

  if [ "$SKIP" = "0" ]; then
  if [ -n "${STAGE:-}" ] && [ -d "$STAGE" ]; then
    mkdir -p "$FAILED_ROOT" 2>/dev/null; chmod 700 "$FAILED_ROOT" 2>/dev/null || true
    exec 8>"$FAILED_LOCK"
    if flock -w 10 8; then failed_evidence_cleanup 2; else echo "=== $(date '+%F %T') 清理失败证据 SKIP_LOCK pid=$$ ===" >> "$LOG"; fi
    exec 8>&-
  fi
  sh /home/j/.openclaw/workspace/tools/stage-agent-dbs.sh >> "$LOG" 2>&1
  sh /home/j/.openclaw/workspace/tools/gen-recovery-doc.sh >> "$LOG" 2>&1
  sh /home/j/.openclaw/workspace/tools/backup-report.sh > /home/j/.openclaw/workspace/state/backup-report.txt 2>&1
  echo "=== $(date '+%F %T') 开始在原生盘打包 ===" >> "$LOG"
  # 2026-11-06 告警修复：sqlite 头探测 10s 硬超时，慢盘/冷缓存下会误杀整次备份 → 有界重试 3 次
  BAK_OK=0; KEEP_DONE=0
  for i in 1 2 3; do
    TRY="$STAGE/.try$i"; rm -rf -- "${TRY:?}"; mkdir -p "$TRY"
    # 2026-12-31 #1124：网关 TMPDIR=/home/j/.openclaw/tmp 自 12-25 起是 backup-excluded 软链。
    # OpenClaw 会返回未解析的软链路径作 scratch，tar 过滤器把 state/tmp 下全部 43 个
    # SQLite 快照当 excluded 静默跳过 → verify 缺 coverage。强制独立 TMPDIR 在源树外的暂存区。
    BTMP="$STAGE/.openclaw-tmp-$$_$i"
    rm -rf -- "${BTMP:?}"; mkdir -p "$BTMP"; chmod 700 "$BTMP"
    case "$(realpath -m -- "$BTMP")" in
      /home/j/.openclaw|/home/j/.openclaw/*|/home/j/openclaw-workspaces|/home/j/openclaw-workspaces/*)
        echo "=== $(date '+%F %T') 拒绝：备份 TMPDIR 落在源树内 $BTMP ===" >> "$LOG"; exit 1;;
    esac
    echo "=== $(date '+%F %T') openclaw backup 尝试 $i/3（TMPDIR=$BTMP） ===" >> "$LOG"
    ATT_LOG="$TRY/openclaw-output.log"
    TMPDIR="$BTMP" openclaw backup create --output "$TRY" --verify 2>&1 | tee -a "$LOG" "$ATT_LOG"
    ORC=${PIPESTATUS[0]}
    rm -rf -- "${BTMP:?}"; BTMP=""
    if [ "$ORC" -eq 0 ]; then
      mv -f "$TRY"/*.tar.gz "$STAGE"/ 2>/dev/null
      rm -rf -- "${TRY:?}"; BAK_OK=1; break
    fi
    echo "=== $(date '+%F %T') 尝试 $i 失败(rc=$ORC)，清理后重试 ===" >> "$LOG"
    if [ "$KEEP_DONE" = "0" ]; then
      if keep_failed_try "$TRY" "$i" "$ORC"; then KEEP_DONE=1; fi
    fi
    rm -rf -- "${TRY:?}"; sleep 20
  done
  [ "$BAK_OK" = "1" ] || { echo "=== $(date '+%F %T') 打包连续 3 次失败 ===" >> "$LOG"; echo "打包失败" >> "$LOG"; exit 1; }
  fi
  if [ "$SKIP" = "1" ]; then F="$DUPF"; else F=$(ls -t "$STAGE"/*.tar.gz 2>/dev/null | head -1); fi
  [ -z "$F" ] && { echo "原生盘无归档产物" >> "$LOG"; exit 1; }
  B=$(basename "$F"); S=$(stat -c%s "$F")
  say "PUSH_START: $B ($S 字节) -> $DEST"
  if [ -f "$DEST/$B" ] && [ "$(stat -c%s "$DEST/$B" 2>/dev/null)" = "$S" ]; then echo "✅ 新 NAS 已有同大小副本，跳过: $B" | tee -a "$LOG"; exit 0; fi
  if [ "${NP_DRY:-0}" = "1" ]; then echo "[dry] 将落盘 X/D 并推 NAS: $B ($S 字节)"; exit 0; fi
  echo "=== $(date '+%F %T') 打包完成 $B ($S 字节)，开始整文件复制到 D ===" >> "$LOG"
# 2026-11-05 22:35 主公令：第一份落 X 盘（本地最快，恢复读取优先）
mkdir -p "$XD"
# 2026-12-04 修：9p 上 133G 整文件 cp 必断（11-10/11-25/12-04 三次同签名）→ 改 rsync 续传+3 次重试，失败保留 .part
XOK=0
if [ "$F" = "$XD/$B" ]; then
  echo "✅ 已在 X 盘(源即副本): $XD/$B" >> "$LOG"; XOK=1
else
  for _xr in 1 2 3; do
    timeout 10800 rsync -a --partial --append-verify --inplace "$F" "$XD/$B.part" >>"$LOG" 2>&1
    XS=$(stat -c %s "$XD/$B.part" 2>/dev/null || echo 0)
    if [ "$XS" = "$S" ]; then mv -f "$XD/$B.part" "$XD/$B"; XOK=1; break; fi
    echo "⚠️ X 复制第 $_xr 次未完成（$XS/$S），20s 后续传" >> "$LOG"; sleep 20
  done
fi
if [ "$XOK" = "1" ]; then echo "✅ 已落 X 盘(第一份): $XD/$B" >> "$LOG";
else echo "❌ 复制到 X 失败（.part 已保留，次日续传；不再阻断 D/NAS/E/H）" >> "$LOG"; fi
  # 2026-11-05 22:46 主公令：X 为第一层，D 降为次级；空间不足只告警不阻断后续推送
  DNEED=$((S/1024 + 2097152))
  DFREE=$(df -Pk /mnt/d 2>/dev/null | sed -n 2p | tr -s " " | cut -d" " -f4)
  [ -z "$DFREE" ] && DFREE=0
  if [ "$DFREE" -lt "$DNEED" ]; then
    echo "⚠️ D 盘空间不足（余 $DFREE KB，需 $DNEED KB）——跳过 D，X/群晖/E/H 继续" >> "$LOG"
    SKIPD=1
  else
    SKIPD=0
  fi
  if [ "$SKIPD" = "0" ]; then
  # 2026-11-26：cp 一次性复制在 9p 上会中途断（11-26 03:18 就是这条把整条链 abort）。
  # 改 rsync 续传 + 3 次重试；失败保留 .part 待次日续传，且不再阻断群晖/E/H 推送。
  DOK=0
  for _i in 1 2 3; do
    timeout 7200 rsync -a --partial --append-verify --inplace "$F" "$OUT/$B.part" >>"$LOG" 2>&1
    RS=$(stat -c %s "$OUT/$B.part" 2>/dev/null || echo 0)
    if [ "$RS" = "$S" ]; then mv -f "$OUT/$B.part" "$OUT/$B"; DOK=1; break; fi
    echo "=== $(date '+%F %T') D 复制第 $_i 次未完成（$RS/$S 字节），5 秒后续传 ===" >> "$LOG"
    sleep 5
  done
  if [ "$DOK" != "1" ]; then
    echo "❌ $(date '+%F %T') 复制到 D 失败（rsync 3 次未完成；余 $DFREE KB 需 $DNEED KB），保留 .part 待续传；继续 X/群晖/E/H" >> "$LOG"
  fi
  DS=$(stat -c%s "$OUT/$B")
  if [ "$DS" != "$S" ]; then echo "❌ D 盘大小不符 本地=$S D=$DS" >> "$LOG"; exit 1; fi
  echo "✅ 已落 D 盘: $B ($DS 字节)" >> "$LOG"
fi
  if [ "${NP_ASYNC:-1}" = "1" ]; then
    systemd-run --user --collect --unit="nas-push-$(date +%H%M%S)" --setenv=PATH=/usr/bin:/bin /bin/bash "$0" push "$F" >> "$LOG" 2>&1 \
      && echo "=== $(date '+%F %T') 已异步派发 NAS 推送 $(basename "$F")（不占备份窗口）" >> "$LOG" \
      || echo "⚠️ $(date '+%F %T') 异步派发失败，本次跳过 NAS（下次 push 补推）" >> "$LOG"
    bash /home/j/.openclaw/workspace/tools/backup-retain.sh >> "$LOG" 2>&1
    exit 0
  fi
  echo "=== $(date '+%F %T') 开始推新 NAS ===" >> "$LOG"
  if nas_guard "$DEST"; then
    AV=$(df -Pk "$DEST" | awk 'NR==2{print $4*1024}')
    if [ "${AV:-0}" -lt "$S" ]; then
      echo "❌ 新 NAS 空间不足：剩余 ${AV:-0} 字节，需要 $S 字节 —— 跳过推送，本地归档保留" >> "$LOG"
    else
      rsync -a --partial --inplace --append-verify "$F" "$DEST/$B.part" && mv -f "$DEST/$B.part" "$DEST/$B"
      R=$(stat -c%s "$DEST/$B" 2>/dev/null)
      if [ "$S" = "$R" ]; then
        echo "✅ 归档已推送到新 NAS: $B ($S 字节)" >> "$LOG"
      else
        echo "❌ 大小不符 本地=$S 目标=${R:-0}" >> "$LOG"
      fi
    fi
  else
    echo "⚠️ 新 NAS 未挂载/no nas_guard：跳过推送，本地归档保留" >> "$LOG"
  fi
  echo "=== $(date '+%F %T') 收尾：保留策略 ===" >> "$LOG"
  bash /home/j/.openclaw/workspace/tools/backup-retain.sh >> "$LOG" 2>&1
  echo "=== $(date '+%F %T') 完成，清理暂存 ===" >> "$LOG"
  # 2026-12-05 修（洞#2）：夜间全量不含 workspace，单独小包快照脚本/文档/AGENTS（失败只告警）
  bash /home/j/.openclaw/workspace/tools/backup-config-snapshot.sh >> "$LOG" 2>&1 \
    || echo "$(date '+%F %T') ⚠️ 配置快照失败（不影响主备份链路）" >> "$LOG"
  rm -f "$STAGE"/*.tar.gz 2>/dev/null
fi
if [ "$1" = "push" ]; then
  F=${2:-$(ls -t "$OUT"/*.tar.gz 2>/dev/null | head -1)}
  [ -z "$F" ] && { say "NO_ARCHIVE: 无归档可推送 ($OUT)"; exit 1; }
  [ -f "$F" ] || { say "SOURCE_MISSING: $F"; exit 1; }
  B=$(basename "$F"); S=$(stat -c%s "$F")
  say "PUSH_START: $B ($S 字节) -> $DEST"
  if [ -f "$DEST/$B" ] && [ "$(stat -c%s "$DEST/$B" 2>/dev/null)" = "$S" ]; then echo "✅ 新 NAS 已有同大小副本，跳过: $B" | tee -a "$LOG"; exit 0; fi
  nas_guard "$DEST" || { say "NAS_NOT_MOUNTED: $DEST"; exit 1; }
  AV=$(df -Pk "$DEST" | awk 'NR==2{print $4*1024}')
  if [ "${AV:-0}" -lt "$S" ]; then say "NAS_NO_SPACE: remain=${AV:-0} need=$S"; exit 1; fi
  ok=0; R=0
  if [ "${NP_FORCE_SSH:-0}" != "1" ]; then
    rm -f "$DEST/$B.part"
    # 2026-12-06 修：9p 读大文件会偶发 D 状态挂死（cp 无重试，03:00 就是这么失败的）→ 与 create 分支同法：rsync 续传 + 3 次重试
    for i in 1 2 3; do
      if timeout 10800 rsync -a --partial --append-verify --inplace "$F" "$DEST/$B.part" && mv -f "$DEST/$B.part" "$DEST/$B"; then
        R=$(stat -c%s "$DEST/$B" 2>/dev/null)
        if [ "$S" = "$R" ]; then ok=1; break; fi
      fi
      echo "⚠️ $(date '+%F %T') CIFS 第 $i 次失败，10s 后重试: $B" >> "$LOG"
      sleep 10
    done
    [ "$ok" = "1" ] || rm -f "$DEST/$B.part" 2>/dev/null
  fi
  if [ "$ok" != "1" ]; then
    echo "⚠️ $(date '+%F %T') CIFS 推送失败/跳过（本地=$S），改用 SSH/cat: $B" >> "$LOG"
    RD="${NAS_SSH_ARCHIVES:-/volume1/homes/guoguonas/archive/jinyu/openclaw-archives}"
    if timeout 7200 ssh -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=30 -o ServerAliveCountMax=10 nas "cat > '$RD/$B.part'" < "$F"; then
      R=$(timeout 60 ssh -o BatchMode=yes nas "stat -c%s '$RD/$B.part'" 2>/dev/null | tr -d '
')
      if [ "$S" = "$R" ]; then
        timeout 60 ssh -o BatchMode=yes nas "mv -f '$RD/$B.part' '$RD/$B'" && ok=1
      fi
    fi
    [ "$ok" = "1" ] || timeout 30 ssh -o BatchMode=yes nas "rm -f '$RD/$B.part'" 2>/dev/null || true
  fi
  if [ "$ok" = "1" ]; then
    # 2026-12-14：写 sidecar，供 push-one 判定「已一致」；失败只记日志，不中断链
    if [ ! -f "$DEST/$B.sha256" ]; then
      EHS=/tmp/.nas-h.$$; rm -f "$EHS"
      NH=$(timeout 3000 dd if="$DEST/$B" bs=8M iflag=fullblock 2>"$EHS" | sha256sum 2>/dev/null | awk '{print $1}')
      NR=$(stat -c%s "$DEST/$B" 2>/dev/null || echo 0)
      case "${NH:-}" in
        ""|*[!0-9a-f]*) echo "⚠️ sidecar 计算失败（哈希无效），本次不写：$B" >> "$LOG" ;;
        *)
          if [ "${NR:-0}" = "$S" ]; then
            printf '%s  %s\n' "$NH" "$B" > "$DEST/$B.sha256.tmp" 2>/dev/null && sync "$DEST/$B.sha256.tmp" 2>/dev/null
            if [ "$(awk '{print $1}' "$DEST/$B.sha256.tmp" 2>/dev/null)" = "$NH" ]; then
              mv -f "$DEST/$B.sha256.tmp" "$DEST/$B.sha256"; sync "$DEST" 2>/dev/null || true
              echo "✅ 已写 NAS sidecar: $B" >> "$LOG"
            else
              echo "⚠️ sidecar 复读不符，本次不写：$B" >> "$LOG"; rm -f "$DEST/$B.sha256.tmp" 2>/dev/null
            fi
          else
            echo "⚠️ 远端大小 $NR != 本地 $S，不写 sidecar：$B" >> "$LOG"
          fi ;;
      esac
    fi
    echo "✅ 归档已推送到新 NAS: $B ($S 字节)" | tee -a "$LOG"
    exit 0
  fi
  echo "❌ 归档推送失败（CIFS 与 SSH 均失败）: $B 本地=$S 目标=${R:-0}" | tee -a "$LOG" >&2
  exit 1
fi
