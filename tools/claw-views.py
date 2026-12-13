"""件图拼版：claw-views.py v1.1（2026-12-13）—— 六视角（含仰视 30°，替掉没内容的俯视）
实测要点：相机相对打光(--relight=cam) 统一亮度；--fill=0.72 让件占七成宽；俯视格删掉（平板顶面天生空白）。
用法: claw-views.py <stl> -o out.png --title "..." --info "a｜b｜c"
视角: 正/仰视30/背/左/右/立体；底部单行参数条，不在图上叠字。
"""
import argparse, os, subprocess, sys
from PIL import Image, ImageDraw, ImageFont

NP = '/home/j/.openclaw/venvs/tts312/bin/python'
RENDER = '/home/j/openclaw-workspaces/maker/tools/stl-render-np.py'
FB = '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc'
FR = '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'
INK = (28, 32, 38); GREY = (110, 116, 124); BG = (250, 250, 247)

VIEWS = [('F', 0, 0, '正视'), ('U', 0, -32, '仰视 30°（看爪口）'), ('K', 180, -12, '背视 12°'),
         ('L', 270, 0, '左视'), ('R', 90, 0, '右视'), ('P', 35, -32, '立体仰视（看爪全貌）')]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('stl'); ap.add_argument('-o', required=True)
    ap.add_argument('--title', default=''); ap.add_argument('--info', default=''); ap.add_argument('--size', type=int, default=640)
    a = ap.parse_args()
    tmp = '/tmp/_clawviews'
    os.system('rm -rf ' + tmp)
    spec = ';'.join('%s:%d:%d' % (n, yw, pt) for n, yw, pt, _ in VIEWS)
    r = subprocess.run([NP, RENDER, a.stl, tmp, str(a.size), '--views=' + spec, '--col1=dfd9cd', '--relight=cam', '--amb=0.42', '--fill=0.72'],
                       capture_output=True, text=True)
    if r.returncode:
        print(r.stdout, r.stderr); sys.exit(1)
    ims = []
    for n, _, _, _ in VIEWS:
        im = Image.open(os.path.join(tmp, 'view-%s.ppm' % n)).convert('RGB')
        ims.append(im)
    w, h = ims[0].size
    pad, top, band = 10, 54, 92
    W = w * 3 + pad * 4
    H = top + (h + pad) * 2 + band
    sheet = Image.new('RGB', (W, H), BG); d = ImageDraw.Draw(sheet)
    fb = ImageFont.truetype(FB, 26); fr = ImageFont.truetype(FR, 24)
    if a.title:
        d.text((pad + 4, 14), a.title, font=ImageFont.truetype(FB, 30), fill=INK)
    for i, (n, yw, pt, lab) in enumerate(VIEWS):
        cx = pad + (i % 3) * (w + pad)
        cy = top + (i // 3) * (h + pad)
        sheet.paste(ims[i], (cx, cy))
        d.rectangle([cx, cy, cx + w, cy + h], outline=(222, 224, 228), width=1)
        d.text((cx + 10, cy + 8), lab, font=fb, fill=INK)
    by = top + (h + pad) * 2 + 8
    if a.info:
        d.text((pad + 4, by), a.info, font=fr, fill=GREY)
    sheet.save(a.o)
    print(a.o, sheet.size)


main()
