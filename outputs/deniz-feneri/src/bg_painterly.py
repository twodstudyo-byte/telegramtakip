# -*- coding: utf-8 -*-
"""
Arka plan katmani.

Oncelik: assets/bg/ altinda AI ile uretilmis gorsel varsa (bg1_room.png vb.)
onu kullanir; yoksa asagidaki detayli boyama (painterly) proseduru ile
2x supersample gece-illustrasyonu uretir. AI gorseller buraya
konuldugu anda render otomatik onlara gecer - kompozisyon ayni kalir.

Nano Banana promptlari: nano_banana_promptlari.txt (kota/kredi acilinca)
mevcut nano-banana-proje/generate_image.py ile uretilebilir.
"""
import math
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

W, H = 1080, 1920
S = 2  # supersample


def vgrad(w, h, top, bottom):
    col = np.zeros((h, 1, 3), dtype=np.uint8)
    for c in range(3):
        col[:, 0, c] = np.linspace(top[c], bottom[c], h).astype(np.uint8)
    return Image.fromarray(np.repeat(col, w, axis=1), "RGB").convert("RGBA")


def glow(w, h, color, amax):
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx, cy = w // 2, h // 2
    rmax = min(w, h) // 2
    for r in range(rmax, 0, -max(2, rmax // 28)):
        a = int(amax * (1 - r / rmax) ** 1.6)
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color + (a,))
    return img


def grain(img, amount=7, seed=9):
    rng = np.random.default_rng(seed)
    arr = np.asarray(img.convert("RGB")).astype(np.int16)
    noise = rng.normal(0, amount, arr.shape[:2])[..., None]
    arr = np.clip(arr + noise, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, "RGB").convert("RGBA")


def vignette(img, strength=0.42):
    w, h = img.size
    mask = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(mask)
    d.ellipse([-int(w * .28), -int(h * .22), int(w * 1.28), int(h * 1.22)], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(min(w, h) // 6))
    black = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    dark = Image.alpha_composite(img.convert("RGBA"), Image.new("RGBA", (w, h), (0, 0, 0, int(255 * strength))))
    return Image.composite(img.convert("RGBA"), dark, mask)


def finish(img, seed=9):
    img = img.convert("RGBA").resize((W, H), Image.LANCZOS)
    img = vignette(img)
    return grain(img, 6, seed)


def brush_streaks(d, box, n, color, seed, alpha_max=16, len_range=(40, 190)):
    rng = np.random.default_rng(seed)
    x0, y0, x1, y1 = [v * S for v in box]
    for _ in range(n):
        x = rng.uniform(x0, x1)
        y = rng.uniform(y0, y1)
        ln = rng.uniform(len_range[0], len_range[1]) * S
        a = int(rng.uniform(6, alpha_max))
        d.line([(x, y), (x + ln, y + rng.uniform(-3, 3) * S)], fill=color + (a,), width=int(rng.uniform(2, 5) * S))


def rain_streaks(d, box, n, seed, slant=-26):
    rng = np.random.default_rng(seed)
    x0, y0, x1, y1 = [v * S for v in box]
    for _ in range(n):
        x = rng.uniform(x0, x1)
        y = rng.uniform(y0, y1)
        ln = rng.uniform(26, 90) * S
        a = int(rng.uniform(45, 140))
        d.line([(x, y), (x + slant * S * ln / (90 * S), y + ln)], fill=(190, 220, 245, a), width=max(1, S))


def droplets(d, box, n, seed):
    rng = np.random.default_rng(seed)
    x0, y0, x1, y1 = [v * S for v in box]
    for _ in range(n):
        x = rng.uniform(x0, x1)
        y = rng.uniform(y0, y1)
        r = rng.uniform(2.5, 7) * S
        d.ellipse([x - r, y - r * 1.25, x + r, y + r * 1.25], outline=(200, 228, 250, 150), width=S)
        d.ellipse([x - r * .35, y - r * .6, x + r * .3, y + r * .05], fill=(235, 248, 255, 170))


def code_lines(d, box, seed, palette=((110, 190, 215), (125, 205, 170), (220, 180, 115), (155, 165, 230)), amax=190):
    rng = np.random.default_rng(seed)
    x0, y0, x1, y1 = [v * S for v in box]
    y = y0
    while y < y1 - 10 * S:
        x = x0 + rng.uniform(0, 34) * S
        while x < x1 - 44 * S:
            ln = rng.uniform(20, 96) * S
            col = palette[rng.integers(0, len(palette))]
            d.rounded_rectangle([x, y, x + ln, y + 6 * S], radius=3 * S, fill=col + (int(rng.uniform(amax * .45, amax)),))
            x += ln + rng.uniform(12, 30) * S
        y += 16 * S


def paste_sky(base, box):
    x0, y0, x1, y1 = box
    sky = vgrad((x1 - x0) * S, (y1 - y0) * S, (12, 24, 52), (34, 62, 98))
    base.alpha_composite(sky, (x0 * S, y0 * S))
    return base


def buildings(d, base_y, seed, color, lit_prob=0.16, x_range=(-20, W + 20)):
    rng = np.random.default_rng(seed)
    x = x_range[0]
    while x < x_range[1]:
        bw = rng.uniform(90, 210)
        bh = rng.uniform(120, 340)
        d.rectangle([x * S, (base_y - bh) * S, (x + bw) * S, base_y * S], fill=color + (235,))
        for _ in range(int(bw * bh / 3000)):
            wx = x + rng.uniform(8, bw - 12)
            wy = base_y - bh + rng.uniform(10, bh - 16)
            if rng.random() < lit_prob:
                d.rectangle([wx * S, wy * S, (wx + 6) * S, (wy + 9) * S], fill=(255, 196, 110, 170))
            else:
                d.rectangle([wx * S, wy * S, (wx + 6) * S, (wy + 9) * S], fill=(90, 120, 160, 45))
        x += bw + rng.uniform(4, 26)


def bg_room():
    img = vgrad(W * S, 1260 * S, (40, 56, 74), (22, 30, 42)).convert("RGBA")
    full = vgrad(W * S, H * S, (34, 48, 64), (16, 22, 30))
    full.alpha_composite(img, (0, 0))
    img = full
    d = ImageDraw.Draw(img, "RGBA")
    for x in range(200, W, 300):
        d.line([(x * S, 0), (x * S, 1260 * S)], fill=(0, 0, 0, 60), width=2 * S)
    brush_streaks(d, (0, 0, W, 1260), 70, (255, 255, 255), seed=1, alpha_max=10)
    brush_streaks(d, (0, 0, W, 1260), 60, (0, 0, 0), seed=2, alpha_max=14)
    # floor (visible left/bottom, desk will cover right part)
    img.alpha_composite(vgrad(W * S, (H - 1240) * S, (60, 44, 32), (30, 21, 16)), (0, 1240 * S))
    d = ImageDraw.Draw(img, "RGBA")
    for y in range(1330, H, 92):
        d.line([(0, y * S), (W * S, y * S)], fill=(18, 12, 8, 140), width=2 * S)
    for x in range(160, W, 250):
        d.line([(x * S, 1240 * S), ((x - 110) * S, H * S)], fill=(18, 12, 8, 70), width=2 * S)
    brush_streaks(d, (0, 1240, 420, H), 40, (210, 170, 120), seed=3, alpha_max=12)
    # rug oval bottom-left
    d.ellipse([40 * S, 1660 * S, 520 * S, 1900 * S], fill=(52, 34, 40, 160))
    d.ellipse([80 * S, 1690 * S, 480 * S, 1870 * S], outline=(120, 84, 84, 120), width=3 * S)
    d.ellipse([150 * S, 1730 * S, 410 * S, 1830 * S], outline=(100, 72, 76, 100), width=2 * S)
    # BIG window left
    img = paste_sky(img, (36, 170, 500, 1180))
    d = ImageDraw.Draw(img, "RGBA")
    g = glow(280 * S, 280 * S, (210, 228, 250), 120)
    img.alpha_composite(g, (300 * S, 180 * S))
    d = ImageDraw.Draw(img, "RGBA")
    d.ellipse([368 * S, 232 * S, 432 * S, 296 * S], fill=(228, 238, 248, 235))
    d.ellipse([356 * S, 224 * S, 420 * S, 288 * S], fill=(16, 30, 58, 255))
    buildings(d, 1180, seed=4, color=(22, 34, 56), x_range=(36, 500))
    # street lamp outside bottom-left of window
    d.line([(118 * S, 1180 * S), (118 * S, 930 * S)], fill=(12, 16, 24, 255), width=6 * S)
    d.line([(118 * S, 930 * S), (190 * S, 920 * S)], fill=(12, 16, 24, 255), width=6 * S)
    g = glow(320 * S, 320 * S, (150, 198, 255), 170)
    img.alpha_composite(g, (55 * S, 800 * S))
    d = ImageDraw.Draw(img, "RGBA")
    d.ellipse([178 * S, 912 * S, 210 * S, 944 * S], fill=(205, 232, 255, 255))
    rain_streaks(d, (50, 190, 490, 1170), 150, seed=5)
    droplets(d, (50, 190, 490, 1170), 70, seed=6)
    d.rounded_rectangle([36 * S, 170 * S, 500 * S, 1180 * S], radius=12 * S, outline=(16, 14, 12, 255), width=14 * S)
    d.line([(268 * S, 170 * S), (268 * S, 1180 * S)], fill=(16, 14, 12, 255), width=10 * S)
    d.line([(36 * S, 700 * S), (500 * S, 700 * S)], fill=(16, 14, 12, 255), width=10 * S)
    d.rectangle([24 * S, 1172 * S, 516 * S, 1202 * S], fill=(20, 17, 14, 255))
    # volumetric shaft
    shaft = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shaft)
    sd.polygon([(480 * S, 420 * S), (1020 * S, 1240 * S), (620 * S, 1340 * S), (330 * S, 760 * S)], fill=(150, 195, 240, 30))
    img.alpha_composite(shaft.filter(ImageFilter.GaussianBlur(16 * S)))
    d = ImageDraw.Draw(img, "RGBA")
    # shelves upper right (bigger)
    rng = np.random.default_rng(8)
    for sy in (320, 478):
        d.rectangle([588 * S, sy * S, 1042 * S, (sy + 16) * S], fill=(38, 27, 19, 255))
        d.rectangle([588 * S, (sy + 16) * S, 1042 * S, (sy + 22) * S], fill=(20, 14, 10, 255))
        x = 606
        while x < 1000:
            bw = rng.uniform(20, 40)
            bh = rng.uniform(88, 132)
            col = (int(rng.uniform(70, 140)), int(rng.uniform(52, 105)), int(rng.uniform(58, 122)))
            d.rounded_rectangle([x * S, (sy - bh) * S, (x + bw) * S, sy * S], radius=3 * S, fill=col + (240,))
            d.line([(x * S, (sy - bh + 14) * S), ((x + bw) * S, (sy - bh + 14) * S)], fill=(255, 240, 200, 80), width=2 * S)
            d.line([((x + bw / 2)) * S, (sy - bh + 4) * S, ((x + bw / 2)) * S, (sy - 6) * S], fill=(0, 0, 0, 70), width=2 * S)
            x += bw + rng.uniform(4, 12) * S
    # plant on top shelf right end
    d.polygon([(980 * S, 250 * S), (1030 * S, 250 * S), (1022 * S, 318 * S), (988 * S, 318 * S)], fill=(140, 70, 50, 255))
    rngp = np.random.default_rng(9)
    for _ in range(9):
        ang = rngp.uniform(-.9, .9)
        ln = rngp.uniform(50, 95)
        x1 = 1005 + math.sin(ang) * ln
        y1 = 255 - math.cos(ang) * ln
        d.line([(1005 * S, 255 * S), (x1 * S, y1 * S)], fill=(70, 120, 80, 230), width=5 * S)
    # poster (bigger, abstract night hills + moon, no text)
    d.rounded_rectangle([600 * S, 545 * S, 1040 * S, 815 * S], radius=10 * S, fill=(18, 26, 38, 255), outline=(150, 130, 90, 200), width=5 * S)
    pg = vgrad(420 * S, 250 * S, (26, 48, 82), (58, 38, 72))
    img.alpha_composite(pg, (610 * S, 555 * S))
    d = ImageDraw.Draw(img, "RGBA")
    d.ellipse([800 * S, 585 * S, 884 * S, 669 * S], fill=(220, 186, 104, 210))
    d.polygon([(610 * S, 805 * S), (740 * S, 675 * S), (870 * S, 755 * S), (1040 * S, 680 * S), (1040 * S, 805 * S)], fill=(10, 16, 28, 225))
    d.polygon([(610 * S, 805 * S), (820 * S, 730 * S), (1040 * S, 790 * S), (1040 * S, 805 * S)], fill=(16, 24, 40, 255))
    # chair back (center, behind character, edges peek out)
    d.rounded_rectangle([330 * S, 1120 * S, 760 * S, 1460 * S], radius=70 * S, fill=(21, 23, 29, 255), outline=(64, 76, 92, 170), width=4 * S)
    d.rounded_rectangle([372 * S, 1162 * S, 718 * S, 1420 * S], radius=52 * S, outline=(74, 88, 104, 130), width=3 * S)
    d.line([(545 * S, 1162 * S), (545 * S, 1420 * S)], fill=(64, 76, 92, 120), width=3 * S)
    # desk: top surface (low, seated framing) + front face to bottom of frame
    d.polygon([(140 * S, 1460 * S), (1080 * S, 1360 * S), (1080 * S, 1660 * S), (90 * S, 1540 * S)], fill=(78, 57, 40, 255))
    d.polygon([(90 * S, 1540 * S), (1080 * S, 1660 * S), (1080 * S, 1920 * S), (90 * S, 1920 * S)], fill=(44, 32, 23, 255))
    d.line([(90 * S, 1540 * S), (1080 * S, 1660 * S)], fill=(150, 116, 82, 200), width=5 * S)
    for i in range(22):
        y = 1380 + i * 12
        x0 = 120 + (1540 - y) * .1
        d.line([(x0 * S, y * S), (1080 * S, (y - 90) * S)], fill=(46, 33, 22, int(36 + (i % 5) * 12)), width=2 * S)
    brush_streaks(d, (120, 1380, 1080, 1560), 30, (255, 214, 160), seed=13, alpha_max=10, len_range=(60, 240))
    # monitors (big)
    for (mx0, my0, mx1, my1) in [(578, 1030, 908, 1290), (858, 1000, 1078, 1240)]:
        d.rounded_rectangle([mx0 * S, my0 * S, mx1 * S, my1 * S], radius=12 * S, fill=(10, 12, 16, 255))
        scr = vgrad((mx1 - mx0 - 18) * S, (my1 - my0 - 18) * S, (20, 44, 58), (12, 27, 40))
        img.alpha_composite(scr, ((mx0 + 9) * S, (my0 + 9) * S))
        d = ImageDraw.Draw(img, "RGBA")
        code_lines(d, (mx0 + 24, my0 + 28, mx1 - 22, my1 - 24), seed=int(mx0))
        d.polygon([((mx0 + mx1) // 2 - 16) * S, my1 * S, ((mx0 + mx1) // 2 + 16) * S, my1 * S,
                   ((mx0 + mx1) // 2 + 52) * S, (my1 + 92) * S, ((mx0 + mx1) // 2 - 52) * S, (my1 + 92) * S], fill=(14, 16, 20, 255))
        d.ellipse([((mx0 + mx1) // 2 - 66) * S, (my1 + 74) * S, ((mx0 + mx1) // 2 + 66) * S, (my1 + 100) * S], fill=(20, 14, 10, 140))
        d.ellipse([((mx0 + mx1) // 2 - 5) * S, (my1 - 12) * S, ((mx0 + mx1) // 2 + 5) * S, (my1 - 2) * S], fill=(140, 220, 240, 200))
    g = glow(680 * S, 460 * S, (110, 200, 230), 42)
    img.alpha_composite(g, (520 * S, 900 * S))
    d = ImageDraw.Draw(img, "RGBA")
    # warm lamp pool right desk
    g = glow(520 * S, 260 * S, (255, 188, 110), 80)
    img.alpha_composite(g, (600 * S, 1300 * S))
    d = ImageDraw.Draw(img, "RGBA")
    # keyboard on desk
    d.rounded_rectangle([556 * S, 1340 * S, 930 * S, 1428 * S], radius=12 * S, fill=(22, 24, 28, 255), outline=(84, 96, 110, 170), width=3 * S)
    rng2 = np.random.default_rng(12)
    for ky in range(1356, 1416, 16):
        for kx in range(572, 914, 24):
            d.rounded_rectangle([kx * S, ky * S, (kx + 16) * S, (ky + 10) * S], radius=3 * S, fill=(96, 110, 126, int(rng2.uniform(130, 210))))
    # mug
    d.rounded_rectangle([968 * S, 1256 * S, 1034 * S, 1344 * S], radius=10 * S, fill=(156, 56, 50, 255))
    d.ellipse([968 * S, 1256 * S, 1034 * S, 1276 * S], fill=(62, 36, 24, 255))
    d.arc([1026 * S, 1274 * S, 1072 * S, 1326 * S], start=-80, end=90, fill=(156, 56, 50, 255), width=7 * S)
    d.line([(984 * S, 1284 * S), (1018 * S, 1284 * S)], fill=(255, 220, 190, 120), width=3 * S)
    # desk lamp far right back
    d.line([(1046 * S, 1340 * S), (1020 * S, 1150 * S)], fill=(24, 24, 28, 255), width=8 * S)
    d.polygon([(962 * S, 1160 * S), (1078 * S, 1160 * S), (1048 * S, 1066 * S), (990 * S, 1066 * S)], fill=(30, 32, 38, 255))
    g = glow(360 * S, 360 * S, (255, 200, 120), 115)
    img.alpha_composite(g, (850 * S, 1030 * S))
    d = ImageDraw.Draw(img, "RGBA")
    # cables from monitors to desk
    for pts in [[(740, 1290), (720, 1370), (770, 1440), (830, 1500)], [(960, 1240), (950, 1330), (985, 1430)]]:
        d.line([(x * S, y * S) for x, y in pts], fill=(8, 8, 10, 210), width=5 * S, joint="curve")
    # dust motes in shaft
    rng3 = np.random.default_rng(21)
    for _ in range(110):
        x = rng3.uniform(320, 1000)
        y = rng3.uniform(420, 1400)
        r = rng3.uniform(1.2, 2.8)
        d.ellipse([(x - r) * S, (y - r) * S, (x + r) * S, (y + r) * S], fill=(220, 235, 250, int(rng3.uniform(40, 120))))
    return finish(img, seed=31)


def bg_desk():
    img = vgrad(W * S, H * S, (20, 30, 42), (10, 14, 20))
    # soft blurred monitors background (low contrast, heavy blur)
    band = Image.new("RGBA", img.size, (0, 0, 0, 0))
    bd = ImageDraw.Draw(band)
    bd.rounded_rectangle([70 * S, 250 * S, 500 * S, 640 * S], radius=16 * S, fill=(26, 62, 78, 210))
    bd.rounded_rectangle([540 * S, 200 * S, 1010 * S, 580 * S], radius=16 * S, fill=(20, 52, 68, 210))
    code_lines(bd, (100, 290, 470, 610), seed=41, amax=110)
    code_lines(bd, (570, 240, 980, 550), seed=42, amax=110)
    rng = np.random.default_rng(43)
    for _ in range(14):
        x, y = rng.uniform(0, W), rng.uniform(120, 700)
        r = rng.uniform(12, 40)
        col = (255, 196, 110) if rng.random() < .4 else (150, 198, 255)
        bd.ellipse([(x - r) * S, (y - r) * S, (x + r) * S, (y + r) * S], fill=col + (int(rng.uniform(28, 70)),))
    img.alpha_composite(band.filter(ImageFilter.GaussianBlur(16 * S)))
    d = ImageDraw.Draw(img, "RGBA")
    d.rectangle([0, 0, 320 * S, 64 * S], fill=(14, 13, 12, 255))
    rain_streaks(d, (20, 90, 300, 680), 34, seed=44)
    # desk surface from y1080
    img.alpha_composite(vgrad(W * S, (H - 1060) * S, (78, 58, 42), (38, 28, 20)), (0, 1060 * S))
    d = ImageDraw.Draw(img, "RGBA")
    d.line([(0, 1062 * S), (W * S, 1062 * S)], fill=(170, 132, 96, 160), width=4 * S)
    for i in range(58):
        y = 1100 + i * 14
        d.line([(0, y * S), (W * S, (y - 24) * S)], fill=(46, 33, 22, int(30 + (i % 6) * 10)), width=2 * S)
    brush_streaks(d, (0, 1080, W, 1500), 24, (255, 214, 160), seed=45, alpha_max=6, len_range=(80, 300))
    brush_streaks(d, (0, 1080, W, 1500), 34, (0, 0, 0), seed=46, alpha_max=12, len_range=(80, 300))
    g = glow(760 * S, 330 * S, (110, 200, 232), 52)
    img.alpha_composite(g, (40 * S, 1010 * S))
    g = glow(720 * S, 320 * S, (255, 188, 110), 66)
    img.alpha_composite(g, (440 * S, 1030 * S))
    d = ImageDraw.Draw(img, "RGBA")
    # notebook small, muted, cropped at left edge
    nb = Image.new("RGBA", (300 * S, 210 * S), (0, 0, 0, 0))
    nd = ImageDraw.Draw(nb)
    nd.rounded_rectangle([0, 0, 300 * S, 210 * S], radius=10 * S, fill=(122, 114, 98, 255))
    nd.rectangle([0, 0, 26 * S, 210 * S], fill=(120, 64, 54, 255))
    for yy in range(34 * S, 192 * S, 22 * S):
        nd.line([(44 * S, yy), (278 * S, yy)], fill=(110, 118, 136, 110), width=2 * S)
    nb = nb.rotate(-9, resample=Image.BICUBIC, expand=True).filter(ImageFilter.GaussianBlur(1 * S))
    img.alpha_composite(nb, (-130 * S, 1330 * S))
    d = ImageDraw.Draw(img, "RGBA")
    d.line([(190 * S, 1430 * S), (320 * S, 1385 * S)], fill=(34, 34, 42, 255), width=8 * S)
    d.polygon([(320 * S, 1385 * S), (342 * S, 1377 * S), (328 * S, 1400 * S)], fill=(170, 170, 182, 255))
    # coffee ring stain right
    d.ellipse([880 * S, 1240 * S, 980 * S, 1340 * S], outline=(52, 36, 24, 130), width=5 * S)
    # near foreground DOF band
    band2 = Image.new("RGBA", img.size, (0, 0, 0, 0))
    b2 = ImageDraw.Draw(band2)
    b2.rectangle([0, 1660 * S, W * S, H * S], fill=(0, 0, 0, 110))
    img.alpha_composite(band2.filter(ImageFilter.GaussianBlur(28 * S)))
    return finish(img, seed=32)


def bg_window():
    img = paste_sky(vgrad(W * S, H * S, (16, 26, 46), (10, 16, 28)), (0, 0, W, H))
    d = ImageDraw.Draw(img, "RGBA")
    buildings(d, 1080, seed=51, color=(44, 64, 94), lit_prob=0.2)
    buildings(d, 1180, seed=52, color=(20, 30, 50), lit_prob=0.14)
    img.alpha_composite(vgrad(W * S, (H - 1120) * S, (22, 30, 42), (8, 10, 16)), (0, 1120 * S))
    d = ImageDraw.Draw(img, "RGBA")
    rng = np.random.default_rng(53)
    for _ in range(30):
        x = rng.uniform(40, W - 40)
        y = rng.uniform(1160, 1820)
        ln = rng.uniform(14, 74)
        col = (255, 196, 110) if rng.random() < .45 else (150, 198, 255)
        d.line([(x * S, y * S), (x * S + rng.uniform(-5, 5) * S, (y + ln) * S)], fill=col + (int(rng.uniform(14, 42)),), width=int(rng.uniform(2, 4) * S))
    d.line([(540 * S, 1520 * S), (540 * S, 770 * S)], fill=(10, 12, 18, 255), width=9 * S)
    d.line([(540 * S, 770 * S), (612 * S, 752 * S)], fill=(10, 12, 18, 255), width=8 * S)
    g = glow(640 * S, 640 * S, (150, 198, 255), 145)
    img.alpha_composite(g, (320 * S, 470 * S))
    g = glow(230 * S, 230 * S, (220, 240, 255), 195)
    img.alpha_composite(g, (500 * S, 660 * S))
    d = ImageDraw.Draw(img, "RGBA")
    d.ellipse([594 * S, 740 * S, 634 * S, 772 * S], fill=(225, 242, 255, 255))
    g = glow(250 * S, 480 * S, (140, 190, 240), 72)
    img.alpha_composite(g, (425 * S, 1180 * S))
    d = ImageDraw.Draw(img, "RGBA")
    fog = Image.new("RGBA", img.size, (0, 0, 0, 0))
    fd = ImageDraw.Draw(fog)
    for fy, fa in [(980, 52), (1120, 80)]:
        fd.rectangle([0, fy * S, W * S, (fy + 130) * S], fill=(160, 190, 225, fa))
    img.alpha_composite(fog.filter(ImageFilter.GaussianBlur(24 * S)))
    d = ImageDraw.Draw(img, "RGBA")
    rain_streaks(d, (0, 0, W, H), 200, seed=54)
    droplets(d, (0, 0, W, H), 120, seed=55)
    if True:
        fr = 46
        d.rectangle([0, 0, W * S, fr * S], fill=(14, 13, 12, 255))
        d.rectangle([0, (H - fr) * S, W * S, H * S], fill=(14, 13, 12, 255))
        d.rectangle([0, 0, fr * S, H * S], fill=(14, 13, 12, 255))
        d.rectangle([(W - fr) * S, 0, W * S, H * S], fill=(14, 13, 12, 255))
        d.line([(540 * S, 0), (540 * S, H * S)], fill=(14, 13, 12, 255), width=10 * S)
        d.line([(0, 660 * S), (W * S, 660 * S)], fill=(14, 13, 12, 255), width=10 * S)
    return finish(img, seed=33)


def bg_door():
    img = vgrad(W * S, H * S, (30, 38, 52), (16, 20, 28))
    img.alpha_composite(vgrad(W * S, (H - 1260) * S, (42, 34, 28), (18, 14, 11)), (0, 1260 * S))
    d = ImageDraw.Draw(img, "RGBA")
    for y in range(1340, H, 96):
        d.line([(0, y * S), (W * S, y * S)], fill=(10, 8, 6, 150), width=2 * S)
    brush_streaks(d, (0, 0, W, 1260), 60, (255, 255, 255), seed=61, alpha_max=9)
    brush_streaks(d, (0, 1260, W, H), 40, (190, 170, 140), seed=63, alpha_max=10)
    # door with wood grain + panels
    d.rounded_rectangle([280 * S, 200 * S, 800 * S, 1320 * S], radius=14 * S, fill=(48, 35, 27, 255), outline=(18, 12, 8, 255), width=7 * S)
    # vertical grain clipped to door
    grain_layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(grain_layer)
    rng = np.random.default_rng(64)
    for _ in range(70):
        x = rng.uniform(300, 780)
        y0 = rng.uniform(210, 700)
        ln = rng.uniform(180, 620)
        col = (30, 20, 13) if rng.random() < .55 else (96, 72, 48)
        gd.line([(x * S, y0 * S), ((x + rng.uniform(-6, 6)) * S, (y0 + ln) * S)], fill=col + (int(rng.uniform(40, 110)),), width=int(rng.uniform(2, 5) * S))
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([286 * S, 206 * S, 794 * S, 1314 * S], radius=12 * S, fill=255)
    img.paste(Image.alpha_composite(img, grain_layer), (0, 0), mask)
    d = ImageDraw.Draw(img, "RGBA")
    # left light / right shade on door
    shade = Image.new("RGBA", img.size, (0, 0, 0, 0))
    shd = ImageDraw.Draw(shade)
    shd.rectangle([600 * S, 200 * S, 800 * S, 1320 * S], fill=(0, 0, 0, 66))
    shd.rectangle([280 * S, 200 * S, 360 * S, 1320 * S], fill=(255, 220, 170, 26))
    img.alpha_composite(shade.filter(ImageFilter.GaussianBlur(10 * S)))
    d = ImageDraw.Draw(img, "RGBA")
    for (x0, y0, x1, y1) in [(350, 280, 730, 700), (350, 770, 730, 1210)]:
        d.rounded_rectangle([x0 * S, y0 * S, x1 * S, y1 * S], radius=14 * S, fill=(54, 40, 30, 255), outline=(30, 21, 14, 255), width=5 * S)
        d.rounded_rectangle([(x0 + 16) * S, (y0 + 16) * S, (x1 - 16) * S, (y1 - 16) * S], radius=10 * S, outline=(124, 96, 64, 150), width=3 * S)
        d.line([(x0 * S, (y1 - 4) * S), (x1 * S, (y1 - 4) * S)], fill=(0, 0, 0, 90), width=4 * S)
    # hinges right
    for hy in (360, 760, 1140):
        d.rectangle([792 * S, hy * S, 812 * S, (hy + 56) * S], fill=(90, 86, 84, 255))
    # knob brass
    d.ellipse([702 * S, 786 * S, 746 * S, 830 * S], fill=(206, 168, 88, 255), outline=(112, 86, 38, 255), width=3 * S)
    d.ellipse([714 * S, 794 * S, 730 * S, 810 * S], fill=(246, 220, 160, 255))
    # kick plate
    d.rectangle([330 * S, 1248 * S, 750 * S, 1300 * S], fill=(96, 92, 88, 230))
    d.line([(330 * S, 1252 * S), (750 * S, 1252 * S)], fill=(190, 186, 180, 180), width=3 * S)
    # light under door (strong)
    d.rectangle([312 * S, 1314 * S, 768 * S, 1342 * S], fill=(255, 220, 150, 255))
    g = glow(720 * S, 280 * S, (255, 196, 116), 130)
    img.alpha_composite(g, (185 * S, 1190 * S))
    d = ImageDraw.Draw(img, "RGBA")
    sheen = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sdd = ImageDraw.Draw(sheen)
    sdd.polygon([(330 * S, 1342 * S), (750 * S, 1342 * S), (940 * S, 1820 * S), (150 * S, 1820 * S)], fill=(255, 205, 130, 30))
    img.alpha_composite(sheen.filter(ImageFilter.GaussianBlur(14 * S)))
    d = ImageDraw.Draw(img, "RGBA")
    # AGENTS 4.3: duz perspektifli tas basamak (kapi esigi) - silindir illuzyonu yok
    d.polygon([(285 * S, 1302 * S), (795 * S, 1302 * S), (832 * S, 1368 * S), (248 * S, 1368 * S)], fill=(96, 94, 90, 255))
    d.polygon([(285 * S, 1302 * S), (795 * S, 1302 * S), (808 * S, 1322 * S), (272 * S, 1322 * S)], fill=(140, 136, 128, 255))
    d.line([(248 * S, 1368 * S), (832 * S, 1368 * S)], fill=(52, 50, 46, 255), width=4 * S)
    for sx in range(330, 780, 92):
        d.line([(sx * S, 1314 * S), ((sx - 14) * S, 1360 * S)], fill=(68, 66, 62, 130), width=2 * S)
    d.polygon([(248 * S, 1368 * S), (832 * S, 1368 * S), (862 * S, 1394 * S), (218 * S, 1394 * S)], fill=(0, 0, 0, 95))
    # basik islak ayak izleri (duz lekeler; silindir/halka yok)
    for i in range(6):
        fy = 1432 + i * 80
        fx = 545 + (48 if i % 2 else -48) + (i * 11 if i % 2 else -i * 11)
        fw = 36 + i * 7
        fh = max(10, int(fw * 0.36))
        d.ellipse([(fx - fw // 2) * S, (fy - fh // 2) * S, (fx + fw // 2) * S, (fy + fh // 2) * S], fill=(22, 28, 38, 165))
        d.arc([(fx - fw // 2 + 4) * S, (fy - fh // 2) * S, (fx + fw // 2 - 4) * S, (fy + fh // 2) * S],
              start=195, end=345, fill=(170, 200, 230, 65), width=2 * S)
    # coat rack left (thicker, rim-lit)
    d.line([(140 * S, 1520 * S), (140 * S, 520 * S)], fill=(22, 16, 12, 255), width=11 * S)
    d.line([(140 * S, 1520 * S), (140 * S, 520 * S)], fill=(120, 140, 165, 90), width=3 * S)
    for hx, hy in [(140, 545), (96, 585), (184, 585)]:
        d.line([(140 * S, 600 * S), (hx * S, hy * S)], fill=(22, 16, 12, 255), width=8 * S)
    d.polygon([(104 * S, 605 * S), (176 * S, 605 * S), (198 * S, 1030 * S), (86 * S, 1030 * S)], fill=(25, 27, 35, 255))
    d.polygon([(140 * S, 605 * S), (176 * S, 605 * S), (198 * S, 1030 * S), (158 * S, 1030 * S)], fill=(40, 44, 56, 210))
    d.line([(152 * S, 620 * S), (142 * S, 1010 * S)], fill=(150, 175, 205, 120), width=4 * S)
    d.ellipse([112 * S, 1495 * S, 168 * S, 1530 * S], fill=(22, 16, 12, 255))
    # shoes bottom-left
    for sx in (70, 195):
        d.rounded_rectangle([sx * S, 1510 * S, (sx + 108) * S, 1578 * S], radius=20 * S, fill=(32, 27, 25, 255))
        d.ellipse([sx * S, 1490 * S, (sx + 66) * S, 1542 * S], fill=(40, 34, 30, 255))
        d.line([(sx * S, 1568 * S), ((sx + 108) * S, 1568 * S)], fill=(140, 140, 145, 160), width=4 * S)
    # picture frame right (bigger)
    d.rounded_rectangle([848 * S, 350 * S, 1028 * S, 620 * S], radius=10 * S, fill=(20, 24, 30, 255), outline=(150, 128, 88, 210), width=5 * S)
    d.ellipse([916 * S, 408 * S, 972 * S, 464 * S], fill=(168, 176, 168, 200))
    d.polygon([(856 * S, 612 * S), (928 * S, 492 * S), (990 * S, 552 * S), (1020 * S, 612 * S)], fill=(64, 80, 74, 210))
    g = glow(520 * S, 900 * S, (120, 170, 230), 38)
    img.alpha_composite(g, (-230 * S, 320 * S))
    return finish(img, seed=34)


BUILDERS = {"bg1_room": bg_room, "bg2_desk": bg_desk, "bg3_window": bg_window, "bg4_door": bg_door}


def find_ai_bg(name, bg_dir):
    for ext in (".png", ".jpg", ".jpeg", ".webp"):
        p = os.path.join(bg_dir, name + ext)
        if os.path.exists(p) and os.path.getsize(p) > 8000:
            return p
    return None


def cover(img, w=W, h=H):
    img = img.convert("RGBA")
    scale = max(w / img.width, h / img.height)
    nw, nh = int(img.width * scale + .5), int(img.height * scale + .5)
    img = img.resize((nw, nh), Image.LANCZOS)
    x0, y0 = (nw - w) // 2, (nh - h) // 2
    return img.crop((x0, y0, x0 + w, y0 + h))


def get_bg(name, bg_dir):
    ai = find_ai_bg(name, bg_dir)
    if ai:
        return cover(Image.open(ai)), "ai:" + os.path.basename(ai)
    return BUILDERS[name](), "painterly"


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    here = os.path.dirname(os.path.abspath(__file__))
    bg_dir = os.path.join(os.path.dirname(here), "assets", "bg")
    os.makedirs(bg_dir, exist_ok=True)
    thumbs = []
    for name, fn in BUILDERS.items():
        im = fn()
        out = os.path.join(bg_dir, f"painterly_{name}.png")
        im.convert("RGB").save(out)
        print("saved", out, im.size)
        thumbs.append(im.resize((270, 480)))
    sheet = Image.new("RGB", (270 * 4, 480), (0, 0, 0))
    for i, th in enumerate(thumbs):
        sheet.paste(th.convert("RGB"), (i * 270, 0))
    sheet.save(os.path.join(bg_dir, "painterly_contact.jpg"), quality=90)
    print("contact saved")
