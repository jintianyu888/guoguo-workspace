# MEMORY.md — 长期记忆索引（2026-12-30 精简版）

> 完整旧版：docs/rules-archive/20261230/MEMORY.md；更早全文 docs/memory-archive/MEMORY-full-20261102.md。只留常用铁律与指针。

## 现状与节奏
- A 机（WSL2，7900X/64G，WSL 现 39G/16G swap，RTX 3070 8G）跑网关与 37 个 agent；B 机（9950X/RX 9070XT 16G，192.168.1.107）跑 ollama；主力云端 DeepSeek。
- 每日 08:00 只重启网关；每周日 04:00 整机重启（备份锁忙则等 40 分钟/跳过）；登录触发 boot-heal 重写 portproxy、跑 boot-recover/cron-catchup、飞书报备。细则 docs/每周重启与开机自愈-20261117.md。
- 升级：07:30 判定挂载、08:00 窗口执行；每日自动、周末也升级；门槛＝备份完整+13 项体检 FAIL 0+正式版+四库快照+失败回滚；窗口外只提案。细则 docs/升级执行-20261124.md。

## 边界与频道
- feishu[backup] 只负责备份与盘位规划；其它转对应管家。主账号（main/果果）按 AGENTS.md 全职责。备份盘位 D/X/E/H/群晖归备份管家；D 盘只留 1 份。
- 默认选最稳：可回退 > 省事。只动果果/OpenClaw 自建物，拿不准＝不动。

## 铁律速查（细则见 USER/AGENTS）
- 凭据 masked secrets，不回显/不明文；删除=名+大小+SHA256 三重校验+回收站+台账，<24h 跳过。
- 页脚按 2026-11-18 令用 tools/model-footer.py；订阅制只报百分比；maint 另附耗时/主机指标。
- 备份重大改前 tools/pre-upgrade-backup.sh；失败停；重启只 tools/restart-gateway.sh；峰谷判 sh tools/peak-status.sh。
- 授权：双审自决（高危三审）→落地→报备；P0 归主公（重启、资源、权限、密钥、防火墙、systemd、白名单、生物特征、BIOS/采购、批量删、升级）；每日决定 ≤1。
- 沟通：不奉承不绕弯，先结论风险再依据下一步；只做有效沟通。
- 上下文：14k 事件/14MB 告警，20k/20MB 冻结；主会话不跑 >60s/IO 密集重活。

## 模型与排工
- 别名：DeepSeek=v4-pro；fast=deepseek-flash；local-14b=ollama/ornith-1.5:9b。
- 默认链：flash → glm-5.3-flash → glm-5.3 → MiniMax-M3.1-Flash-Preview → ollama/gpt-oss:20b；kimi 额度耗尽不入链。
- 评审池真源 workspace-model/state/model-warden/dispatch-rules.json；只取旗舰、随机两家不同厂商、禁同配对连用；真跑完=rc=0+输出>80B+非报错。
- 集中度按近 7 天调用量占比判 45%（模型管家工具 tools/model-pool-model.py）；日常 flash、重活 v4-pro、零成本巡检本地 9b。
- 高峰：DeepSeek 工作日北京 09-12/14-18；智谱 coding 工作日 14-18；周末/节假日全天半价。模型事务找模型管家；新模型 tools/model-eval.py quick。

## 环境与关键路径
- 主区 /home/j/.openclaw/workspace；管家 /home/j/openclaw-workspaces/<agent> 与 ~/.openclaw/workspace-{model,backup}。
- 网关 openclaw-gateway（user 单元 18789 token，0.0.0.0）；LAN 192.168.1.108 / WSL 172.18.242.44。
- WSL vhdx X:\WSL\Ubuntu；改配置需 wsl --shutdown（走重启流程+备份）。GPU 用 /usr/lib/wsl/lib/nvidia-smi（不在 PATH）。
- venv：tts312（musicgen）、face（insightface+onnxruntime-gpu）、demucs（半装）。HF 下载带 HF_ENDPOINT=https://hf-mirror.com HF_HUB_DISABLE_XET=1。
- 9p(/mnt/e) 慢、吞输出、chmod 无效；大文件禁 cp，用 rsync --append-verify --inplace。
- vhdx 曾因缓存快照膨胀；~/.cache/openclaw 已软链 /dev/shm/oc-cache + oc-cache-janitor；~/.cache/openclaw-<uid> 绝不能软链（会静默挂 CLI）。详见 state/work/vhdx-膨胀修复-20261110.md。
- 长任务 systemd-run --user --unit=X --collect；搜索 tools/ds-tools.sh search|fetch；看板 tools/dashboard-gen.py；SQLite 卫生 tools/sqlite-hygiene.sh（每小时 checkpoint，WAL>256MB 告警）。
- 模型日检 oc-model-sweep.timer 04:30 → state/work/model-bench-b.md；调度总表 docs/调度总表-真源.md；核验 tools/schedule-audit.py。

