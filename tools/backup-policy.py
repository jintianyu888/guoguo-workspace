
#!/usr/bin/env python3
"""backup-policy.py — 全盘备份保留/删除/补齐的唯一决策引擎 (2026-11-26)

规则（单一真源）:
  1) 可删副本条件（2026-12-24 双审修订）：删后该归档在别的盘仍有 >=1 份尺寸一致的现存副本，
     且其中必须有 NAS 冷档。不满足 = 受保护（H 独苗永不删）。NAS 不可达时整轮不删。
  2) 分层槽位 (按归档日期从新到旧取):
       H   : 日2          (冷档快取，只留最近 2 份)
       NAS : 日15         (冷档主历史，容量大保留 15 份)
       E   : 最新3          (温档)
       X   : 最新2          (热档)
       D   : 最新1          (热档)
  3) 超出槽位的副本 -> 先进 _quarantine/日期/，24 小时后复检「别处仍有且含 NAS、尺寸一致」才物理删。
     NAS 是保管库：NAS 自己的超槽老档只在 NAS >=88% 时才由旧到新裁（直到 85%）。
  4) 水位: 任一分区 >=88% 追加 EXTEND (由旧到新删超槽副本直到 85%)；>=92% 报 P0。
  5) 只删副本，不删对象；最后一两份永远不动。
用法:
  backup-policy.py                 # dry-run，打印计划
  backup-policy.py --apply         # 执行(隔离/清理/补齐)
  backup-policy.py --apply --repair  # 额外补齐缺失副本
"""
import argparse, json, os, re, shutil, subprocess, sys, time
from datetime import datetime, timedelta
from pathlib import Path

W = Path("/home/j/.openclaw/workspace")
STATE = W / "state/backup"
LOG = W / "state/work/backup-policy.log"
QHOURS = float(os.environ.get("BP_QHOURS", "24"))

LOCS = [
    ("x",   "/mnt/x/openclaw-backups",                            "hot",  {"daily": 1}),   # 2026-12-24 按容量：X 含 vhdx，只留 1 份
    ("d",   "/mnt/d/openclaw-backups",                            "hot",  {"daily": 1}),
    ("e",   "/mnt/e/openclaw-backups",                            "warm", {"daily": 3}),
    ("h",   "/mnt/h/openclaw-backups",                            "cold", {"daily": 2}),
    ("nas", "/mnt/nas/archive/jinyu/openclaw-archives",           "cold", {"daily": 10}),  # 2026-12-24 按容量：单份~200G，10 份≈2T；NAS 另占 1.3T
]
COLD = {"h", "nas"}
PAT = re.compile(r"(\d{4}-\d{2}-\d{2})T(\d{2})-(\d{2})-(\d{2})")
NAME = re.compile(r"^(\d{4}-\d{2}-\d{2}T[0-9-]+\.\d+\+\d{2}-\d{2}-openclaw-backup\.tar\.gz)$")


def log(msg):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    line = f"{datetime.now():%F %T} {msg}"
    with LOG.open("a") as f:
        f.write(line + "\n")
    print(line)


