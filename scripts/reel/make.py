#!/usr/bin/env python3
"""Instagram リール(縦 1080×1920・24秒・30fps)を、content/reels.json の台本から作る。開発用の道具(サイトのビルドには使わない)。

使い方: python3 scripts/reel/make.py <slug> <音源(mp3/wav)> [出力フォルダ(既定 ./out)]
        → <出力フォルダ>/<slug>_reel.mp4
形: 2026-11 の「未来年表」のリールと同じ。黒地 #0A0A0A、上下に細い線、中央に言葉(灰・白・金)、下に注記、最後にロゴ(public/images/logo-dark.webp)と
    「20歳未満の飲酒は法律で禁止されています」。音は、音源の audio_start 秒から24秒を使い、フェードと -14 LUFS に整える。
必要なもの: Python3 + Pillow + numpy、ffmpeg、書体 Noto Sans JP(taplist-pdf の make.py が ~/.cache/yagiri-taplist/ へ取る)と DejaVu Serif Bold。
★音源はリポジトリに入れない。商用利用の可否は、使うサービスのプランの規約で確認する。
★言葉は、記事の本文にあることだけを使う(推測や、出典のないことは書かない)。
"""
import sys, os, json, subprocess, tempfile, shutil
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
W, H, FPS, TOTAL = 1080, 1920, 30, 24.0
BG = (10, 10, 10)
COL = {'gray': (191, 183, 175), 'white': (241, 235, 227), 'gold': (196, 164, 108)}
HAIR = (68, 55, 41)
FOOT = (189, 183, 177)
NOTE = (153, 153, 153)
NOTO = os.path.expanduser('~/.cache/yagiri-taplist/NotoSansJP.ttf')
SERIF = '/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf'
MAXW = 880


def noto(size, wght=350):
    f = ImageFont.truetype(NOTO, size)
    f.set_variation_by_axes([wght])
    return f


def mask_of(text, font):
    """文字を、白(255)の透明度マスクにする。"""
    l, t, r, b = font.getbbox(text)
    m = Image.new('L', (r - l + 8, b - t + 8), 0)
    ImageDraw.Draw(m).text((4 - l, 4 - t), text, font=font, fill=255)
    return m


def fit(text, size, kind='noto'):
    """幅が MAXW に収まるまで、書体を小さくする。"""
    while True:
        font = noto(size) if kind == 'noto' else ImageFont.truetype(SERIF, size)
        m = mask_of(text, font)
        if m.width <= MAXW or size <= 24:
            return m
        size -= 2


class Item:
    """1つの要素(文字・ロゴ)。マスクと色と位置と、現れる時刻を持つ。"""
    def __init__(self, mask, color, cx, top, appear, rgb_img=None):
        self.mask, self.color, self.rgb = mask, color, rgb_img
        self.x = int(cx - mask.width / 2); self.y = int(top); self.appear = appear


def stack(lines, y_center, pitch_k=1.75):
    """行を縦に並べて、全体の中心が y_center になるようにする。lines: [(mask, color)]"""
    pitches = [0]
    for i in range(1, len(lines)):
        pitches.append(max(lines[i][0].height, lines[i - 1][0].height) * 0.0 + (lines[i - 1][0].height + lines[i][0].height) / 2 * pitch_k - (lines[i - 1][0].height + lines[i][0].height) / 2 + (lines[i - 1][0].height + lines[i][0].height) / 2)
    tops = []; y = 0
    for i, (m, c) in enumerate(lines):
        if i: y += pitches[i] + 8
        tops.append(y)
    total = tops[-1] + lines[-1][0].height
    base = y_center - total / 2
    return [base + t for t in tops]


def build_scene(sc, logo_img, notice_font):
    items = []; t0 = sc['t'][0]
    if sc.get('endcard'):
        sw = int(logo_img.width * 0.667); sh = int(logo_img.height * 0.667)
        lg = logo_img.resize((sw, sh), Image.LANCZOS)
        items.append(Item(Image.new('L', lg.size, 255), None, W / 2, 623, t0 + 0.1, lg))
        m = mask_of('20歳未満の飲酒は法律で禁止されています', noto(28, 350))
        items.append(Item(m, NOTE, W / 2, 1466, t0 + 0.9))
        return items
    if 'title' in sc:
        parts = [(fit(sc['title'], 170, 'serif'), COL['gold']), (fit(sc['sub'], 64), COL['white']),
                 (fit(sc['small1'], 54, 'serif'), COL['white']), (fit(sc['small2'], 46), (98, 97, 94))]
        gaps = [0, 70, 150, 70]
        y = 596; tops = []
        for i, (m, c) in enumerate(parts):
            if i: y += gaps[i]
            tops.append(y); y += m.height
        shift = 860 - (tops[0] + y) / 2
        for i, ((m, c), top) in enumerate(zip(parts, tops)):
            items.append(Item(m, c, W / 2, top + shift, t0 + 0.1 + i * 0.5))
        return items
    if 'cta' in sc:
        lg = logo_img.resize((int(logo_img.width * sc['logo']), int(logo_img.height * sc['logo'])), Image.LANCZOS)
        items.append(Item(Image.new('L', lg.size, 255), None, W / 2, 430, t0 + 0.1, lg))
        ms = [(fit(t, s), COL[c]) for t, c, s in sc['cta']]
        y = 975
        for i, (m, c) in enumerate(ms):
            items.append(Item(m, c, W / 2, y, t0 + 0.7 + i * 0.5)); y += m.height + 46
        return items
    ms = [(fit(t, s), COL[c]) for t, c, s in sc['lines']]
    total = sum(m.height for m, c in ms) + 70 * (len(ms) - 1)
    y = 860 - total / 2
    for i, (m, c) in enumerate(ms):
        items.append(Item(m, c, W / 2, y, t0 + 0.1 + i * 0.5)); y += m.height + 70
    return items


