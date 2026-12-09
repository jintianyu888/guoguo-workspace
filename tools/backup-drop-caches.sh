#!/bin/bash
# backup-drop-caches.sh —— 备份窗口前后各释放一次页缓存（2026-12-05 干活管家限定批准）
# 批准口径：只在备份窗口前后各一次，每晚最多两次，其它时间不许跑。
# 做法：WSL 内无 root，用 Windows interop 的 wsl.exe -u root（不需要 sudo），执行 sync + drop_caches。
# ⚠️ root 口子使用限制（2026-12-05 干活管家批准）：
#   `wsl.exe -u root` 仅限本脚本内这一条 drop_caches 命令，禁止把它包装成通用「以 root 执行任意命令」的工具，
#   禁止其它脚本复用这条通道。原因：drop_caches 必须 root，而 sudo 需要交互认证，interop 是目前唯一可用且可审计的路径；
#   通用化会等于绕开 sudo 策略。
# 允许窗口：00:30-01:10（备份前）｜03:20-04:00（备份后）
# 回滚：删掉本脚本与两条 cron 即可，无系统改动。
set -u
W=/home/j/.openclaw/workspace
LOG=$W/state/work/drop-caches.log
CNT=$W/state/work/drop-caches-count
today=$(date +%F)
hm=$(date +%H%M)
in_win=0
[ "$hm" -ge 0030 ] && [ "$hm" -le 0110 ] && in_win=1
[ "$hm" -ge 0320 ] && [ "$hm" -le 0400 ] && in_win=1
if [ "$in_win" != 1 ]; then
  echo "$(date '+%F %T') SKIP 不在允许窗口（00:30-01:10 / 03:20-04:00）" >> "$LOG"
  echo "跳过：当前 $(date '+%H:%M') 不在允许窗口"
  exit 0
fi
n=0
[ -f "$CNT" ] && n=$(cut -d' ' -f1 "$CNT" 2>/dev/null || echo 0)
d=$(cut -d' ' -f2 "$CNT" 2>/dev/null || echo "")
[ "$d" != "$today" ] && n=0
if [ "$n" -ge 2 ]; then
  echo "$(date '+%F %T') SKIP 今晚已跑 $n 次（上限 2）" >> "$LOG"
  echo "跳过：今晚已释放 $n 次，达到上限"
  exit 0
fi
B=$(awk '/^Cached:/{print $2}' /proc/meminfo)
# 2026-12-09: interop 偶发失败（03:50 rc=1，cache 13.0G→12.1G）。去掉代理变量并重试一次。
rc=1
for try in 1 2; do
  env -u ALL_PROXY -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u http_proxy -u https_proxy \
    /mnt/c/Windows/System32/wsl.exe -u root -e sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches' >/dev/null 2>&1
  rc=$?
  [ "$rc" = 0 ] && break
  sleep 5
done
A=$(awk '/^Cached:/{print $2}' /proc/meminfo)
echo "$(date '+%F %T') rc=$rc Cached ${B}kB -> ${A}kB" >> "$LOG"
if [ "$rc" = 0 ]; then
  echo "已释放页缓存：${B}kB 到 ${A}kB"
else
  echo "释放失败：wsl.exe -u root 两次都没成功（rc=$rc），缓存仍是 ${A}kB；下个窗口自动重试"
fi
if [ "$rc" = 0 ]; then n=$((n+1)); echo "$n $today" > "$CNT"; fi
exit "$rc"
