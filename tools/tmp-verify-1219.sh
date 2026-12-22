#!/bin/bash
S=/home/j/.openclaw/workspace/state/work/sha-verify-1219
EM=/mnt/e/openclaw-backups/2026-12-19T01-03-04.212+08-00-openclaw-backup.tar.gz
HM=/mnt/h/openclaw-backups/2026-12-19T01-03-04.212+08-00-openclaw-backup.tar.gz
(sha256sum "$EM" > $S.e 2>&1) &
(sha256sum "$HM" > $S.h 2>&1) &
wait
echo DONE $(date +%T) > $S.done
