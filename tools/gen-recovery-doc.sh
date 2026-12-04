#!/bin/sh
# gen-recovery-doc.sh —— 备份前刷新 RECOVERY.md 的「现状」段（§8）
WS=/home/j/.openclaw/workspace
DOC=/home/j/.openclaw/RECOVERY.md
[ -f "$DOC" ] || exit 0
# 砍掉旧 §8 之后的内容
sed -n '1,/^## 8\. 现状/p' "$DOC" > /home/j/.openclaw/workspace/state/work/recovery.head
TS=$(date "+%F %T")
# L0 归档实际输出目录（2026-10-11 审查修正：create 已改为 openclaw backup create --output /mnt/d/openclaw-backups）
ARCH=$(ls -t /mnt/x/openclaw-backups/*.tar.gz /mnt/d/openclaw-backups/*.tar.gz /mnt/x/openclaw-backups/*.tar.zst 2>/dev/null | head -n 1)
ARCSZ=$(du -h "$ARCH" 2>/dev/null | cut -f1)
ARCB=$(stat -c %s "$ARCH" 2>/dev/null)
PART=$(ls -t /mnt/x/openclaw-backups/*.part /mnt/d/openclaw-backups/*.part 2>/dev/null | head -n 3 | while read -r p; do printf "%s(%s) " "$(basename "$p")" "$(du -h "$p" | cut -f1)"; done)
GOOD=""
for f in $(ls -t /mnt/x/openclaw-backups/*.tar.gz /mnt/d/openclaw-backups/*.tar.gz /mnt/x/openclaw-backups/*.tar.zst 2>/dev/null); do
  b=$(stat -c %s "$f" 2>/dev/null)
  [ "$b" -ge 100000000000 ] 2>/dev/null && { GOOD=$f; break; }
done
AG=$(ls -d /home/j/.openclaw/agents/*/ 2>/dev/null | wc -l)
WSS=$(ls -d /home/j/.openclaw/workspace-* 2>/dev/null | wc -l)
EXTRA=$(du -sh /home/j/.openclaw/backup-extra 2>/dev/null | cut -f1)
ADB=$(ls /home/j/.openclaw/backup-extra/agents-db/*.gz 2>/dev/null | wc -l)
NAS=$(ssh -o BatchMode=yes -o ConnectTimeout=8 nas "find ~/archive/jinyu/openclaw-archives -maxdepth 1 -name \"*.tar.gz\" -size +100G 2>/dev/null | wc -l" 2>/dev/null)
{
  echo ""
  echo "- **刷新时间**：$TS"
  echo "- **最新本地归档**：$(basename "$ARCH" 2>/dev/null)（$ARCSZ，位置 $(dirname "$ARCH" 2>/dev/null)）"
  [ -n "$GOOD" ] && echo "- **最新可用归档（≥100G）**：$(basename "$GOOD")（$(du -h "$GOOD" | cut -f1)，位置 $(dirname "$GOOD")）"
  echo "- **群晖归档份数**：${NAS:-取不到} 份 ≥100G（<100G 的旧档/在传件不计）"
  echo "- **管家目录**：$AG 个 · **工作区**：$WSS 个"
  echo "- **L3 暂存**：$EXTRA（其中管家原始库 $ADB 个）"
  [ -n "$ARCB" ] && [ "$ARCB" -lt 100000000000 ] 2>/dev/null && echo "- **⚠️ 最新归档疑似截断**：$ARCB B < 100G，解包前必须 gzip -t/zstd -t"
  [ -n "$PART" ] && echo "- **半成品 .part（不可用）**：$PART"
  echo "- **密钥库**：state/openclaw.sqlite（随 L0 归档）"
} >> /home/j/.openclaw/workspace/state/work/recovery.head
mv /home/j/.openclaw/workspace/state/work/recovery.head "$DOC"
echo "RECOVERY.md 已刷新：$TS"