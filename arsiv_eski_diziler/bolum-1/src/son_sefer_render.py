# -*- coding: utf-8 -*-
"""
SON SEFER: 04:12 - Bolum 1 renderer (1080x1920 @60fps, Pillow -> ffmpeg).

Kurallar (AGENTS.md):
  - ust guvenli 250px, alt guvenli 320px (altyazi bitis <=1600)
  - hizli kamera kesmeleri 2.5-3 sn; hicbir kadro 3 sn'den uzun hareketsiz degil
    (her karede kamera mikro-sarsintisi, floresan titremesi, pencere akisi)
  - ekran kararmasi YOK; gecisler dogrudan yeni aciya kesilir
  - final: karakter ust yarida, A/B kartlari 1150-1490, altyazi GIZLI
  - agiz senkronu: wav RMS zarfi (ses-senkronizasyon)

Kullanim:
  python son_sefer_render.py stills "1.0,4.5,9.5,..."
  python son_sefer_render.py render [cikti.mp4]
  python son_sefer_render.py kapak
"""
import json
import math
import os
import subprocess
import sys
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
EP = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from son_sefer_rig import draw_character  # noqa: E402

W, H, FPS = 1080, 1920, 60
_FX = os.path.join(EP, "assets", "fonts", "Montserrat-ExtraBold.ttf")
_FB = os.path.join(EP, "assets", "fonts", "Montserrat-Bold.ttf")
FONT_B = _FX if os.path.exists(_FX) else r"C:\Windows\Fonts\arialbd.ttf"
FONT_R = _FB if os.path.exists(_FB) else FONT_B


def font(sz, bold=True):
    return ImageFont.truetype(FONT_B if bold else FONT_R, sz)


def clamp(u, a=0.0, b=1.0):
    return max(a, min(b, u))


def ease(u):
    u = clamp(u)
    return u * u * (3 - 2 * u)


TL = json.load(open(os.path.join(EP, "timeline_son_sefer.json"), encoding="utf-8"))
ITEMS, TOTAL, EV = TL["items"], TL["total"], TL["events"]
FIRST, ARDA, ANONS, SELIM, DEFNE, FINAL = ITEMS


# ---------------- kesimler (2.5-3 sn ritim) ----------------
def build_shots():
    raw = [
        (0.00, 2.70, "wide"),                       # dis ses: vagon genis + hizli zoom
        (2.70, ARDA["start"], "window"),            # pencere/kapi detayi (tren durmuyor)
        (ARDA["start"], ARDA["start"] + 2.57, "wake"),     # Arda irkilerek uyanir
        (ARDA["start"] + 2.57, 11.00, "arda_close"),       # yakin plan, gozler hoparlorde
        (11.00, 13.00, "speaker"),                 # hoparlor yakin plan (anons)
        (13.00, SELIM["start"], "red_wide"),        # vagon kirmiziya doner
        (SELIM["start"], 17.00, "selim"),           # Selim + bilet (hizli insert)
        (17.00, DEFNE["start"], "two_shot"),        # ikili suphe
        (DEFNE["start"], 21.70, "defne"),           # Defne fisilti
        (21.70, FINAL["start"], "key"),             # kanli anahtar yakin plan
        (FINAL["start"], 26.40, "tunnel"),          # tunel cikisi + Arda tepkisi
        (26.40, TOTAL, "final"),                    # A/B final
    ]
    shots = []
    for i, (a, b, name) in enumerate(raw):
        a = max(a, shots[-1][1] if shots else 0.0)
        b = min(b, TOTAL)
        if b - a < 0.4:  # guvenlik: cok kisa kadro birlesir
            if shots:
                shots[-1] = (shots[-1][0], b, shots[-1][2])
            continue
        shots.append((a, b, name))
    if shots and shots[-1][1] < TOTAL:
        shots[-1] = (shots[-1][0], TOTAL, shots[-1][2])
    return shots


SHOTS = build_shots()


def shot_at(t):
    cur = SHOTS[0]
    for s in SHOTS:
        if t >= s[0]:
            cur = s
        else:
            break
    return cur


# ---------------- kamera ----------------
CAM = {
    "wide":       dict(fx=540, fy=930, z0=0.88, z1=1.12, fast=True),
    "window":     dict(fx=800, fy=660, z0=1.00, z1=1.26),
    "wake":       dict(fx=540, fy=950, z0=1.00, z1=1.11),
    "arda_close": dict(fx=540, fy=810, z0=1.14, z1=1.27),
    "speaker":    dict(fx=540, fy=175, z0=1.44, z1=1.72),
    "red_wide":   dict(fx=540, fy=980, z0=1.00, z1=1.11),
    "selim":      dict(fx=540, fy=865, z0=1.17, z1=1.30),
    "two_shot":   dict(fx=540, fy=1040, z0=1.00, z1=1.10),
    "defne":      dict(fx=540, fy=855, z0=1.13, z1=1.26),
    "key":        dict(fx=540, fy=960, z0=1.00, z1=1.06),
    "tunnel":     dict(fx=485, fy=845, z0=1.05, z1=1.18),
    "final":      dict(fx=540, fy=640, z0=1.00, z1=1.06),
}


def cam(t):
    a, b, name = shot_at(t)
    cfg = CAM[name]
    u = ease((t - a) / max(b - a, 0.01))
    z = cfg["z0"] + (cfg["z1"] - cfg["z0"]) * u
    # mikro sarsinti: hicbir kare tamamen hareketsiz degil
    jx = math.sin(t * 1.7) * 4.5 + math.sin(t * 3.13 + 1.2) * 2.2
    jy = math.cos(t * 1.31 + 0.5) * 4.0 + math.sin(t * 2.71) * 2.0
    return dict(z=z, fx=cfg["fx"], fy=cfg["fy"], jx=jx, jy=jy, name=name, u=u, a=a, b=b)


def M(c, x, y):
    return ((x - c["fx"]) * c["z"] + W / 2 + c["jx"], (y - c["fy"]) * c["z"] + H / 2 + c["jy"])


def MS(c, v):
    return v * c["z"]


