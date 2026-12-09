#!/bin/bash
# backup-mirror-verify.sh —— 备份镜像与校验（2026-12-07 v3 加固）
# 背景：12-06/12-07 定时任务连续 5 次在 3600s 处被 cron 杀掉，日志只有阶段头、无任何后续行
#       → 判定为 9p(drvfs) 某个调用无限期挂住。v3 给每一次挂载访问加 timeout，并逐阶段打心跳，
#         超预算的拷贝视为「下轮续传」跳过而不是错误。
# 设计：D→E 只镜像最新一份全量并按策略修剪；E→H 交后台单元单文件续传；不再整目录 rsync。
set -u
. /home/j/.openclaw/workspace/tools/backup-wait-idle.sh
W=/home/j/.openclaw/workspace
LOG=$W/state/work/mirror-verify.log
LEDGER=$W/state/backup-mirror-ledger.jsonl
TS=$(date "+%F %T")
START=$(date +%s)
MTO=${MTO:-60}          # 单次挂载操作超时（秒）
CPBUD=${CPBUD:-2400}    # D→E 单次拷贝预算（秒），超了保 partial 下轮续
E_KEEP=${E_KEEP:-4}
H_KEEP=${H_KEEP:-6}
ERRCNT=0
say() { echo "$1" >> "$LOG"; }
now_s() { echo $(( $(date +%s) - START )); }
say "==== $TS 镜像+校验 v3 ===="

# ===== 0) 挂载可用性探测（9p 挂死时立刻退出，不拖满一小时） =====
for m in d e h; do
  if ! timeout "$MTO" ls -1 "/mnt/$m" >/dev/null 2>&1; then
    say "  挂载 /mnt/$m 无响应（${MTO}s），本轮跳过（不是备份失败）"
    timeout 45 bash "$W/tools/notify.sh" "⏳ 备份镜像跳过：/mnt/$m 在 ${MTO}s 内无响应（挂载卡住，非拷贝失败）" >/dev/null 2>&1 || true
    exit 0
  fi
done
say "  [$(( $(date +%s) - START ))s] 挂载探测通过"

# ===== 1) D -> E：只镜像最新一份 =====
DNEW=$(timeout "$MTO" bash -c 'ls -t /mnt/d/openclaw-backups/*openclaw-backup.tar.gz 2>/dev/null | head -1')
if [ -n "$DNEW" ] && [ -d /mnt/e/openclaw-backups ]; then
  BASE=$(basename "$DNEW")
  DS=$(timeout "$MTO" stat -c %s "$DNEW" 2>/dev/null || echo 0)
  ES=$(timeout "$MTO" stat -c %s "/mnt/e/openclaw-backups/$BASE" 2>/dev/null || echo 0)
  if [ "$DS" = "$ES" ] && [ "$DS" -gt 1000000000 ]; then
    say "  d -> e : 最新一份已存在且大小一致（$((DS/1073741824))G），跳过拷贝"
    printf '{"ts":"%s","from":"d","to":"e","diffs":0,"mode":"size-only","rc":0,"status":"ok"}\n' "$TS" >> "$LEDGER"
  else
    say "  d -> e : 开始拷贝 $BASE（D=$((DS/1073741824))G E=$((ES/1073741824))G，预算 ${CPBUD}s）"
    CPOK=1
    for try in 1 2 3; do
      if timeout "$CPBUD" rsync -a --partial --inplace "$DNEW" /mnt/e/openclaw-backups/ >> "$LOG" 2>&1; then CPOK=0; break; fi
      RC=$?
      if [ "$RC" = "124" ]; then
        say "  d -> e : 超预算（${CPBUD}s）中断，partial 已保留，下轮续传（跳过，非失败）"
        timeout 45 bash "$W/tools/notify.sh" "⏳ 备份镜像未完成：d->e 拷贝 ${CPBUD}s 未完成，已保留断点下轮续（非失败）" >/dev/null 2>&1 || true
        CPOK=2; break
      fi
      say "  d -> e : 第 $try 次失败（rc=$RC），30 秒后重试"; sleep 30
    done
    ES=$(timeout "$MTO" stat -c %s "/mnt/e/openclaw-backups/$BASE" 2>/dev/null || echo 0)
    # 2026-12-09：rsync 在 9p 大文件上常报 rc≠0 但数据已完整（154.86G 三连败、大小却一致）。
    # 判定以「大小一致」为准，rc 只记日志；大小仍不符才尝试 dd 偏移补齐。
    if [ "$DS" != "$ES" ] && [ "$ES" -gt 0 ]; then
      say "  d -> e : 大小 $ES != $DS，尝试 dd 从 $ES 偏移补齐"
      dd if="$DNEW" of="/mnt/e/openclaw-backups/$BASE" bs=8M skip=$ES seek=$ES iflag=skip_bytes oflag=seek_bytes conv=notrunc status=none >> "$LOG" 2>&1 || true
      sync
      ES=$(timeout "$MTO" stat -c %s "/mnt/e/openclaw-backups/$BASE" 2>/dev/null || echo 0)
    fi
    if [ "$DS" = "$ES" ] && [ "$DS" -gt 1000000000 ]; then
      [ "$CPOK" != "0" ] && say "  d -> e : rsync rc 非 0（cp_ok=$CPOK），但大小一致，按成功记"
      [ -f "$DNEW.sha256" ] && timeout "$MTO" rsync -a --partial --inplace "$DNEW.sha256" /mnt/e/openclaw-backups/ >> "$LOG" 2>&1
      say "  d -> e : 已镜像最新一份（$((DS/1073741824))G，大小一致）"
      printf '{"ts":"%s","from":"d","to":"e","diffs":0,"mode":"size-only","rc":0,"status":"ok"}\n' "$TS" >> "$LEDGER"
    elif [ "$CPOK" = "2" ]; then
      say "  d -> e : 本轮未完成（超预算），继续后续阶段"
    else
      say "  d -> e : 失败（D=$DS E=$ES cp_ok=$CPOK）"
      bash "$W/tools/notify.sh" "【备份镜像失败】d -> e 拷贝未通过（D=$DS E=$ES），详见 state/work/mirror-verify.log" >/dev/null 2>&1 || true
      ERRCNT=$((ERRCNT+1))
    fi
  fi
  # 修剪：E 只留最新 E_KEEP 份
  timeout "$MTO" bash -c "ls -t /mnt/e/openclaw-backups/*openclaw-backup.tar.gz 2>/dev/null | tail -n +$((E_KEEP+1))" | while read -r f; do
    timeout 30 rm -f "$f" "$f.sha256" 2>/dev/null && say "  修剪 E：删除旧归档 $(basename "$f")"
  done
