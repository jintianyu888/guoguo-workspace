# backup-quiet / cron 任务计数同类问题审计 — 2026-12-30

## 结论
同类问题已全部按根因处理，不只是改 maint 的 38→92 显示：
- 统一取数入口 tools/cron-list-effective.py：以 openclaw cron list --json --all 为真值；backup-quiet ledger 只在 state.json 存在时归因，state 缺失残留不恢复、不造假绿；同时识别 peak-governor 的临时暂停（14:00-18:00 会再停 30 个 agentTurn）。
- 审计/计数/自检/调度/能力快照共 30 个脚本已从裸 openclaw cron list --json 切到统一入口。
- 堵住“日审/巡检白天直接跑 backup-run.sh”这条复现路径：R04 fix 改写，backup-run、backup-with-quiet、backup-quiet.py 三处入口加 00:00-08:00 白天闸门；越权需 BACKUP_FORCE/BACKUP_QUIET_FORCE 并写审计日志。
- 新增回归检查 tools/cron-effective-check.py + 规则 R88，每日规矩稽核会拦住回退。

## 根因
1. backup-with-quiet 在备份期间把约 54 个任务 enabled=false；openclaw cron list 默认只列启用任务，于是事实包/自检/调度审计看到 38（正常 92）。12-30 网关日志 12:20 返回 returnedCount=38，12:40 恢复 returnedCount=92。同类还有 peak-token-governor：工作日 14-18 暂停 30 个 agentTurn，裸读只剩 62。
2. R04（今天有备份归档落盘）的 fix 原文直接写「跑 tools/backup-run.sh」，日审A/巡检把它当整改动作，白天启动 backup-run→backup-with-quiet；12-27 已造成日审A 被打断（senate-audit P2 #12），只做了「日审前缀免暂停」的局部止血，没有堵住白天触发。
3. 多个审计脚本各自直接调 openclaw cron list --json，没有统一注意 backup-quiet，漏改就会复发。

## 过去同类事件（state/backup-quiet/ledger.jsonl）
- 2026-12-27 12:04:44 → 12:37:21，暂停 56 个（日审A 12:04 触发 backup-run，日审A 自身被停）
- 2026-12-28 13:28:18 → 13:59:54，暂停 54 个（日间临时重跑）
- 2026-12-29 12:08:09 → 12:39:58，暂停 54 个（日审A 12:08 触发 backup-run）
- 2026-12-30 12:02:48 → 12:33:43，暂停 54 个（日审A 12:02 触发 backup-run；12:20 事实包 38）
- 更早白天静默窗：10-19、10-21、10-23、10-30、11-05、11-15、11-21、11-23、11-29、12-04 等（ledger 有记录）；当前 pending=0，无残留。
- 当前口径：总任务 103（有效启用 92 = 实际 92 + 静默暂停 0；正常停用 11）。

## 改动清单
- 新增：tools/cron-list-effective.py、tools/cron-effective-check.py、本审计文档。
- 统一取数：daily-gate、schedule-audit、schedule-plan、automation-audit、butler-fact-pack、backup-watchdog、bg-status、butler-idle-report、cap_lib、check-script-delivery、console-cmd、cron-failure-alert、evening-upgrade、full-selfcheck、info-window-card(v3)、maint-status、model-apply、post-upgrade-check、r24-xhs-ondemand、senate-pack、stability-check、upgrade-acceptance、upgrade-openclaw、upgrade-panel、wsl-disk-health、alert-digest、footer-collect、inspector、oc-doctor、zai-quota-restore、free-review-pack、news-slot-guard、cron-miss、verify-nightly、capability-inventory、maint-cron-view、maint-boot-notice。
- 统一取数同时覆盖 backup-quiet 与 peak-token-governor 两种临时暂停；未修改 peak-token-governor 自身逻辑。
- 机理修复：tools/backup-run.sh、tools/backup-with-quiet.sh、tools/backup-quiet.py 加闸门；backup-with-quiet 加 .backup-quiet 标记与 backup-quiet.log 起止日志；rules.json R04 fix 改写并新增 R88。

## 验证
- tools/cron-list-effective.py --summary：峰时实况 total=103 effective_enabled=92 raw_enabled=62 normal_disabled=11 quiet_paused=0 peak_paused=30 quiet=False residue=False（窗口外 raw_enabled=92）。
- 模拟 backup 静默（54 个启用任务变禁用，叠加峰时 30 个 peak 暂停）：total=103 effective_enabled=92 raw_enabled=8 normal_disabled=11 quiet_paused=54 peak_paused=30 quiet=True residue=False；--all 同口径。
- 模拟 ledger 残留但 state 缺失：effective 只等于 real（残留不恢复），quiet_paused=0、residue=True，写 WARN，不造假绿。
- bash tools/automation-audit.sh：共 92 个启用任务；python3 tools/daily-gate.py：92 个任务；maintenance/maint-status.sh：失败任务正确列出 4 条；maint-cron-view：103（有效 92 = 实际 92 + 静默 0；正常停用 11）。
- 白天闸门：bash tools/backup-run.sh rc=7；bash tools/backup-with-quiet.sh true rc=7；python3 tools/backup-quiet.py pause rc=7；均未生成 state.json/.backup-quiet 标记。
- 语法：所有改动 py 编译通过，所有改动 sh bash -n 通过。
- R88：python3 tools/cron-effective-check.py → CRON_EFFECTIVE_CHECK_OK。

## 回滚
- 单脚本：对应 .bak-20261230-1415 / -1420 / -1430 / -1440 备份恢复。
- 统一入口可保留或删除 tools/cron-list-effective.py；但恢复旧调用会失去静默窗保护。
- 关闸门：恢复 tools/backup-run.sh.bak-20261230-1420、tools/backup-with-quiet.sh.bak-20261230-1420、tools/backup-quiet.py.bak-20261230-1430；rules.json 恢复 rules.json.bak-20261230-1440。