def lut(a):
    return [int(v * a) for v in range(256)]


def draw_item(img, it, a, drift=0):
    if a <= 0: return
    pos = (it.x, int(it.y + drift))
    if it.rgb is not None:
        base = it.rgb.copy(); m = Image.new('L', base.size, int(255 * a))
        img.paste(base, pos, m)
    else:
        img.paste(Image.new('RGB', it.mask.size, it.color), pos, it.mask.point(lut(a)))


def ease(x):
    x = max(0.0, min(1.0, x)); return x * x * (3 - 2 * x)


def main():
    slug, audio = sys.argv[1], sys.argv[2]
    out = sys.argv[3] if len(sys.argv) > 3 else './out'
    spec = json.load(open(os.path.join(ROOT, 'content', 'reels.json'), encoding='utf-8'))[slug]
    logo = Image.open(os.path.join(ROOT, 'public', 'images', 'logo-dark.webp')).convert('RGB')
    foot_f1, foot_f2 = noto(32, 350), noto(29, 350)
    foot1 = mask_of(spec['footer'][0], foot_f1); foot2 = mask_of(spec['footer'][1], foot_f2)
    scenes = [(sc, build_scene(sc, logo, None)) for sc in spec['scenes']]
    os.makedirs(out, exist_ok=True)
    tmp = tempfile.mkdtemp()
    n = int(TOTAL * FPS)
    chrome_end = [sc['t'][0] for sc in spec['scenes'] if sc.get('endcard')][0]
    for i in range(n):
        t = i / FPS
        img = Image.new('RGB', (W, H), BG)
        # 上下の細い線と注記(最後のロゴの場面では消える)
        ca = ease(t / 0.4) * (1 - ease((t - (chrome_end - 0.4)) / 0.3))
        if ca > 0:
            d = ImageDraw.Draw(img)
            c = tuple(int(BG[k] + (HAIR[k] - BG[k]) * ca) for k in range(3))
            d.rectangle([90, 150, 989, 151], fill=c); d.rectangle([90, 1670, 989, 1671], fill=c)
            img.paste(Image.new('RGB', foot1.size, FOOT), (int(W / 2 - foot1.width / 2), 1703), foot1.point(lut(ca)))
            img.paste(Image.new('RGB', foot2.size, FOOT), (int(W / 2 - foot2.width / 2), 1753), foot2.point(lut(ca)))
        for sc, items in scenes:
            s0, s1 = sc['t']
            if not (s0 <= t < s1 + 0.01): continue
            out_a = 1 - ease((t - (s1 - 0.3)) / 0.3) if not sc.get('endcard') else 1 - ease((t - (TOTAL - 0.6)) / 0.5)
            for it in items:
                a = ease((t - it.appear) / 0.45) * out_a
                draw_item(img, it, a, drift=(1 - ease((t - it.appear) / 0.45)) * 14)
        img.save(f'{tmp}/f{i:05d}.png')
    # 音: audio_start 秒から24秒。フェードと、2パスの -14 LUFS
    st = spec.get('audio_start', 0)
    cut = f'{tmp}/cut.wav'
    subprocess.run(['ffmpeg', '-hide_banner', '-v', 'error', '-y', '-ss', str(st), '-t', str(TOTAL), '-i', audio, '-af', f'afade=t=in:st=0:d=0.5,afade=t=out:st={TOTAL - 1.8}:d=1.8', cut], check=True)
    r = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-i', cut, '-af', 'loudnorm=I=-14:TP=-1.5:LRA=7:print_format=json', '-f', 'null', '-'], capture_output=True, text=True).stderr
    m = json.loads(r[r.index('{', r.rindex('Parsed_loudnorm')):r.rindex('}') + 1]) if '{' in r else {}
    af = f"loudnorm=I=-14:TP=-1.5:LRA=7:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true"
    bgm = f'{tmp}/bgm.wav'
    subprocess.run(['ffmpeg', '-hide_banner', '-v', 'error', '-y', '-i', cut, '-af', af, '-ar', '48000', bgm], check=True)
    dest = os.path.join(out, f'{slug}_reel.mp4')
    subprocess.run(['ffmpeg', '-hide_banner', '-v', 'error', '-y', '-framerate', str(FPS), '-i', f'{tmp}/f%05d.png', '-i', bgm, '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '18', '-preset', 'medium', '-r', str(FPS),
                    '-c:a', 'aac', '-b:a', '192k', '-shortest', '-movflags', '+faststart', dest], check=True)
    for t in (2.0, 5.5, 9.5, 13.0, 17.0, 22.0):
        shutil.copy(f'{tmp}/f{int(t * FPS):05d}.png', os.path.join(out, f'{slug}_reel_{t}s.png'))
    shutil.rmtree(tmp)
    print('できました:', dest)


if __name__ == '__main__':
    main()
