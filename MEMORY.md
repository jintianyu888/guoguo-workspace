# MEMORY.md — 长期记忆索引（2026-11-02 指针化版）

> 全文旧版：docs/memory-archive/MEMORY-full-20261102.md
> 规则：本文件只留「每轮都可能用到」的铁律与指针；细节进 docs，需要时再读。目标 ~8KB 且**不被截断**。

## 0. 一句话现状
A 机（Windows+WSL2，7900X / 64G（WSL 分 48G）/ RTX 3070 8G）跑网关与 37 个 agent；B 机（9950X / RX 9070XT 16G，192.168.1.107）跑本地 ollama；云端 DeepSeek 为主力执行模型。7900X/9950X 均无核显。

## 0.01 升级窗口（2026-11-17 定）
升级走「07:30 判定挂载 + 08:00 窗口执行」：`oc-upgrade-auto.timer`→`tools/upgrade-auto.sh`（判定，写 state/work/.upgrade-armed）→`restart-window.sh` 升级分支→`upgrade-openclaw.sh --version=X`（内置成熟度闸门：目标 <7 天直接拒绝）。计划与时间线：docs/升级执行-20261124.md；策略：docs/OpenClaw升级节奏与策略-20261115.md。

## 0.02 整机重启节奏（2026-11-17 主公定 B）
每天 08:00 只重启网关；每周日 04:00 整机重启（`OpenClaw-Weekly-Reboot`→`openclaw-weekly-reboot.ps1`，先查备份锁，忙则等 40 分钟或跳过）；登录触发 `OpenClaw-Boot-Heal`→按新 IP 重写 5 条 portproxy→跑 `tools/boot-recover.sh`（含漏档补跑 `tools/cron-catchup.py`：白名单轻活、最多 6 个、12 分钟宽限、6 小时去重）→飞书报备。自动登录已开（2026-11-17 22:23 实跑验证）：账户 GY\J 密码存 Winlogon/DefaultPassword（仅管理员可读），关键是 DevicePasswordLessBuildVersion 必须=0（=2 时系统只认 Hello/PIN，自动登录被忽略）；登录后 60 秒由 OpenClaw-Lock-After-Logon 自动锁屏。校验密码用 LogonUser，别用 PrincipalContext.ValidateCredentials（本机抛 extended error）。安装器 oc-autologon-v14.ps1，回滚走桌面 OpenClaw-关闭自动登录.bat。细则 docs/每周重启与开机自愈-20261117.md。

## 0.1 频道职责边界（2026-10-31 12:52 主公令）
- feishu[backup] 账号只负责：①备份 ②磁盘空间规划。其它事务转交对应管家。
- 本账号（main/果果）按 AGENTS.md 全职责执行；备份盘位（D/X/E/H/群晖）归备份管家规划，D 盘另有他人文件慎占、只留 1 份。
- 一切操作默认选「最稳」方案：可回退 > 省事。

## 1. 铁律速查（细则见 USER.md）
- 凭据：masked secrets，绝不聊天明文、不回显。
- 页脚：**只有 maint 附页脚**；果果与其余管家不附、不贴数字。
- 删除：名+大小+SHA256 三重校验，走回收站/备份站留台账；<24h 文件跳过。
- 备份：重大变更前 tools/pre-upgrade-backup.sh，失败禁止继续。
- 重启：只走 bash tools/restart-gateway.sh --reason "..."，禁 gateway.restart 与裸 systemctl。
- 峰谷：**工作日** 09-12/14-18 非紧急只入 state/work/peak-queue.md；**周末与法定假日全天半价**；判据 sh tools/peak-status.sh。
- 硬盘边界：只动果果/OpenClaw 自建物；拿不准＝不动。
- 授权：双审自决（高危三审）→ 落地 → 报备；P0 仍归主公：重启/关机、资源上限、权限扩容、密钥、防火墙、systemd、账号白名单、**生物特征、BIOS/物理设置、采购**、批量删除、版本升级。
- 每天给主公 **≤1 个决定**，不连番追问。
- 沟通铁律（2026-12-27）：不奉承、不绕弯、不先说好听的；实事求是，直接指出问题并给下一步，只做有效沟通（全管家共用，见 docs/管家通用守则.md 一·七）。
- 子任务结果只报一次；收讫用 agents_wait，不因重投递重发。
- 开新会话：14k 事件/14MB 告警、20k/20MB 冻结；提醒前先落盘。

