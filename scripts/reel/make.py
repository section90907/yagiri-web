#!/usr/bin/env python3
"""Instagram リール(縦 1080×1920・24秒・30fps)を、content/reels.json の台本から作る。開発用の道具(サイトのビルドには使わない)。

使い方: python3 scripts/reel/make.py <slug> <音源(mp3/wav)> [出力フォルダ(既定 ./out)]
        → <出力フォルダ>/<slug>_reel.mp4
形: 2026-11 の「未来年表」のリールと同じ。黒地 #0A0A0A、上下に細い線、中央に言葉(灰・白・金)、下に注記、最後にロゴ(public/images/logo-dark.webp)と
    「20歳未満の飲酒は法律で禁止されています」。音は、音源の audio_start 秒から24秒を使い、-14 LUFS に整え、audio_fadeout の区間でフェードアウトする。
    ロゴの赤い矢は、場面の arrow 区間で、左から飛んできて刺さる(尾を引いて飛び、刺さったあと、矢じりが少し震える)。その時刻に、風切り音(whoosh)と、刺さる音(thunk)を、合成して重ねる。
必要なもの: Python3 + Pillow + numpy、ffmpeg、書体 Noto Sans JP(taplist-pdf の make.py が ~/.cache/yagiri-taplist/ へ取る)と DejaVu Serif Bold。
★音源はリポジトリに入れない。商用利用の可否は、使うサービスのプランの規約で確認する。
★言葉は、記事の本文にあることだけを使う(推測や、出典のないことは書かない)。
"""
import sys, os, json, math, wave, subprocess, tempfile, shutil
import numpy as np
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


def build_scene(sc, logo_img, notice_font, logo_full=None):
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
        if 'arrow' not in sc and logo_full is not None: logo_img = logo_full   # 矢のアニメーションが無い場面は、矢つきのロゴをそのまま使う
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



# ---- 矢(ロゴの赤い矢)のアニメーションと、効果音 ----------------------------------------------
ARROW_RED = (212, 55, 28)
# ロゴ画像(1200×620)の中の矢: 線は y=285〜287、x=20〜1135、矢じりは x=1135〜1177(高さ ±13)
A_X0, A_X1, A_Y, A_HEAD, A_HALF = 20, 1177, 286, 42, 13
SR = 48000


def logo_without_arrow(logo):
    """ロゴから赤い矢だけを消す(矢は、アニメーションで描き直す)。"""
    im = logo.copy(); ImageDraw.Draw(im).rectangle([0, 268, logo.width, 304], fill=BG)
    return im