# ---------------- atmosfer ----------------
def flicker(t):
    """Floresan titremesi: surekli degisir, arada duser."""
    n = math.sin(t * 23.7) * 0.5 + math.sin(t * 7.3 + 2.0) * 0.35 + math.sin(t * 61.0) * 0.15
    f = 0.82 + 0.18 * n
    drop = (math.sin(t * 41.7) + math.sin(t * 13.9 + 4.0)) / 2
    if drop > 0.93:
        f *= 0.45
    return clamp(f, 0.3, 1.0)


def red_amount(t):
    if t < EV["red_on"]:
        return 0.0
    a = clamp((t - EV["red_on"]) / 0.45)
    puls = 0.85 + 0.15 * math.sin(t * 5.1)
    return a * puls


def dust_layer(t, seed=5):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    rng = np.random.default_rng(seed)
    for i in range(34):
        bx = rng.uniform(60, W - 60)
        by = rng.uniform(320, 1520)
        ph = rng.uniform(0, 6.28)
        x = bx + math.sin(t * 0.25 + ph) * 30
        y = by + math.cos(t * 0.19 + ph * 1.7) * 22 - (t * 4 + i * 9) % 70
        r = rng.uniform(1.2, 3.0)
        a = int(46 + 56 * (0.5 + 0.5 * math.sin(t * 1.1 + ph * 3)))
        d.ellipse([x - r, y - r, x + r, y + r], fill=(214, 230, 248, a))
    return img


_VIGNETTE = None


def vignette():
    global _VIGNETTE
    if _VIGNETTE is None:
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        r = np.sqrt(((xx - W / 2) / (W * 0.62)) ** 2 + ((yy - H / 2) / (H * 0.60)) ** 2)
        a = np.clip((r - 0.62) / 0.75, 0, 1) * 165
        v = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        v.putalpha(Image.fromarray(a.astype(np.uint8), "L"))
        _VIGNETTE = v
    return _VIGNETTE


# ---------------- vagon sahnesi ----------------
WIN_L = (80, 440, 470, 880)
WIN_R = (610, 440, 1000, 880)


