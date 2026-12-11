# -*- coding: utf-8 -*-
"""
SON SEFER karakter motoru - katmanli duz vektor kukla (@karakter-tasarimi kurallari).

Karakterler:
  arda  : genc erkek, dağınık sac, teal hoodie (panik/şok)
  selim : orta yasli kontrolor, uniforma + sapka + bıyık (sert/supheci)
  defne : genc kadin, uzun sac, hardal ceket (titrek/korkmus)

Kurallar:
  - tek isik yonu (sol), cel-shading 2 ton, rim-light sol kenar
  - kas uzerinde ten seridi YOK (AGENTS 4.3), golge yamasi yok (AGENTS 4.5)
  - sok aninda el yuze GITMEZ: eller iki yana acilir (AGENTS 4.3)
  - nefes: gerilim periyodu 1.6-1.9 sn, goz kirpmasi 2.4-5.0 sn rastgele
Donus: (katman RGBA, boyun_pivotu_xy)
"""
import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

_cache = {}

CW, CH = 920, 960
CX = 460

# ---------------- karakter konfigleri ----------------
CHARS = {
    "arda": dict(
        skin=(240, 205, 170), skin_shade=(200, 146, 108), lip=(168, 96, 84),
        hair=(46, 36, 32), hair_dark=(34, 26, 24), hair_light=(96, 76, 58),
        top=(56, 96, 108), top_dark=(38, 66, 76), top_lite=(92, 134, 146),
        inner=(28, 34, 42), rim=(172, 212, 238), line=(40, 34, 30),
        hair_style="messy", outfit="hoodie",
    ),
    "selim": dict(
        skin=(230, 190, 154), skin_shade=(198, 146, 110), lip=(156, 92, 80),
        hair=(70, 62, 56), hair_dark=(50, 44, 40), hair_light=(110, 100, 92),
        top=(74, 92, 118), top_dark=(52, 66, 88), top_lite=(110, 130, 158),
        inner=(36, 44, 58), rim=(186, 216, 240), line=(38, 36, 34),
        hair_style="short", outfit="uniform",
    ),
    "defne": dict(
        skin=(244, 210, 180), skin_shade=(208, 156, 120), lip=(176, 96, 92),
        hair=(64, 44, 36), hair_dark=(46, 32, 26), hair_light=(116, 86, 62),
        top=(128, 102, 58), top_dark=(94, 74, 40), top_lite=(164, 138, 88),
        inner=(40, 42, 50), rim=(190, 218, 240), line=(44, 36, 30),
        hair_style="long", outfit="jacket",
    ),
}


def _grad(w, h, top, bottom, left_boost=0.0):
    w, h = int(w), int(h)
    arr = np.zeros((h, w, 3), dtype=np.float32)
    for c in range(3):
        arr[:, :, c] = np.linspace(top[c], bottom[c], h)[:, None]
    if left_boost:
        xs = np.linspace(1.0, 1.0 - left_boost, w)[None, :]
        arr *= xs[:, :, None]
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB").convert("RGBA")


def _face_pts():
    right = [(CX, 62), (CX + 80, 78), (CX + 138, 120), (CX + 165, 190), (CX + 160, 270),
             (CX + 138, 345), (CX + 105, 400), (CX + 65, 435), (CX + 25, 448), (CX, 450)]
    left = [(2 * CX - x, y) for x, y in right[-2::-1]]
    return right + left


def _almond(cx, cy, w, h):
    pts = []
    for i in range(9):
        u = i / 8
        pts.append((cx - w / 2 + u * w, cy - math.sin(u * math.pi) * h / 2))
    for i in range(8, -1, -1):
        u = i / 8
        pts.append((cx - w / 2 + u * w, cy + math.sin(u * math.pi) * h * 0.38))
    return pts


