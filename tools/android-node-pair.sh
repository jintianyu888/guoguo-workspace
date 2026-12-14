#!/usr/bin/env bash
# 生成移动端(安卓/iOS)配对 setup code，并给出有效期
# 用法: bash tools/android-node-pair.sh [gateway_url]
# 说明: openclaw qr 的 setup code 10 分钟有效；手机端 OpenClaw App
#       支持「扫码」或「粘贴 setup code」两种方式，粘贴更稳（终端二维码在聊天里易变形）。
set -uo pipefail
cd /home/j/.openclaw/workspace || exit 1
URL="${1:-http://192.168.1.108:18789}"
RAW=$(mktemp)
timeout 60 openclaw qr --url "$URL" > "$RAW" 2>&1
RC=$?
if [ $RC -ne 0 ] || ! grep -q 'Setup code:' "$RAW"; then
  echo "FAIL: openclaw qr rc=$RC"; tail -5 "$RAW"; rm -f "$RAW"; exit 2
fi
CODE=$(grep -o 'Setup code: .*' "$RAW" | head -1 | sed 's/^Setup code: //')
ACCESS=$(grep -o 'Access: .*' "$RAW" | head -1 | sed 's/^Access: //')
EXP=$(python3 - "$CODE" <<'PY'
import sys, json, base64, datetime
code = sys.argv[1]
d = json.loads(base64.urlsafe_b64decode(code + '=' * (-len(code) % 4)))
print(datetime.datetime.fromtimestamp(d.get('expiresAtMs', 0)/1000).strftime('%H:%M:%S'))
PY
)
rm -f "$RAW"
echo "URL=$URL"
echo "ACCESS=$ACCESS"
echo "EXPIRES_AT=$EXP"
echo "SETUP_CODE=$CODE"
