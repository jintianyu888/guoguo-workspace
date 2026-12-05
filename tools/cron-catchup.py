#!/usr/bin/env python3
# cron-catchup.py v1.2 (2026-12-05 重建) —— 开机漏档补跑（零 token 判定，串行执行）
# 背景：v1.1 (2026-11-17) 于 2026-12-05 10:38 被误覆盖丢失；全量/tier2 归档均不含 workspace/tools，
#       无法从备份恢复，故按 11-29 会话留存的前 2.5KB 原文（ALLOW/DENY 正则、参数、日志格式）+ 运行日志行为重建。
#       原文片段与备份证据见 state/work/cron-catchup-rebuild-20261205.md。
# 判定以任务自身的 lastRunAtMs 为准（cron-miss.py 的判据有假阳性，不再采信它的 last）。
# 安全边界：只补简报/报告/体检/自审/汇总类；备份、镜像、推送、压缩、升级、重启、删除、外发一律不补。
# 用法：python3 tools/cron-catchup.py [--since-minutes 240] [--max 6] [--dry-run] [--force]
# SKIP-DANGER: 作者已审查排除名单 —— 不补备份/镜像/推送/压缩/升级/重启/删除/外发（boot-recover 开机闸门据此放行）
import argparse, datetime as dt, importlib.util, json, os, re, subprocess, sys

W = "/home/j/.openclaw/workspace"
LOG = os.path.join(W, "state/work/cron-catchup.log")
SEEN = os.path.join(W, "state/work/cron-catchup-seen.json")
ALLOW = re.compile(r"简报|briefing|日报|report|体检|自审|汇总|审计|audit|扫描|summary|提醒|计划|盘点|巡检|维护|提炼|双审|自查|检查")
# 第二道防线：名字关键词硬排除（英文小写匹配，中文原样匹配）
BLOCK = ("backup", "bak", "mirror", "push", "upgrade", "pkg-", "pkg_", "restart", "reboot",
         "delete", "purge", "notify", "announce", "trash", "gc", "prune", "rotate",
         "备份", "镜像", "推送", "升级", "重启", "删除", "清理", "归档", "网盘", "外发", "通知")

def blocked(name):
    n = (name or "").lower()
    return any(k in n for k in BLOCK)
DENY = re.compile(r"备份|backup|镜像|mirror|推送|push|清理|clean|压缩|compact|升级|upgrade|重启|restart|删除|delete|演练|drill|归档|archive|下单|付款|发送|发布")

def say(m):
    line = "%s %s" % (dt.datetime.now().strftime("%F %T"), m)
    print(line)
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")

def sh(args, timeout=180):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout
    except Exception as e:
        return 255, str(e)