def _draw_head(d, bhd, C, k, mouth, eyes, brow, gaze, eyes_open, char):
    def S(box):
        return [v * k for v in box]

    def P(pts):
        return [(x * k, y * k) for x, y in pts]

    gx, gy = gaze
    skin, skin_s, lip = C["skin"], C["skin_shade"], C["lip"]
    hair, hair_d, hair_l = C["hair"], C["hair_dark"], C["hair_light"]

    # sac arka kitle (kulak ustunde biter - yanak kenarinda yama olusmaz)
    if C["hair_style"] == "long":
        back = [(CX, 34), (CX + 96, 50), (CX + 156, 110), (CX + 176, 220), (CX + 186, 380),
                (CX + 168, 520), (CX + 120, 560), (CX, 540), (CX - 120, 560),
                (CX - 168, 520), (CX - 186, 380), (CX - 176, 220), (CX - 156, 110), (CX - 96, 50)]
    else:
        back = [(CX, 38), (CX + 90, 52), (CX + 145, 105), (CX + 165, 200), (CX + 158, 244),
                (CX, 96), (CX - 158, 244), (CX - 165, 200), (CX - 145, 105), (CX - 90, 52)]
    bhd.polygon(P(back), fill=hair_d + (255,))
    # kulaklar
    for ex in (CX - 148, CX + 148):
        d.ellipse(S([ex - 27, 228, ex + 27, 302]), fill=(skin[0] - 14, skin[1] - 29, skin[2] - 32, 255))
        d.ellipse(S([ex - 14, 248, ex + 12, 286]), fill=skin_s + (255,))
        d.arc(S([ex - 16, 244, ex + 16, 288]), start=200, end=340,
              fill=(skin_s[0] - 30, skin_s[1] - 30, skin_s[2] - 26, 255), width=max(2, int(3 * k)))
    # burun (tek kisa hat)
    d.line(P([(CX - 2, 284), (CX - 8, 322), (CX + 4, 330)]), fill=skin_s + (230,),
           width=max(2, int(4 * k)), joint="curve")
    # gozler
    eye_h_base = 31 if eyes == "wide" else (24 if eyes == "worried" else 27)
    eye_h = max(3.0, eye_h_base * eyes_open)
    for sgn in (-1, 1):
        ecx, ecy = CX + sgn * 74, 252
        pts = _almond(ecx, ecy, 64, eye_h)
        d.polygon(P(pts), fill=(249, 247, 243, 255))
        if eyes_open > 0.12:
            ir = 15 if eyes == "wide" else 16.5
            ix, iy = ecx + gx * 14, ecy + gy * 9 + 1
            iris = (92, 64, 44) if char != "defne" else (78, 96, 74)
            d.ellipse(S([ix - ir, iy - ir, ix + ir, iy + ir]), fill=iris + (255,))
            d.ellipse(S([ix - ir, iy - ir, ix + ir, iy + ir]), outline=(48, 32, 22, 255),
                      width=max(2, int(3 * k)))
            d.ellipse(S([ix - 7, iy - 7, ix + 7, iy + 7]), fill=(16, 12, 10, 255))
            d.ellipse(S([ix - 5, iy - 7, ix + 5, iy + 3]), fill=(255, 255, 255, 245))
        lid = _almond(ecx, ecy - 2, 66, eye_h + 4)
        d.line(P(lid[:9]), fill=C["line"] + (255,), width=max(3, int(5 * k)), joint="curve")
        d.arc(S([ecx - 30, ecy + 2, ecx + 30, ecy + eye_h * .8 + 6]), start=15, end=165,
              fill=(skin_s[0], skin_s[1], skin_s[2], 170), width=max(2, int(3 * k)))
    # kaslar (belirgin mimik)
    for sgn in (-1, 1):
        ix, ox = CX + sgn * 34, CX + sgn * 108
        if brow == "worried":
            iy, oy = 210, 234
        elif brow == "angry":
            iy, oy = 240, 212
        elif brow == "surprised":
            iy, oy = 198, 196
        else:
            iy, oy = 222, 228
        mx, my = (ix + ox) / 2, min(iy, oy) - (10 if brow in ("normal", "surprised") else 4)
        d.line(P([(ix, iy), (mx, my), (ox, oy)]), fill=C["line"] + (255,),
               width=max(5, int(13 * k)), joint="curve")
    # agiz (viseme)
    my = 384
    if mouth == "AH":
        d.ellipse(S([CX - 35, my - 19, CX + 35, my + 19]), fill=(88, 38, 36, 255),
                  outline=lip + (255,), width=max(2, int(4 * k)))
        d.rounded_rectangle(S([CX - 23, my - 17, CX + 23, my - 6]), radius=3 * k, fill=(248, 244, 238, 255))
        d.ellipse(S([CX - 21, my + 4, CX + 21, my + 21]), fill=(196, 104, 96, 255))
    elif mouth == "EH":
        d.ellipse(S([CX - 28, my - 9, CX + 28, my + 9]), fill=(92, 42, 40, 255),
                  outline=lip + (255,), width=max(2, int(4 * k)))
        d.rounded_rectangle(S([CX - 16, my - 8, CX + 16, my - 2]), radius=2 * k, fill=(248, 244, 238, 255))
    elif mouth == "OO":
        d.ellipse(S([CX - 18, my - 18, CX + 18, my + 18]), fill=(88, 38, 36, 255))
        d.ellipse(S([CX - 18, my - 18, CX + 18, my + 18]), outline=lip + (255,),
                  width=max(4, int(7 * k)))
        d.arc(S([CX - 10, my - 16, CX + 10, my - 2]), start=200, end=340,
              fill=(248, 244, 238, 255), width=max(3, int(4 * k)))
    else:  # closed
        bend = 7 if brow in ("worried", "angry") else 2
        d.arc(S([CX - 30, my - 12 - bend, CX + 30, my + 10 - bend]), start=10, end=170,
              fill=lip + (255,), width=max(3, int(6 * k)))
    # bıyık (selim) - dudagin USTUNDE, agiza binmez
    if char == "selim":
        d.pieslice(S([CX - 36, my - 48, CX + 36, my - 8]), start=200, end=340,
                   fill=hair + (255,))
        d.pieslice(S([CX - 36, my - 48, CX + 36, my - 8]), start=200, end=340,
                   outline=hair_d + (255,), width=max(2, int(3 * k)))
    # yanak cel golgesi (sag taraf - isik soldan), yama degil ince sekil golgesi
    d.polygon(P([(CX + 132, 258), (CX + 152, 322), (CX + 114, 400), (CX + 94, 380), (CX + 112, 296)]),
              fill=skin_s + (55,))
    # not: sol rim-light MASKELI cizilir (draw_character icinde face_mask ile) -
    # boylece sacin ustunde tel gibi durmaz, sadece ten kenarinda okunur


