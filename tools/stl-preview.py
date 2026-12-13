#!/usr/bin/env python3
"""STL 技术预览版式: 复用 stl-render-np.py 的正交渲染 + 尺寸标注 + 规格/使用示意
用法: python3 tools/stl-preview.py <stl> <out.png> --meta <render-meta.json> --title .. --sub .. --spec "a;b;c"
"""
import json, math, os, sys
from PIL import Image, ImageDraw, ImageFont

F_LAT = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
F_CJK = '/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf'
INK = (30, 30, 34)
GREY = (105, 105, 112)
LIGHT = (208, 204, 196)
ACC = (196, 92, 66)

def _f(sz):
    return ImageFont.truetype(F_LAT, sz), ImageFont.truetype(F_CJK, sz)

def text(dr, xy, s, sz, fill=INK):
    fl, fc = _f(sz); x, y = xy
    for ch in s:
        f = fl if ord(ch) < 0x2E80 else fc
        dr.text((x, y), ch, font=f, fill=fill)
        x += dr.textlength(ch, font=f)
    return x

def tlen(dr, s, sz):
    fl, fc = _f(sz)
    return sum(dr.textlength(ch, font=fl if ord(ch) < 0x2E80 else fc) for ch in s)

def rot(p, yaw, pitch):
    x, y, z = p
    a, b = math.radians(yaw), math.radians(pitch)
    x, y = x*math.cos(a)-y*math.sin(a), x*math.sin(a)+y*math.cos(a)
    y, z = y*math.cos(b)-z*math.sin(b), y*math.sin(b)+z*math.cos(b)
    return (x, y, z)

def dim(dr, p1, p2, label, sz=16, color=(72, 72, 78), tick=5):
    x1, y1 = p1; x2, y2 = p2
    dr.line([x1, y1, x2, y2], fill=color, width=1)
    for (x, y) in (p1, p2):
        dr.line([x-tick, y+tick, x+tick, y-tick], fill=color, width=1)
        dr.line([x-tick, y-tick, x+tick, y+tick], fill=color, width=1)
    mx, my = (x1+x2)/2, (y1+y2)/2
    tw = tlen(dr, label, sz)
    dr.rectangle([mx-tw/2-4, my-sz/2-4, mx+tw/2+4, my+sz/2+4], fill=(252, 251, 248))
    text(dr, (mx-tw/2, my-sz/2-3), label, sz, color)

def schematic(dr, box, W, D, BASE_T, LIP_T, LIP_H, SLOT, LEAN, BACK_T, BACK_H):
    """侧视使用示意: 支架剖面 + 75° 手机虚线 + 关键尺寸"""
    x0, y0, w, h = box
    s = min(w/(D*1.16), (h-46)/(BASE_T + 150.0*math.cos(math.radians(LEAN)) + 10))
    def P(y, z):  # 模型(y,z) -> 画布
        return (x0 + 24 + y*s, y0 + h - 22 - z*s)
    TAN = math.tan(math.radians(LEAN))
    prof = [(0, 0), (D, 0), (D, BASE_T), (LIP_T, BASE_T)]
    prof += [(LIP_T, LIP_H), (0, LIP_H)]
    body = [(0, 0), (D, 0), (D, BASE_T),
            (LIP_T + SLOT + BACK_T, BASE_T), (LIP_T + SLOT + BACK_T, BASE_T),
            (LIP_T + SLOT, BASE_T)]
    # 底座 + 前挡墙
    dr.polygon([P(y, z) for (y, z) in [(0, 0), (D, 0), (D, BASE_T), (LIP_T, BASE_T), (LIP_T, LIP_H), (0, LIP_H)]],
               fill=(226, 222, 212), outline=(120, 118, 112))
    # 靠背
    yb = LIP_T + SLOT
    back = [(yb, BASE_T), (yb + (BACK_H-BASE_T)*TAN, BACK_H),
            (yb + (BACK_H-BASE_T)*TAN + BACK_T, BACK_H), (yb + BACK_T, BASE_T)]
    dr.polygon([P(y, z) for (y, z) in back], fill=(214, 209, 198), outline=(120, 118, 112))
    # 手机 (厚 12, 长 150, 贴靠背, 15° 后倾)
    PH_T, PH_L = 12.0, 150.0
    ov = Image.new('RGBA', (w, h), (0, 0, 0, 0)); do = ImageDraw.Draw(ov)
    q = []
    for (t, l) in [(PH_T, 0), (0, 0), (0, PH_L), (PH_T, PH_L)]:
        yy = yb - t + l*TAN
        zz = BASE_T + l
        q.append(((P(yy, zz)[0]-x0), (P(yy, zz)[1]-y0)))
    do.polygon(q, fill=(70, 120, 165, 46), outline=(60, 100, 140, 210))
    mask = Image.new('L', (w, h), 0)
    ImageDraw.Draw(mask).rectangle([0, 0, w, h], fill=255)
    dr._image.paste(ov, (x0, y0), Image.composite(ov.split()[3], mask, mask))
    # 角度弧 75°
    ox2, oy2 = P(yb, BASE_T)          # 夹角顶点: 靠背根/底座面
    r = 54
    dr.arc([ox2-r, oy2-r, ox2+r, oy2+r], start=285, end=360, fill=ACC, width=2)
    lab = P(yb + 26*math.sin(math.radians(37)), BASE_T + 26*math.cos(math.radians(37)))
    text(dr, (lab[0] + 6, lab[1] - 30), '%d°' % (90-LEAN), 14, ACC)
    # 槽 13mm 标注
    y1, y2 = P(LIP_T, BASE_T + 8), P(yb, BASE_T + 8)
    dim(dr, y1, y2, '%d' % round(SLOT), 13, ACC)
    return P