## 2. 模型与排工
- 别名：DeepSeek=v4-pro；fast=deepseek-flash；local=qwen3.5:9b；local-14b=qwen3.5:9b-fast；kimi=kimi-for-coding；kimi-review=k3-256k（2026-11-02 已修失效别名）。
- 默认链（2026-11-18 改）：flash → glm-5.3-flash → glm-5.3 → minimax/MiniMax-M3.1-Flash-Preview → ollama/gpt-oss:20b；kimi 额度耗尽期间不入任何链。
- 集中度口径：按近 7 天**调用量**占比判 45%（按管家个数算会假绿：个数 39% 对应真实调用 86%）。工具 `python3 tools/model-pool-model.py`（越线 rc=2），每日 09:10 `oc-model-pool.timer` 越线才推。研究详见 docs/模型机制研究-20261118.md，治理流程见共享技能 model-pool-governance。
- 分工：日常 flash；重活 v4-pro；零成本巡检本地 9b；14b 只兜底。
- 评审池唯一真源：workspace-model/state/model-warden/dispatch-rules.json；只取旗舰、随机两家不同厂商、禁同配对连用；真跑完判据 rc=0 且输出 >80B 且非报错文本。
- 接替表 docs/备用模型接替表.md；新模型准入 python3 tools/model-eval.py <model> quick。
- 高峰：DeepSeek 工作日北京 09-12、14-18；智谱 coding 工作日 14-18。

## 3. 环境与关键路径
- 工作区 /home/j/.openclaw/workspace；管家工作区 /home/j/openclaw-workspaces/<agent> 及 ~/.openclaw/workspace-{model,backup}。
- 网关：user 单元 openclaw-gateway，18789，token 鉴权，0.0.0.0；LAN 192.168.1.108 / WSL 172.18.242.44。
- WSL：vhdx X:\WSL\Ubuntu，上限 20G 内存/14 线程/12G swap；改配置需 wsl --shutdown（走重启流程+备份）。
- GPU：**/usr/lib/wsl/lib/nvidia-smi（不在 PATH，脚本一律用绝对路径）**；venv：tts312（musicgen）、face（insightface+onnxruntime-gpu）、demucs（分轨，半装）。
- HF 下载必须：HF_ENDPOINT=https://hf-mirror.com HF_HUB_DISABLE_XET=1
- 9p(/mnt/e)：慢、吞输出、chmod 无效；大文件禁 cp，用 rsync --append-verify --inplace。
- vhdx 膨胀根因（2026-11-10 查实并已处置）：OpenClaw 每次「只读打开状态库」（agent 回合、`openclaw status/cron list/sessions` 等 CLI）都会把 ~145MB 的 session 库整份复制到缓存目录且不自动删；面板每 15s 三连 CLI 只是其中一部分（A/B：停面板 3 分钟 +5 份，开面板 +10 份）。处置：`~/.cache/openclaw` 已软链到 `/dev/shm/oc-cache`（tmpfs，纯内存），`tools/oc-cache-janitor.sh` + `oc-cache-janitor.timer`（每 10 分钟，上限 4G，开机 30s 后跑一次）保证用完即销毁 → 不再写盘、vhdx 不再涨。剩余：vhdx 已涨到 967G 需一次性 `sudo fstrim -av` + Windows `wsl --shutdown` 后 `diskpart compact vdisk`；fstrim.timer 此前从未真跑过。
- 长任务：systemd-run --user --unit=X --collect（网关 cron 有 600s 硬墙）。
- 搜索/抓取：tools/ds-tools.sh search|fetch。
- 看板：tools/dashboard-gen.py → 静态 HTML；dashboard-serve.py 127.0.0.1:18810（每次请求重生成）。
- SQLite 卫生：tools/sqlite-hygiene.sh + sqlite-hygiene.timer（每小时 checkpoint，WAL>256MB 告警，周日 vacuum）。