def _draw_hair_front(d, C, k, char):
    def P(pts):
        return [(x * k, y * k) for x, y in pts]

    hair, hair_d, hair_l = C["hair"], C["hair_dark"], C["hair_light"]
    if C["hair_style"] == "messy":  # Arda: daginik perceler
        fringe = [(CX - 142, 300), (CX - 146, 208), (CX - 116, 146), (CX - 66, 92), (CX, 66),
                  (CX + 66, 92), (CX + 116, 146), (CX + 146, 208), (CX + 142, 300),
                  (CX + 120, 198), (CX + 96, 186), (CX + 80, 210), (CX + 58, 188),
                  (CX + 36, 198), (CX + 12, 182), (CX - 12, 194), (CX - 36, 180),
                  (CX - 58, 198), (CX - 82, 188), (CX - 104, 200), (CX - 126, 186)]
        d.polygon(P(fringe), fill=hair + (255,))
        for pts, col in ((
                [(CX - 100, 194), (CX - 74, 118), (CX - 36, 84), (CX - 8, 96), (CX - 46, 148), (CX - 76, 192)], hair_l),
                ([(CX + 84, 204), (CX + 112, 138), (CX + 126, 198), (CX + 116, 264), (CX + 98, 236)], hair_d),
                ([(CX + 16, 184), (CX + 46, 98), (CX + 82, 118), (CX + 62, 168), (CX + 30, 180)], hair_l)):
            d.polygon(P(pts), fill=col + (225,))
    elif C["hair_style"] == "long":  # Defne: yan ayrım + uzun on tutamlar
        fringe = [(CX - 148, 330), (CX - 150, 190), (CX - 110, 120), (CX - 30, 74), (CX + 40, 74),
                  (CX + 120, 122), (CX + 150, 200), (CX + 150, 330), (CX + 138, 210),
                  (CX + 96, 176), (CX + 40, 168), (CX - 20, 160), (CX - 80, 172), (CX - 126, 214)]
        d.polygon(P(fringe), fill=hair + (255,))
        # yan tutamlar (yuz kenarini cerceveler, kulakta biter)
        for sgn in (-1, 1):
            side = [(CX + sgn * 148, 240), (CX + sgn * 168, 380), (CX + sgn * 156, 520),
                    (CX + sgn * 122, 540), (CX + sgn * 134, 400), (CX + sgn * 126, 268)]
            d.polygon(P(side), fill=hair + (255,))
        for pts, col in ((
                [(CX - 110, 190), (CX - 60, 118), (CX - 10, 104), (CX - 44, 156), (CX - 84, 196)], hair_l),
                ([(CX + 60, 150), (CX + 110, 130), (CX + 132, 186), (CX + 104, 214)], hair_d)):
            d.polygon(P(pts), fill=col + (220,))
    else:  # selim: kisa sac + sapka
        fringe = [(CX - 142, 280), (CX - 144, 190), (CX - 110, 132), (CX - 40, 96), (CX + 30, 96),
                  (CX + 110, 132), (CX + 144, 190), (CX + 142, 280), (CX + 130, 200),
                  (CX + 60, 172), (CX - 20, 168), (CX - 96, 186), (CX - 128, 214)]
        d.polygon(P(fringe), fill=hair + (255,))
        # kontrolor sapkasi (imza aksesuar 1): duz cap + altın cerceve + rozet
        cap = [(CX - 176, 150), (CX - 168, 78), (CX - 120, 34), (CX, 20), (CX + 120, 34),
               (CX + 168, 78), (CX + 176, 150), (CX + 150, 140), (CX + 90, 118), (CX, 112),
               (CX - 90, 118), (CX - 150, 140)]
        d.polygon(P(cap), fill=(44, 56, 78, 255))
        d.polygon(P([(CX - 176, 150), (CX + 176, 150), (CX + 168, 176), (CX - 168, 176)]),
                  fill=(30, 38, 56, 255))  # siperlik
        d.line(P([(CX - 168, 152), (CX + 168, 152)]), fill=(206, 176, 96, 255),
               width=max(3, int(7 * k)))
        # sapka rozeti
        d.ellipse([(CX - 26) * k, 62 * k, (CX + 26) * k, 110 * k], fill=(206, 176, 96, 255),
                  outline=(120, 96, 40, 255), width=max(2, int(3 * k)))
        d.line([(CX - 10) * k, 86 * k, (CX + 10) * k, 86 * k], fill=(80, 64, 30, 255),
               width=max(2, int(4 * k)))