def main():
    args = sys.argv[1:]
    stl, out = args[0], args[1]
    kv = {}
    i = 2
    while i < len(args):
        if args[i].startswith('--'): kv[args[i][2:]] = args[i+1]; i += 2
        else: i += 1
    meta = json.load(open(kv['meta']))
    spec = [x for x in kv.get('spec', '').split(';') if x]
    dims = json.loads(kv.get('dims', '{}'))

    TW = 620; M = 48; GAP = 30; RW = 430
    CANW = M + TW*2 + GAP + RW + M
    CANH = 132 + TW*2 + 44 + 34
    sheet = Image.new('RGB', (CANW, CANH), (249, 248, 245))
    dr = ImageDraw.Draw(sheet)
    dr._image = sheet
    text(dr, (M, 26), kv.get('title', 'STL'), 34, INK)
    if kv.get('sub'): text(dr, (M, 74), kv['sub'], 17, GREY)
    dr.line([M, 112, CANW-M, 112], fill=LIGHT, width=1)

    tiles = [('A', '透视 3/4'), ('B', '正视 · 前挡墙/出线缺口'), ('C', '侧视 · 75° 靠背 / 14mm 槽'), ('D', '后视 3/4 · 加强筋/配重后缘')]
    if kv.get('labels'):
        lab = dict(x.split(':', 1) for x in kv['labels'].split(';'))
        tiles = [(k, lab.get(k, n)) for k, n in tiles]
    for k, (key, name) in enumerate(tiles):
        cx = M + (k % 2)*(TW+GAP)
        cy = 132 + (k//2)*(TW+44)
        m = meta[key]
        img = Image.open(m['file']).convert('RGB')
        sheet.paste(img, (cx, cy+22))
        dr.rectangle([cx, cy+22, cx+TW, cy+22+TW], outline=(214, 210, 200), width=1)
        text(dr, (cx, cy - 1), name, 18, (58, 58, 62))
        s, ox, oy = m['s'], m['ox'], m['oy']
        def SP(p):
            q = rot(p, m['yaw'], m['pitch'])
            return (cx + q[0]*s + ox, cy + 22 + oy - q[2]*s)
        lo = SP((0, 0, 0)); hi = SP((0, 0, 0))
        pts = [SP((-46, 0, 0)), SP((46, 0, 0)), SP((0, 0, 0)), SP((0, 96, 0)),
               SP((0, 0, 105)), SP((-46, 96, 0)), SP((46, 96, 0)), SP((0, 96, 105))]
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
        xmin, xmax, ymin, ymax = min(xs), max(xs), min(ys), max(ys)
        if key == 'B':
            yb = min(ymax + 26, cy + 22 + TW - 16)
            dim(dr, (SP((-46, 0, 0))[0], yb), (SP((46, 0, 0))[0], yb), '%d' % round(dims.get('w', 92)))
            xr = min(xmax + 30, cx + TW - 8)
            dim(dr, (xr, SP((0, 0, 0))[1]), (xr, SP((0, 0, float(dims.get('h', 105))))[1]), '%d' % round(dims.get('h', 105)))
        if key == 'B' and kv.get('gap'):
            g = float(kv['gap'])
            dim(dr, (SP((-g/2, 0, 0))[0], yb - 0), (SP((g/2, 0, 0))[0], yb - 0), '%d' % round(g), 13, ACC)
        if key == 'C':
            yb = min(ymax + 26, cy + 22 + TW - 16)
            dim(dr, (SP((0, 0, 0))[0], yb), (SP((0, float(dims.get('d', 96)), 0))[0], yb), '%d' % round(dims.get('d', 96)))
            xr = min(xmax + 30, cx + TW - 8)
            dim(dr, (xr, SP((0, 0, 0))[1]), (xr, SP((0, 0, float(dims.get('h', 105))))[1]), '%d' % round(dims.get('h', 105)))
        if key == 'D':
            yb = min(ymax + 26, cy + 22 + TW - 16)
            dim(dr, (SP((-46, 0, 0))[0], yb), (SP((46, 0, 0))[0], yb), '%d' % round(dims.get('w', 92)))

    rx = M + TW*2 + GAP
    if kv.get('schematic', 'phone') != 'none':
        text(dr, (rx, 132), '使用示意 / GAUGE', 18, (58, 58, 62))
        schematic(dr, (rx, 168, RW, 420), 92, 116, 6, 14, 34, 14, 15, 6, 105)
        sy = 604
    else:
        sy = 140
    text(dr, (rx, sy), '规格 / SPEC', 18, (58, 58, 62))
    for j, t in enumerate(spec):
        text(dr, (rx, sy + 32 + j*28), t, 16, (66, 66, 72))
    sheet.save(out)
    print(out, sheet.size)

main()