## 4. 备份与清理（真源 tools/retention.env）
- 保留：D=1、X=2、E/H=7+最多 4 个周一、NAS=7+4；/home/j/Backups 本地层已废止（同盘不算备份）。
- 节奏：每日 01:00 全量；周一三五 13:00 全量 + 14:10 校验 + 14:45 推送 + 16:00 演练。
- 校验：backup-drill v3 全量 grep + gzip + 关键文件抽取（抽样会假阴性）。
- 清理唯一入口：tools/disk-cleanup-all.sh（三重校验+白名单+flock，账本 state/trash-ledger.jsonl）。
- 静默窗：backup-quiet v2（暂停 ~41 任务、180 分钟自恢复、PROTECT 关键词）。
- 加密云备份：tools/secure-cloud-backup.sh，**-pass file:~/.cloud-escrow，禁字面口令**；产物 3 片 + manifest。

## 5. 告警与监控
- 独立 webhook：/home/j/.config/feishu-alert-webhook（消息须含「告警」）；tools/notify.sh --alert 先 webhook 后网关；notify.sh 无超时，外层包 timeout。
- 体检 tools/stability-check.sh（三环 17 项，恒 exit 0，判定进 JSON，6h 去重）；07:00 日常、周日 07:30 深检。
- 看门狗 gateway-watchdog.sh（2 分钟；**2026-11-02 起含真写探测**，/health 200 不再算活；维护期 touch state/work/.watchdog-pause）。
- 会话哨兵 tools/session-guard.sh（7,22,37,52 每 15 分钟）。
- 告警摘要 tools/alert-digest.sh（--hours N；含 SQLITE_FULL/SqliteWorkerError 关键词）。
- 已知盲区：网关全死时 webhook 与 CLI 两条告警路径都可能失效。

## 6. 网络
- 路由器每晚 **04:45 断网**（约 20 分钟恢复）：重 IO/依赖网络任务避开 04:00–06:05。
- 固定 IP（2026-11-02 路由器已绑定）：路由器 .1｜A 机 .108｜B 机 .107｜新群晖 GuoGuoNAS(6TB,/mnt/nas) .109+.110｜老群晖(13T) .5+.101｜打印机 .80。**.104 已不是 NAS；.106 只是 Windows 端口映射别名。**
- 群晖双网口各拿一个 DHCP 是「两台同指纹」误判的根因。
- ollama：A 127.0.0.1:11434 → tools/ollama-proxy.py → B .107；B 掉线时报明确错误不静默。

## 7. 最常踩的坑（全表见 docs/教训台账-20261101.md）
1. 自检复用错误输入 → 永远通过。
2. 只看退出码/静默告警 → 假绿；成功要有下限（rc=0 且输出 ≥200B 且不命中错误文本）。
3. pkill -f 会杀自己；pgrep -f 匹配自身 → 判活用 systemctl --user is-active。
4. setsid/nohup 会被掐 → 用 systemd-run。
5. ���样查备份清单 → 假阴性，必须全量 grep。
6. 判断 cron 用 openclaw cron list --json（automations 是另一套）。
7. 账本按 id 改，禁模糊标题 regex。
8. 写配置 tmp+fsync+os.replace；读空绝不回写，写完 wc -c 校验。
9. 跨 9p 搬大文件禁 cp（20G 必报 Cannot allocate memory）。
10. 声明的授权机制必须实测（UAC 不弹窗却报「你点了」＝谎报）。
11. **/health 200 ≠ 活**：11-02 出现 2h41m 假活（41 万次 SQLITE_FULL），判活必须真写库。
12. **WAL 不 checkpoint 会撑爆整个 SQLite worker 池**：lcm.db WAL 曾达 762MB。
13. **一次性 poke 不算保活**，且探活脚本会成为「最后会话」触发 logind 关机；探活前先 `pgrep -fx` 确认保活进程在，不在先拉起。
14. **关键计划任务只有 logon 触发器＝被杀后永不复活**：必须 boot trigger + RestartCount/RestartInterval + IgnoreNew，改完 `Get-ScheduledTask` 回读。
15. **~\.cache/openclaw-<uid> 临时目录绝不能软链**（2026-11-10 实测）：fs-safe 报 `Unsafe fallback OpenClaw temp dir ... is a symbolic link`，整个 openclaw CLI 静默全挂（status/cron/memory 全废，cron「模型时段」连带失败）。只有 `~/.cache/openclaw`（快照缓存）可以软链到 tmpfs。详见 state/work/vhdx-膨胀修复-20261110.md v3。

