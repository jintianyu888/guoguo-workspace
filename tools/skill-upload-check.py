#!/usr/bin/env python3
"""skill-upload-check.py —— 检查管家本地技能是否都已上传到共享库。

判据：每个本地技能目录（agents/*/agent/workshop-skills、workspace*/skills、
workspace*/agent/workshop-skills、openclaw-workspaces/*/skills）里的 SKILL.md，
共享库必须有同名副本且内容一致（sha256 相同）。
不一致 = 管家有进步没传给别的管家 → 退出码 1，并列出差异。
用法：python3 tools/skill-upload-check.py [--json]
"""
import glob, hashlib, json, os, sys

SHARED = "/home/j/.openclaw/shared-skills"
PATTERNS = [
    "/home/j/.openclaw/agents/*/agent/workshop-skills/*/SKILL.md",
    "/home/j/.openclaw/workspace*/skills/*/SKILL.md",
    "/home/j/.openclaw/workspace*/agent/workshop-skills/*/SKILL.md",
    "/home/j/openclaw-workspaces/*/skills/*/SKILL.md",
]


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        h.update(f.read())
    return h.hexdigest()[:16]


def main():
    missing, stale, ok = [], [], 0
    seen = set()
    for pat in PATTERNS:
        for f in glob.glob(pat):
            name = os.path.basename(os.path.dirname(f))
            if (name, f) in seen:
                continue
            seen.add((name, f))
            dst = os.path.join(SHARED, name, "SKILL.md")
            if not os.path.exists(dst):
                missing.append((name, f))
            elif sha(f) != sha(dst):
                if os.path.getmtime(f) > os.path.getmtime(dst):
                    stale.append((name, f))  # 本地更新，还没上传
                else:
                    ok += 1  # 本地是旧副本，共享库已更新，不算问题
            else:
                ok += 1
    out = {"ok": ok, "missing": missing, "stale": stale}
    if "--json" in sys.argv:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print("✅ 已上传且一致 %d 个" % ok)
        for n, f in missing:
            print("❌ 未上传：%s  (%s)" % (n, f))
        for n, f in stale:
            print("⚠ 有新版未上传：%s  (%s)" % (n, f))
        print("总判：%s" % ("PASS" if not missing and not stale else "FAIL"))
    return 0 if not missing and not stale else 1


if __name__ == "__main__":
    sys.exit(main())
