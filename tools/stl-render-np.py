#!/usr/bin/env python3
"""STL -> PPM 正交渲染 (numpy z-buffer, 正确遮挡, 多色件, 无 GPU)
用法: python3 stl-render-np.py <stl> <outdir> <size> [--mesh2=b.stl] [--col1=1e1e22] [--col2=f2f0ea]
        [--views=A:38:26;B:0:0;C:270:0;D:0:-89.9]
输出: outdir/view-<key>.ppm + outdir/render-meta.json
"""
import json, math, os, struct, sys
import numpy as np

def read_stl(path):
    with open(path, 'rb') as f:
        n = struct.unpack('<I', f.read(84)[80:84])[0]
        a = np.frombuffer(f.read(n*50), dtype=np.uint8).reshape(n, 50)
    return a[:, 12:48].copy().view('<f4').reshape(n, 3, 3).astype(np.float64)

def R(yaw, pitch):
    a, b = math.radians(yaw), math.radians(pitch)
    Rz = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
    Rx = np.array([[1, 0, 0], [0, math.cos(b), -math.sin(b)], [0, math.sin(b), math.cos(b)]])
    return Rx @ Rz

def hexcol(s):
    s = s.lstrip('#')
    return np.array([int(s[i:i+2], 16) for i in (0, 2, 4)], dtype=np.float64)

BG = np.array([247., 246., 242.])
_AMB, _LIGHT_CAM = 0.34, False
# 相机相对光（看哪个角度都亮，供仰视/俯视用）：-Y 是相机方向
LC1 = np.array([0.40, -0.58, 0.71]); LC1 /= np.linalg.norm(LC1)
LC2 = np.array([-0.62, -0.42, 0.30]); LC2 /= np.linalg.norm(LC2)
LC3 = np.array([0.10, -0.30, -0.94]); LC3 /= np.linalg.norm(LC3)
L1 = np.array([-0.45, -0.70, 0.56]); L1 /= np.linalg.norm(L1)
L2 = np.array([0.72, 0.30, 0.34]); L2 /= np.linalg.norm(L2)

def boxblur(a, k):
    pad = k//2
    b = np.pad(a, ((0, 0), (pad+1, pad)), mode='edge')
    c = np.cumsum(b, axis=1)
    h = (c[:, k:] - c[:, :-k]) / k
    b2 = np.pad(h, ((pad+1, pad), (0, 0)), mode='edge')
    c2 = np.cumsum(b2, axis=0)
    return (c2[k:, :] - c2[:-k, :]) / k

