#!/usr/bin/env python3
# STL 接地复核(G3门槛R13): 每个组件必须进底板区 或 座装白名单区 或 大壳体(>=300面)
# 用法: python3 stl-ground-check.py [stl路径]; 退出码 0=过 1=有悬浮
import struct, collections, sys
p = sys.argv[1] if len(sys.argv) > 1 else '/home/j/openclaw-workspaces/maker/data/models/wcqh-v1.0-250mm/wcqh-v1.3-massing.stl'
b = open(p, 'rb').read(); n = struct.unpack('<I', b[80:84])[0]
tris = []
for i in range(n):
    o = 84 + 50*i
    vals = struct.unpack('<9f', b[o+12:o+48])
    tris.append([tuple(vals[3*j:3*j+3]) for j in range(3)])
vid = {}; parent = list(range(len(tris)))
def find(x):
    while parent[x] != x: parent[x] = parent[parent[x]]; x = parent[x]
    return x
def uni(a, c):
    ra, rc = find(a), find(c)
    if ra != rc: parent[rc] = ra
for ti, t in enumerate(tris):
    for v in t:
        k = (round(v[0],2), round(v[1],2), round(v[2],2))
        if k in vid: uni(vid[k], ti)
        else: vid[k] = ti
comps = collections.defaultdict(list)
for ti in range(len(tris)): comps[find(ti)].append(ti)
def seated(xs, ys):
    cx = (min(xs)+max(xs))/2; cy = (min(ys)+max(ys))/2
    return (-72 < cx < 72 and -2 < cy < 20) or (-60 < cx < 56 and 12 < cy < 80)
bad = []
for root, tls in comps.items():
    xs = []; ys = []; zs = []
    for ti in tls:
        for v in tris[ti]:
            xs.append(v[0]); ys.append(v[1]); zs.append(v[2])
    zmin = min(zs)
    if zmin > 64.5 and not seated(xs, ys) and len(tls) < 300:
        bad.append((len(tls), round(zmin,1), round((min(xs)+max(xs))/2), round((min(ys)+max(ys))/2)))
print('[R13-ground]', p.split('/')[-1], 'comps', len(comps), 'floating:', len(bad), bad[:8])
sys.exit(1 if bad else 0)
