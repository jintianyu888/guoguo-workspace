#!/usr/bin/env python3
"""stl-snap.py：把 STL 里 1e-3 mm 内的重复顶点吸附到一起，删掉退化三角面。
用途：m3 输出是 float32，边端点会差 1 ulp，导致 stl-verify 报 1~2 条「非 2 次」边。
用法: stl-snap.py <in.stl> [out.stl] [--tol 0.001]
"""
import sys, json, collections
import numpy as np
import trimesh


def read_bin(p):
    d = open(p, "rb").read()
    n = int(np.frombuffer(d[80:84], "<u4")[0])
    a = np.frombuffer(d[84:84 + n * 50], dtype=np.uint8).reshape(n, 50)
    return a[:, 12:48].copy().view("<f4").reshape(n, 3, 3).astype(np.float64)


def bad_count(tri, tol=6):
    v = tri.reshape(-1, 3)
    key = np.round(v, tol)
    uniq, inv = np.unique(key, axis=0, return_inverse=True)
    f = inv.reshape(-1, 3)
    e = np.sort(np.stack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]], 1).reshape(-1, 2), axis=1)
    c = collections.Counter(map(tuple, e))
    return sum(1 for n in c.values() if n != 2)


def main():
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    tol = float(sys.argv[sys.argv.index("--tol") + 1]) if "--tol" in sys.argv else 0.001
    src = a[0]
    dst = a[1] if len(a) > 1 else src
    tri = read_bin(src)
    before = bad_count(tri)

    v = tri.reshape(-1, 3)
    q = np.round(v / tol).astype(np.int64)
    uniq, inv = np.unique(q, axis=0, return_inverse=True)
    # 每簇用质心
    cen = np.zeros_like(uniq, dtype=np.float64)
    np.add.at(cen, inv, v)
    cnt = np.bincount(inv, minlength=len(uniq))
    cen /= cnt[:, None]
    vv = cen[inv].reshape(-1, 3, 3)

    area = 0.5 * np.linalg.norm(np.cross(vv[:, 1] - vv[:, 0], vv[:, 2] - vv[:, 0]), axis=1)
    keep = area > 1e-9
    tri2 = vv[keep]
    print(json.dumps(dict(dropped_degenerate=int((~keep).sum()), kept=int(keep.sum())), ensure_ascii=False))

    n = len(tri2)
    out = np.zeros((n, 50), dtype=np.uint8)
    out[:, 12:48] = tri2.astype(np.float32).view(np.uint8).reshape(n, 36)
    hdr = b"snapped by stl-snap" + b" " * (80 - 19)
    with open(dst, "wb") as f:
        f.write(hdr)
        f.write(np.uint32(n).tobytes())
        f.write(out.tobytes())

    tri3 = read_bin(dst)
    print(json.dumps(dict(file=dst, bad_before=before, bad_after=bad_count(tri3)), ensure_ascii=False))


if __name__ == "__main__":
    main()