## 8. 常用文件
- 任务账本 state/tasks/tasks.json（唯一真源；kind=decision 即待拍板）。
- 页脚 tools/footer-all.sh + tasks-footer.py + footer-row.py（maint 专用）。
- 台账：docs/交叉验证台账.md、state/trash-ledger.jsonl、state/work/alert-fix-ledger.jsonl。
- 桌面：果果助手.bat v2.1.0（唯一入口）+ tools/desktop-rescue.sh（网关外自救）。

## 9. 账号与真源指针
- 模型事务全归模型管家：真源 /home/j/.openclaw/workspace-model/{state/model-warden,docs}；主区同名文件是软链。
- 时间表唯一真源：docs/时间表与窗口规则-20261031.md；核验 python3 tools/schedule-audit.py。
- 会话卫生：主会话不跑重活（>60s 或 IO 密集 → 子代理）；单会话 20k 事件/20MB 冻结；评审并发 ≤2。
- 飞书 open_id：主 app ou_74fec7bc81cc6ec6d2b4de1c0967923b；备份 app ou_19e43ddd…96b；维护 app ou_008693…7b3。
- **语义记忆检索已启用（2026-11-07）**：memory.search=ollama/nomic-embed-text（768 维）。注意 127.0.0.1:11434 是 ollama-proxy 转发到 **B 机 192.168.1.107**，向量实际在 B 机算（面板显示 B 机是对的）；A 机 11435 另装了同名模型作冷备，但索引是用 B 的权重建的，切 A 必须整库重嵌（需离线窗口）。索引 docs/ + state/tasks/ + 记忆文件；用法 `openclaw memory search "按意思描述" --agent main`。向量索引是派生物，丢了重建即可，不是备份。

