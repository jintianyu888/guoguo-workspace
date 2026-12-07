#!/bin/bash
set -u
Q=/mnt/h/openclaw-backups/_quarantine/20261205-truncated-20261202
T=/mnt/h/openclaw-backups/_trash/20261207-waste
mkdir -p "$T"
for f in "$Q"/*; do
  [ -e "$f" ] || continue
  sz=$(stat -c%s "$f"); sha=$(sha256sum "$f" | cut -d' ' -f1)
  echo "$(basename "$f") $sz $sha $(date '+%F %T') from=$Q" >> "$T/manifest.txt"
  mv "$f" "$T/"
  echo "moved $(basename "$f") $sz $sha"
done
rmdir "$Q" 2>/dev/null || true
ls -l "$T"