def render(meshes, yaw, pitch, size, ss=3, fit_first=False, kv=None):
    global _AMB, _LIGHT_CAM
    kv = kv or {}
    _AMB = float(kv.get('amb', 0.34))
    _LIGHT_CAM = kv.get('relight') == 'cam'
    S = size*ss
    allt = np.concatenate([m[0] for m in meshes])
    cols = np.concatenate([np.tile(m[1], (len(m[0]), 1)) for m in meshes])
    P = allt @ R(yaw, pitch).T
    sx, sy = P[:, :, 0], -P[:, :, 2]
    depth = P[:, :, 1]
    if fit_first:
        P1 = meshes[0][0] @ R(yaw, pitch).T
        fx0, fx1 = P1[:, :, 0].min(), P1[:, :, 0].max()
        fy0, fy1 = (-P1[:, :, 2]).min(), (-P1[:, :, 2]).max()
        x0, x1, y0, y1 = fx0, fx1, fy0, fy1
    else:
        x0, x1, y0, y1 = sx.min(), sx.max(), sy.min(), sy.max()
    fillv = float(kv.get('fill', 0.86))
    s = (S*fillv)/max(x1-x0, y1-y0)
    ox = (S-(x1-x0)*s)/2 - x0*s
    oy = (S-(y1-y0)*s)/2 - y0*s
    px, py = sx*s+ox, sy*s+oy
    zb = np.full((S, S), 1e9)
    img = np.zeros((S, S, 3)) + BG
    nrm = np.cross(P[:, 1]-P[:, 0], P[:, 2]-P[:, 0])
    ln = np.linalg.norm(nrm, axis=1); ln[ln == 0] = 1
    nrm = nrm/ln[:, None]
    if _LIGHT_CAM:
        shade = _AMB + 0.46*np.clip(nrm @ LC1, 0, None) + 0.22*np.clip(nrm @ LC2, 0, None) + 0.10*np.clip(nrm @ LC3, 0, None)
    else:
        shade = _AMB + 0.52*np.clip(nrm @ L1, 0, None) + 0.18*np.clip(nrm @ L2, 0, None)
    for i in range(len(px)):
        X, Y, D = px[i], py[i], depth[i]
        xa, xb = int(max(0, math.floor(X.min()))), int(min(S-1, math.ceil(X.max())))
        ya, yb = int(max(0, math.floor(Y.min()))), int(min(S-1, math.ceil(Y.max())))
        if xa > xb or ya > yb: continue
        xs = np.arange(xa, xb+1)+0.5
        ys = np.arange(ya, yb+1)[:, None]+0.5
        d = (X[1]-X[0])*(Y[2]-Y[0]) - (X[2]-X[0])*(Y[1]-Y[0])
        if abs(d) < 1e-12: continue
        w1 = ((xs-X[0])*(Y[2]-Y[0]) - (ys-Y[0])*(X[2]-X[0]))/d
        w2 = ((ys-Y[0])*(X[1]-X[0]) - (xs-X[0])*(Y[1]-Y[0]))/d
        w0 = 1-w1-w2
        m = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
        if not m.any(): continue
        z = w0*D[0] + w1*D[1] + w2*D[2]
        sub = zb[ya:yb+1, xa:xb+1]
        keep = m & (z < sub)
        if not keep.any(): continue
        sub[keep] = z[keep]
        col = np.clip(cols[i]*shade[i], 0, 255)
        img[ya:yb+1, xa:xb+1][keep] = col
    img = img.reshape(size, ss, size, ss, 3).mean(axis=(1, 3))
    obj = zb < 1e8
    if obj.any():
        zmax, zmin = zb[obj].max(), zb[obj].min()
        zf = np.where(obj, zb, zmax)
        if '--noshadow' in sys.argv:
            deep = np.zeros_like(zf)
        else:
            blur = boxblur(zf, max(5, (S//26) | 1))
            deep = np.clip((zf-blur)/(0.05*(zmax-zmin+1e-9)), 0, 1)
        occ = 1.0 - 0.55*deep*obj
        occ = occ.reshape(size, ss, size, ss).mean(axis=(1, 3))
        img = img*occ[..., None]
    return np.clip(img, 0, 255).astype(np.uint8), dict(size=size, s=s/ss, ox=ox/ss, oy=oy/ss,
                                                      bbox=[float(x0), float(x1), float(y0), float(y1)])

def write_ppm(path, img):
    h, w, _ = img.shape
    with open(path, 'wb') as f:
        f.write(b'P6\n%d %d\n255\n' % (w, h)); f.write(img.tobytes())

def main():
    stl, outdir = sys.argv[1], sys.argv[2]
    size = int(sys.argv[3]) if len(sys.argv) > 3 else 600
    kv = {}
    for a in sys.argv[4:]:
        if a.startswith('--') and '=' in a:
            k, v = a[2:].split('=', 1); kv[k] = v
    os.makedirs(outdir, exist_ok=True)
    c1 = hexcol(kv.get('col1', 'cfc9bc'))
    meshes = [(read_stl(stl), c1)]
    for n in (2, 3, 4):
        if kv.get('mesh%d' % n):
            meshes.append((read_stl(kv['mesh%d' % n]), hexcol(kv.get('col%d' % n, 'f4f2ec'))))
    views = []
    for spec in kv.get('views', 'A:38:26;B:0:0;C:270:0;D:218:22').split(';'):
        nm, yw, pt = spec.split(':')
        views.append((nm, float(yw), float(pt)))
    meta = {}
    for name, yaw, pitch in views:
        img, m = render(meshes, yaw, pitch, size, fit_first=(kv.get('fit') == 'mesh1'), kv=kv)
        p = os.path.join(outdir, 'view-%s.ppm' % name)
        write_ppm(p, img)
        m.update(yaw=yaw, pitch=pitch, file=p)
        meta[name] = m
    json.dump(meta, open(os.path.join(outdir, 'render-meta.json'), 'w'))
    print('rendered', list(meta))

main()
