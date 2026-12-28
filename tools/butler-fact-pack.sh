#!/bin/bash
# butler-fact-pack.sh v1.0 — 通用管家自审事实包（零 token）
set -u
W=/home/j/.openclaw/workspace
A=${1:-}
case "$A" in
  work) WS=/home/j/openclaw-workspaces/work ;;
  hermess) WS=/home/j/openclaw-workspaces/sheet-music ;;
  model) WS=/home/j/.openclaw/workspace-model ;;
  backup) WS=/home/j/.openclaw/workspace-backup ;;
  *) echo 'usage: butler-fact-pack.sh <work|hermess|model|backup>' >&2; exit 2 ;;
esac
D=$(date +%F)
OUT="$WS/state/self-review/self-review-$D.md"
mkdir -p "$WS/state/self-review"
{
  echo "# $A 自审事实包 $(date '+%F %T')"
  echo "> 零 token 脚本生成；结论段由 agent 补写，缺失=未写结论"
  echo "## 网关"
  curl -s -o /dev/null -w 'HTTP %{http_code}\n' --max-time 5 http://127.0.0.1:18789/health 2>/dev/null || echo 'HTTP 不可达'
  echo "## 磁盘"
  timeout 20 df -h / /mnt/x /mnt/d /mnt/e /mnt/h 2>/dev/null | head -8  # 2026-12-24 修：原 awk 只留 /dev 行，Windows 盘 X:/D:/E:/H: 全被过滤掉
  echo "阈值：预警 75% / 告警 85%（2026-12-28 写入）"  # 2026-12-26 审阅第 6 条：阈值写进事实包
  echo "## cron 错误任务"
  # 2026-12-22 修（连 5 天采集失败）：加 automations 备选命令 + 容忍前导非 JSON 噪声 + 失败留证
  # 2026-12-28 修：cron/定时器环境 PATH 缺 npm-global，timeout 找不到 openclaw → 用绝对路径；失败记录退出码
  _OC=$(command -v openclaw 2>/dev/null || true)
  [ -n "$_OC" ] || _OC=/home/j/.npm-global/bin/openclaw
  _CJ=""; _ERRT=/tmp/.fp-cron-err.$; _RC=0
  for _try in 1 2 3 4; do
    _OUT=$(timeout 60 "$_OC" cron list --json 2>>"$_ERRT"); _rc=$?
    if [ -n "$_OUT" ]; then _CJ="$_OUT"; _RC=0; break; fi
    _RC=$_rc
    _OUT=$(timeout 60 "$_OC" automations list --json 2>>"$_ERRT"); _rc=$?
    if [ -n "$_OUT" ]; then _CJ="$_OUT"; _RC=0; break; fi
    _RC=$_rc
    sleep 5
  done
  if [ -n "$_CJ" ]; then
    printf '%s' "$_CJ" | python3 -c "import json,sys
raw=sys.stdin.read(); i=raw.find('{')
if i<0: raise SystemExit(3)
d=json.loads(raw[i:]); js=d.get('jobs',[]) if isinstance(d,dict) else (d if isinstance(d,list) else [])
e=[j.get('name') for j in js if isinstance(j,dict) and j.get('enabled') and j.get('lastRunStatus')=='error']
print(chr(10).join([x for x in e[:6] if x]) or '无')" 2>/dev/null || echo '采集失败'
  else
    echo '采集失败'
  fi
  if [ -z "$_CJ" ]; then { printf '[%s] %s 采集失败 rc=%s err: ' "$(date '+%F %T')" "$A" "$_RC"; head -c 300 "$_ERRT" 2>/dev/null | tr '\n' ' '; echo; } >> "$W/state/work/fact-pack-cron-err.log" 2>/dev/null; fi
  rm -f "$_ERRT"
  echo "## 今日在办"
  python3 /home/j/.openclaw/workspace/tools/tasks-db.py list 2>/dev/null | grep -E '\[(pending|in_progress)' | head -8
  case "$A" in
    work)
      echo "## work 队列(按 owner=work)"
      python3 /home/j/.openclaw/workspace/tools/tasks-db.py list 2>/dev/null | grep -i 'work' | head -6
      echo "## 最近工作日志(5 条)"
      tail -5 /home/j/.openclaw/workspace/state/log/worklog.jsonl 2>/dev/null | cut -c1-220
      echo "## 今日互审文件"
      for _rf in work model; do [ -s "/home/j/.openclaw/workspace/state/butler/review/$D/$_rf.md" ] && echo "$_rf.md OK" || echo "$_rf.md MISSING"; done
      echo "## 最近写过的文件"
      find "$WS" -type f -newermt '-2 days' 2>/dev/null | grep -v '/\.' | head -8
      ;;
    hermess)
      echo "## Hermes 任务与产出"
      python3 /home/j/.openclaw/workspace/tools/tasks-db.py list 2>/dev/null | grep -i -E 'hermess|sheet|乐谱' | head -6
      echo "## 工作区最近文件"
      find "$WS" -type f -newermt '-3 days' 2>/dev/null | grep -v '/\.' | head -8
      echo "## 最近自审文件"
      ls -t "$WS/state/self-review" 2>/dev/null | head -3
      ;;
  esac
} > "$OUT.tmp" 2>&1
# 2026-12-19 修：重生成事实包不得抹掉 harvest 收割的结论段（12-18 R12 假红根因）
if [ -f "$OUT" ] && grep -q '^## 结论' "$OUT"; then
  sed -n '/^## 结论/,$p' "$OUT" >> "$OUT.tmp"
fi
mv "$OUT.tmp" "$OUT"
echo "$OUT $(wc -c < "$OUT") bytes"