def draw_arrow(img, scale, ox, oy, t, fly, alpha):
    """矢を、画面(img)に描く。fly=[飛び始め, 刺さる時刻]。飛んでいるあいだは尾を引き、刺さったあとは、矢じりが減衰しながら震える。"""
    if alpha <= 0 or t < fly[0]: return
    ss = 3  # 描画は3倍で行って縮める(線が荒れないように)
    y = oy + A_Y * scale
    end = ox + A_X1 * scale
    start = -60.0
    p = (t - fly[0]) / (fly[1] - fly[0])
    if p < 1:
        tip = start + (end - start) * (p ** 2.2)          # だんだん速くなる
        tail = max(start, tip - 0.55 * W * (0.4 + 0.6 * p))   # 飛ぶほど、尾が長くなる
        settle = 0.0
    else:
        d = t - fly[1]
        tip = end + 7 * math.exp(-9 * d) * math.sin(2 * math.pi * 15 * d)  # 刺さった反動の震え
        settle = ease(d / 0.35)
        tail = (1 - settle) * max(start, end - 0.55 * W) + settle * (ox + A_X0 * scale)  # 尾が、元の線の長さに戻る
    th = 3 * scale * (1 + (1 - settle) * 1.6)
    x0 = int(max(0, min(tail, tip)) - 40); x1 = int(min(W, max(tail, tip) + 60))
    if x1 <= x0: return
    bw, bh = (x1 - x0), int(th * 6 + A_HALF * scale * 2 + 40)
    by = int(y - bh / 2)
    m = Image.new('L', (bw * ss, bh * ss), 0); d_ = ImageDraw.Draw(m)
    cy = (y - by) * ss
    d_.rectangle([(tail - x0) * ss, cy - th * ss / 2, (tip - x0) * ss, cy + th * ss / 2], fill=255)
    hl, hh = A_HEAD * scale * ss, A_HALF * scale * ss
    d_.polygon([((tip - x0) * ss + 1, cy), ((tip - x0) * ss - hl, cy - hh), ((tip - x0) * ss - hl, cy + hh)], fill=255)
    m = m.resize((bw, bh), Image.LANCZOS)
    if p < 1:  # 尾を、後ろへ向けて薄くする
        grad = np.linspace(0.0, 1.0, bw)[None, :]
        lo = max(0, (tail - x0) / bw); hi = max(lo + 1e-3, (tip - x0) / bw)
        g = np.clip((np.linspace(0, 1, bw)[None, :] - lo) / (hi - lo), 0, 1) ** 1.5
        m = Image.fromarray((np.array(m).astype(float) * np.maximum(g, 0.0)).astype(np.uint8))
    m = m.point(lut(alpha))
    flash = max(0.0, 1 - (t - fly[1]) / 0.12) if t >= fly[1] else 0.0   # 刺さった瞬間だけ、少し明るく
    col = tuple(int(c + (255 - c) * 0.45 * flash) for c in ARROW_RED)
    img.paste(Image.new('RGB', m.size, col), (x0, by), m)


def whoosh(dur, rng):
    """風切り音。雑音を、帯域を上へ動かしながら通す(左から右へ飛ぶので、定位も左から右へ)。"""
    n = int(dur * SR); x = rng.standard_normal(n); t = np.linspace(0, 1, n)
    fc = 500 * (9000 / 500) ** (t ** 1.5)
    def lp(sig, f):
        a = 1 - np.exp(-2 * np.pi * f / SR); y = np.zeros_like(sig); acc = 0.0
        for i in range(len(sig)):
            acc += a[i] * (sig[i] - acc); y[i] = acc
        return y
    band = lp(x, fc) - lp(x, fc * 0.3)
    env = (t ** 1.4) * ((1 - t) ** 0.35); env /= env.max()
    mono = band * env; mono /= np.abs(mono).max()
    pan = t  # 0=左 1=右
    return np.stack([mono * np.sqrt(1 - pan), mono * np.sqrt(pan)], axis=1)


def thunk(rng):
    """矢が刺さる音。低い「ドン」と、木の硬い「コッ」。"""
    n = int(0.45 * SR); t = np.arange(n) / SR
    f = 52 + 120 * np.exp(-t * 28); ph = 2 * np.pi * np.cumsum(f) / SR
    body = np.sin(ph) * np.exp(-t * 11)
    click = rng.standard_normal(n) * np.exp(-t * 900); click = np.diff(click, prepend=0)
    knock = np.sin(2 * np.pi * 420 * t) * np.exp(-t * 45) * 0.35
    mono = body + 0.5 * click / (np.abs(click).max() + 1e-9) + knock
    mono /= np.abs(mono).max()
    return np.stack([mono, mono], axis=1)


def sfx_track(events):
    """events: [(時刻, 種類, ゲイン)]。24秒ぶんの効果音(ステレオ)を作る。"""
    rng = np.random.default_rng(7); out = np.zeros((int(TOTAL * SR) + SR, 2))
    for t, kind, g in events:
        s = whoosh(0.35, rng) if kind == 'whoosh' else thunk(rng)
        i = int(t * SR); out[i:i + len(s)] += s * g * 0.8
    return out[:int(TOTAL * SR)]


