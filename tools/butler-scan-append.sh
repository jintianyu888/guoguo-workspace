#!/usr/bin/env bash
# butler-scan-append.sh — R68 主动扫描记录专用追加入口（2026-12-13 立，qwen4 审查采纳）
# 用法: printf '%s\n' '<一行 JSON>' | butler-scan-append.sh
# 身份不取 argv：从当前工作目录反推管家工作区，杜绝 backup 传 maint 伪造他人记录。
# 只写 <ws>/state/work/scan/<aid>.jsonl，追加 + flock，逐行 JSON 校验，尾部换行保证，行数上限 2000。
set -uo pipefail
export PATH=/usr/bin:/bin

WSMAP="main=/home/j/.openclaw/workspace
maint=/home/j/openclaw-workspaces/maint
backup=/home/j/.openclaw/workspace-backup
model=/home/j/.openclaw/workspace-model
work=/home/j/openclaw-workspaces/work
hermess=/home/j/openclaw-workspaces/sheet-music"

CWD=$(python3 -c 'import os,sys;print(os.path.realpath(sys.argv[1]))' "$(pwd)" 2>/dev/null) || { echo "ERR: 取不到 cwd" >&2; exit 2; }
AID=""; WS=""
while IFS='=' read -r id p; do
  [ -n "$id" ] || continue
  case "$CWD" in
    "$p"|"$p"/*) AID="$id"; WS="$p"; break ;;
  esac
done <<EOF
$WSMAP
EOF
if [ -z "$AID" ]; then
  echo "ERR: 当前目录不在任何管家工作区内（cwd=$CWD），拒绝写入" >&2; exit 2
fi
case "$AID" in
  *[!a-z0-9_-]*|"") echo "ERR: 管家 id 非法: $AID" >&2; exit 2 ;;
esac

DIR="$WS/state/work/scan"
OUT="$DIR/$AID.jsonl"
mkdir -p "$DIR" || { echo "ERR: 建目录失败 $DIR" >&2; exit 3; }
if [ -L "$DIR" ] || [ -L "$OUT" ]; then echo "ERR: 目录或目标为符号链接，拒绝写入" >&2; exit 3; fi

TMP=$(mktemp) || { echo "ERR: mktemp 失败" >&2; exit 4; }
trap 'rm -f "$TMP"' EXIT
cat > "$TMP"
BYTES=$(wc -c < "$TMP")
[ "$BYTES" -gt 0 ] || { echo "ERR: 内容为空" >&2; exit 6; }
[ "$BYTES" -le 8192 ] || { echo "ERR: 单条超过 8KB" >&2; exit 5; }

python3 - "$TMP" "$OUT" "$AID" <<'PY'
import json, os, sys, fcntl
tmp, out, aid = sys.argv[1], sys.argv[2], sys.argv[3]
raw = open(tmp, 'rb').read().decode('utf-8', 'replace')
lines = [l for l in raw.splitlines() if l.strip()]
if len(lines) != 1:
    print("ERR: 只接受单行 JSON（收到 %d 行）" % len(lines)); sys.exit(7)
try:
    obj = json.loads(lines[0])
except Exception as e:
    print("ERR: JSON 解析失败 %s" % e); sys.exit(7)
if not isinstance(obj, dict):
    print("ERR: 必须是 JSON 对象"); sys.exit(7)
line = json.dumps(obj, ensure_ascii=False)
limit = 2000
with open(out, 'a+', encoding='utf-8') as f:
    fcntl.flock(f, fcntl.LOCK_EX)
    f.seek(0)
    data = f.read()
    keep = [l for l in data.splitlines() if l.strip()]
    if keep and not data.endswith("\n"):
        f.write("\n")
        keep_tail = ""
    else:
        keep_tail = ""
    f.write(line + "\n")
    f.flush(); os.fsync(f.fileno())
    if len(keep) + 1 > limit:
        f.seek(0); f.truncate()
        f.write("\n".join(keep[-limit + 1:] + [line]) + "\n")
        f.flush(); os.fsync(f.fileno())
print("OK %s +1 行（共 %d 行）" % (out, min(len(keep) + 1, limit)))
PY
rc=$?
exit $rc