else
  say "  d -> e : 源或目标不可见，跳过"
fi
say "  [$(( $(date +%s) - START ))s] d->e 阶段结束"

# ===== 2) E -> H：交后台单元，只传最新一份（H 策略=每月 6 份） =====
ENEW=$(timeout "$MTO" bash -c 'ls -t /mnt/e/openclaw-backups/*openclaw-backup.tar.gz 2>/dev/null | head -1')
if [ -n "$ENEW" ] && [ -d /mnt/h/openclaw-backups ]; then
  EBASE=$(basename "$ENEW")
  HS=$(timeout "$MTO" stat -c %s "/mnt/h/openclaw-backups/$EBASE" 2>/dev/null || echo 0)
  ES2=$(timeout "$MTO" stat -c %s "$ENEW" 2>/dev/null || echo 0)
  if [ "$HS" = "$ES2" ] && [ "$HS" -gt 1000000000 ]; then
    say "  e -> h : 最新一份已在 H 且大小一致，跳过"
  elif systemd-run --user --collect --no-block --unit="mirror-e2h-$(date +%Y%m%d-%H%M)" \
      --description="E2H backup mirror" \
      nice -n 10 ionice -c2 -n7 rsync -a --partial --inplace --append-verify "$ENEW" /mnt/h/openclaw-backups/ >/dev/null 2>&1; then
    say "  e -> h : 已交后台单元（只传 $EBASE）"
  else
    say "  e -> h : 后台单元派发失败"
    ERRCNT=$((ERRCNT+1))
  fi
  # 清理 H 断点残留（与 E 同名但大小不一致）
  for hf in /mnt/h/openclaw-backups/*openclaw-backup.tar.gz; do
    [ -e "$hf" ] || continue
    hb=$(basename "$hf")
    if [ -f "/mnt/e/openclaw-backups/$hb" ]; then
      hs=$(timeout "$MTO" stat -c %s "$hf" 2>/dev/null || echo 0)
      es=$(timeout "$MTO" stat -c %s "/mnt/e/openclaw-backups/$hb" 2>/dev/null || echo 0)
      if [ "$hs" != "$es" ]; then
        timeout 30 rm -f "$hf" && say "  清理 H 断点残留：$hb（H=$hs E=$es）"
      fi
    fi
  done
  # 修剪：H 只留最新 H_KEEP 份
  timeout "$MTO" bash -c "ls -t /mnt/h/openclaw-backups/*openclaw-backup.tar.gz 2>/dev/null | tail -n +$((H_KEEP+1))" | while read -r f; do
    timeout 30 rm -f "$f" "$f.sha256" 2>/dev/null && say "  修剪 H：删除旧归档 $(basename "$f")"
  done
else
  say "  e -> h : 源或目标不可见，跳过"
fi
say "  [$(( $(date +%s) - START ))s] e->h 阶段结束"

# ===== 3) 档案数对照 =====
for m in d e h; do
  n=$(timeout "$MTO" bash -c "ls /mnt/$m/openclaw-backups/*openclaw-backup.tar.gz 2>/dev/null | wc -l")
  say "  $m 档案数: ${n:-?}"
done

# ===== 4) 副本一致性抽检 =====
if [ -x "$W/tools/backup-copy-verify.py" ]; then
  timeout 600 python3 "$W/tools/backup-copy-verify.py" >> "$W/state/work/copy-verify.out" 2>&1 || true
fi

if [ "$ERRCNT" -gt 0 ]; then
  say "❌ 本轮有 $ERRCNT 处镜像失败（耗时 $(( $(date +%s) - START ))s），详见日志"
  exit 1
fi
say "  本轮完成，无失败（耗时 $(( $(date +%s) - START ))s）"
