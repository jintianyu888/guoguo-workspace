#!/usr/bin/env python3
"""upgrade-changelog.py — 升级后自动产出「这版改了什么 / 对我们有什么影响」简报

用法:
  python3 tools/upgrade-changelog.py            # 读取已安装版本的 CHANGELOG 段
  python3 tools/upgrade-changelog.py --version 2026.12.2
  python3 tools/upgrade-changelog.py --print    # 只打印，不落报告

为什么: 主公 2026-12-04 13:31 令——每次升级完必须把「更新内容 + 对我们的影响」报给他。
机器化落点: upgrade-panel.sh 升级成功后自动调用本脚本，报告落 state/reports/upgrade-notes-<ver>.md，
并由 R46 每日闸门核对当天有新版本却没报告即报红。
"""
import json, os, re, subprocess, sys, datetime

PKG = "/home/j/.npm-global/lib/node_modules/openclaw"
CL = os.path.join(PKG, "CHANGELOG.md")
WS = "/home/j/.openclaw/workspace"
OUTDIR = os.path.join(WS, "state/reports")

# 版本 -> 对我们这套系统的关注点（关键词 -> 影响解读）
IMPACT_RULES = [
    (r"update|install|finaliz", "升级/安装链路：影响我们 npm 直装 + 快照 + 回滚这套流程"),
    (r"gateway|responsive|stall|hang|event loop", "网关稳定性：影响事件循环卡顿/新会话挂起"),
    (r"compaction|context window|overflow", "长会话/压缩：影响长时间任务与 /new 收口"),
    (r"sign-?in|auth|profile", "认证/登录态：影响推理账号与 fallback"),
    (r"database|sqlite|wal", "数据库：影响 state 库、损坏恢复与写探针"),
    (r"memory|retain|leak", "内存：影响网关 RSS 增长与重启频率"),
    (r"backup", "备份：影响归档链路（11.12 曾出现 backup create 挂死）"),
    (r"cron|schedule|timer", "调度：影响 103 个定时任务"),
    (r"plugin", "插件：影响 95 个已加载插件"),
    (r"windows|node|paired|tailscale", "节点/Windows：影响 B/C/D 机与配对"),
    (r"provider|z.ai|zai|deepseek|openai|anthropic|model", "模型供应商：影响主链与顾问位"),
    (r"sandbox|exec|tool", "工具执行：影响 exec 白名单与子代理"),
]

# 主公版重点（2026-12-19 重做）：只用本版 CHANGELOG 原文条目，标签只标关注面，不再输出固定句子
MAIN_RULES = [
    (r"fallback|rate limit|usage limit|retry|quota|throttl", "模型/限流"),
    (r"stop targets|queued message|pending message|interrupt(s|ed)? (a |the )?(turn|run)|stop button", "Stop/排队"),
    (r"compaction|context window|long-chat|session history|checkpoint", "会话/压缩"),
    (r"feishu|slack|discord|telegram|whatsapp|chat thread", "聊天通道"),
    (r"plugin (install|id|approval)|allowlist", "插件/权限"),
    (r"windows|reinstall|upgrade handoff", "Windows"),
    (r"database|sqlite|backup|rollback", "数据库/备份"),
    (r"automation|cron|scheduled", "定时任务"),
    (r"voice|talk|speech|transcri", "语音"),
]


def installed_version():
    try:
        out = subprocess.run(["openclaw", "--version"], capture_output=True, text=True, timeout=30).stdout
        m = re.search(r"(\d{4}\.\d+\.\d+)", out)
        return m.group(1) if m else ""
    except Exception:
        return ""


def extract(version):
    if not os.path.exists(CL):
        return "", []
    text = open(CL, encoding="utf-8", errors="replace").read()
    lines = text.splitlines()
    start = None
    for i, ln in enumerate(lines):
        if ln.strip().startswith("## ") and version in ln:
            start = i
            break
    if start is None:
        return "", []
    body = []
    for ln in lines[start + 1:]:
        if ln.strip().startswith("## "):
            break
        body.append(ln)
    # 只保留到 "Complete contribution record" 之前（PR 清单对主公没意义）
    cut = []
    for ln in body:
        if "Complete contribution record" in ln:
            break
        cut.append(ln)
    return "\n".join(cut).strip(), cut


def bullets(sec_lines):
    out = []
    for ln in sec_lines:
        s = ln.strip()
        if s.startswith("- "):
            out.append(re.sub(r"\s+", " ", s[2:]).strip())
    return out