def _seg(d, k, p1, p2, width, color):
    d.line([(p1[0] * k, p1[1] * k), (p2[0] * k, p2[1] * k)], fill=color,
           width=max(3, int(width * k)), joint="curve")
    for p in (p1, p2):
        r = width * 0.5
        d.ellipse([(p[0] - r) * k, (p[1] - r) * k, (p[0] + r) * k, (p[1] + r) * k], fill=color)


def _hand(d, k, wrist, direction, skin):
    dx, dy = direction
    palm_end = (wrist[0] + dx * 76, wrist[1] + dy * 76)
    _seg(d, k, wrist, palm_end, 58, skin)
    for ang in (-0.38, -0.13, 0.13, 0.38):
        ca, sa = math.cos(ang), math.sin(ang)
        fx = palm_end[0] + (dx * ca - dy * sa) * 52
        fy = palm_end[1] + (dy * ca + dx * sa) * 52
        _seg(d, k, palm_end, (fx, fy), 14, skin)
    bx = wrist[0] + (dx * .6 - dy * .8) * 58
    by = wrist[1] + (dy * .6 + dx * .8) * 58
    _seg(d, k, (wrist[0] + dx * 30, wrist[1] + dy * 30), (bx, by), 16, skin)


def _ticket(d, k, center, angle_deg, skin):
    """Kontrolor biletine: isim alani BOS (AGENTS 4.11: rastgele isim yok)."""
    w, h = 132, 76
    card = Image.new("RGBA", (int((w + 20) * k), int((h + 20) * k)), (0, 0, 0, 0))
    cd = ImageDraw.Draw(card)
    x0, y0 = 10 * k, 10 * k
    cd.rounded_rectangle([x0, y0, x0 + w * k, y0 + h * k], radius=8 * k,
                         fill=(238, 232, 214, 255), outline=(120, 112, 96, 255), width=max(2, int(3 * k)))
    # bos isim satiri + kesik cizgi
    cd.line([(x0 + 14 * k), (y0 + 40 * k), (x0 + (w - 14) * k, y0 + 40 * k)],
            fill=(150, 142, 124, 255), width=max(2, int(3 * k)))
    for i in range(6):
        xx = x0 + (18 + i * 18) * k
        cd.line([xx, y0 + 20 * k, xx + 10 * k, y0 + 20 * k], fill=(90, 84, 72, 255),
                width=max(2, int(3 * k)))
    cd.line([x0 + 14 * k, y0 + 58 * k, x0 + 70 * k, y0 + 58 * k], fill=(170, 120, 60, 255),
            width=max(2, int(4 * k)))
    card = card.rotate(angle_deg, resample=Image.BICUBIC, expand=True)
    return card, (int(center[0] * k - card.width / 2), int(center[1] * k - card.height / 2))


