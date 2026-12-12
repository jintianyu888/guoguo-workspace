#!/usr/bin/env python3
"""component-status.py —— 自用组件统一检测 + 可控升级（零 token）
覆盖：apt / npm -g / yt-dlp / venv 依赖(委派 pkg-upgrade) / openclaw 本体(委派 upgrade-decide) / ollama(成对规则)
用法：
  python3 tools/component-status.py            # 只检测，写 state/work/component-status.{json,md}
  python3 tools/component-status.py --apply    # 执行低风险自动升级（npm 补丁级 + yt-dlp），失败回滚
  python3 tools/component-status.py --json
"""
import json, os, re, shutil, subprocess, sys, time

W = "/home/j/.openclaw/workspace"
OUT_JSON = os.path.join(W, "state/work/component-status.json")
OUT_MD = os.path.join(W, "state/work/component-status.md")
NPM_SNAP = os.path.join(W, "state/work/npm-global-versions.json")
BIN_BAK = os.path.join(W, "state/backup/_bin")
ENV = dict(os.environ, PATH="/home/j/.npm-global/bin:/home/j/.local/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin")


def sh(cmd, timeout=180):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout, env=ENV)
        return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"


def ver(cmd):
    rc, out, _ = sh(cmd, 30)
    if rc != 0 or not out:
        return ""
    m = re.search(r"(\d{4}\.\d{1,2}\.\d{1,2}|\d+\.\d+\.\d+)", out)
    return m.group(1) if m else out.split()[0]


def apt_info():
    rc, out, _ = sh("apt list --upgradable 2>/dev/null", 120)
    lines = [l for l in out.splitlines() if "/" in l and "upgradable" in l]
    sec = [l.split("/")[0] for l in lines if "-security" in l]
    return {"upgradable": len(lines), "security": sec}


def npm_info():
    rc, out, _ = sh("npm outdated -g --depth=0 --json 2>/dev/null", 120)
    try:
        d = json.loads(out) if out.strip().startswith("{") else {}
    except Exception:
        d = {}
    items = []
    for name, m in d.items():
        items.append({"name": name, "current": m.get("current"), "wanted": m.get("wanted"),
                      "latest": m.get("latest"), "type": m.get("type")})
    return items


def npm_patch_level(items):
    """同一 major.minor 内的补丁级更新才自动（openclaw 本体走自己的流程，跳过）"""
    out = []
    for it in items:
        if it["name"] in ("openclaw",) or not it.get("current") or not it.get("latest"):
            continue
        c, l = it["current"].split("."), str(it["latest"]).split(".")
        if len(c) >= 3 and len(l) >= 3 and c[0] == l[0] and c[1] == l[1]:
            out.append(it)
    return out


def backup_npm():
    rc, out, _ = sh("npm ls -g --depth=0 --json 2>/dev/null", 120)
    vers = {}
    try:
        deps = json.loads(out).get("dependencies", {})
        for k, v in deps.items():
            vers[k] = v.get("version")
    except Exception:
        pass
    os.makedirs(os.path.dirname(NPM_SNAP), exist_ok=True)
    if vers:
        json.dump({"at": time.strftime("%F %T"), "versions": vers}, open(NPM_SNAP, "w"), indent=1)
    return vers


def smoke_npm(name):
    base = name.split("/")[-1].replace(".js", "")
    rc, out, err = sh("timeout 25 %s --version 2>/dev/null || true" % base, 40)
    return (out + err).strip()[:120]


def apply_npm(items):
    res = []
    for it in items:
        name, tgt = it["name"], it["latest"]
        rc, out, err = sh("npm install -g %s@%s --no-audit --no-fund --silent" % (name, tgt), 600)
        ok = rc == 0
        got = ""
        if ok:
            rc2, out2, _ = sh("npm ls -g --depth=0 --json 2>/dev/null", 60)
            try:
                got = json.loads(out2)["dependencies"].get(name, {}).get("version", "")
            except Exception:
                got = ""
            ok = (got == tgt)
        res.append({"name": name, "from": it["current"], "to": tgt, "ok": ok, "got": got,
                    "smoke": smoke_npm(name), "err": err[:200]})
    return res


def rollback_npm(fail_items, before):
    out = []
    for it in fail_items:
        old = (before or {}).get(it["name"])
        if not old:
            out.append({"name": it["name"], "rollback": "no-snapshot"})
            continue
        rc, _, err = sh("npm install -g %s@%s --no-audit --no-fund --silent" % (it["name"], old), 600)
        out.append({"name": it["name"], "rollback": "ok" if rc == 0 else "fail:" + err[:120], "to": old})
    return out


def ytdlp_info():
    cur = ver("yt-dlp --version")
    rc, out, _ = sh("timeout 40 yt-dlp --update-to stable --simulate 2>&1 || true", 60)
    latest = ""
    m = re.search(r"(\d{4}\.\d{1,2}\.\d{1,2})", out)
    if m:
        latest = m.group(1)
    return {"current": cur, "latest": latest or cur}