def load_matcher():
    try:
        spec = importlib.util.spec_from_file_location("cron_miss", os.path.join(W, "tools/cron-miss.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for fn in ("last_fire", "matches"):
            if not hasattr(mod, fn):
                raise AttributeError("缺少 %s" % fn)
        return mod
    except Exception as e:
        say("✗ cron-miss 加载失败（%s），跳过补跑" % e)
        return None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since-minutes", type=int, default=240)
    ap.add_argument("--max", type=int, default=6)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--grace-minutes", type=int, default=12, help="应跑时刻距今不足这么多分钟就不补（防正在跑）")
    ap.add_argument("--boot-window-minutes", type=int, default=5, help="仅开机后 N 分钟内允许补跑（0=不限）")
    ap.add_argument("--version", action="store_true", help="打印版本与安全标记后退出")
    a = ap.parse_args()
    if a.version:
        print("cron-catchup 1.2  SKIP-DANGER  BLOCK=%d  since-minutes/max/boot-window 均支持" % len(BLOCK))
        return 0
    now = dt.datetime.now()
    since = now - dt.timedelta(minutes=a.since_minutes)
    say("=== catchup start since=%s max=%d dry=%s ===" % (since.strftime("%F %H:%M"), a.max, a.dry_run))

    if a.boot_window_minutes and not a.force:
        try:
            up = float(open("/proc/uptime").read().split()[0])
        except Exception:
            up = 0.0
        if up > a.boot_window_minutes * 60:
            say("非开机窗口（uptime %.0f 分钟 > %d），不补跑" % (up / 60.0, a.boot_window_minutes))
            return 0

    if not a.force and now.weekday() < 5 and (9 <= now.hour < 12 or 14 <= now.hour < 18):
        say("工作日高峰时段，不补跑（避免烧 token）")
        return 0

    cm = load_matcher()
    if cm is None:
        return 0

    rc, jout = sh(["openclaw", "cron", "list", "--json"], 60)
    try:
        jobs = json.loads(jout).get("jobs", [])
    except Exception:
        say("✗ 取不到任务清单 rc=%s" % rc)
        return 0

    try:
        seen = json.load(open(SEEN, encoding="utf-8"))
    except Exception:
        seen = {}

    picked, skipped = [], 0
    for j in jobs:
        name = j.get("name") or ""
        if not j.get("enabled"):
            skipped += 1
            continue
        if DENY.search(name) or blocked(name):
            say("[SKIP-DANGER] %s (%s)" % (name, (j.get("schedule") or {}).get("expr") or ""))
            skipped += 1
            continue
        if not ALLOW.search(name):
            skipped += 1
            continue
        expr = (j.get("schedule") or {}).get("expr") or ""
        if len(expr.split()) != 5:
            skipped += 1
            continue
        slot = cm.last_fire(expr, now, a.since_minutes / 60.0)
        if not slot or slot < since:
            skipped += 1
            continue
        if (now - slot).total_seconds() < a.grace_minutes * 60:
            skipped += 1
            continue
        last_run = j.get("lastRunAtMs") or 0
        if last_run and dt.datetime.fromtimestamp(last_run / 1000) >= slot:
            skipped += 1
            continue
        newer = max(j.get("createdAtMs") or 0, j.get("updatedAtMs") or 0)
        if newer and newer > slot.timestamp() * 1000:
            say("  - 跳过 %s：任务在应跑时刻后才创建/修改（%s > %s），非漏跑" % (
                name,
                dt.datetime.fromtimestamp(newer / 1000).strftime("%m-%d %H:%M"),
                slot.strftime("%m-%d %H:%M")))
            skipped += 1
            continue
        jid = j.get("id")
        if jid in seen and float(seen[jid]) >= slot.timestamp():
            skipped += 1
            continue
        nxt = j.get("nextRunAtMs") or 0
        if nxt and nxt < int(now.timestamp() * 1000):
            skipped += 1
            continue
        picked.append((jid, name, slot))
        if len(picked) >= a.max:
            break

    say("候选 %d 个，跳过 %d 个" % (len(picked), skipped))
    if not picked:
        say("=== catchup end (no run) ===")
        return 0

    ran, failed = [], []
    for jid, name, slot in picked:
        say("  → 补跑 %s（应跑 %s）" % (name, slot.strftime("%m-%d %H:%M")))
        if a.dry_run:
            continue
        say("run %s (%s)" % (name, jid))
        rc, _ = sh(["openclaw", "cron", "run", jid], 300)  # v1.1 口径：重活（自审/汇总）需 300s
        say("  rc=%d" % rc)
        if rc == 0:
            seen[jid] = now.timestamp()
            ran.append(name)
        else:
            failed.append(name)

    if not a.dry_run:
        try:
            json.dump(seen, open(SEEN, "w", encoding="utf-8"), ensure_ascii=False)
        except Exception as e:
            say("⚠️ seen 写入失败：%s" % e)
        msg = "【漏档补跑】补跑 %d 个%s；跳过 %d 个" % (
            len(ran), ("：" + "、".join(ran)) if ran else "", skipped)
        if failed:
            msg += "；失败：" + "、".join(failed)
        say(msg)
        try:  # v1.1 行为：结果推飞书，缺了等于补跑无人知
            sh(["bash", os.path.join(W, "tools/notify.sh"), msg], 60)
        except Exception as e:
            say("⚠️ 通知失败：%s" % e)
    say("=== catchup end ===")
    return 0

if __name__ == "__main__":
    sys.exit(main())