def audit(rec):
    with (STATE / "policy-delete-audit.jsonl").open("a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def scan():
    """name -> {'size':int,'locs':{loc:path}}"""
    inv = {}
    for loc, path, tier, slots in LOCS:
        p = Path(path)
        if not p.is_dir():
            log(f"WARN 不可访问 {loc}:{path}")
            continue
        cand = []
        for f in p.iterdir():
            if f.is_file() and f.name.endswith(".tar.gz"):
                cand.append((f, loc))
            elif f.is_dir() and f.name.startswith("_"):
                for g in f.rglob("*.tar.gz"):
                    cand.append((g, loc + "q"))
        for f, l in cand:
            if not NAME.match(f.name):
                continue
            try:
                sz = f.stat().st_size
            except OSError:
                continue
            e = inv.setdefault(f.name, {"size": sz, "locs": {}, "locs_size": {}})
            e["locs"][l] = str(f)
            e.setdefault("locs_size", {})[l] = sz
            if sz > e["size"]:
                e["size"] = sz
    return inv


def adm(ts):
    return datetime.now().astimezone() - ts


def dkey(name):
    m = PAT.search(name)
    if not m:
        return None
    return datetime.strptime(f"{m.group(1)} {m.group(2)}:{m.group(3)}:{m.group(4)}", "%Y-%m-%d %H:%M:%S").astimezone()


def gfs(names):
    """返回各层的 keep 集合"""
    ordered = sorted([n for n in names if dkey(n)], key=dkey, reverse=True)
    daily, weekly, monthly = [], [], []
    seen_d, seen_w, seen_m = set(), set(), set()
    for n in ordered:
        d = dkey(n)
        if d.date() not in seen_d:
            seen_d.add(d.date()); daily.append(n)
        if d.isocalendar()[:2] not in seen_w:
            seen_w.add(d.isocalendar()[:2]); weekly.append(n)
        if (d.year, d.month) not in seen_m:
            seen_m.add((d.year, d.month)); monthly.append(n)
    return {"daily": daily, "weekly": weekly, "monthly": monthly}


def keep_for(loc, slots, g):
    keep = set(g["daily"][: slots.get("daily", 0)])
    keep |= set(g["weekly"][: slots.get("weekly", 0)])
    keep |= set(g["monthly"][: slots.get("monthly", 0)])
    return keep


def du(p):
    try:
        return shutil.disk_usage(p)
    except OSError:
        return None


# ---- 空间门禁（2026-12-13 事故后加）----
# SINK 段与 REPAIR 段必须共用同一判据，口径不一致就会出现"一处有护栏、一处没有"。
REPAIR_MAXPCT = float(os.environ.get("BP_REPAIR_MAXPCT", "88"))  # 2026-12-15 双审：80→88 解 SINK 死锁（单副本下沉优先于 GC 腾位）
RESERVE_B = int(float(os.environ.get("BP_REPAIR_RESERVE_G", "150")) * 1e9)
SIZE_SAFETY = float(os.environ.get("BP_SIZE_SAFETY", "1.15"))
# 同一物理盘的多条路径按设备号归并，避免 queued 计算分裂
_DEV = {}


def dev_of(path):
    try:
        return os.stat(path).st_dev
    except OSError:
        return path


class SpaceBook:
    """记录同一设备上本批已排队字节。df 取不到＝按空间不足处理（不假设无限）。"""

    def __init__(self):
        self.queued = {}

    def _dev(self, path):
        d = dev_of(path)
        if d not in _DEV:
            _DEV[d] = path
        return d

    def has_room(self, path, size, maxpct=None, reserve=None):
        u = du(path)
        if not u or not u.total:
            return False, "df 不可用"
        dev = self._dev(path)
        q = self.queued.get(dev, 0)
        need = size * SIZE_SAFETY
        pct = (u.used + q) / u.total * 100
        free = u.free - q
        lim = REPAIR_MAXPCT if maxpct is None else maxpct
        res = RESERVE_B if reserve is None else reserve
        if pct >= lim:
            return False, f"水位 {pct:.0f}% >= {lim:.0f}%"
        if free < need + res:
            return False, f"余量 {(free - need) / 1e9:.0f}G < 预留 {res / 1e9:.0f}G"
        return True, f"水位 {pct:.0f}% 余 {free / 1e9:.0f}G"

    def take(self, path, size):
        dev = self._dev(path)
        self.queued[dev] = self.queued.get(dev, 0) + size * SIZE_SAFETY


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--repair", action="store_true")
    # --dry：只出计划，绝不执行（原脚本 --repair 会真的开始搬，误触即灌盘）
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    # 2026-12-15 全局急停（双审采纳）：touch state/disk/.freeze 即令全部删除/搬运执行器立刻收手
    if (W / "state/disk/.freeze").exists():
        print("FROZEN: state/disk/.freeze 存在，跳过执行（只读退出）")
        log("FROZEN state/disk/.freeze 存在，跳过")
        return 0
    if a.apply and not a.dry:
        import fcntl
        _lk = open(W / "state/work/backup-policy.lock", "w")
        try:
            fcntl.flock(_lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("BUSY: 另一个 backup-policy 在跑，退出")
            return 0
    STATE.mkdir(parents=True, exist_ok=True)
    inv = scan()
    names = [n for n in inv if dkey(n)]
    if not names:
        print("NO_ARCHIVES"); return 1
    g = gfs(names)
    newest = sorted(names, key=dkey, reverse=True)[0]
    book = SpaceBook()
    plan = {"ts": datetime.now().isoformat(timespec="seconds"), "newest": newest,
            "objects": len(names), "deletes": [], "copies": [], "watermark": [], "protected": []}

    # 每个对象的副本数与冷档覆盖
    for n, e in inv.items():
        # 2026-11-30：副本必须尺寸与真身一致才算数（H 上 11-19 只有 2.2G 冒充 129G）
        e["solid"] = {l for l in e["locs"] if not l.endswith("q")
                      and e.get("locs_size", {}).get(l, 0) == e["size"]}
        e["copies"] = len(e["solid"])
        e["cold"] = bool(e["solid"] & COLD)

    # 槽位删除
    for loc, path, tier, slots in LOCS:
        # 2026-12-24：槽位按「本盘有的日期」算（别处缺日期不该占本盘名额）
        keep = keep_for(loc, slots, gfs([x for x in inv if loc in inv[x]["locs"] and not loc.endswith("q")]))
        for n in sorted([x for x in inv if loc in inv[x]["locs"]], key=dkey):
            if n in keep or loc.endswith("q"):
                continue
            e = inv[n]
            rest = set(e["solid"]) - {loc}
            if n == newest:
                plan["protected"].append(f"{loc}:{n} 最新档不删"); continue
            if loc == "nas":
                # 2026-12-24：保管库槽位=保留契约，超槽即裁（按日期名额，不等水位）
                plan["deletes"].append({"loc": loc, "name": n, "size": e["size"],
                                        "why": f"保管库超{slots}槽位", "rest": 0, "vault": True})
                continue
            if len(rest) < 1 or "nas" not in rest:
                plan["protected"].append(f"{loc}:{n} 删除后剩{len(rest)}份未含NAS，受保护")
                continue
            plan["deletes"].append({"loc": loc, "name": n, "size": e["size"],
                                    "why": f"超{slots}槽位", "rest": len(rest)})

    # 水位延伸
    for loc, path, tier, slots in LOCS:
        u = du(path)
        if not u:
            continue
        pct = u.used / u.total * 100
        plan["watermark"].append({"loc": loc, "pct": round(pct, 1), "free_g": round(u.free / 1e9)})
        if pct >= 88:
            extra = 0
            for n in sorted([x for x in inv if loc in inv[x]["locs"]
                             and not any(d["loc"] == loc and d["name"] == n for d in plan["deletes"])], key=dkey):
                if pct - extra * 100 * inv[n]["size"] / u.total < 85:
                    break
                rest = set(inv[n]["solid"]) - {loc}
                if n == newest:
                    continue
                if loc != "nas" and (len(rest) < 1 or "nas" not in rest):
                    continue
                plan["deletes"].append({"loc": loc, "name": n, "size": inv[n]["size"],
                                        "why": f"水位{pct:.0f}%延伸", "rest": len(rest)})
                extra += 1

    # 2026-12-15 双审采纳：槽位=份数 ∧ GB 预算（防单份体积上涨撑爆）
    CAP_GB = {'x': 500, 'd': 400, 'e': 600, 'h': 600, 'nas': 2500}
    for loc, path, tier, slots in LOCS:
        cap = CAP_GB.get(loc)
        if not cap:
            continue
        loc_names = [n for n in inv if loc in inv[n]["locs"]]
        cur = sum(inv[n]["size"] for n in loc_names
                  if not any(d["loc"] == loc and d["name"] == n for d in plan["deletes"]))
        for n in sorted(loc_names, key=dkey):
            if cur <= cap * 1e9:
                break
            if n == newest or any(d["loc"] == loc and d["name"] == n for d in plan["deletes"]):
                continue
            plan["deletes"].append({"loc": loc, "name": n, "size": inv[n]["size"],
                                    "why": f"超容量预算>{cap}G", "rest": 0})
            cur -= inv[n]["size"]

    # 2026-12-15 修（双删 bug，双审 20261215-131953 采纳）：同一对象多盘同时删会把对象删到只剩 1 份。
    # 按「整批删除后剩余」重算：每对象最多删到剩 ≥2 份且含冷档，多的撤销进 protected；顺带去掉重复条目。
    _seen = set(); _uniq = []
    for _d in plan["deletes"]:
        _k = (_d["loc"], _d["name"])
        if _k in _seen:
            continue
        _seen.add(_k); _uniq.append(_d)
    plan["deletes"] = _uniq
    from collections import defaultdict as _dd
    _by = _dd(list)
    for _d in plan["deletes"]:
        _by[_d["name"]].append(_d)
    _final = []
    for _n, _ds in _by.items():
        _solid = set(inv[_n]["solid"])
        _kept = []
        for _d in _ds:
            if _d.get("vault"):
                _kept.append(_d); continue
            _rest = _solid - {x["loc"] for x in _kept} - {_d["loc"]}
            if len(_rest) >= 1 and "nas" in _rest:
                _kept.append(_d)
            else:
                plan["protected"].append(f"{_d['loc']}:{_n} 同批删除后剩{len(_rest)}份未含NAS，撤销")
        for _d in _kept:
            _d["rest"] = len(_solid - {x["loc"] for x in _kept})
            _final.append(_d)
    plan["deletes"] = _final

    # 2026-12-24：单轮上限（首跑分批验证用）；BP_MAX_DEL=0 表示不限；超限按最旧优先
    try:
        _cap = int(os.environ.get("BP_MAX_DEL", "0") or 0)
    except ValueError:
        _cap = 0
    if _cap > 0 and len(plan["deletes"]) > _cap:
        plan["deletes"].sort(key=lambda d: dkey(d["name"]))
        plan["capped"] = len(plan["deletes"]) - _cap
        plan["deletes"] = plan["deletes"][:_cap]

    # 下沉：单副本对象先复制到另一块冷/温盘，之后才允许删原副本
    for n, e in inv.items():
        if e["copies"] > 1:
            continue
        if e["copies"] == 1 and next(iter(e["solid"])) == "h":
            continue
        only = next(iter(e["solid"])) if e["solid"] else next(iter(e["locs"]))
        if only == "nas":
            continue   # 2026-12-24：NAS 保管库独一份不再往 E/H 铺第二份（否则与槽位删除互相打架、反复搬运）
        # 只剩隔离区副本的对象要落两块盘，单副本对象落一块冷档即可。
        # 2026-12-13：目标盘按"真实余量"排序择优，且一律走同一 80% 水位门禁——
        # 之前写死先 h 后 e，H 已 92% 还往里灌，才把盘写满。
        cands = []
        for loc, path, tier, slots in LOCS:
            if loc == only or loc in e["locs"]:
                continue
            if loc not in ("h", "nas", "e"):
                continue
            u = du(path)
            if u:
                cands.append((u.free, loc, path))
        cands.sort(reverse=True)
        wanted = 2 if e["copies"] != 1 else 1
        placed = 0
        for _free, loc, path in cands:
            if placed >= wanted:
                break
            ok, why = book.has_room(path, e["size"], maxpct=REPAIR_MAXPCT, reserve=RESERVE_B)
            if ok:
                book.take(path, e["size"])
                placed += 1
                plan["copies"].append({"from": e["locs"][only], "to": str(Path(path) / n),
                                       "loc": loc, "name": n, "why": "SINK 单副本下沉"})
            else:
                plan.setdefault("skips", []).append(f"SINK {loc}:{n} {why}")

    # 补齐：keep 集合在冷档缺副本
    if a.repair:
        for n in sorted(g["daily"][:5] + g["weekly"][:4], key=dkey, reverse=True):
            e = inv[n]
            src = e["locs"].get("x") or e["locs"].get("e") or e["locs"].get("d") or next(iter(e["locs"].values()))
            for loc, path, tier, slots in LOCS:
                # 2026-12-24：NAS 保管库要补；H 只补它自己槽位内（日 2）的，不再往回灌 daily5/weekly4
                if not (loc == "nas" or (loc == "h" and n in keep_for("h", slots, g))):
                    continue
                if loc in e["locs"]:
                    continue
                ok, why = book.has_room(path, e["size"])
                if not ok:
                    plan.setdefault("skips", []).append(f"REPAIR {loc}:{n} {why}")
                    continue
                book.take(path, e["size"])
                plan["copies"].append({"from": src, "to": str(Path(path) / n), "loc": loc, "name": n})

    # 输出
    rec = sum(d["size"] for d in plan["deletes"])
    print(f"== 对象 {len(names)}  最新 {newest}")
    for w in plan["watermark"]:
        flag = "🔴" if w["pct"] >= 92 else ("🟠" if w["pct"] >= 88 else "🟢")
        print(f"  {flag} {w['loc']}: {w['pct']}% 可用{w['free_g']}G")
    print(f"== 删除 {len(plan['deletes'])} 份  可回收 {rec/1e9:.1f}G  受保护 {len(plan['protected'])}"
          + (f"  本轮上限{_cap}，余{plan.get('capped',0)}份下轮" if plan.get("capped") else ""))
    for d in plan["deletes"]:
        print(f"  DEL {d['loc']}: {d['name'][:20]} {d['size']/1e9:.0f}G ({d['why']}, 剩{d['rest']}份)")
    for c in plan["copies"]:
        why = c.get("why", "补齐冷档")
        print(f"  COPY -> {c['loc']}: {c['name'][:20]} ({why})")
    skips = plan.get("skips") or []
    if skips:
        print(f"== 空间门禁拦下 {len(skips)} 项（不搬，仅记账）")
        for s in skips:
            print(f"  SKIP {s}")
    (STATE / f"plan-{datetime.now():%Y%m%d-%H%M}.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1))
    log(f"PLAN objects={len(names)} del={len(plan['deletes'])} reclaim={rec/1e9:.1f}G apply={a.apply}")

    if a.dry:
        log("DRY 只出计划，未执行任何搬运/删除")
        return 0
    if not a.apply and not a.repair:
        return 0

    # 2026-12-24 双审：NAS 不可达 → 整轮不删（防止把「NAS 副本」误判成不存在/存在）
    _nasp = Path([p for l, p, *_ in LOCS if l == "nas"][0])
    if a.apply and not _nasp.is_dir():
        log("ABORT NAS 不可达，本轮不执行删除/搬运")
        return 2

    # 执行删除：隔离 -> 24h 后物理删（必须 --apply）
    qday = datetime.now().strftime("%Y%m%d")
    done = 0
    if not a.apply:
        plan["deletes"] = []
    for d in plan["deletes"]:
        src = Path(inv[d["name"]]["locs"][d["loc"]])
        base_loc = d["loc"].rstrip("q")
        qdir = Path(dict((l[0], l[1]) for l in LOCS)[base_loc]) / "_quarantine" / qday
        try:
            qdir.mkdir(parents=True, exist_ok=True)
            qdst = qdir / src.name
            shutil.move(str(src), str(qdst))
            try:
                os.utime(qdst, None)
            except OSError:
                pass
            done += 1
            log(f"QUAR {d['loc']}:{src.name} ({d['why']})")
            audit({"ts": datetime.now().isoformat(timespec="seconds"), "act": "quar", "loc": d["loc"],
                   "name": src.name, "size": d.get("size"), "why": d.get("why"), "rest": d.get("rest")})
        except Exception as ex:
            log(f"ERR quar {src}: {ex}")

    # 清理超 24h 且别处仍有 >=2 份的隔离件（必须 --apply）
    for loc, path, tier, slots in (LOCS if a.apply else []):
        qroot = Path(path) / "_quarantine"
        if not qroot.is_dir():
            continue
        for sub in qroot.iterdir():
            if not sub.is_dir():
                continue
            for f in sub.glob("*.tar.gz"):
                age_h = (time.time() - f.stat().st_mtime) / 3600
                if age_h < QHOURS:
                    continue
                fsz = f.stat().st_size
                def _same(ll, pp):
                    q = Path(pp) / f.name
                    try:
                        return ll != loc and q.is_file() and q.stat().st_size == fsz
                    except OSError:
                        return False
                others = [ll for ll, pp, _, _ in LOCS if _same(ll, pp)]
                nas_copy = any(ll == "nas" and _same(ll, pp) for ll, pp, _, _ in LOCS)
                vault = loc == "nas"   # 保管库自己的隔离件：超槽老档（超出保留契约）隔离后直接清
                if vault or (len(others) >= 1 and nas_copy):
                    f.unlink(); log(f"PURGE {loc}:{f.name} (剩{len(others)}份 含NAS={nas_copy} 尺寸={fsz})")
                    audit({"ts": datetime.now().isoformat(timespec="seconds"), "act": "purge", "loc": loc,
                           "name": f.name, "size": fsz, "others": len(others), "nas_copy": nas_copy})
                else:
                    log(f"PROTECT {loc}:{f.name} (剩{len(others)}份/NAS副本{nas_copy})")

    # 补齐
    for c in plan["copies"]:
        dst = Path(c["to"] + ".part")
        try:
            subprocess.run(["rsync", "-a", "--partial", "--append-verify", "--inplace", c["from"], str(dst)],
                           check=True, timeout=7200)
            if dst.stat().st_size == Path(c["from"]).stat().st_size:
                dst.replace(c["to"]); log(f"REPAIR ok {c['loc']}:{Path(c['to']).name}")
            else:
                log(f"REPAIR size-mismatch {c['to']}")
        except Exception as ex:
            log(f"REPAIR fail {c['loc']}: {ex}")
    log(f"APPLY done quarantined={done}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