def write_wav(path, arr):
    pk = np.abs(arr).max()
    if pk > 0.98: arr = arr / pk * 0.98
    with wave.open(path, 'wb') as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((arr * 32767).astype('<i2').tobytes())


def ease(x):
    x = max(0.0, min(1.0, x)); return x * x * (3 - 2 * x)


def main():
    slug, audio = sys.argv[1], sys.argv[2]
    out = sys.argv[3] if len(sys.argv) > 3 else './out'
    spec = json.load(open(os.path.join(ROOT, 'content', 'reels.json'), encoding='utf-8'))[slug]
    logo_full = Image.open(os.path.join(ROOT, 'public', 'images', 'logo-dark.webp')).convert('RGB')
    logo = logo_without_arrow(logo_full)
    foot_f1, foot_f2 = noto(32, 350), noto(29, 350)
    foot1 = mask_of(spec['footer'][0], foot_f1); foot2 = mask_of(spec['footer'][1], foot_f2)
    scenes = [(sc, build_scene(sc, logo, None, logo_full)) for sc in spec['scenes'] if 'outro_clip' not in sc]
    os.makedirs(out, exist_ok=True)
    tmp = tempfile.mkdtemp()
    global TOTAL
    TOTAL = max(sc['t'][1] for sc in spec['scenes'])
    n = int(round(TOTAL * FPS))
    clip_sc = next((sc for sc in spec['scenes'] if 'outro_clip' in sc), None)
    chrome_end = [sc['t'][0] for sc in spec['scenes'] if sc.get('endcard') or 'outro_clip' in sc][0]
    clip_frames = None
    if clip_sc:   # 動画クリップを、30fps の静止画に開いておく(最後の clip_fade 秒は、背景色へ沈める)
        os.makedirs(f'{tmp}/clip', exist_ok=True)
        cpath = os.path.join(ROOT, clip_sc['outro_clip'])
        subprocess.run(['ffmpeg', '-hide_banner', '-v', 'error', '-y', '-ss', str(clip_sc.get('clip_from', 0)), '-t', str(clip_sc['clip_len']), '-i', cpath,
                        '-vf', f'fps={FPS},scale={W}:{H}:flags=lanczos', f'{tmp}/clip/c%05d.png'], check=True)
        clip_frames = sorted(os.listdir(f'{tmp}/clip'))
    arrows = []   # (場面, 倍率, 画像の左上x, 左上y, 飛ぶ区間, ゲイン)
    for sc in spec['scenes']:
        if 'arrow' not in sc: continue
        scale = 0.667 if sc.get('endcard') else sc['logo']
        top = 623 if sc.get('endcard') else 430
        arrows.append((sc, scale, W / 2 - logo.width * scale / 2, top, sc['arrow'], sc.get('arrow_gain', 1.0)))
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
        if clip_sc and t >= clip_sc['t'][0]:
            k = int((t - clip_sc['t'][0]) * FPS)
            if k < len(clip_frames):
                img = Image.open(f'{tmp}/clip/{clip_frames[k]}').convert('RGB')
                left = (clip_sc['t'][0] + clip_sc['clip_len']) - t
                if left < clip_sc.get('clip_fade', 0.5):
                    img = Image.blend(Image.new('RGB', (W, H), BG), img, max(0.0, left / clip_sc.get('clip_fade', 0.5)))
        for sc, items in scenes:
            s0, s1 = sc['t']
            if not (s0 <= t < s1 + 0.01): continue
            out_a = 1 - ease((t - (s1 - 0.3)) / 0.3) if not sc.get('endcard') else 1 - ease((t - (TOTAL - 0.6)) / 0.5)
            for it in items:
                a = ease((t - it.appear) / 0.45) * out_a
                draw_item(img, it, a, drift=(1 - ease((t - it.appear) / 0.45)) * 14)
        for sc, scale, ox, oy, fly, g in arrows:
            s0, s1 = sc['t']
            if not (s0 <= t < s1 + 0.01): continue
            out_a = 1 - ease((t - (s1 - 0.3)) / 0.3) if not sc.get('endcard') else 1 - ease((t - (TOTAL - 0.6)) / 0.5)
            draw_arrow(img, scale, ox, oy, t, fly, out_a)
        img.save(f'{tmp}/f{i:05d}.png')
    # 音: audio_start 秒から24秒を切り出す。フェードインと、台本の audio_fadeout の区間でのフェードアウト、2パスの -14 LUFS
    st = spec.get('audio_start', 0)
    fo = spec.get('audio_fadeout', [TOTAL - 1.8, TOTAL])
    cut = f'{tmp}/cut.wav'
    subprocess.run(['ffmpeg', '-hide_banner', '-v', 'error', '-y', '-ss', str(st), '-t', str(TOTAL), '-i', audio, '-af', f'afade=t=in:st=0:d=0.5,afade=t=out:st={fo[0]}:d={fo[1] - fo[0]}:curve=qsin', cut], check=True)
    r = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-i', cut, '-af', 'loudnorm=I=-14:TP=-1.5:LRA=7:print_format=json', '-f', 'null', '-'], capture_output=True, text=True).stderr
    m = json.loads(r[r.index('{', r.rindex('Parsed_loudnorm')):r.rindex('}') + 1]) if '{' in r else {}
    af = f"loudnorm=I=-14:TP=-1.5:LRA=7:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true"
    bgm0 = f'{tmp}/bgm0.wav'
    subprocess.run(['ffmpeg', '-hide_banner', '-v', 'error', '-y', '-i', cut, '-af', af, '-ar', '48000', bgm0], check=True)
    # 効果音(矢の風切りと、刺さる音)。BGM の上に重ねて、天井で抑える
    events = []
    for sc, scale, ox, oy, fly, g in arrows:
        events += [(fly[0] - 0.02, 'whoosh', g), (fly[1], 'thunk', g)]
    write_wav(f'{tmp}/sfx.wav', sfx_track(events))
    bgm = f'{tmp}/bgm.wav'
    inputs = ['-i', bgm0, '-i', f'{tmp}/sfx.wav']; chain = '[0:a][1:a]'; cnt = 2
    if clip_sc:   # 動画クリップの音(風切りと、刺さる音)を、場面の開始時刻に重ねる
        inputs += ['-ss', str(clip_sc.get('clip_from', 0)), '-t', str(clip_sc['clip_len']), '-i', os.path.join(ROOT, clip_sc['outro_clip'])]
        d_ms = int(clip_sc['t'][0] * 1000)
        chain = f"[2:a]aformat=sample_rates=48000:channel_layouts=stereo,afade=t=out:st={clip_sc['clip_len'] - 0.3}:d=0.3,adelay={d_ms}|{d_ms}[c];[0:a][1:a][c]"; cnt = 3
    subprocess.run(['ffmpeg', '-hide_banner', '-v', 'error', '-y'] + inputs + ['-filter_complex',
                    f'{chain}amix=inputs={cnt}:normalize=0:duration=first,alimiter=limit=0.8:level=disabled', '-ar', '48000', bgm], check=True)
    dest = os.path.join(out, f'{slug}_reel.mp4')
    subprocess.run(['ffmpeg', '-hide_banner', '-v', 'error', '-y', '-framerate', str(FPS), '-i', f'{tmp}/f%05d.png', '-i', bgm, '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '18', '-preset', 'medium', '-r', str(FPS),
                    '-c:a', 'aac', '-b:a', '192k', '-shortest', '-movflags', '+faststart', dest], check=True)
    for t in (2.0, 5.5, 9.5, 13.0, 17.0, 20.5, 22.0):
        if int(t * FPS) >= n: continue
        shutil.copy(f'{tmp}/f{int(t * FPS):05d}.png', os.path.join(out, f'{slug}_reel_{t}s.png'))
    shutil.rmtree(tmp)
    print('できました:', dest)


if __name__ == '__main__':
    main()
