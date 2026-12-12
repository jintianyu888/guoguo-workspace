#!/usr/bin/env python3
# make-app-icons.py v1.0 (2026-12-12) —— 生成无文字、统一风格的两字 App 图标
# 输出: 512x512 PNG（RGBA，圆角深色底 + 彩色图形）
import math, os
from PIL import Image, ImageDraw

S = 2048          # 绘制尺寸（最后降采样到 512 得抗锯齿）
OUT = 512
R = 440           # 圆角半径

def base(bg1, bg2):
    im = Image.new('RGB', (S, S), bg1)
    d = ImageDraw.Draw(im)
    for y in range(S):
        t = y / (S - 1)
        c = tuple(int(bg1[i] + (bg2[i] - bg1[i]) * t) for i in range(3))
        d.line([(0, y), (S, y)], fill=c)
    mask = Image.new('L', (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=R, fill=255)
    out = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    out.paste(im, (0, 0), mask)
    # 内描边
    d2 = ImageDraw.Draw(out)
    d2.rounded_rectangle([26, 26, S - 27, S - 27], radius=R - 26, outline=(255, 255, 255, 26), width=6)
    return out

def hexagon(cx, cy, r, rot=0):
    return [(cx + r * math.cos(rot + i * math.pi / 3), cy + r * math.sin(rot + i * math.pi / 3)) for i in range(6)]

def lens(cx, cy, w, h, n=120):
    # 眼睛形：上下两条正弦弧
    top = [(cx - w + 2 * w * i / n, cy - h * math.sin(math.pi * i / n)) for i in range(n + 1)]
    bot = [(cx + w - 2 * w * i / n, cy + h * math.sin(math.pi * i / n)) for i in range(n + 1)]
    return top + bot

def flame(cx, cy, w, h):
    pts = []
    n = 90
    for i in range(n + 1):          # 右半边外轮廓
        t = i / n
        x = cx + w * math.sin(math.pi * t) * (0.45 + 0.55 * t)
        y = cy + h - 2 * h * t
        pts.append((x - (w * 0.25) * (1 - t) ** 2, y))
    for i in range(n + 1):          # 左半边
        t = 1 - i / n
        x = cx - w * math.sin(math.pi * t) * (0.45 + 0.55 * t)
        y = cy + h - 2 * h * t
        pts.append((x + (w * 0.25) * (1 - t) ** 2, y))
    return pts

def icon_eye():
    im = base((18, 40, 66), (8, 18, 34))
    d = ImageDraw.Draw(im)
    d.polygon(lens(S // 2, S // 2, 560, 340), fill=(232, 244, 255, 255))
    d.ellipse([S//2 - 210, S//2 - 210, S//2 + 210, S//2 + 210], fill=(56, 189, 248, 255))
    d.ellipse([S//2 - 110, S//2 - 110, S//2 + 110, S//2 + 110], fill=(10, 26, 46, 255))
    d.ellipse([S//2 + 40, S//2 - 150, S//2 + 130, S//2 - 60], fill=(255, 255, 255, 235))
    return im

def icon_core():
    im = base((26, 32, 44), (12, 16, 24))
    d = ImageDraw.Draw(im)
    d.polygon(hexagon(S//2, S//2, 470, math.pi/6), outline=(240, 168, 66, 255), width=64)
    d.polygon(hexagon(S//2, S//2, 250, math.pi/6), fill=(240, 168, 66, 255))
    d.polygon(hexagon(S//2, S//2, 120, math.pi/6), fill=(26, 32, 44, 255))
    for ang in (math.pi/2, math.pi/6 + math.pi/2, -math.pi/6 + math.pi/2):
        x1 = S//2 + 250 * math.cos(ang); y1 = S//2 + 250 * math.sin(ang)
        x2 = S//2 + 400 * math.cos(ang); y2 = S//2 + 400 * math.sin(ang)
        d.line([x1, y1, x2, y2], fill=(240, 168, 66, 255), width=56)
    return im

def icon_flame():
    im = base((56, 22, 18), (24, 10, 10))
    d = ImageDraw.Draw(im)
    d.polygon(flame(S//2, S//2, 430, 520), fill=(255, 122, 65, 255))
    d.polygon(flame(S//2, S//2 + 90, 210, 300), fill=(255, 214, 130, 255))
    return im

def icon_print():
    im = base((16, 34, 40), (8, 16, 22))
    d = ImageDraw.Draw(im)
    teal = (94, 234, 212, 255)
    # 三层堆叠
    for i, w in enumerate((520, 400, 280)):
        y = 1420 - i * 190
        d.rounded_rectangle([S//2 - w//2, y - 90, S//2 + w//2, y], radius=40, fill=teal if i == 0 else (94, 234, 212, 190 - i * 40))
    # 喷头
    d.polygon([(S//2 - 150, 900), (S//2 + 150, 900), (S//2 + 60, 1060), (S//2 - 60, 1060)], fill=(226, 250, 246, 255))
    d.rounded_rectangle([S//2 - 40, 800, S//2 + 40, 900], radius=16, fill=(226, 250, 246, 255))
    return im

ICONS = {'mingmou': icon_eye, 'guohe': icon_core, 'caipu': icon_flame, 'zaowu': icon_print}

def main(dest):
    os.makedirs(dest, exist_ok=True)
    for name, fn in ICONS.items():
        im = fn().resize((OUT, OUT), Image.LANCZOS)
        p = os.path.join(dest, name + '.png')
        im.save(p)
        print(p, os.path.getsize(p))

if __name__ == '__main__':
    import sys
    main(sys.argv[1] if len(sys.argv) > 1 else '.')
