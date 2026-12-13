#!/usr/bin/env python3
"""stl-pinch.py：拆开「刀口」——两个独立实体沿一条边相切（该边被 4 个面共用）。
做法：找出被 !=2 面使用的边，定位它在哪个岛；把其中一个岛整体平移 0.03 mm
（打印看不见的量级），让两个壳真正分开。反复迭代到 0 条异常边。
用法: stl-pinch.py <in.stl> [out.stl]
"""
import sys, json, collections
import numpy as np
import trimesh
import trimesh.graph as tgraph


def edge_counts(tri, tol=6):
    v = np.round(tri.reshape(-1, 3), tol)
    uniq, inv = np.unique(v, axis=0, return_inverse=True)
    f = inv.reshape(-1, 3)
    e = np.sort(np.stack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]], 1).reshape(-1, 2), axis=1)
    c = collections.Counter(map(tuple, e))
    return uniq, f, c


def main():
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    src = a[0]
    dst = a[1] if len(a) > 1 else src
    t = trimesh.load(src, process=True)
    log = []
    for it in range(6):
        tri = t.vertices[np.asarray(t.faces)]
        uniq, f, c = edge_counts(tri)
        bad = [(k, n) for k, n in c.items() if n != 2]
        if not bad:
            break
        # 面 → 岛
        lab = np.full(len(t.faces), -1)
        for i, comp in enumerate(tgraph.connected_components(t.face_adjacency, nodes=np.arange(len(t.faces)))):
            lab[comp] = i
        vlab = {}
        for fi, face in enumerate(t.faces):
            for v in face:
                vlab.setdefault(int(v), lab[fi])
        moved = set()
        for k, n in bad:
            i0, i1 = k
            l0, l1 = vlab.get(i0, -1), vlab.get(i1, -1)
            if l0 < 0 or l1 < 0 or l0 == l1:
                continue
            if l1 in moved:
                continue
            p0, p1 = t.vertices[i0], t.vertices[i1]
            d = np.array([-(p1[1] - p0[1]), (p1[0] - p0[0]), 0.0])
            nl = np.linalg.norm(d)
            d = d / nl * 0.03 if nl > 1e-9 else np.array([0.03, 0.0, 0.0])
            which = lab == l1
            t.vertices[np.unique(t.faces[which])] += d
            moved.add(l1)
            log.append(dict(iter=it, island=int(l1), edge=[[round(float(x), 4) for x in p0], [round(float(x), 4) for x in p1]],
                            used=int(n), shift_mm=[round(float(x), 4) for x in d]))
        if not moved:
            break
    t.export(dst)
    tri = trimesh.load(dst, process=True)
    _, _, c = edge_counts(tri.vertices[np.asarray(tri.faces)])
    print(json.dumps(dict(file=dst, moves=log, bad_after=sum(1 for n in c.values() if n != 2),
                          watertight=bool(tri.is_watertight),
                          grams=round(float(tri.volume) / 1000.0 * 1.24, 2)), ensure_ascii=False))


if __name__ == "__main__":
    main()