<!-- BUTLER-DIGEST:BEGIN -->
### 跨管家周摘要 2026-W51（自动生成，只读指针）
- :00–08:20（20 分钟）：查「cron 错误任务采集失败」根因，附原始报错发果果（tools/agent-msg.sh send main），不自行改采集脚本。（state/self-review-2026-12-17.md:55）
- :00 起，20 分钟：写 state/work/failures/cron-collect-20261215.md（现象／连续 4 天／根因未知／止血＝自审该段固定标「不可信」／根治＝修采集脚本／危险度 P1），全文报（state/self-review-2026-12-15.md:60）
- ✅ R34 失败必复盘：近 48h 定时任务失败必须有根因/修法/状态记录，不接受偶发说法（state/audit-inputs.md:93）
- R28 技能闸门：回执目录 state/skills/lookups/ 在我工作区缺失，我一次都没跑过 skill-gate.sh 并落回执。果果稽核连着几天判 R28 红，根因大概率就在这个目录上，而我今天才第一次核实（state/self-review-2026-12-14.md:52）
- :35 起，25 分钟：写 state/work/failures/cron-collect-20261217.md（现象／连续 6 天／根因未知／止血＝自审该段标采集不可用／根治＝修采集脚本／危险度 P1），并用 ag（state/self-review-2026-12-17.md:57）
- :35 起，25 分钟：写 state/work/failures/cron-collect-20261218.md（现象／连续 7 天／根因未知／止血＝事实包该段标注「采集失败·不可用」／根治＝修采集脚本／危险度 P1（state/self-review-2026-12-18.md:57）
- :00 起，20 分钟：写 state/work/failures/cron-collect-20261216.md（现象／连续 5 天／根因未知／止血＝自审该段标采集不可用／根治＝修采集脚本／危险度 P1），全文 ag（state/self-review-2026-12-16.md:58）
- ) 互审意见由昨日 5 条换成今日 4 条，均落在 state/butler/review/2026-12-19/backup.md（口径/遗漏、P0 反复故障、明日可执行性、数字来源与截断）。（state/self-review-2026-12-19.md:88）
- :50–09:20（30 分钟）：不出 shell 也能做的两件先落盘：①面板外网验证口径（401/200 双验步骤+对照表）②果核 3.3.1 四项复核清单（每条给出 read 可查路径），等 shell 到即执行。（state/self-review-2026-12-16.md:53）
- 盘位：/dev/sdd 1007G，用 825G，剩 132G，87%；同日维护事实包口径 / 87%、D 59%（368G/632G）、E 53%、H 65%；WSL 盘位体检：通过 33、警告 9、失败 0、提示 8（state/self-review-2026-12-20.md:22）
全文：state/briefs/butler-weekly-2026-W51.md
<!-- BUTLER-DIGEST:END -->
- 主公手册（2026-11-10 立）：docs/主公手册-20261110.md，调用 `bash tools/manual.sh [list|节号|关键词]`；工作模式=完成即顺延（plan-reflow 1 分钟间隔）
- 体积体检（2026-11-10 立，主公令）：每次体检必带体积/文件扫描。tools/space-audit.py（零 token/只读/1.5s，落 state/disk/latest.json + history.jsonl），已挂 20:30 简报「▍体积」与每日 03:47 四盘清理尾部；判定线 P0 盘≥90%、P1 盘≥85%/回收站≥100G/残包≥10G/膨胀≥125%。规则 docs/体积体检与空间清理-20261110.md
- 保留回收站清理（2026-11-10 主公批准 #972）：tools/archive-trash-purge.py 只删 openclaw-backups/_trash 内满 7 天、且有 ≥2 份同尺寸副本的归档，默认空跑、--apply 才删；主公 2026-11-10 18:20 令：超过 7 天的存档一律无用，可删最后一份（--allow-last-copy），每日任务已带该开关，台账 state/backup/archive-purge-ledger.jsonl；已挂每日 03:47，当日两次共实删 20 份，释放 1306G
- 自有队列上限（2026-11-10 主公问询后立硬性）：我的未结任务 ≤6 条，新增必先减；等主公/周期性/未来架构债/已降级四类不进账本（用 paused 或 docs 备查）；3 天内不会动手的不许留在 pending。当天从 17 条收到 3 条活跃（其余 11 冻结、2 合并撤销）
- GitHub 私有仓（2026-11-10 通）：jintianyu888/guoguo-workspace，本地仓 /home/j/openclaw-git/guoguo，鉴权用专用部署密钥 ~/.ssh/id_ed25519_github（git@ 远端走 SSH，只有 https 才用 GH_TOKEN）；同步脚本 tools/github-sync.sh --push，每日 23:20 定时器 oc-github-sync.timer 自动跑；只含 tools/docs/panel/根配置，不含 state/数据库/密钥
- 统一账本（2026-11-10 主公令）：每件事都入账。四层=任务账本 state/tasks/tasks.db｜工作日志 state/log/worklog.jsonl（tools/worklog.py add 类别 对象 结果 evidence= rollback= task=，带哈希链）｜领域账本｜说明文档 docs/。日报 docs/工作日志-YYYY-MM.md 由账本重渲染禁手改，每日 23:20 随 git 进仓。细则 docs/统一账本与记录规则-20261110.md
- 技能沉淀（2026-11-10 主公令）：每做成功一件事就沉淀成技能；tools/skill-new.sh 生成→--publish 发布到 /home/j/.openclaw/shared-skills（配置 skills.load.extraDirs 让 33 个管家共享，软链会被安全边界跳过）。先 bash tools/skills-sync.sh 查重。细则 docs/技能共享机制-20261110.md

## 2026-11-24 机制指针（新增，防止"记得做过但找不到"）
- 模型池：state/model/policy.json 单源 → tools/model-apply.py 对齐 → tools/model-audit.py 零残留 → tools/model-probe.py 真实探活；规则 R36。
- 验收：tools/third-eye.py 三视角（machine 复跑 / model 异厂商审 / human ack）；收口 gate rc=8；规则 R37、R38。
- 互审交换：tools/review-exchange.sh submit|get|status；文件落 state/butler/review/<date>/<target>.md；规则 R35，禁止"顺延"。
- 页脚：bash tools/footer.sh <管家id>（读配置真实模型，禁止自报）。
- 记忆：tools/memory-health.py（lcm 新鲜度/索引/金标检索/去重）；记忆提炼每日 03:20 写 state/memory/facts-YYYY-MM.md。
- 本日教训：删旧密钥会打断依赖它的配置（advisors.json 曾硬写 ZHIPU_API_KEY）；任何删除后必须跑一遍依赖方自检。
- 2026-12-17 主公令（低风险权限直接批）：只读/固定范围/不改数据与服务安全的权限、白名单、技能放行请求，我分析利弊后可直接批并留回执；高风险（删数据/密钥/花钱/重启/系统级扩权）仍先请示主公。同类问题要全管家一起扫，能放的一并放，并补齐管家需要的技能权限。
