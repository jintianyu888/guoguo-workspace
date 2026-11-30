#!/bin/bash
cd /home/j/.openclaw/workspace
mkdir -p state/reviews
echo "=== start $(date '+%F %T')" >> state/reviews/qwen-batch-20261130.log
python3 tools/advice-ask.py --plan tools/db-autorepair.sh --advisor qwen --goal "代码审查：只报能落到具体行或具体条件的问题，按 P0/P1/P2 分级并给最小修复，末尾给可验收标准" >> state/reviews/qwen-batch-20261130.log 2>&1 || echo "FAIL tools/db-autorepair.sh" >> state/reviews/qwen-batch-20261130.log
python3 tools/advice-ask.py --plan tools/upgrade-panel.sh --advisor qwen --goal "代码审查：只报能落到具体行或具体条件的问题，按 P0/P1/P2 分级并给最小修复，末尾给可验收标准" >> state/reviews/qwen-batch-20261130.log 2>&1 || echo "FAIL tools/upgrade-panel.sh" >> state/reviews/qwen-batch-20261130.log
python3 tools/advice-ask.py --plan tools/backup-policy.py --advisor qwen --goal "代码审查：只报能落到具体行或具体条件的问题，按 P0/P1/P2 分级并给最小修复，末尾给可验收标准" >> state/reviews/qwen-batch-20261130.log 2>&1 || echo "FAIL tools/backup-policy.py" >> state/reviews/qwen-batch-20261130.log
python3 tools/advice-ask.py --plan tools/backup-run.sh --advisor qwen --goal "代码审查：只报能落到具体行或具体条件的问题，按 P0/P1/P2 分级并给最小修复，末尾给可验收标准" >> state/reviews/qwen-batch-20261130.log 2>&1 || echo "FAIL tools/backup-run.sh" >> state/reviews/qwen-batch-20261130.log
python3 tools/advice-ask.py --plan tools/align-backup-triple.sh --advisor qwen --goal "代码审查：只报能落到具体行或具体条件的问题，按 P0/P1/P2 分级并给最小修复，末尾给可验收标准" >> state/reviews/qwen-batch-20261130.log 2>&1 || echo "FAIL tools/align-backup-triple.sh" >> state/reviews/qwen-batch-20261130.log
python3 tools/advice-ask.py --plan tools/state-db-integrity.sh --advisor qwen --goal "代码审查：只报能落到具体行或具体条件的问题，按 P0/P1/P2 分级并给最小修复，末尾给可验收标准" >> state/reviews/qwen-batch-20261130.log 2>&1 || echo "FAIL tools/state-db-integrity.sh" >> state/reviews/qwen-batch-20261130.log
python3 tools/advice-ask.py --plan tools/l1-db-sync.sh --advisor qwen --goal "代码审查：只报能落到具体行或具体条件的问题，按 P0/P1/P2 分级并给最小修复，末尾给可验收标准" >> state/reviews/qwen-batch-20261130.log 2>&1 || echo "FAIL tools/l1-db-sync.sh" >> state/reviews/qwen-batch-20261130.log
python3 tools/advice-ask.py --plan tools/daily-gate.py --advisor qwen --goal "代码审查：只报能落到具体行或具体条件的问题，按 P0/P1/P2 分级并给最小修复，末尾给可验收标准" >> state/reviews/qwen-batch-20261130.log 2>&1 || echo "FAIL tools/daily-gate.py" >> state/reviews/qwen-batch-20261130.log
python3 tools/advice-ask.py --plan tools/rules-check.py --advisor qwen --goal "代码审查：只报能落到具体行或具体条件的问题，按 P0/P1/P2 分级并给最小修复，末尾给可验收标准" >> state/reviews/qwen-batch-20261130.log 2>&1 || echo "FAIL tools/rules-check.py" >> state/reviews/qwen-batch-20261130.log
python3 tools/advice-ask.py --plan tools/preflight.sh --advisor qwen --goal "代码审查：只报能落到具体行或具体条件的问题，按 P0/P1/P2 分级并给最小修复，末尾给可验收标准" >> state/reviews/qwen-batch-20261130.log 2>&1 || echo "FAIL tools/preflight.sh" >> state/reviews/qwen-batch-20261130.log
python3 tools/advice-ask.py --plan tools/job-ledger.py --advisor qwen --goal "代码审查：只报能落到具体行或具体条件的问题，按 P0/P1/P2 分级并给最小修复，末尾给可验收标准" >> state/reviews/qwen-batch-20261130.log 2>&1 || echo "FAIL tools/job-ledger.py" >> state/reviews/qwen-batch-20261130.log
python3 tools/advice-ask.py --plan tools/notify.sh --advisor qwen --goal "代码审查：只报能落到具体行或具体条件的问题，按 P0/P1/P2 分级并给最小修复，末尾给可验收标准" >> state/reviews/qwen-batch-20261130.log 2>&1 || echo "FAIL tools/notify.sh" >> state/reviews/qwen-batch-20261130.log
python3 tools/advice-ask.py --plan tools/skill-gate.sh --advisor qwen --goal "代码审查：只报能落到具体行或具体条件的问题，按 P0/P1/P2 分级并给最小修复，末尾给可验收标准" >> state/reviews/qwen-batch-20261130.log 2>&1 || echo "FAIL tools/skill-gate.sh" >> state/reviews/qwen-batch-20261130.log
python3 tools/advice-ask.py --plan tools/model-apply.py --advisor qwen --goal "代码审查：只报能落到具体行或具体条件的问题，按 P0/P1/P2 分级并给最小修复，末尾给可验收标准" >> state/reviews/qwen-batch-20261130.log 2>&1 || echo "FAIL tools/model-apply.py" >> state/reviews/qwen-batch-20261130.log
echo "=== done $(date '+%F %T')" >> state/reviews/qwen-batch-20261130.log