def apply_ytdlp():
    os.makedirs(BIN_BAK, exist_ok=True)
    p = shutil.which("yt-dlp", path=ENV["PATH"])
    if not p:
        return {"ok": False, "err": "not found"}
    bak = os.path.join(BIN_BAK, "yt-dlp.%s" % time.strftime("%Y%m%d-%H%M%S"))
    try:
        shutil.copy2(p, bak)
    except Exception as e:
        return {"ok": False, "err": "backup fail: %s" % e}
    rc, out, err = sh("timeout 300 yt-dlp -U 2>&1 || true", 340)
    now = ver("yt-dlp --version")
    ok = bool(now) and ("Updated" in out or "yt-dlp is up to date" in out or rc == 0)
    if not ok:
        try:
            shutil.copy2(bak, p)
            os.chmod(p, 0o755)
        except Exception:
            pass
    return {"ok": ok, "current": now, "backup": bak, "log": out[-200:]}


def venv_info():
    rc, out, _ = sh("ls -d /home/j/.openclaw/venvs/*/ 2>/dev/null", 30)
    names = [os.path.basename(x.rstrip("/")) for x in out.splitlines() if x]
    return {"count": len(names), "names": names}


def ollama_info():
    rc, out, _ = sh("timeout 30 python3 tools/ollama-rocm-check.py 2>&1 | tail -3", 40)
    return {"check": (out or "未采集")[:300]}


def main():
    apply_mode = "--apply" in sys.argv
    only_json = "--json" in sys.argv
    t0 = time.time()
    apt = apt_info()
    npm = npm_info()
    auto_npm = npm_patch_level(npm)
    yt = ytdlp_info()
    venv = venv_info()
    ol = ollama_info()
    oc = {"openclaw": ver("openclaw --version"), "node": ver("node -v"), "npm": ver("npm -v")}

    applied = {"npm": [], "npm_rollback": [], "ytdlp": None}
    if apply_mode:
        before = backup_npm()
        if auto_npm:
            applied["npm"] = apply_npm(auto_npm)
            fails = [x for x in applied["npm"] if not x["ok"]]
            if fails:
                applied["npm_rollback"] = rollback_npm(fails, before)
        if yt.get("latest") and yt["latest"] != yt.get("current"):
            applied["ytdlp"] = apply_ytdlp()

    data = {"at": time.strftime("%F %T"), "elapsed_s": round(time.time() - t0, 1),
            "apt": apt, "npm_outdated": len(npm), "npm_patch_auto": auto_npm,
            "npm_all": npm, "ytdlp": yt, "venv": venv, "ollama": ol, "core": oc,
            "applied": applied}
    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    json.dump(data, open(OUT_JSON, "w"), ensure_ascii=False, indent=1)

    lines = []
    lines.append("# 自用组件检测 %s（%.1fs）" % (data["at"], data["elapsed_s"]))
    lines.append("")
    lines.append("- apt 可升级：%d（安全更新 %d 个：%s）" % (apt["upgradable"], len(apt["security"]), ", ".join(apt["security"][:6]) or "无"))
    lines.append("- npm 全局待更新：%d 个，其中补丁级可自动 %d 个" % (len(npm), len(auto_npm)))
    for it in auto_npm[:8]:
        lines.append("  · %s %s → %s" % (it["name"], it["current"], it["latest"]))
    lines.append("- yt-dlp：%s（最新 %s）" % (yt.get("current") or "未装", yt.get("latest") or "?"))
    lines.append("- venv：%d 个（依赖升级走 oc-pkg-upgrade 03:40）" % venv["count"])
    lines.append("- openclaw 本体：%s / node %s / npm %s（本体走 08:00 窗口）" % (oc["openclaw"], oc["node"], oc["npm"]))
    lines.append("- ollama：%s" % ol["check"].replace("\n", " "))
    if apply_mode:
        lines.append("")
        lines.append("## 本次执行")
        for x in applied["npm"]:
            lines.append("  · npm %s %s→%s %s" % (x["name"], x["from"], x["to"], "OK" if x["ok"] else "FAIL"))
        for x in applied["npm_rollback"]:
            lines.append("  · 回滚 %s → %s（%s）" % (x["name"], x.get("to"), x["rollback"]))
        if applied["ytdlp"]:
            y = applied["ytdlp"]
            lines.append("  · yt-dlp %s（备份 %s）" % ("OK" if y.get("ok") else "FAIL/已回滚", y.get("backup", "")))
    md = "\n".join(lines) + "\n"
    open(OUT_MD, "w").write(md)
    if only_json:
        print(json.dumps(data, ensure_ascii=False))
    else:
        print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())