def impacts(text):
    hits = []
    low = text.lower()
    for pat, desc in IMPACT_RULES:
        if re.search(pat, low):
            hits.append(desc)
    return hits


HIST = os.path.join(WS, "state/upgrade/main-points-history.json")


def _load_hist():
    try:
        return json.load(open(HIST, encoding="utf-8"))
    except Exception:
        return {}


def _save_hist(hist):
    try:
        os.makedirs(os.path.dirname(HIST), exist_ok=True)
        tmp = HIST + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(hist, f, ensure_ascii=False, indent=0)
        os.replace(tmp, HIST)
    except Exception:
        pass


def _norm_bullets(text):
    """只取「这版改了什么」段的原始 bullet；没有该段才扫全文。"""
    m = re.search(r"^##\s*这版改了什么[^\n]*\n(.*?)(?=^##\s|\Z)", text, re.M | re.S)
    body = m.group(1) if m else text
    out = []
    for ln in body.splitlines():
        s = ln.strip()
        if s.startswith("- "):
            b = re.sub(r"\s+", " ", s[2:]).strip()
            if b and b not in out:
                out.append(b)
    return out


def _labels(b):
    return [label for pat, label in MAIN_RULES if re.search(pat, b, re.I)]


def _jaccard(a, b):
    ta = set(re.findall(r"[a-z0-9]{3,}", a.lower()))
    tb = set(re.findall(r"[a-z0-9]{3,}", b.lower()))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def main_points(text, ver=None):
    """本版真实条目为准：命中规则的原始 bullet → 【关注面】原文；跨版近重复项降权。"""
    bl = _norm_bullets(text)
    if not bl:
        return []
    hist = _load_hist()
    old = [b for v, bs in hist.items() if v != ver for b in bs]
    scored = []
    for i, b in enumerate(bl):
        labs = _labels(b)
        if not labs:
            continue
        dup = any(_jaccard(b, o) >= 0.8 for o in old)
        scored.append((0 if dup else 1, len(labs), -i, b, labs[0]))
    if not scored:
        return []
    scored.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    picked = scored[:6]
    out = []
    for _, _, _, b, lab in picked:
        snip = b if len(b) <= 120 else b[:118].rstrip() + "…"
        out.append(f"【{lab}】{snip}")
    if ver:
        hist[ver] = [b for _, _, _, b, _ in picked]
        _save_hist(hist)
    return out


def main():
    args = sys.argv[1:]
    ver = ""
    do_print = "--print" in args
    if "--version" in args:
        i = args.index("--version")
        if i + 1 < len(args):
            ver = args[i + 1]
    ver = ver or installed_version()
    if not ver:
        print("ERR 取不到版本")
        return 2
    sec, lines = extract(ver)
    if not sec:
        print(f"WARN 本地 CHANGELOG 没有 {ver} 段（该版本可能只带 12.2 记录）")
        return 1
    if not sec.strip():
        print(f"ERR 本地 CHANGELOG 的 {ver} 段为空，拒绝生成空简报")
        return 2
    bl = bullets(lines)
    imp = impacts(sec)
    mp = main_points(sec, None if do_print else ver)
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    md = [f"# 升级变更与影响 — OpenClaw {ver}", "", f"生成：{ts}　来源：{CL}", ""]
    md.append("## 主公重点（自动归纳）")
    if mp:
        for x in mp:
            md.append(f"- {x}")
    else:
        md.append("- 未命中内置重点规则，按下面清单人工过一眼")
    md.append("")
    md.append(f"## 这版改了什么（{len(bl)} 条要点）")
    for b in bl:
        md.append(f"- {b}")
    md += ["", "## 对我们这套系统的影响（自动匹配）"]
    if imp:
        for x in imp:
            md.append(f"- {x}")
    else:
        md.append("- 未命中内置影响规则，需要人工过一眼")
    md += ["", "## 待验证项（升级后 24h 内回填）",
           "- [ ] 今晚 01:00 全量备份是否正常出包（11.12 的 backup create 挂死是否修复）",
           "- [ ] 网关 RSS 是否仍单向增长",
           "- [ ] 事件循环卡顿/新会话挂起是否减少",
           "- [ ] cron 是否有新的 inference-account 类失败",
           ""]
    body = "\n".join(md)
    if do_print:
        print(body)
        return 0
    os.makedirs(OUTDIR, exist_ok=True)
    p = os.path.join(OUTDIR, f"upgrade-notes-{ver}.md")
    open(p, "w", encoding="utf-8").write(body)
    print(f"报告已写 {p}（要点 {len(bl)} 条，影响 {len(imp)} 项）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