def draw_window(d, c, t, rect, red_a, glow=0.0, speed=1.0):
    x0, y0, x1, y1 = rect
    px0, py0 = M(c, x0, y0)
    px1, py1 = M(c, x1, y1)
    # cam (derin tunel)
    base = (16, 10, 12) if red_a > 0.4 else (8, 10, 16)
    d.rectangle([px0, py0, px1, py1], fill=base + (255,))
    # tunel lambalari: YATAY akis - hareket bulanikligi seritleri (dikey cubuk degil)
    ix0, iy0 = int(max(0, px0)), int(max(0, py0))
    ix1, iy1 = int(min(W, px1)), int(min(H, py1))
    if ix1 - ix0 > 4 and iy1 - iy0 > 4:
        ov = Image.new("RGBA", (ix1 - ix0, iy1 - iy0), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        span_x, span_y = px1 - px0, py1 - py0
        for k in range(4):
            ph = ((t * (0.72 + 0.13 * (k % 2)) * speed) + k / 4.0) % 1.0
            sy = py0 + span_y * (0.24 + 0.18 * k) + MS(c, 7) * math.sin(t * 2.1 + k * 1.7)
            sh = MS(c, 11 + 6 * (k % 3))
            sx = px1 + span_x * 0.55 - ph * span_x * 1.7
            sw = MS(c, 120 + 70 * (k % 2))
            edge = math.sin(ph * math.pi)
            if edge <= 0.03:
                continue
            col = (255, 132, 96) if red_a > 0.4 else (196, 218, 252)
            a = int(100 * edge)
            if glow > 0.0:
                col = (255, 250, 228)
                a = int(min(255, (125 + 130 * glow) * edge))
            lx, ly = sx - ix0, sy - iy0
            for mul, al in ((2.3, 0.16), (1.4, 0.40), (1.0, 1.0)):
                ww, hh = sw * mul, sh * (1 + (mul - 1) * 0.6)
                od.rounded_rectangle([lx - ww / 2, ly - hh / 2, lx + ww / 2, ly + hh / 2],
                                     radius=hh / 2, fill=col + (int(a * al),))
        d._image.alpha_composite(ov, (ix0, iy0))
    # cikis isigi (tunnel glow)
    if glow > 0:
        g = Image.new("RGBA", (int(px1 - px0), int(py1 - py0)), (0, 0, 0, 0))
        gd = ImageDraw.Draw(g)
        gw, gh = g.size
        for i in range(26, 0, -1):
            rr = int(gw * 0.62 * i / 26)
            gd.ellipse([gw // 2 - rr, gh // 2 - rr, gw // 2 + rr, gh // 2 + rr],
                       fill=(255, 246, 214, int(9 * glow)))
        d._image.alpha_composite(g, (int(px0), int(py0)))
    # cerceve
    d.rectangle([px0, py0, px1, py1], outline=(96, 104, 118, 255), width=max(3, int(MS(c, 8))))
    d.rectangle([px0 + MS(c, 10), py0 + MS(c, 10), px1 - MS(c, 10), py1 - MS(c, 10)],
                outline=(40, 46, 58, 255), width=max(2, int(MS(c, 4))))


def draw_straps(d, c, t, red_a, fl):
    # aski cubugu
    bx0, by0 = M(c, 40, 300)
    bx1, _ = M(c, 1040, 300)
    d.rectangle([bx0, by0, bx1, by0 + MS(c, 16)], fill=(148, 156, 170, 255))
    d.rectangle([bx0, by0 + MS(c, 16), bx1, by0 + MS(c, 26)], fill=(78, 84, 96, 255))
    for i, sx in enumerate((150, 330, 540, 750, 930)):
        ang = math.sin(t * 1.35 + i * 1.1) * math.radians(7)
        px, py = M(c, sx, 322)
        L = MS(c, 116)
        ex, ey = px + math.sin(ang) * L, py + math.cos(ang) * L
        d.line([px, py, ex, ey], fill=(120, 128, 142, 255), width=max(3, int(MS(c, 10))))
        rw, rh = MS(c, 34), MS(c, 52)
        d.ellipse([ex - rw / 2, ey, ex + rw / 2, ey + rh],
                  outline=(168, 176, 190, 255), width=max(3, int(MS(c, 9))))


def draw_speaker(d, c, t, red_a, fl):
    """Tavan hoparlörü - anons sahnesinin yildizi."""
    x0, y0 = M(c, 330, 55)
    x1, y1 = M(c, 750, 245)
    d.rectangle([x0 + MS(c, 10), y0 + MS(c, 12), x1 + MS(c, 10), y1 + MS(c, 12)],
                fill=(0, 0, 0, 120))
    d.rounded_rectangle([x0, y0, x1, y1], radius=int(MS(c, 18)),
                        fill=(52, 56, 66, 255), outline=(24, 26, 32, 255),
                        width=max(3, int(MS(c, 7))))
    # izgaralar
    gy0, gy1 = y0 + MS(c, 26), y1 - MS(c, 40)
    n = 7
    for i in range(n):
        yy = gy0 + (gy1 - gy0) * i / (n - 1)
        d.line([x0 + MS(c, 34), yy, x1 - MS(c, 34), yy],
               fill=(30, 32, 40, 255), width=max(2, int(MS(c, 11))))
    # LED
    lx, ly = x1 - MS(c, 44), y1 - MS(c, 24)
    lr = MS(c, 11)
    led_col = (240, 60, 50) if red_a > 0.3 else (90, 220, 130)
    blink = 0.55 + 0.45 * math.sin(t * 6.0)
    d.ellipse([lx - lr, ly - lr, lx + lr, ly + lr], fill=led_col + (int(255 * blink),))


def draw_carriage(cv, c, t, red_a, fl, glow=0.0, tunnel_speed=1.0):
    d = ImageDraw.Draw(cv, "RGBA")

    def rect(x0, y0, x1, y1, fill, outline=None, w=0):
        a, b = M(c, x0, y0)
        bb, aa = M(c, x1, y1)
        box = [a, b, bb, aa]
        if outline:
            d.rectangle(box, fill=fill, outline=outline, width=max(2, int(MS(c, w))))
        else:
            d.rectangle(box, fill=fill)

    # TAVAN
    rect(-600, -500, 1680, 360, (28, 30, 37, 255))
    # floresan panelleri (titreyen)
    for px in (150, 810):
        a, b = M(c, px, 70)
        bb, aa = M(c, px + 300, 195)
        col = (236, 244, 255) if red_a < 0.4 else (255, 120, 110)
        alpha = int(210 * fl)
        d.rectangle([a, b, bb, aa], fill=col + (alpha,))
        d.rectangle([a - MS(c, 12), b - MS(c, 10), bb + MS(c, 12), aa + MS(c, 10)],
                    outline=(70, 74, 84, 255), width=max(3, int(MS(c, 6))))
        # isik huzmesi (sahne-tasarimi: opacity 0.15-0.3)
        cone = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        cd = ImageDraw.Draw(cone)
        ccol = (255, 250, 235) if red_a < 0.4 else (255, 130, 120)
        pts = [(a, aa), (bb, aa), (bb + MS(c, 240), H + 100), (a - MS(c, 240), H + 100)]
        cd.polygon(pts, fill=ccol + (int(34 * fl),))
        cv.alpha_composite(cone)
    # hoparlör
    draw_speaker(d, c, t, red_a, fl)
    # DUVAR
    rect(-600, 360, 1680, 1360, (36, 38, 47, 255) if red_a < 0.4 else (52, 30, 34, 255))
    # PENCERELER
    draw_window(d, c, t, WIN_L, red_a, glow, tunnel_speed)
    draw_window(d, c, t, WIN_R, red_a, glow, tunnel_speed)
    # DIKEY DIREKLER
    for px in (44, 1016):
        a, b = M(c, px, 300)
        bb, aa = M(c, px + 34, 1720)
        d.rectangle([a, b, bb, aa], fill=(146, 154, 168, 255))
        d.rectangle([a, b, a + (bb - a) * 0.38, aa], fill=(186, 194, 206, 255))
        d.rectangle([a + (bb - a) * 0.7, b, bb, aa], fill=(84, 90, 102, 255))
    draw_straps(d, c, t, red_a, fl)
    # KOLTUK (moquette)
    rect(-600, 1330, 1680, 1560, (66, 58, 84, 255))
    for row in range(4):
        for col in range(14):
            cx = -40 + col * 92 + (46 if row % 2 else 0)
            cy = 1360 + row * 56
            a, b = M(c, cx, cy)
            r = MS(c, 11)
            d.ellipse([a - r, b - r, a + r, b + r], fill=(96, 86, 116, 255))
    rect(-600, 1560, 1680, 1672, (78, 68, 98, 255))
    a, b = M(c, -600, 1560)
    bb, _ = M(c, 1680, 1560)
    d.line([a, b, bb, b], fill=(120, 108, 146, 255), width=max(3, int(MS(c, 7))))
    # ZEMIN
    rect(-600, 1672, 1680, 2400, (26, 27, 32, 255))
    for gy in (1760, 1870, 2000):
        a, b = M(c, -600, gy)
        bb, _ = M(c, 1680, gy)
        d.line([a, b, bb, b], fill=(38, 40, 47, 255), width=max(2, int(MS(c, 5))))
    # kirmizi alarm huzmesi (red_wide)
    if red_a > 0.02:
        alarm = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ad = ImageDraw.Draw(alarm)
        ax, ay = M(c, 540, 380)
        pulse = red_a * (0.55 + 0.45 * math.sin(t * 7.0))
        for rr in range(6):
            r = MS(c, 120 + rr * 90)
            ad.ellipse([ax - r, ay - r * 0.5, ax + r, ay + r * 0.5],
                       outline=(255, 40, 40, int(46 * pulse * (1 - rr / 6))), width=int(MS(c, 14)))
        cv.alpha_composite(alarm)


# ---------------- karakterler ----------------
def rms_env(item):
    with wave.open(os.path.join(EP, "assets", "son_sefer", "voice", item["wav"])) as wf:
        data = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(float) / 32768.0
    hop = int(44100 / FPS)
    env = []
    for s in range(0, len(data), hop):
        seg = data[s:s + hop * 2]
        env.append(float(np.sqrt((seg ** 2).mean())) if len(seg) else 0.0)
    env = np.array(env)
    peak = np.percentile(env, 95) if len(env) else 1.0
    return env / max(peak, 1e-6)


ENVS = {it["i"]: rms_env(it) for it in ITEMS}
SPEAKER_CHAR = {"arda": "arda", "selim": "selim", "defne": "defne"}
_mouth = {"m": "closed", "hold": 0}


def active_item(t):
    for it in ITEMS:
        if it["start"] <= t <= it["start"] + it["dur"]:
            return it
    return None


def subtitle_item(t):
    a = active_item(t)
    if a:
        return a
    nxt = [it for it in ITEMS if it["start"] > t]
    if nxt and t >= nxt[0]["start"] - nxt[0]["pre"]:
        return nxt[0]
    for it in ITEMS:
        if 0 <= t - (it["start"] + it["dur"]) < 0.5:
            return it
    return None


def mouth_for(char, t):
    """RMS zarfindan viseme; konusan karakter disinda None."""
    it = active_item(t)
    if it is None or SPEAKER_CHAR.get(it["speaker"]) != char:
        return None
    rel = t - it["start"]
    if rel < 0 or rel > it["dur"]:
        return None
    env = ENVS[it["i"]]
    r = float(env[min(int(rel * FPS), len(env) - 1)])
    slot = int(rel * 9)
    if r < 0.16:
        m = "closed"
    elif r < 0.38:
        m = "EH"
    elif r < 0.66:
        m = "AH" if slot % 2 == 0 else "EH"
    else:
        m = "OO" if slot % 2 else "AH"
    if m != _mouth["m"] and _mouth["hold"] > 0:
        _mouth["hold"] -= 1
        return _mouth["m"]
    _mouth["m"] = m
    _mouth["hold"] = 2
    return m


def reset_mouth():
    _mouth["m"] = "closed"
    _mouth["hold"] = 0


def blink_schedule():
    rng = np.random.default_rng(91)
    iv, t = [], 1.2
    while t < TOTAL:
        iv.append((t, t + 0.15))
        t += 0.15 + rng.uniform(2.4, 5.0)
    return iv


BLINKS = blink_schedule()


def eyes_open(t, shock=False):
    if shock:  # tehlike aninda goz acik kalir (kirpma bastirilir)
        return 1.0
    for a, b in BLINKS:
        if a <= t <= b:
            u = (t - a) / (b - a)
            return 1.0 - (0.92 * (u / 0.3) if u < 0.3 else 0.92 * (1 - (u - 0.3) / 0.7))
    return 1.0


def breath(t, fast=True):
    period = 1.7 if fast else 3.6
    return math.sin(2 * math.pi * t / period)


POSES = {
    # wake: irkilme - eller iki yana (AGENTS 4.3: el yuze gitmez)
    "wake": dict(ch="arda", nx=540, ny=1085, hw=360, armL=36, armR=42,
                 elbowL=18, elbowR=22, brow="surprised", eyes="wide",
                 gaze=(0.0, -0.75), tilt=-2, shock=True),
    "arda_close": dict(ch="arda", nx=540, ny=1195, hw=545, armL=42, armR=48,
                       elbowL=20, elbowR=24, brow="surprised", eyes="wide",
                       gaze=(0.0, -0.85), tilt=-3, shock=True),
    "selim": dict(ch="selim", nx=540, ny=1215, hw=505, armL=18, armR=54,
                  elbowL=14, elbowR=46, brow="angry", eyes="normal",
                  gaze=(0.12, 0.05), tilt=1, prop="ticket"),
    "defne": dict(ch="defne", nx=540, ny=1195, hw=485, armL=22, armR=30,
                  elbowL=16, elbowR=20, brow="worried", eyes="worried",
                  gaze=(-0.28, 0.10), tilt=-3),
    "tunnel": dict(ch="arda", nx=475, ny=1135, hw=430, armL=38, armR=44,
                   elbowL=20, elbowR=24, brow="surprised", eyes="wide",
                   gaze=(0.5, -0.15), tilt=2, shock=True),
    "final": dict(ch="arda", nx=540, ny=676, hw=270, armL=26, armR=30,
                  elbowL=16, elbowR=18, brow="worried", eyes="wide",
                  gaze=(0.0, 0.0), tilt=0),  # dogrudan kameraya (final cagrisi)
}

TWO_SHOT = [
    dict(ch="selim", nx=745, ny=1185, hw=335, armL=20, armR=58,
         elbowL=14, elbowR=40, brow="angry", eyes="normal",
         gaze=(-0.35, 0.1), tilt=1, prop="ticket"),
    dict(ch="defne", nx=330, ny=1235, hw=315, armL=24, armR=30,
         elbowL=16, elbowR=20, brow="worried", eyes="worried",
         gaze=(0.35, 0.05), tilt=-2),
]


def place_character(cv, pose, t, phase=0.0, shock=False, blink_char=True):
    ch = pose["ch"]
    br = breath(t + phase) * (0.5 if pose["hw"] < 400 else 1.0)
    bob = math.sin((t + phase) * 2.1) * 3
    eo = eyes_open(t + phase, shock=shock) if blink_char else 1.0
    mouth = mouth_for(ch, t) or "closed"
    tilt = pose["tilt"] + math.sin((t + phase) * 0.7) * 1.2
    layer, piv = draw_character(ch, head_w=pose["hw"], mouth=mouth, eyes=pose["eyes"],
                                brow=pose["brow"], gaze=pose["gaze"], tilt=tilt,
                                breath=br, armL=pose["armL"], armR=pose["armR"],
                                elbowL=pose["elbowL"], elbowR=pose["elbowR"],
                                prop=pose.get("prop"), eyes_open=eo)
    c = cam(t)
    fx, fy = M(c, pose["nx"], pose["ny"] + bob)
    f = c["z"]
    lw, lh = int(layer.width * f), int(layer.height * f)
    if abs(f - 1.0) > 0.01 or True:
        layer = layer.resize((max(2, lw), max(2, lh)), Image.LANCZOS)
    cv.alpha_composite(layer, (int(fx - piv[0] * f), int(fy - piv[1] * f)))
    return c


# ---------------- anahtar yakin plani ----------------
def draw_key_closeup(cv, t):
    """Defne repligi: kanli anahtar close-up (cepten cekilmis, yumrukta)."""
    u = clamp((t - 21.70) / 0.6)
    drift = math.sin(t * 1.4) * 6
    dx = drift * (1 - u * 0.3)
    dy = math.cos(t * 1.1) * 5
    d = ImageDraw.Draw(cv, "RGBA")
    # uniforma kumesi (koyu mavi)
    d.rectangle([0, 0, W, H], fill=(44, 56, 80, 255))
    for i in range(-40, H, 46):
        d.line([0, i + dy, W, i + 40 + dy], fill=(50, 62, 88, 120), width=3)
    # kirmizi alarm yikamasi
    rl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    rld = ImageDraw.Draw(rl)
    rld.rectangle([0, 0, W, H], fill=(190, 24, 24, int(34 + 14 * math.sin(t * 5.1))))
    cv.alpha_composite(rl)
    # cep (alt bolumde, anahtarin arkasi)
    px0, py0 = 90 + dx, 1270 + dy
    px1, py1 = 990 + dx, 1860 + dy
    d.rounded_rectangle([px0, py0, px1, py1], radius=30, fill=(36, 46, 68, 255),
                        outline=(24, 30, 46, 255), width=9)
    d.rounded_rectangle([px0 + 26, py0 + 12, px1 - 26, py0 + 120], radius=20,
                        fill=(48, 60, 86, 255), outline=(26, 32, 48, 255), width=6)

    kx = 540 + dx
    gold = (208, 178, 98, 255)
    gold_d = (140, 114, 54, 255)
    blood = (126, 16, 22, 255)
    spec = 0.5 + 0.5 * math.sin(t * 3.1)

    # --- ANAHTAR: halka ustte, sap asagi, disler sagda ---
    rcx, rcy, r = kx, 655 + dy, 108
    # sap
    d.rounded_rectangle([kx - 26, rcy + 20, kx + 26, 1240 + dy], radius=18,
                        fill=gold, outline=gold_d, width=6)
    # disler (sapin sag kenari - yumruğun ALTINDA net gorunur)
    d.rounded_rectangle([kx + 12, 1090 + dy, kx + 112, 1152 + dy], radius=14,
                        fill=gold, outline=gold_d, width=5)
    d.rounded_rectangle([kx + 12, 1176 + dy, kx + 86, 1236 + dy], radius=14,
                        fill=gold, outline=gold_d, width=5)
    # halka (sapin ustunde)
    d.ellipse([rcx - r, rcy - r, rcx + r, rcy + r], outline=gold, width=34)
    d.ellipse([rcx - r, rcy - r, rcx + r, rcy + r], outline=gold_d, width=8)
    # kan lekeleri (halka + sap + dis ucu)
    d.ellipse([rcx - 66, rcy - 46, rcx + 8, rcy + 40], fill=blood)
    d.ellipse([rcx + 4, rcy - 10, rcx + 46, rcy + 54], fill=(150, 24, 28, 255))
    d.ellipse([kx - 20, 755 + dy, kx + 16, 805 + dy], fill=blood)
    d.ellipse([kx + 34, 1114 + dy, kx + 78, 1150 + dy], fill=blood)
    # damla: dis ucundan suruklenir (altyazi ustune cikmaz)
    dpy = 1246 + dy + ((t * 55) % 40)
    d.ellipse([kx + 34, dpy, kx + 60, dpy + 30], fill=(150, 24, 28, 225))
    # metal parlama (surekli hareketli)
    d.line([kx - 12, 700 + dy, kx - 12, 800 + dy],
           fill=(255, 240, 190, int(110 + 95 * spec)), width=9)
    d.arc([rcx - r + 14, rcy - r + 14, rcx + r - 14, rcy + r - 14],
          start=200, end=310, fill=(255, 244, 200, int(100 + 100 * spec)), width=12)
    d.line([rcx - r - 6, rcy - r + 4, rcx + r + 6, rcy - r + 4],
           fill=(255, 90, 80, 160), width=10)

    # --- EL: sapi kavrayan yumruk (parmaklar sapin USTUNDE, disler acik) ---
    skin = (232, 192, 156, 255)
    skin_d = (196, 148, 110, 255)
    hx, hy = kx + 8 + dx * 0.2, 905 + dy
    # avuc (sapin ustunde)
    d.rounded_rectangle([hx - 130, hy - 118, hx + 148, hy + 150], radius=74,
                        fill=skin, outline=skin_d, width=6)
    # parmaklar: sapi one dogru kavrayan 4 yatay bant
    for i, fy in enumerate((hy - 76, hy - 14, hy + 48, hy + 110)):
        fl = 176 - i * 8
        d.rounded_rectangle([hx - 34, fy - 31, hx - 34 + fl, fy + 31], radius=31,
                            fill=skin, outline=skin_d, width=5)
        d.line([hx - 20, fy - 18, hx - 34 + fl - 22, fy - 18],
               fill=(248, 218, 188, 150), width=6)
    # bas (avucun solunda, sapin sol kenarini kavrar)
    d.rounded_rectangle([hx - 208, hy - 46, hx - 34, hy + 74], radius=54,
                        fill=skin, outline=skin_d, width=6)
    # bilek: alttan SOL taraftan gelir, disleri (sagda) ortmez - uniformali kol
    d.rounded_rectangle([hx - 150, hy + 128, hx + 6, H + 60], radius=56,
                        fill=(74, 92, 118, 255), outline=(34, 44, 62, 255), width=8)


# ---------------- altyazi / baslik / A-B ----------------
SPEAKER_TAG = {
    "dis_ses": ("DIŞ SES", (150, 110, 230)),
    "arda": ("ARDA", (64, 130, 230)),
    "anons": ("ANONS", (220, 62, 62)),
    "selim": ("SELİM", (206, 168, 74)),
    "defne": ("DEFNE", (86, 190, 140)),
}
HIGHLIGHT = {"04:12", "durmuyoruz", "geçtik", "durmuyoruz", "sahtekarı", "yazmıyor",
             "kanlı", "anahtar", "inanacaksın", "tünel", "bitiyor", "yorumlara",
             "selim", "defne", "a", "b"}
HIGHLIGHT_COL = (255, 214, 10)


def _tr_lower(s):
    return s.replace("I", "ı").replace("İ", "i").lower()


def _clean_word(w):
    return _tr_lower(w.strip(".,!?;:—-…\"'()"))


def subtitle_chunks(text):
    words = text.split()
    n = len(words)
    if n <= 4:
        return [" ".join(words)]
    nch = -(-n // 4)
    base, rem = divmod(n, nch)
    sizes = [base + 1] * rem + [base] * (nch - rem)
    # cumle sonuna (... ! ? .) yakin kesim noktalari varsa oraya kaydirmayi dene
    forces = [i for i, w in enumerate(words[:-1]) if w.endswith(("...", ".", "!", "?"))]

    def layout(shift):
        bounds, acc = [0], 0
        for sz in sizes[:-1]:
            acc += sz
            if shift and forces:
                cand = min(forces, key=lambda f: abs(f + 1 - acc))
                if 0 < abs(cand + 1 - acc) <= 2:
                    acc = cand + 1
            bounds.append(acc)
        bounds.append(n)
        return bounds

    bounds = layout(True)
    csizes = [bounds[i + 1] - bounds[i] for i in range(len(bounds) - 1)]
    if not all(2 <= s <= 5 for s in csizes):
        bounds = layout(False)  # kaydirma chunk'i bozuyorsa duz dagilim
    return [" ".join(words[bounds[i]:bounds[i + 1]]) for i in range(len(bounds) - 1)]


def _chunk_for(it, t):
    chunks = subtitle_chunks(it["text"])
    if len(chunks) == 1:
        rel = clamp(t - it["start"], 0, it["dur"]) if t >= it["start"] else 0.0
        return chunks[0], rel
    weights = []
    for c in chunks:
        w = len(c)
        if c.rstrip()[-1:] in ".!?":
            w += 7
        if "..." in c:
            w += 4
        weights.append(w)
    tot = float(sum(weights))
    rel = t - it["start"]
    if rel <= 0:
        return chunks[0], 0.0
    if rel >= it["dur"]:
        return chunks[-1], it["dur"]
    acc = 0.0
    for c, w in zip(chunks, weights):
        nxt = acc + (w / tot) * it["dur"]
        if rel < nxt:
            return c, rel - acc
        acc = nxt
    return chunks[-1], it["dur"]


def draw_subtitle(cv, it, t, y0=1300):
    if it is None:
        return
    chunk, age = _chunk_for(it, t)
    pop = 0.92 + 0.08 * ease(age / 0.14) if age >= 0 else 0.92
    d = ImageDraw.Draw(cv, "RGBA")
    size = 62
    f = font(size)
    while size > 40 and d.textlength(chunk, font=f) > 860:
        size -= 2
        f = font(size)
    size = int(size * min(pop, 1.0))
    f = font(max(36, size))
    text_w = d.textlength(chunk, font=f)
    pill_x0 = int((W - text_w) / 2 - 30)
    pill_x1 = int((W + text_w) / 2 + 30)
    tag_txt, tag_col = SPEAKER_TAG[it["speaker"]]
    tf = font(23, False)
    tw = d.textlength(tag_txt, font=tf) + 26
    d.rounded_rectangle([pill_x0 + 6, y0 - 46, pill_x0 + 6 + tw, y0 - 8], radius=16,
                        fill=tag_col + (245,))
    d.text((pill_x0 + 6 + tw / 2, y0 - 27), tag_txt, fill=(255, 255, 255), font=tf, anchor="mm")
    d.rounded_rectangle([pill_x0, y0, pill_x1, y0 + 118], radius=59, fill=(10, 12, 18, 170),
                        outline=(255, 255, 255, 70), width=2)
    cy = y0 + 60
    sw = max(6, size // 9)
    words = chunk.split()
    space_w = d.textlength(" ", font=f)
    widths = [d.textlength(wd, font=f) for wd in words]
    start_x = (W - text_w) / 2
    sh_layer = Image.new("RGBA", (W, 240), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh_layer)
    x = start_x
    for wd, ww in zip(words, widths):
        sd.text((x, 120), wd, fill=(0, 0, 0, 175), font=f, anchor="lm",
                stroke_width=sw, stroke_fill=(0, 0, 0, 175))
        x += ww + space_w
    cv.alpha_composite(sh_layer.filter(ImageFilter.GaussianBlur(5)), (5, int(cy - 120 + 6)))
    x = start_x
    for wd, ww in zip(words, widths):
        cw = _clean_word(wd)
        hl = cw in HIGHLIGHT or cw.split("'")[0] in HIGHLIGHT
        col = HIGHLIGHT_COL if hl else (255, 255, 255)
        d.text((x, cy), wd, fill=col + (255,), font=f, anchor="lm", stroke_width=sw,
               stroke_fill=(20, 22, 30, 255))
        x += ww + space_w


def draw_title(cv, t):
    d = ImageDraw.Draw(cv, "RGBA")
    d.text((W // 2, 300), "SON SEFER • 04:12", fill=(255, 255, 255, 255), font=font(46),
           anchor="mm", stroke_width=2, stroke_fill=(0, 0, 0, 255))
    d.text((W // 2, 354), "BÖLÜM 1", fill=(255, 214, 140, 255), font=font(30), anchor="mm",
           stroke_width=2, stroke_fill=(0, 0, 0, 255))


AB_Y0 = 1150  # AGENTS 4.5: 1100-1550 arasi, karakterin ustunde degil


def draw_ab(cv, t, alpha):
    if alpha <= 0:
        return
    layer = Image.new("RGBA", (W, 400), (0, 0, 0, 0))
    pulse = 1.0 + 0.018 * math.sin(t * 3.4)
    bw, bh = int(900 * pulse), int(150 * pulse)
    x0 = (W - bw) // 2
    specs = [
        ("A", "KONTROLÖR SELİM'İN YANINA GİT!", (255, 84, 64)),
        ("B", "DEFNE'YE İNAN VE ANAHTARI AL!", (72, 160, 255)),
    ]
    y = 4
    for idx, (letter, big, accent) in enumerate(specs):
        gy = y
        region = cv.crop((x0, AB_Y0 + gy, x0 + bw, AB_Y0 + gy + bh)).filter(ImageFilter.GaussianBlur(9))
        dark = Image.new("RGBA", region.size, (12, 16, 24, 150))
        region = Image.alpha_composite(region.convert("RGBA"), dark)
        mask = Image.new("L", region.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, bw, bh], radius=34, fill=int(255 * alpha))
        region.putalpha(mask)
        layer.alpha_composite(region, (x0, y))
        d = ImageDraw.Draw(layer, "RGBA")
        ea = int(alpha * (170 + 70 * (0.5 + 0.5 * math.sin(t * 3.4 + idx * 1.6))))
        d.rounded_rectangle([x0, y, x0 + bw, y + bh], radius=34, outline=(255, 255, 255, ea), width=3)
        d.rounded_rectangle([x0 + 3, y + 14, x0 + 17, y + bh - 14], radius=7,
                            fill=accent + (int(240 * alpha),))
        d.ellipse([x0 + 36, y + 26, x0 + 118, y + bh - 26], fill=(255, 255, 255, int(38 * alpha)),
                  outline=accent + (int(235 * alpha),), width=4)
        d.text((x0 + 77, y + bh // 2 + 2), letter, fill=(255, 255, 255, int(255 * alpha)),
               font=font(56), anchor="mm", stroke_width=5, stroke_fill=(10, 12, 18, int(200 * alpha)))
        bsz = 46
        bf_big = font(bsz)
        while bsz > 26 and d.textlength(big, font=bf_big) > bw - 185:
            bsz -= 2
            bf_big = font(bsz)
        d.text((x0 + 146, y + bh // 2 + 2), big, fill=(255, 255, 255, int(255 * alpha)),
               font=bf_big, anchor="lm", stroke_width=5, stroke_fill=(10, 12, 18, int(200 * alpha)))
        y += bh + 20
    # tek ortak CTA (kartlarda tekrar yok)
    cta = "Kime inanacaksın? Yorumlara yaz!"
    cf = font(40)
    cw = ImageDraw.Draw(layer).textlength(cta, font=cf)
    d = ImageDraw.Draw(layer, "RGBA")
    d.text(((W - cw) / 2, 368), cta, fill=(255, 214, 10, int(255 * alpha)), font=cf,
           anchor="lm", stroke_width=4, stroke_fill=(10, 12, 18, int(210 * alpha)))
    cv.alpha_composite(layer, (0, AB_Y0))


# ---------------- ses dalgasi yaylari (anons) ----------------
def draw_waves(cv, t, c):
    if t < ANONS["start"] - 0.35:
        return
    d = ImageDraw.Draw(cv, "RGBA")
    ax, ay = M(c, 540, 150)  # hoparlor merkezi
    app = clamp((t - (ANONS["start"] - 0.35)) / 0.4)
    for k in range(3):
        ph = ((t * 1.3 + k / 3.0) % 1.0)
        r = MS(c, 70 + ph * 330)
        a = int(115 * (1 - ph) * app)
        if a <= 2:
            continue
        bb = [ax - r, ay - r * 0.7, ax + r, ay + r * 0.7]
        d.arc(bb, start=140, end=220, fill=(255, 90, 80, a), width=max(3, int(MS(c, 13))))
        d.arc(bb, start=320, end=400, fill=(255, 90, 80, a), width=max(3, int(MS(c, 13))))


# ---------------- kare cizimi ----------------
def draw_frame(t):
    c = cam(t)
    name = c["name"]
    red_a = red_amount(t)
    fl = flicker(t)

    # tunel cikisi isigi + hiz
    glow = 0.0
    speed = 1.0
    if name == "tunnel":
        glow = ease(clamp((t - FINAL["start"]) / 2.0))
        speed = 1.0 + 2.4 * glow
    elif name == "final":
        glow = 1.0
        speed = 3.4

    cv = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if name == "key":
        draw_key_closeup(cv, t)
    else:
        draw_carriage(cv, c, t, red_a, fl, glow, speed)
        if name == "speaker":
            draw_waves(cv, t, c)
        # karakterler
        if name == "wake":
            # gozler acilir (0.45 sn), sonra blink devrede
            p = dict(POSES["wake"])
            place_character(cv, p, t, shock=p["shock"])
        elif name == "arda_close":
            place_character(cv, POSES["arda_close"], t, shock=True)
        elif name == "selim":
            place_character(cv, POSES["selim"], t)
            # anahtar jinglesi: Selim gogs rozetinde kisa parilti
            if abs(t - EV["key"]) < 0.45:
                spark(cv, t, c, POSES["selim"], (126, 188))
        elif name == "two_shot":
            place_character(cv, TWO_SHOT[0], t, phase=0.0)
            place_character(cv, TWO_SHOT[1], t, phase=0.45)
            if abs(t - EV["key"]) < 0.45:
                spark(cv, t, c, TWO_SHOT[0], (126, 188))
        elif name == "defne":
            place_character(cv, POSES["defne"], t, phase=0.45)
        elif name == "tunnel":
            place_character(cv, POSES["tunnel"], t, shock=True)
        elif name == "final":
            place_character(cv, POSES["final"], t)

    # kirmizi yikama
    if red_a > 0.01:
        rw = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        rd = ImageDraw.Draw(rw)
        rd.rectangle([0, 0, W, H], fill=(170, 18, 18, int(46 * red_a)))
        cv.alpha_composite(rw)

    cv.alpha_composite(vignette())
    cv.alpha_composite(dust_layer(t))

    draw_title(cv, t)

    # altyazi (final kartlarinda GIZLI - AGENTS 4.5/4.14)
    if name != "final":
        sub = subtitle_item(t)
        y0 = 1300
        if name in ("wake", "arda_close"):
            y0 = 1360
        draw_subtitle(cv, sub, t, y0=y0)
    else:
        a = ease((t - (shot_at(t)[0] + 0.12)) / 0.5)
        draw_ab(cv, t, a)
    return cv


def spark(cv, t, c, pose, off):
    """Kisa metal pariltisi (rozet uzerinde)."""
    dt = t - EV["key"]
    a = int(210 * max(0.0, 1 - abs(dt) / 0.45) * (0.6 + 0.4 * math.sin(t * 30)))
    if a <= 0:
        return
    sx = pose["nx"] + off[0] * (pose["hw"] / 300.0)
    sy = pose["ny"] + off[1] * (pose["hw"] / 300.0)
    x, y = M(c, sx, sy)
    d = ImageDraw.Draw(cv, "RGBA")
    r = 46
    d.line([x - r, y, x + r, y], fill=(255, 245, 210, a), width=6)
    d.line([x, y - r, x, y + r], fill=(255, 245, 210, a), width=6)
    rr = r * 0.6
    d.line([x - rr, y - rr, x + rr, y + rr], fill=(255, 245, 210, int(a * 0.7)), width=4)
    d.line([x - rr, y + rr, x + rr, y - rr], fill=(255, 245, 210, int(a * 0.7)), width=4)


# ---------------- kapak ----------------
def draw_kapak():
    t = 10.6  # kirmizi vagon anons ani
    c = cam(t)
    c = dict(c, z=0.98, fx=540, fy=980, jx=0, jy=0)
    cv = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw_carriage(cv, c, t, 1.0, 0.9, 0.0, 1.0)
    # Arda: sok - eller acik, gozler kocaman
    pose = dict(POSES["arda_close"], nx=540, ny=1315, hw=445)
    layer, piv = draw_character("arda", head_w=445, mouth="AH", eyes="wide",
                                brow="surprised", gaze=(0.0, -0.35), tilt=-2,
                                breath=0.5, armL=44, armR=50, elbowL=20, elbowR=24,
                                eyes_open=1.0)
    cv.alpha_composite(layer, (int(540 - piv[0]), int(1315 - piv[1])))
    # baslik
    d = ImageDraw.Draw(cv, "RGBA")
    d.text((W // 2, 388), "SON SEFER", fill=(255, 255, 255, 255), font=font(132),
           anchor="mm", stroke_width=8, stroke_fill=(12, 12, 16, 255))
    d.text((W // 2, 512), "04:12", fill=(255, 70, 60, 255), font=font(96), anchor="mm",
           stroke_width=7, stroke_fill=(12, 12, 16, 255))
    d.text((W // 2, 604), "BÖLÜM 1 • TREN HİÇ DURMUYOR", fill=(255, 214, 140, 255),
           font=font(38), anchor="mm", stroke_width=3, stroke_fill=(12, 12, 16, 255))
    # alt cagri (guvenli alan: <=1600)
    txt = "Kime inanacaksın? Yorumlara yaz!"
    f = font(54)
    tw = d.textlength(txt, font=f)
    d.rounded_rectangle([(W - tw) / 2 - 40, 1478, (W + tw) / 2 + 40, 1584], radius=54,
                        fill=(8, 10, 14, 210), outline=(255, 255, 255, 90), width=3)
    d.text((W // 2, 1534), txt, fill=(255, 255, 255, 255), font=f, anchor="mm")
    # rozet
    d.rounded_rectangle([W / 2 - 250, 268, W / 2 + 250, 330], radius=30,
                        fill=(190, 26, 26, 235))
    d.text((W // 2, 300), "SON METRO • SAHTEKAR KİM?", fill=(255, 255, 255, 255),
           font=font(34), anchor="mm")
    cv.alpha_composite(vignette())
    cv.alpha_composite(dust_layer(3.3))
    out = os.path.join(EP, "kapak.jpg")
    cv.convert("RGB").save(out, quality=92)
    print("kapak yazildi:", out)
    return out


# ---------------- modlar ----------------
def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    mode = sys.argv[1] if len(sys.argv) > 1 else "render"
    if mode == "stills":
        times = [float(x) for x in sys.argv[2].split(",")]
        out = os.path.join(EP, "qc", "son_sefer")
        os.makedirs(out, exist_ok=True)
        thumbs = []
        for tt in sorted(times):
            reset_mouth()
            fr = draw_frame(tt)
            p = os.path.join(out, f"t{tt:05.1f}.png")
            fr.convert("RGB").save(p)
            thumbs.append(fr.resize((270, 480)))
            print("still", tt, "shot", shot_at(tt)[2])
        cols = 5
        rows = (len(thumbs) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * 270, rows * 480), (20, 20, 24))
        for i, th in enumerate(thumbs):
            sheet.paste(th.convert("RGB"), ((i % cols) * 270, (i // cols) * 480))
        sheet.save(os.path.join(out, "contact.jpg"), quality=90)
        print("contact saved")
        return 0
    if mode == "kapak":
        draw_kapak()
        return 0
    # tam render
    out_mp4 = os.path.join(EP, sys.argv[2] if len(sys.argv) > 2 else "son_sefer_b1.mp4")
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-i", os.path.join(EP, "soundtrack_son_sefer.wav"),
           "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", out_mp4]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    n = int(TOTAL * FPS)
    for f in range(n):
        t = f / FPS
        if f % 300 == 0:
            print(f"frame {f}/{n} t={t:.1f}s shot={shot_at(t)[2]}", flush=True)
        fr = draw_frame(t)
        proc.stdin.write(fr.convert("RGB").tobytes())
    proc.stdin.close()
    proc.wait()
    print("done:", out_mp4)
    return 0


if __name__ == "__main__":
    sys.exit(main())