## 备份与清理
- 保留：D=1、X=2、E/H=7+最多 4 个周一、NAS=7+4；同盘本地备份层已废止。
- 节奏：每日 01:00 全量；周一三五 13:00 全量+14:10 校验+14:45 推送+16:00 演练；backup-drill v3 全量 grep+gzip+关键抽取。
- 清理唯一入口 tools/disk-cleanup-all.sh（三重校验+白名单+flock，state/trash-ledger.jsonl）；_trash 自动清须 ≥2 份同尺寸同 SHA 副本，缺证据保留。
- 静默窗 backup-quiet v2（暂停 ~41 任务、180 分钟自恢复）；加密云备份 tools/secure-cloud-backup.sh，-pass file:~/.cloud-escrow，禁字面口令。

## 告警与网络
- 告警唯一口果果；独立 webhook /home/j/.config/feishu-alert-webhook（消息含「告警」）；tools/notify.sh --alert 先 webhook 后网关；一条一结。
- 体检 tools/stability-check.sh（三环 17 项，6h 去重，07:00 日常/周日 07:30 深检）；看门狗 gateway-watchdog.sh 2 分钟，/health 200 不算活，须真写库；维护期 touch state/work/.watchdog-pause。
- 会话哨兵 tools/session-guard.sh（7/22/37/52）；告警摘要 tools/alert-digest.sh；网关全死时 webhook 与 CLI 都可能失效（已知盲区）。
- 路由器每晚 04:45 断网约 20 分钟，重 IO/网络任务避开 04:00–06:05。固定 IP：路由 .1｜A .108｜B .107｜新群晖 .109+.110｜老群晖 .5+.101｜打印机 .80；.104 非 NAS，.106 仅映射别名。
- ollama：A 127.0.0.1:11434 → tools/ollama-proxy.py → B .107；B 掉线报明确错误。群晖双网口各拿 DHCP 会误判两台。

## 最常踩的坑
1. 自检复用错误输入永远通过；只看退出码/静默告警会假绿，成功需 rc=0+输出下限+不中错误文本。
2. 判活用 systemctl --user is-active（pkill -f/pgrep -f 会杀/匹配自己）；长任务用 systemd-run。
3. 查备份用全量 grep，抽样假阴性；cron 看 openclaw cron list --json；账本按 id 改。
4. 写配置 tmp+fsync+os.replace；读空不回写；写完 wc -c。跨 9p 大文件禁用 cp。
5. 授权机制必须实测；一次性 poke 不算保活且可能触发 logind 关机。
6. 关键计划任务必须 boot trigger+RestartCount/Interval+IgnoreNew，改完 Get-ScheduledTask 回读。
7. /health 200 ≠ 活；WAL 不 checkpoint 会撑爆 SQLite worker；~/.cache/openclaw-<uid> 不能软链。

## 指针
- 任务账本 state/tasks/tasks.db（视图 state/tasks/tasks.json）；工作日志 state/log/worklog.jsonl；执行账本 state/ledger/exec.db；定时任务 state/ledger/jobs.db。
- 页脚 tools/footer-all.sh + tasks-footer.py（maint 专用）；桌面入口「果盘」+ tools/desktop-rescue.sh（网关外自救）。
- 模型真源 /home/j/.openclaw/workspace-model/{state/model-warden,docs}；主区别名软链。
- 主公手册 docs/主公手册-20261110.md（bash tools/manual.sh）；规则真源 tools/rules.json（python3 tools/rules-check.py）；调度真源 docs/调度总表-真源.md。
- 飞书 open_id：主 app ou_74fec7bc81cc6ec6d2b4de1c0967923b；备份 app ou_19e43ddd…96b；维护 app ou_008693…7b3。
- 语义记忆：memory.search=ollama/nomic-embed-text（768 维），实际在 B 机算（A 11434 是代理）；A 11435 冷备但换 A 需重嵌；索引为派生物。
- 果果邮箱：guoguo@agentmail.to（AgentMail 2027-01-02 开通；登录邮箱 jintianyu777@163.com；API key 在 secret store AGENTMAIL_API_KEY；收发 `python3 tools/agentmail.py`）；每日学新随机定时见 docs/每日学新-20261225.md（oc-daily-learn.timer）。

<!-- BUTLER-DIGEST:BEGIN -->
### 跨管家周摘要 2026-W53（自动生成，只读指针）
- 本周 12 条，全文：state/briefs/butler-weekly-2026-W53.md
<!-- BUTLER-DIGEST:END -->
