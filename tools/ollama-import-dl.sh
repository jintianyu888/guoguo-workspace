#!/bin/bash
# ollama-import-dl.sh v1.0 (2026-12-07) —— 在 A 下载 ollama 模型 blob（B 直连只有 0.8MB/s），落到 B 共享目录待导入
set -u
TAG="${1:?tag}"; DEST="${2:-/mnt/b/in/ollama-import}"
LOG=/home/j/.openclaw/workspace/state/work/ollama-import.log
repo=library/${TAG%%:*}; ver=${TAG#*:}
mkdir -p "$DEST/blobs"
{
  echo "=== $(date '+%F %T') start $TAG -> $DEST"
  man=$(curl -s --retry 3 -H 'Accept: application/vnd.docker.distribution.manifest.v2+json' "https://registry.ollama.ai/v2/$repo/manifests/$ver")
  echo "$man" > "$DEST/manifest.json"
  echo "$man" | python3 -c 'import sys,json;d=json.load(sys.stdin);print("\n".join("%s %d"%(l["digest"],l["size"]) for l in d["layers"]+[d["config"]]))' > "$DEST/layers.txt"
  while read -r dg sz; do
    f="$DEST/blobs/sha256-${dg#sha256:}"
    if [ -f "$f" ] && [ "$(stat -c%s "$f")" = "$sz" ]; then echo "skip $(basename "$f") ($sz)"; continue; fi
    echo "get $(basename "$f") $sz"
    curl -sL --retry 3 --retry-delay 5 -C - -o "$f" "https://registry.ollama.ai/v2/$repo/blobs/$dg" || echo "FAIL $dg"
  done < "$DEST/layers.txt"
  echo "=== $(date '+%F %T') done"
} >> "$LOG" 2>&1
