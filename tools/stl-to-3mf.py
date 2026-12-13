#!/usr/bin/env python3
"""stl-to-3mf.py — 把多个 STL 合成一个多件 3MF（MakerWorld/BambuStudio 可打开）
用法: stl-to-3mf.py out.3mf 名称=part.stl ... [--gap 8] [--title 标题]
每个 STL 一个 object，按网格排在 256x256 板上。
"""
import argparse, os, struct, zipfile, sys

HEAD = '''<?xml version="1.0" encoding="UTF-8"?>
<model unit="millimeter" xml:lang="zh-CN" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">
 <metadata name="Title">{title}</metadata>
 <metadata name="Application">maker-3mf-writer</metadata>
 <resources>
{objects}
 </resources>
 <build>
{items}
 </build>
</model>'''


def read_stl(path):
    with open(path, 'rb') as f:
        data = f.read()
    if data[:5] == b'solid' and b'facet' in data[:200]:
        verts, tris = [], []
        cur = []
        for line in data.decode('ascii', 'ignore').splitlines():
            p = line.split()
            if p[:1] == ['vertex']:
                cur.append((float(p[1]), float(p[2]), float(p[3])))
                if len(cur) == 3:
                    verts.extend(cur); tris.append((len(verts)-3, len(verts)-2, len(verts)-1)); cur = []
        return verts, tris
    n = struct.unpack('<I', data[80:84])[0]
    verts, tris = [], []
    off = 84
    for _ in range(n):
        vals = struct.unpack('<12fH', data[off:off+50]); off += 50
        base = len(verts)
        verts.extend([vals[3:6], vals[6:9], vals[9:12]])
        tris.append((base, base+1, base+2))
    return [tuple(map(float, v)) for v in verts], tris


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('-o', '--out', required=True)
    ap.add_argument('--gap', type=float, default=8.0)
    ap.add_argument('--plate', type=float, default=256.0)
    ap.add_argument('--title', default='design')
    ap.add_argument('items', nargs='+', help='名称=路径')
    a = ap.parse_args()
    objs, items, metas = [], [], []
    x = 0.0; y = 0.0; row_h = 0.0
    for i, it in enumerate(a.items, start=1):
        name, path = it.split('=', 1)
        vs, ts = read_stl(path)
        xs = [v[0] for v in vs]; ys = [v[1] for v in vs]; zs = [v[2] for v in vs]
        w = max(xs) - min(xs); d = max(ys) - min(ys)
        if x + w > a.plate:
            x = 0.0; y += row_h + a.gap; row_h = 0.0
        dx = x - min(xs); dy = y - min(ys); dz = -min(zs)
        verts = ''.join('<vertex x="%.4f" y="%.4f" z="%.4f"/>' % (v[0]+dx, v[1]+dy, v[2]+dz) for v in vs)
        tris = ''.join('<triangle v1="%d" v2="%d" v3="%d"/>' % t for t in ts)
        objs.append('  <object id="%d" type="model" name="%s"><mesh><vertices>%s</vertices><triangles>%s</triangles></mesh></object>' % (i, name, verts, tris))
        items.append('  <item objectid="%d"/>' % i)
        metas.append('%s: %.1f x %.1f x %.1f mm' % (name, w, d, max(zs)-min(zs)))
        x += w + a.gap
        row_h = max(row_h, d)
    model = HEAD.format(title=a.title, objects='\n'.join(objs), items='\n'.join(items))
    ct = '<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>'
    rels = '<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>'
    os.makedirs(os.path.dirname(a.out) or '.', exist_ok=True)
    with zipfile.ZipFile(a.out, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', ct)
        z.writestr('_rels/.rels', rels)
        z.writestr('3D/3dmodel.model', model)
    print('OK', a.out, os.path.getsize(a.out), 'bytes,', len(objs), 'objects')
    for m in metas:
        print('  ', m)


if __name__ == '__main__':
    main()

