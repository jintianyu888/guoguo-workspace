# 反复故障清单 · 2026-12-18 · 网关 OOM 崩溃循环（119 次 boot）

- **签名**：openclaw-gateway 进程无 SIGTERM 消失 → systemd Restart=always 5s 后拉起 → 运行 2–3 分钟再死，循环；每次启动 cron 把 running job 标 `interrupted by gateway restart`
- **出现次数/范围**：2026-12-18 03:05:55–08:01 共 119 次 boot（03:08:34 起约每 2.5 分钟一次，08:13:10 再一次）；03:09:25 起 9 条 job 被标 interrupted（含 01:00「每日全量备份归档」9d5f221d）
- **现象与证据**：
  - 网关日志 /home/j/.openclaw/logs/openclaw-2026-12-18.log：03:05:55 后断档，全天 0 条 SIGTERM（非优雅重启）；`startup phase: state.schema-preflight` 出现 119 次（03:08:34→08:01:09）
  - job 9d5f221d：lastRunAtMs=1797526800017（01:00:00），lastDurationMs=7,765,549（→03:09:25），lastError=`cron: job interrupted by gateway restart`
  - bk-run.log：02:34:32 已跑完 archive-write（bytes=114,290,969,053 / outputBytes=51,860,627,914），进入 verify-archive-read totalBytes=227,748,925,883 + verify-spool phase=start 后被截断
  - 产物：/mnt/e/openclaw-backups 无 12-18 归档（最新 12-17 01:02 204G）→ R04 红、RPO 缺 1 天
  - 内存：WSL 总内存 24G（free 24030M）；旧网关 MemoryHigh/Max=28G/36G 超过整机内存，限不住；drop-in 注释「2026-12-18 OOM 修复：原 28G/36G 超过 WSL 24G，限不住导致整机 OOM」
- **根因**：整机 OOM。01:00 全量读 114GB、页缓存上涨 → WSL 24G 下旧 limit（28G/36G）起不到限流作用 → 内核杀 gateway → systemd 5s 重启 → 新进程启动即查 cron 把原 job 判失败 → 2–3 分钟内再被 OOM 杀 → 崩溃循环；直到 07:59 整机重启内存复位才停
- **止血（已做，2026-12-18 08:12）**：
  1) drop-in /home/j/.config/systemd/user/openclaw-gateway.service.d/70-memory.conf：MemoryHigh=17179869184（16G）/ MemoryMax=21474836480（20G）
  2) 10-tmpdir.conf：TMPDIR=/home/j/.openclaw/tmp
  3) 08:14 验证 state/work/oom-fix-verify-20261218.txt：gateway=active health=200 pid=22684、limits=17179869184/21474836480 生效、oom_lines_this_boot=0
- **根治是否成立（待观察）**：新限流 08:13 起生效、至今无重启；需经 1 个夜间 + 1 次完整全量（今晚 22:30 补跑 / 12-19 01:00 周末全量）验证：全量跑完不被杀、日志无新 boot 串、oom_lines_this_boot=0。若再复现→ 降 MemoryMax 到 14G、给备份进程单独 cgroup/限内存、把页缓存释放前置（0040 drop-caches 已有 00:55）。
- **危险度**：P0（网关中断 ~3.5h；12-18 全量缺档 RPO 1 天；无数据损坏证据）
- **状态（2026-12-18 09:12）**：止血已上，观察中。观察点：今 22:30 补跑、明 01:00 周末全量、明日 08:00 前复核 oom_lines_this_boot。