def draw_character(char, head_w=420, mouth="closed", eyes="normal", brow="normal",
                   gaze=(0.0, 0.0), tilt=0.0, breath=0.0, armL=14, armR=22,
                   elbowL=16, elbowR=16, prop=None, eyes_open=1.0):
    C = CHARS[char]
    key = (char, int(head_w), mouth, eyes, brow, round(gaze[0] * 2) / 2, round(gaze[1] * 2) / 2,
           round(tilt), round(breath * 4) / 4, round(armL / 4) * 4, round(armR / 4) * 4,
           round(elbowL / 6) * 6, round(elbowR / 6) * 6, prop, round(eyes_open * 8) / 8)
    if key in _cache:
        return _cache[key]

    scale = head_w / 300.0
    k = scale * 2  # 2x supersample
    W2, H2 = int(CW * k), int(CH * k)

    def S(box):
        return [v * k for v in box]

    def P(pts):
        return [(x * k, y * k) for x, y in pts]

    skin = C["skin"] + (255,)
    skin_sh = C["skin_shade"] + (255,)

    # ---------- GOVDE ----------
    base = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    torso_mask = Image.new("L", (W2, H2), 0)
    md = ImageDraw.Draw(torso_mask)
    shoulder_y = 512 - breath * 7
    torso_pts = [(CX - 56, 462), (CX - 208, shoulder_y + 18), (CX - 256, shoulder_y + 84),
                 (CX - 270, 950), (CX + 270, 950), (CX + 256, shoulder_y + 84),
                 (CX + 208, shoulder_y + 18), (CX + 56, 462)]
    md.polygon(P(torso_pts), fill=255)
    top_grad = _grad(W2, H2, C["top"], C["top_dark"], left_boost=0.10)
    base.paste(top_grad, (0, 0), torso_mask)
    d = ImageDraw.Draw(base, "RGBA")

    if C["outfit"] == "hoodie":
        d.polygon(P([(CX - 42, 468), (CX + 42, 468), (CX, 566)]), fill=C["inner"] + (255,))
        d.pieslice(S([CX - 108, 438, CX + 108, 548]), start=0, end=180, fill=C["top_dark"] + (255,))
        d.line(P([(CX, 566), (CX, 948)]), fill=(20, 26, 32, 255), width=max(3, int(5 * k)))
        for fy in range(586, 936, 18):
            d.line(P([(CX - 8, fy), (CX + 8, fy)]), fill=C["top_lite"] + (170,),
                   width=max(2, int(2 * k)))
        for sx, ex, ey in ((-26, -44, 648), (26, 48, 642)):
            pts = [(CX + sx, 524), (CX + sx * 1.7, 580), (CX + ex, ey)]
            d.line(P(pts), fill=(214, 220, 226, 255), width=max(3, int(6 * k)), joint="curve")
        d.rounded_rectangle(S([CX - 116, 776, CX + 116, 900]), radius=16 * k,
                            outline=C["top_dark"] + (230,), width=max(3, int(5 * k)))
    elif C["outfit"] == "uniform":
        # gomlek yaka + dugmeler + omuz epauletleri + rozet (imza aksesuar 2)
        d.polygon(P([(CX - 60, 466), (CX, 560), (CX + 60, 466), (CX + 24, 452), (CX, 494),
                     (CX - 24, 452)]), fill=C["inner"] + (255,))
        d.polygon(P([(CX - 66, 462), (CX - 8, 556), (CX - 40, 470)]), fill=C["top_lite"] + (255,))
        d.polygon(P([(CX + 66, 462), (CX + 8, 556), (CX + 40, 470)]), fill=C["top_lite"] + (255,))
        d.line(P([(CX, 566), (CX, 948)]), fill=C["top_dark"] + (255,), width=max(3, int(5 * k)))
        for fy in range(600, 930, 66):
            d.ellipse(S([CX - 11, fy, CX + 11, fy + 22]), fill=(206, 176, 96, 255),
                      outline=(110, 88, 40, 255), width=max(2, int(2 * k)))
        for sgn in (-1, 1):
            d.rounded_rectangle(S([CX + sgn * 236 - 44, shoulder_y + 30, CX + sgn * 236 + 44,
                                   shoulder_y + 62]), radius=8 * k, fill=C["top_dark"] + (255,),
                                outline=(34, 42, 58, 255), width=max(2, int(3 * k)))
            d.line(P([(CX + sgn * 236 - 30, shoulder_y + 46), (CX + sgn * 236 + 30, shoulder_y + 46)]),
                   fill=(206, 176, 96, 255), width=max(2, int(5 * k)))
        # gogs rozeti
        d.ellipse(S([CX + 96, 620, CX + 156, 680]), fill=(206, 176, 96, 255),
                  outline=(110, 88, 40, 255), width=max(2, int(3 * k)))
        d.line(P([(CX + 112, 650), (CX + 140, 650)]), fill=(90, 72, 34, 255), width=max(2, int(5 * k)))
    else:  # jacket (defne)
        d.polygon(P([(CX - 52, 466), (CX, 548), (CX + 52, 466), (CX + 30, 450), (CX, 500),
                     (CX - 30, 450)]), fill=C["inner"] + (255,))
        d.polygon(P([(CX - 74, 462), (CX - 14, 552), (CX - 46, 468)]), fill=C["top_lite"] + (255,))
        d.polygon(P([(CX + 74, 462), (CX + 14, 552), (CX + 46, 468)]), fill=C["top_lite"] + (255,))
        d.line(P([(CX, 556), (CX, 948)]), fill=C["top_dark"] + (255,), width=max(3, int(5 * k)))
        for fy in range(596, 930, 74):
            d.ellipse(S([CX - 9, fy, CX + 9, fy + 18]), fill=(58, 54, 44, 255))

    # cel golge (sag taraf) + sol rim omuz
    d.polygon(P([(CX + 150, shoulder_y + 30), (CX + 256, shoulder_y + 84), (CX + 270, 950),
                 (CX + 170, 950)]), fill=(16, 24, 36, 115))
    d.line(P([(CX - 250, shoulder_y + 20), (CX - 232, shoulder_y + 150), (CX - 260, 780)]),
           fill=C["rim"] + (150,), width=max(2, int(5 * k)), joint="curve")

    # ---------- KOLLAR (FK: omuz -> dirsek -> bilek) ----------
    def arm(side, raise_deg, elbow_deg, with_ticket=False):
        sgn = -1 if side == "L" else 1
        sh = (CX + sgn * 234, shoulder_y + 36)
        a1 = math.radians(raise_deg)
        dir1 = (sgn * math.sin(a1), math.cos(a1))
        el = (sh[0] + dir1[0] * 206, sh[1] + dir1[1] * 206)
        a2 = a1 + math.radians(elbow_deg) * sgn
        dir2 = (sgn * math.sin(a2), math.cos(a2))
        wr = (el[0] + dir2[0] * 190, el[1] + dir2[1] * 190)
        wr = (max(40, min(CW - 140, wr[0])), max(40, min(CH - 60, wr[1])))
        _seg(d, k, sh, el, 74, C["top_dark"] + (255,))
        d.line([(sh[0] * k, sh[1] * k), (el[0] * k, el[1] * k)], fill=C["top"] + (255,),
               width=max(4, int(46 * k)))
        _seg(d, k, el, wr, 58, C["top"] + (255,))
        m1 = (wr[0] - dir2[0] * 32, wr[1] - dir2[1] * 32)
        _seg(d, k, m1, wr, 66, C["top_dark"] + (255,))
        perp = (-dir2[1] * sgn, dir2[0] * sgn)
        d.line([((el[0] + perp[0] * 25) * k, (el[1] + perp[1] * 25) * k),
                ((wr[0] + perp[0] * 25) * k, (wr[1] + perp[1] * 25) * k)],
               fill=(14, 22, 32, 150), width=max(3, int(7 * k)))
        if with_ticket:
            _seg(d, k, wr, (wr[0] + dir2[0] * 40, wr[1] + dir2[1] * 40), 44, skin)
            tc = (wr[0] + dir2[0] * 78, wr[1] + dir2[1] * 78)
            card, off = _ticket(d, k, tc, -math.degrees(a2) * 0.5, skin)
            base.alpha_composite(card, off)
        else:
            _hand(d, k, wr, dir2, skin)
        return wr

    arm("L", armL, elbowL)
    arm("R", armR, elbowR, with_ticket=(prop == "ticket"))

    # ---------- KAFA ----------
    back_layer = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    bhd = ImageDraw.Draw(back_layer, "RGBA")
    head_layer = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    hd = ImageDraw.Draw(head_layer, "RGBA")
    bhd.rounded_rectangle(S([CX - 50, 420, CX + 50, 500]), radius=20 * k, fill=(skin[0] - 22, skin[1] - 34, skin[2] - 36, 255))
    face_mask = Image.new("L", (W2, H2), 0)
    fmd = ImageDraw.Draw(face_mask)
    fmd.polygon(P(_face_pts()), fill=255)  # YUZ MASKESI (ten gradyani buraya duser)
    _draw_head(hd, bhd, C, k, mouth, eyes, brow, gaze, eyes_open, char)
    skin_grad = _grad(W2, H2, C["skin"], (C["skin"][0] - 18, C["skin"][1] - 35, C["skin"][2] - 40),
                      left_boost=0.06)
    base_face = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    base_face.paste(skin_grad, (0, 0), face_mask)
    head_layer = Image.alpha_composite(back_layer, Image.alpha_composite(base_face, head_layer))
    # sol rim-light: TEN uzerinde, ONCE (sac/sapka ustune cikmasin diye fringe'den once)
    rim_layer = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    rmd = ImageDraw.Draw(rim_layer, "RGBA")
    rim_pts = [(CX, 140), (CX - 96, 150), (CX - 140, 196), (CX - 158, 266),
               (CX - 136, 344), (CX - 104, 398), (CX - 66, 432)]
    rmd.line(P(rim_pts), fill=C["rim"] + (150,), width=max(2, int(4 * k)), joint="curve")
    from PIL import ImageChops
    rim_layer.putalpha(ImageChops.multiply(rim_layer.split()[3], face_mask))
    head_layer = Image.alpha_composite(head_layer, rim_layer)
    # sac on kitle + sapka: AYRI taze katmanda (eski hd referansi artik gecerli degil)
    fringe_layer = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fringe_layer, "RGBA")
    _draw_hair_front(fd, C, k, char)
    head_layer = Image.alpha_composite(head_layer, fringe_layer)
    if abs(tilt) > 0.01:
        head_layer = head_layer.rotate(-tilt, resample=Image.BICUBIC, expand=False,
                                       center=(CX * k, 462 * k))
    base.alpha_composite(head_layer)

    # temas golgesi
    sh_img = Image.new("RGBA", (W2, int(90 * k)), (0, 0, 0, 0))
    shd = ImageDraw.Draw(sh_img)
    shd.ellipse([int((CX - 280) * k), int(18 * k), int((CX + 280) * k), int(78 * k)], fill=(0, 0, 0, 120))
    base.alpha_composite(sh_img.filter(ImageFilter.GaussianBlur(10 * k)), (0, int(878 * k)))

    final = base.resize((int(CW * scale), int(CH * scale)), Image.LANCZOS)
    pivot = (CX * scale, 462 * scale)
    _cache[key] = (final, pivot)
    return final, pivot
