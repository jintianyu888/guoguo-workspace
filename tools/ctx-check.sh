#!/usr/bin/env bash
# ctx-check.sh — 会话上下文用量体检（通用版，各管家可共用）
# 目的：任何建议主公 /new 之前，先拿到真实 token 数再开口；低于阈值不许提醒。
#
# 用法：
#   bash ctx-check.sh --agent wealth            # 查该管家最近活跃会话
#   bash ctx-check.sh --agent wealth --threshold 120000
#   bash ctx-check.sh --key agent:wealth:feishu:direct:ou_xxx
# 退出码：0=未达阈值（不许提醒）｜1=已达阈值（可以提醒）｜2=查不到会话
set -uo pipefail
AGENT=''; KEY=''; TH=120000
while [ $# -gt 0 ]; do
  case "$1" in
    --agent) AGENT=${2:-}; shift 2;;
    --key) KEY=${2:-}; shift 2;;
    --threshold) TH=${2:-120000}; shift 2;;
    *) echo "未知参数 $1"; exit 2;;
  esac
done
python3 - "$AGENT" "$KEY" "$TH" <<'PY'
import json,subprocess,sys,datetime
agent,key,th=sys.argv[1],sys.argv[2],int(sys.argv[3])
raw=subprocess.run(['timeout','25','openclaw','gateway','call','sessions.list','--json','--timeout','20000'],capture_output=True).stdout.decode('utf-8','ignore')
try:
    d=json.loads(raw)
except Exception:
    print('❌ 取不到会话列表，不允许凭感觉提醒；报果果修命令'); sys.exit(2)
items=[s for s in d.get('sessions',[]) if not s.get('archived')]
if key:
    cand=[s for s in items if s.get('key')==key]
elif agent:
    cand=[s for s in items if s.get('agentId')==agent]
else:
    print('用法：--agent <id> 或 --key <sessionKey>'); sys.exit(2)
if not cand:
    print('❌ 没找到会话（agent=%s key=%s）'%(agent,key)); sys.exit(2)
cand.sort(key=lambda s: s.get('lastActivityAt') or 0, reverse=True)
s=cand[0]; b=s.get('contextBudgetStatus') or {}
est=b.get('estimatedPromptTokens') or 0; bud=s.get('contextTokens') or 0
print('会话：',s.get('key'))
print('估算提示词 tokens：',est)
print('累计用量 tokens：',s.get('totalTokens'))
print('上下文预算：',bud)
print('shouldCompact：',b.get('shouldCompact'))
print('快照时间：',datetime.datetime.fromtimestamp((s.get('snapshotAt') or 0)/1000).strftime('%Y-%m-%d %H:%M:%S'))
print('阈值：',th)
if bud and est>=bud*0.9:
    print('判定：**可以提醒 /new**（已达预算 90%%，提醒里必须带上面这个数）'); sys.exit(1)
if est>=th:
    print('判定：**可以提醒 /new**（已达阈值，提醒里必须带上面这个数）'); sys.exit(1)
print('判定：**不许提醒 /new**（%.1f%% 阈值，余量 %d tokens）'%(est/th*100 if th else 0, th-est)); sys.exit(0)
PY
