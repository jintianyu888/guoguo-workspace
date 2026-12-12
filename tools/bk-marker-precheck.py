#!/usr/bin/env python3
"""bk-marker-precheck.py —— 备份前检查 update-capture 隐私标记可读性

背景：2026-12-12 01:00 周末全量备份跑了 4 小时，最后在归档写出阶段全部失败，
报 "Private update capture marker is unreadable; export refused."。
根因是 OpenClaw 导出时会 lstat 每个捕获目录下的 .openclaw-private-update-capture，
一旦 lstat 报 ENOENT/ENOTDIR 以外的错（EACCES/EIO/EBUSY），整次导出拒绝。

本脚本在备份开始前先验一遍：标记在不在、内容对不对、能不能读。
缺了或内容不对 → 原子重写（可恢复，不动任何数据）。不是标记的问题则如实报出来。

用法：python3 tools/bk-marker-precheck.py [--fix] [--json]
返回：0 正常 / 1 有问题（--fix 时已修复记 0） / 2 路径层面报错（需人看）
"""
import argparse
import json
import os
import stat
import sys

MARKER = ".openclaw-private-update-capture"
CONTENT = b"openclaw-private-update-capture-v1\n"
HOME = os.path.expanduser("~")
ROOTS = [
    os.path.join(HOME, ".openclaw.update-captures"),
]


def check_root(root):
    res = {"root": root, "exists": os.path.isdir(root), "actions": [], "errors": []}
    if not res["exists"]:
        return res
    # 1) 路径本身可 lstat（父链可读）
    try:
        os.lstat(root)
    except OSError as e:
        res["errors"].append(f"lstat root: {e.strerror} ({e.errno})")
        return res

    # 2) 根标记
    mk = os.path.join(root, MARKER)
    try:
        st = os.lstat(mk)
        if not stat.S_ISREG(st.st_mode):
            res["actions"].append("marker-not-regular")
        else:
            with open(mk, "rb") as f:
                data = f.read(len(CONTENT) + 8)
            if data != CONTENT:
                res["actions"].append("marker-content-mismatch")
    except FileNotFoundError:
        res["actions"].append("marker-missing")
    except OSError as e:
        res["errors"].append(f"lstat marker: {e.strerror} ({e.errno})")
        return res

    # 3) 子目录里如果已有标记，也验一遍；有目录但无标记不报（正常）
    for name in sorted(os.listdir(root)):
        sub = os.path.join(root, name)
        if not os.path.isdir(sub) or os.path.islink(sub):
            continue
        smk = os.path.join(sub, MARKER)
        try:
            st = os.lstat(smk)
        except FileNotFoundError:
            continue
        except OSError as e:
            res["errors"].append(f"{name}: lstat marker {e.strerror} ({e.errno})")
            continue
        if not stat.S_ISREG(st.st_mode):
            res["actions"].append(f"{name}: marker-not-regular")
            continue
        try:
            with open(smk, "rb") as f:
                data = f.read(len(CONTENT) + 8)
        except OSError as e:
            res["errors"].append(f"{name}: read marker {e.strerror} ({e.errno})")
            continue
        if data != CONTENT:
            res["actions"].append(f"{name}: marker-content-mismatch")
    return res


def fix_root(root, actions):
    """只修根标记；子目录标记有问题就报，不擅自改子目录内容。"""
    fixed = []
    if not os.path.isdir(root):
        return fixed
    root_needs = [a for a in actions if a in ("marker-missing", "marker-not-regular", "marker-content-mismatch")]
    if root_needs:
        mk = os.path.join(root, MARKER)
        tmp = mk + f".tmp.{os.getpid()}"
        with open(tmp, "wb") as f:
            f.write(CONTENT)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, mk)
        fixed.append("root-marker-rewritten")
    return fixed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fix", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    out = []
    rc = 0
    for root in ROOTS:
        r = check_root(root)
        if a.fix and r["actions"]:
            r["fixed"] = fix_root(root, r["actions"])
            r2 = check_root(root)
            r["after"] = {"actions": r2["actions"], "errors": r2["errors"]}
        out.append(r)
        if r["errors"]:
            rc = 2
        elif r["actions"] and not (a.fix and r.get("fixed")):
            rc = max(rc, 1)

    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        for r in out:
            print(f"{r['root']}: exists={r['exists']} actions={r['actions'] or '无'} errors={r['errors'] or '无'}")
    print("BK_MARKER_OK" if rc == 0 else f"BK_MARKER_PROBLEM rc={rc}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
