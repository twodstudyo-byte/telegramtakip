# -*- coding: utf-8 -*-
"""
Mert - katmanli vektor kukla motoru (@karakter-tasarimi kurallari).

Katmanlar (25+):
  govde: temas golgesi, hoodie govde (maske gradyan), ic tisort, kapson/yaka,
         fermuar + disleri + cekme, kanguru cep, ipler+uclar, kumas kivrimlari
         (koyu/acik), cel-shading golgeler, sol kenar rim-light
  kollar (FK: omuz -> dirsek -> bilek): ust kol, on kol, manşet, golge cizgisi,
         avuc + 4 parmak + basparmak, telefon (el uzerine sarilan parmaklar)
  kafa: boyun + cene golgesi, sac arka kitle, kulaklar (+ic golge), yuz (maske
        gradyan), yanak cel golgesi, burun (kopru/kanat/golge/parlama),
        goz beyazi (badem), iris + kenar halkasi, pupilla (bakis489), catchlight,
        ust goz kapagi + kirpisma cizgisi, alt kapak, gozalti golgesi,
        kaslar (normal/worried/angry/surprised + tel cizgiler),
        agiz viseme'leri (closed/EH/AH/OO/smile: dudak, dis, dil, agiz boslugu),
        sac on kitle + püskül uclari, 6 sac tutami (koyu/acik/parlama),
        sac tutam ayirma cizgileri, alin sac golgesi, sol rim-light kontur

Parametreler:
  head_w   : bas genisligi (px, final olcekte)
  mouth    : closed | EH | AH | OO | smile
  eyes     : normal | wide | worried(gozler kisik+yukari bakis)
  brow     : normal | worried | angry | surprised
  gaze     : (-1..1, -1..1) pupilla kaymasi
  tilt     : kafa egimi (derece, + saga)
  breath   : -1..1 nefes fazi (omuzlar kalkar iner)
  armL/armR: omuzdan kaldirma derecesi (0=asagi, 90=yana, 150=yukari)
  elbowR/L : dirsek bukme (derece, icedogru)
  prop     : None | "phone"
  hand_over_mouth: sag el agzin uzerinde (sok jesti)
  eyes_open: 0..1 kirpma acikligi
Donus: (katman RGBA, boyun_pivotu_xy) -- pivot layer koordinatlarindadir.
"""
import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

_cache = {}

# tasarim birimleri (head_w=300 bazli)
CW, CH = 920, 920
CX = 460
SKIN_TOP = (240, 205, 170)
SKIN_BOT = (222, 170, 130)
SKIN_SHADE = (198, 142, 104)
HAIR = (52, 38, 30)
HAIR_DARK = (38, 28, 22)
HAIR_LIGHT = (102, 76, 54)
HOOD_TOP = (60, 87, 99)
HOOD_BOT = (35, 51, 62)
LIP = (166, 92, 80)
DARK_LINE = (42, 33, 28)
RIM = (175, 215, 240)

# Dizi bazinda karakter profilleri (AGENTS 4.16): sac/kiyafet/aksesuar diziye ozel
PROFILES = {
    "varsayilan": dict(hair=(52, 38, 30), hair_dark=(38, 28, 22), hair_light=(102, 76, 54),
                       hood_top=(60, 87, 99), hood_bot=(35, 51, 62),
                       arm_dark=(44, 62, 76), arm_mid=(56, 78, 92), arm_fore=(46, 66, 80),
                       cap=False, stripe=False),
    "gorevli": dict(hair=(30, 26, 24), hair_dark=(18, 16, 15), hair_light=(64, 56, 50),
                    hood_top=(38, 52, 66), hood_bot=(22, 30, 40),
                    arm_dark=(28, 40, 52), arm_mid=(38, 54, 68), arm_fore=(30, 44, 56),
                    cap=True, stripe=True),
    "pijama": dict(hair=(74, 52, 34), hair_dark=(54, 38, 26), hair_light=(124, 96, 64),
                   hood_top=(96, 100, 108), hood_bot=(62, 66, 74),
                   arm_dark=(66, 70, 78), arm_mid=(84, 90, 98), arm_fore=(70, 76, 84),
                   cap=False, stripe=False),
    "fenerci": dict(hair=(168, 168, 170), hair_dark=(116, 116, 118), hair_light=(208, 208, 210),
                    hood_top=(198, 166, 62), hood_bot=(146, 120, 42),
                    arm_dark=(150, 126, 46), arm_mid=(172, 144, 54), arm_fore=(158, 132, 48),
                    cap=True, stripe=False, beard=True,
                    cap_color=(238, 238, 236), cap_brim=(120, 128, 138)),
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
    right = [(CX, 62), (CX + 80, 78), (CX + 138, 120), (CX + 165, 190), (CX + 160, 270), (CX + 138, 345),
             (CX + 105, 400), (CX + 65, 435), (CX + 25, 448), (CX, 450)]
    left = [(x, y) for x, y in right[-2::-1]]
    left = [(2 * CX - x, y) for x, y in left]
    return right + left


def _almond(cx, cy, w, h):
    pts = []
    for i in range(9):
        u = i / 8
        x = cx - w / 2 + u * w
        y = cy - math.sin(u * math.pi) * h / 2
        pts.append((x, y))
    for i in range(8, -1, -1):
        u = i / 8
        x = cx - w / 2 + u * w
        y = cy + math.sin(u * math.pi) * h * 0.38
        pts.append((x, y))
    return pts


def _draw_head(features_d, back_d, mask_d, k, mouth, eyes, brow, gaze, eyes_open, pal=None):
    pal = pal or PROFILES["varsayilan"]
    def S(box):
        return [v * k for v in box]

    def P(pts):
        return [(x * k, y * k) for x, y in pts]

    gx, gy = gaze
    d = features_d
    # --- sac arka kitle (yuzun arkasinda ayri katmanda cizilir, yuze asla tasma yapamaz) ---
    # Yanlar kulak ustunde (y~235) biter: yanak kenarinda siyah yama olusmaz (AGENTS 4.5 yuz temizligi)
    back = [(CX, 38), (CX + 90, 52), (CX + 145, 105), (CX + 165, 200), (CX + 160, 238),
            (CX + 122, 168), (CX, 96), (CX - 122, 168), (CX - 160, 238),
            (CX - 165, 200), (CX - 145, 105), (CX - 90, 52)]
    back_d.polygon(P(back), fill=pal["hair_dark"] + (255,))
    # --- yuz maskesi ---
    mask_d.polygon(P(_face_pts()), fill=255)
    # --- kulaklar ---
    for ex in (CX - 148, CX + 148):
        d.ellipse(S([ex - 27, 228, ex + 27, 302]), fill=(226, 176, 138, 255))
        d.ellipse(S([ex - 14, 248, ex + 12, 286]), fill=(198, 142, 104, 255))
        d.arc(S([ex - 16, 244, ex + 16, 288]), start=200, end=340, fill=(160, 108, 78, 255), width=max(2, int(3 * k)))
    # --- burun ---
    d.polygon(P([(CX + 12, 272), (CX + 20, 272), (CX + 8, 322), (CX, 330), (CX - 4, 322)]), fill=SKIN_SHADE + (120,))
    d.line(P([(CX - 8, 278), (CX - 12, 318)]), fill=(244, 214, 178, 170), width=max(2, int(3 * k)))
    d.ellipse(S([CX - 22, 326, CX + 22, 340]), fill=(196, 144, 108, 130))
    for nx in (CX - 12, CX + 12):
        d.arc(S([nx - 9, 318, nx + 9, 334]), start=20, end=170, fill=(150, 104, 76, 220), width=max(2, int(3 * k)))
    # --- gozler ---
    eye_h_base = 30 if eyes == "wide" else (24 if eyes == "worried" else 27)
    eye_h = max(3.0, eye_h_base * eyes_open)
    for sgn in (-1, 1):
        ecx = CX + sgn * 74
        ecy = 252
        pts = _almond(ecx, ecy, 64, eye_h)
        d.polygon(P(pts), fill=(248, 246, 242, 255))
        if eyes_open > 0.12:
            ir = 15 if eyes == "wide" else 16.5
            ix = ecx + gx * 14  # AGENTS 4.5: goz takibi belirgin (nesneye bakis kameraya bakistan ayirt edilir)
            iy = ecy + gy * 9 + 1
            d.ellipse(S([ix - ir, iy - ir, ix + ir, iy + ir]), fill=(100, 68, 42, 255))
            d.ellipse(S([ix - ir, iy - ir, ix + ir, iy + ir]), outline=(52, 34, 22, 255), width=max(2, int(3 * k)))
            d.ellipse(S([ix - 7, iy - 7, ix + 7, iy + 7]), fill=(16, 12, 10, 255))
            d.ellipse(S([ix - 5, iy - 7, ix + 5, iy + 3]), fill=(255, 255, 255, 245))
            d.ellipse(S([ix - 2, iy + 5, ix + 3, iy + 10]), fill=(255, 255, 255, 180))
        # ust kapak + kirpisma cizgisi
        lid = _almond(ecx, ecy - 2, 66, eye_h + 4)
        top_half = lid[:9]
        d.line(P(top_half), fill=DARK_LINE + (255,), width=max(3, int(5 * k)), joint="curve")
        d.arc(S([ecx - 34, ecy - eye_h * .95 - 8, ecx + 34, ecy - 2]), start=200, end=340,
              fill=(150, 104, 78, 160), width=max(2, int(3 * k)))
        # alt kapak + gozalti golgesi (uc gecesi!)
        d.arc(S([ecx - 30, ecy + 2, ecx + 30, ecy + eye_h * .8 + 6]), start=15, end=165,
              fill=(176, 132, 104, 190), width=max(2, int(3 * k)))
        d.arc(S([ecx - 32, ecy + 10, ecx + 32, ecy + eye_h * .8 + 18]), start=20, end=160,
              fill=(150, 108, 84, 65), width=max(3, int(5 * k)))  # Sensec: temiz yuz (golge yamasi yok)
    # kaslar sac PERCEMININ ALTINDA degil ustunde cizilir (asagida, sac blokundan sonra)
    # fenerci profili: gri sakal + bıyık (çene bandı yüze tam oturur; ağız üstüne çizilir)
    if pal.get("beard"):
        d.polygon(P([(CX - 146, 272), (CX - 130, 368), (CX - 66, 436), (CX, 450), (CX + 66, 436),
                     (CX + 130, 368), (CX + 146, 272), (CX + 104, 290), (CX + 72, 372), (CX, 392),
                     (CX - 72, 372), (CX - 104, 290)]), fill=pal["hair_light"] + (240,))
        # bıyık: burun altı iki kanat
        d.polygon(P([(CX - 6, 360), (CX - 46, 352), (CX - 54, 366), (CX - 8, 374)]), fill=pal["hair_light"] + (240,))
        d.polygon(P([(CX + 6, 360), (CX + 46, 352), (CX + 54, 366), (CX + 8, 374)]), fill=pal["hair_light"] + (240,))
        # yaş çizgileri: alin yatay + kazayaglari (goz dis koseleri)
        for wy in (206, 218):
            d.arc(S([CX - 92, wy - 14, CX + 92, wy + 14]), start=25, end=155, fill=(150, 108, 84, 95), width=max(2, int(3 * k)))
        for sgn in (-1, 1):
            ecx = CX + sgn * 74
            for dy in (-7, 0, 7):
                d.line(P([(ecx + sgn * 34, 252 + dy), (ecx + sgn * 50, 250 + dy * 2)]),
                       fill=(150, 108, 84, 95), width=max(2, int(2 * k)))
    # --- agiz (viseme) ---
    my = 384
    if mouth == "AH":
        d.ellipse(S([CX - 35, my - 19, CX + 35, my + 19]), fill=(88, 38, 36, 255), outline=LIP + (255,), width=max(2, int(4 * k)))
        d.rounded_rectangle(S([CX - 23, my - 17, CX + 23, my - 6]), radius=3 * k, fill=(248, 244, 238, 255))
        for tx in (-8, 1, 10):
            d.line(P([(CX + tx, my - 16), (CX + tx, my - 7)]), fill=(190, 180, 170, 255), width=max(2, int(2 * k)))
        d.ellipse(S([CX - 21, my + 4, CX + 21, my + 21]), fill=(196, 104, 96, 255))
        d.ellipse(S([CX - 10, my + 10, CX + 10, my + 18]), fill=(214, 128, 118, 255))
    elif mouth == "EH":
        d.ellipse(S([CX - 28, my - 9, CX + 28, my + 9]), fill=(92, 42, 40, 255), outline=LIP + (255,), width=max(2, int(4 * k)))
        d.rounded_rectangle(S([CX - 16, my - 8, CX + 16, my - 2]), radius=2 * k, fill=(248, 244, 238, 255))
        d.ellipse(S([CX - 12, my + 3, CX + 12, my + 10]), fill=(196, 104, 96, 255))
    elif mouth == "OO":
        d.ellipse(S([CX - 18, my - 18, CX + 18, my + 18]), fill=(88, 38, 36, 255))
        d.ellipse(S([CX - 18, my - 18, CX + 18, my + 18]), outline=LIP + (255,), width=max(4, int(7 * k)))
        d.arc(S([CX - 10, my - 16, CX + 10, my - 2]), start=200, end=340, fill=(248, 244, 238, 255), width=max(3, int(4 * k)))
    elif mouth == "smile":
        d.arc(S([CX - 34, my - 16, CX + 34, my + 18]), start=25, end=155, fill=(146, 84, 74, 255), width=max(3, int(6 * k)))
        d.ellipse(S([CX - 16, my + 6, CX + 16, my + 13]), fill=(196, 130, 112, 90))
    else:  # closed
        bend = 7 if brow == "worried" else 2
        d.arc(S([CX - 30, my - 12 - bend, CX + 30, my + 10 - bend]), start=10, end=170,
              fill=(146, 84, 74, 255), width=max(3, int(6 * k)))
        d.ellipse(S([CX - 15, my + 8 - bend, CX + 15, my + 15 - bend]), fill=(205, 140, 122, 120))
    # --- sac arka kitleyi ozellik katmanina da ciz: ten gradyani sac ustunde serit birakmasin ---
    d.polygon(P(back), fill=HAIR_DARK + (255,))
    # --- sac on kitle + puskul ---
    fringe = [(CX - 140, 300), (CX - 144, 210), (CX - 118, 150), (CX - 70, 96), (CX, 70), (CX + 70, 96), (CX + 118, 150),
              (CX + 144, 210), (CX + 140, 300), (CX + 122, 200), (CX + 100, 190), (CX + 84, 208), (CX + 62, 192), (CX + 40, 196),
              (CX + 16, 186), (CX - 8, 192), (CX - 32, 184), (CX - 56, 196), (CX - 80, 190), (CX - 104, 198), (CX - 124, 188)]
    d.polygon(P(fringe), fill=pal["hair"] + (255,))
    # sac tutamlari: koyu golge + acik parlamalar + sirt sweep
    strands = [
        ([(CX - 104, 196), (CX - 78, 120), (CX - 40, 86), (CX - 10, 96), (CX - 48, 150), (CX - 78, 194)], pal["hair_light"]),
        ([(CX - 34, 184), (CX, 84), (CX + 46, 84), (CX + 62, 116), (CX + 16, 128), (CX - 14, 172)], pal["hair_light"]),
        ([(CX + 84, 208), (CX + 112, 140), (CX + 130, 200), (CX + 122, 270), (CX + 102, 240)], HAIR_DARK),
        ([(CX + 16, 186), (CX + 46, 100), (CX + 84, 120), (CX + 64, 170), (CX + 32, 182)], (108, 82, 58)),
        ([(CX - 82, 172), (CX - 58, 104), (CX - 24, 92), (CX - 36, 140), (CX - 64, 180)], (108, 82, 58)),
    ]
    for pts, col in strands:
        d.polygon(P(pts), fill=col + (220,))
    # tutam ayirma cizgileri
    for pts in [[(CX - 78, 192), (CX - 40, 120)], [(CX - 14, 176), (CX + 12, 104)], [(CX + 58, 202), (CX + 80, 128)],
                [(CX - 102, 194), (CX - 84, 150)], [(CX + 32, 188), (CX + 58, 132)]]:
        d.line(P(pts), fill=(28, 20, 16, 190), width=max(2, int(3 * k)))
    # parlatma cizgileri (isik yonu: sol)
    for pts in [[(CX - 90, 190), (CX - 54, 110)], [(CX - 22, 160), (CX + 8, 98)], [(CX - 112, 230), (CX - 100, 170)]]:
        d.line(P(pts), fill=(158, 126, 92, 150), width=max(2, int(4 * k)))
    # gorevli profili: sapka (kubbe + on siperlik, kaslarin hafif ustunde)
    if pal.get("cap"):
        d.pieslice(S([CX - 150, 14, CX + 150, 196]), start=180, end=360, fill=pal.get("cap_color", (46, 64, 86)) + (255,))
        # siperlik: onden yamuk plaka (daire degil; sacla temasli, kopukluk yok)
        d.polygon(P([(CX - 122, 148), (CX + 122, 148), (CX + 104, 182), (CX - 104, 182)]),
                  fill=pal.get("cap_brim", (32, 46, 64)) + (255,))
        # yirpranma izleri (scuffs)
        d.line(P([(CX - 80, 60), (CX - 30, 84)]), fill=(120, 124, 128, 160), width=max(2, int(3 * k)))
        d.line(P([(CX + 40, 48), (CX + 78, 72)]), fill=(120, 124, 128, 140), width=max(2, int(3 * k)))
        d.ellipse(S([CX - 10, 18, CX + 10, 38]), fill=(186, 154, 96, 255))
    # --- kaslar (purcusun USTUNDE; anime dilinde kaslar sacin ustunden okunur) ---
    for sgn in (-1, 1):
        ix = CX + sgn * 34
        ox = CX + sgn * 108
        if brow == "worried":
            iy, oy = 210, 232
        elif brow == "angry":
            iy, oy = 238, 214
        elif brow == "surprised":
            iy, oy = 200, 198
        else:
            iy, oy = 222, 226
        mx, my = (ix + ox) / 2, min(iy, oy) - (10 if brow in ("normal", "surprised") else 4)
        pts = [(ix, iy), (mx, my), (ox, oy)]
        d.line(P(pts), fill=(44, 32, 26, 255), width=max(5, int(13 * k)), joint="curve")  # Sensec: belirgin kas mimiği
        for u in (0.25, 0.5, 0.75):  # kas tel cizgileri
            bx = ix + (ox - ix) * u
            by = iy + (oy - iy) * u - 3
            d.line(P([(bx, by - 6), (bx + sgn * 5, by + 7)]), fill=(110, 86, 64, 210), width=max(2, int(2 * k)))
    # AGENTS 4.3: kas uzerinde yarim saydam ten seridi KALDIRILDI (alin golgesi yok)
    # yanak cel golgesi (sag taraf, isik soldan)
    d.polygon(P([(CX + 130, 250), (CX + 152, 320), (CX + 112, 402), (CX + 88, 380), (CX + 108, 290)]), fill=SKIN_SHADE + (50,))  # Sensec: sade/net yuz
    # sol rim-light kontur
    left_outline = [(CX, 62), (CX - 80, 78), (CX - 138, 120), (CX - 165, 190), (CX - 160, 270), (CX - 138, 345), (CX - 105, 400), (CX - 65, 435)]
    d.line(P(left_outline), fill=RIM + (130,), width=max(2, int(4 * k)), joint="curve")


def _seg(d, k, p1, p2, width, color):
    d.line([(p1[0] * k, p1[1] * k), (p2[0] * k, p2[1] * k)], fill=color, width=max(3, int(width * k)), joint="curve")
    for p in (p1, p2):
        r = width * 0.5
        d.ellipse([(p[0] - r) * k, (p[1] - r) * k, (p[0] + r) * k, (p[1] + r) * k], fill=color)


def _hand(d, k, wrist, direction, skin=(228, 178, 140, 255), spread=1.0):
    dx, dy = direction
    px, py = -dy, dx
    palm_end = (wrist[0] + dx * 78, wrist[1] + dy * 78)
    _seg(d, k, wrist, palm_end, 60, skin)
    # parmaklar
    for i, ang in enumerate((-0.38, -0.13, 0.13, 0.38)):
        ca, sa = math.cos(ang * spread), math.sin(ang * spread)
        fx = palm_end[0] + (dx * ca - dy * sa) * 54
        fy = palm_end[1] + (dy * ca + dx * sa) * 54
        _seg(d, k, palm_end, (fx, fy), 15, skin)
    # basparmak
    bx = wrist[0] + (dx * .6 - dy * .8) * 60
    by = wrist[1] + (dy * .6 + dx * .8) * 60
    _seg(d, k, (wrist[0] + dx * 30, wrist[1] + dy * 30), (bx, by), 17, skin)
    # tirnak parlamalari
    for ang in (-0.13, 0.13):
        ca, sa = math.cos(ang * spread), math.sin(ang * spread)
        fx = palm_end[0] + (dx * ca - dy * sa) * 46
        fy = palm_end[1] + (dy * ca + dx * sa) * 46
        d.ellipse([(fx - 6) * k, (fy - 5) * k, (fx + 6) * k, (fy + 5) * k], fill=(244, 220, 196, 200))
    return palm_end


def _phone(d, k, center, angle_deg):
    # AGENTS 4.5: Telefon boyutu insan eli oranina uygun kucultuldu (78x152)
    wpx, hpx = 78, 152
    ph = Image.new("RGBA", (int((wpx + 24) * k), int((hpx + 24) * k)), (0, 0, 0, 0))
    pd = ImageDraw.Draw(ph)
    x0, y0 = 12 * k, 12 * k
    pd.rounded_rectangle([x0, y0, x0 + wpx * k, y0 + hpx * k], radius=12 * k, fill=(16, 18, 24, 255),
                         outline=(150, 158, 170, 255), width=max(2, int(2.5 * k)))
    scr = _grad(int(wpx * k) - 12 * k, int(hpx * k) - 12 * k, (30, 216, 196), (18, 120, 128))
    ph.alpha_composite(scr, (int(x0 + 6 * k), int(y0 + 6 * k)))
    pd = ImageDraw.Draw(ph)
    pd.rounded_rectangle([x0 + 10 * k, y0 + 44 * k, x0 + (wpx - 10) * k, y0 + 70 * k], radius=7 * k, fill=(240, 246, 250, 235))
    pd.ellipse([x0 + 34 * k, y0 + 84 * k, x0 + 44 * k, y0 + 94 * k], fill=(235, 245, 250, 200))
    ph = ph.rotate(angle_deg, resample=Image.BICUBIC, expand=True)
    return ph


def _phone_grip_fingers(d, k, center, angle_deg, sgn=1, skin=(228, 178, 140, 255)):
    """Parmaklar telefonun ortasina degil, sag/sol yan kenarlarina yerlestirilir."""
    wpx, hpx = 78, 152
    rad = math.radians(-angle_deg)
    ca, sa = math.cos(rad), math.sin(rad)

    def rot_pt(lx, ly):
        return (center[0] + lx * ca - ly * sa, center[1] + lx * sa + ly * ca)

    # basparmak bir yan kenarda, 4 parmak ucu karsi yan kenari kavrar
    thumb_side = -1 if sgn > 0 else 1
    tb1 = rot_pt(thumb_side * (wpx * 0.54), 24)
    tb2 = rot_pt(thumb_side * (wpx * 0.44), 4)
    _seg(d, k, tb1, tb2, 16, skin)
    for dy_off in (-32, -12, 8, 28):
        f_out = rot_pt(-thumb_side * (wpx * 0.54), dy_off + 2)
        f_in = rot_pt(-thumb_side * (wpx * 0.41), dy_off)
        _seg(d, k, f_out, f_in, 13, skin)


def draw_mert(head_w=460, mouth="closed", eyes="normal", brow="normal", gaze=(0.0, 0.0),
              tilt=0.0, breath=0.0, armL=14, armR=22, elbowL=18, elbowR=18,
              prop=None, hand_over_mouth=False, eyes_open=1.0, profile="varsayilan", pal_override=None):
    pal = PROFILES.get(profile, PROFILES["varsayilan"])
    if pal_override:
        pal = dict(pal)
        pal.update(pal_override)
    key = (profile, repr(sorted((pal_override or {}).items())), int(head_w), mouth, eyes, brow, round(gaze[0] * 2) / 2, round(gaze[1] * 2) / 2,
           round(tilt), round(breath * 4) / 4, round(armL / 4) * 4, round(armR / 4) * 4,
           round(elbowL / 6) * 6, round(elbowR / 6) * 6, prop, hand_over_mouth, round(eyes_open * 8) / 8)
    if key in _cache:
        return _cache[key]

    scale = head_w / 300.0
    k = scale * 2  # 2x supersample
    W2, H2 = int(CW * k), int(CH * k)

    def S(box):
        return [v * k for v in box]

    def P(pts):
        return [(x * k, y * k) for x, y in pts]

    # ---------- GOVDE ----------
    base = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    d = ImageDraw.Draw(base, "RGBA")
    torso_mask = Image.new("L", (W2, H2), 0)
    md = ImageDraw.Draw(torso_mask)
    shoulder_y = 512 - breath * 7
    torso_pts = [(CX - 58, 462), (CX - 210, shoulder_y + 18), (CX - 258, shoulder_y + 84),
                 (CX - 272, 920), (CX + 272, 920), (CX + 258, shoulder_y + 84),
                 (CX + 210, shoulder_y + 18), (CX + 58, 462)]
    md.polygon(P(torso_pts), fill=255)
    hood = _grad(W2, H2, pal["hood_top"], pal["hood_bot"], left_boost=0.10)
    base.paste(hood, (0, 0), torso_mask)
    d = ImageDraw.Draw(base, "RGBA")
    # ic tisort V
    d.polygon(P([(CX - 42, 468), (CX + 42, 468), (CX, 566)]), fill=(24, 28, 34, 255))
    d.line(P([(CX - 42, 468), (CX, 566), (CX + 42, 468)]), fill=(90, 110, 120, 140), width=max(2, int(3 * k)))
    # kapson/yaka bandi
    d.pieslice(S([CX - 108, 438, CX + 108, 548]), start=0, end=180, fill=(44, 66, 78, 255))
    d.arc(S([CX - 108, 438, CX + 108, 548]), start=0, end=180, fill=(120, 150, 164, 160), width=max(2, int(4 * k)))
    # fermuar
    d.line(P([(CX, 566), (CX, 918)]), fill=(16, 22, 28, 255), width=max(3, int(5 * k)))
    for fy in range(586, 906, 18):
        d.line(P([(CX - 8, fy), (CX + 8, fy)]), fill=(150, 160, 168, 170), width=max(2, int(2 * k)))
    d.rounded_rectangle(S([CX - 9, 600, CX + 9, 634]), radius=4 * k, fill=(170, 178, 186, 255))
    # kanguru cep
    d.rounded_rectangle(S([CX - 118, 756, CX + 118, 884]), radius=16 * k, outline=(20, 28, 36, 220), width=max(3, int(5 * k)))
    d.line(P([(CX - 118, 788), (CX - 62, 756)]), fill=(20, 28, 36, 220), width=max(3, int(5 * k)))
    d.line(P([(CX + 118, 788), (CX + 62, 756)]), fill=(20, 28, 36, 220), width=max(3, int(5 * k)))
    # ipler
    for sx, ex, ey in [(-26, -44, 648), (26, 48, 642)]:
        pts = [(CX + sx, 524), (CX + sx * 1.7, 580), (CX + ex, ey)]
        d.line(P(pts), fill=(205, 212, 218, 255), width=max(3, int(6 * k)), joint="curve")
        d.rounded_rectangle(S([CX + ex - 6, ey, CX + ex + 6, ey + 20]), radius=3 * k, fill=(170, 178, 186, 255))
    # kumas kivrimlari (koyu + acik ciftleri)
    folds_dark = [[(CX - 190, 640), (CX - 100, 690), (CX - 10, 672)], [(CX + 180, 650), (CX + 112, 700), (CX + 28, 688)],
                  [(CX - 170, 820), (CX - 90, 860), (CX - 10, 844)], [(CX + 165, 830), (CX + 90, 866), (CX + 16, 850)]]
    folds_lite = [[(CX - 190, 654), (CX - 100, 704), (CX - 10, 686)], [(CX + 180, 664), (CX + 112, 714), (CX + 28, 702)]]
    for pts in folds_dark:
        d.line(P(pts), fill=(16, 24, 32, 150), width=max(3, int(6 * k)), joint="curve")
    for pts in folds_lite:
        d.line(P(pts), fill=(140, 170, 188, 90), width=max(2, int(4 * k)), joint="curve")
    # gorevli profili: reflektorlu cerit (uniform imzasi)
    if pal.get("stripe"):
        d.rounded_rectangle(S([CX - 228, 640, CX + 228, 666]), radius=8 * k, fill=(186, 206, 172, 230))
        d.rounded_rectangle(S([CX - 228, 656, CX + 228, 666]), radius=4 * k, fill=(130, 152, 128, 200))
    # cel golge: sag taraf + kol alti
    d.polygon(P([(CX + 150, shoulder_y + 30), (CX + 258, shoulder_y + 84), (CX + 272, 920), (CX + 170, 920)]),
              fill=(18, 28, 38, 110))
    d.polygon(P([(CX - 240, 620), (CX - 160, 690), (CX - 210, 880), (CX - 258, 880)]), fill=(18, 28, 38, 90))
    # sol rim-light omuz
    d.line(P([(CX - 252, shoulder_y + 20), (CX - 232, shoulder_y + 150), (CX - 262, 760)]),
           fill=RIM + (150,), width=max(2, int(5 * k)), joint="curve")

    # ---------- KOLLAR (FK) ----------
    def arm(side, raise_deg, elbow_deg, with_phone=False):
        sgn = -1 if side == "L" else 1
        sh = (CX + sgn * 238, shoulder_y + 36)
        a1 = math.radians(raise_deg)
        dir1 = (sgn * math.sin(a1), math.cos(a1))
        el = (sh[0] + dir1[0] * 212, sh[1] + dir1[1] * 212)
        a2 = a1 + math.radians(elbow_deg) * sgn  # on kol ice/yukari bukulur (telefon yuz yaninda)
        dir2 = (sgn * math.sin(a2), math.cos(a2))
        wr = (el[0] + dir2[0] * 196, el[1] + dir2[1] * 196)
        wr = (max(40, min(CW - 140, wr[0])), max(40, min(CH - 40, wr[1])))
        # ust kol + on kol (hoodie)
        _seg(d, k, sh, el, 76, pal["arm_dark"] + (255,))
        d.line([(sh[0] * k, sh[1] * k), (el[0] * k, el[1] * k)], fill=pal["arm_mid"] + (255,), width=max(4, int(48 * k)))
        _seg(d, k, el, wr, 60, pal["arm_fore"] + (255,))
        # manset
        m1 = (wr[0] - dir2[0] * 34, wr[1] - dir2[1] * 34)
        _seg(d, k, m1, wr, 70, (32, 46, 58, 255))
        # golge cizgisi (alt kenar)
        perp = (-dir2[1] * sgn, dir2[0] * sgn)
        d.line([((el[0] + perp[0] * 26) * k, (el[1] + perp[1] * 26) * k),
                ((wr[0] + perp[0] * 26) * k, (wr[1] + perp[1] * 26) * k)],
               fill=(18, 28, 38, 150), width=max(3, int(7 * k)))
        if with_phone:
            cxp = max(70, min(CW - 70, wr[0] + dir2[0] * 46))
            cyp = max(120, min(CH - 120, wr[1] + dir2[1] * 46))
            pang = -math.degrees(a2) * 0.55 + (12 if sgn > 0 else -12)
            # Avuc/bilek telefonu arkadan tutar, telefon ustte, parmaklar yan kenarlari sarar
            _seg(d, k, wr, (cxp, cyp), 46, (214, 164, 126, 255))
            ph = _phone(d, k, (cxp, cyp), angle_deg=pang)
            base.alpha_composite(ph, (int(cxp * k - ph.width / 2), int(cyp * k - ph.height / 2)))
            _phone_grip_fingers(d, k, (cxp, cyp), pang, sgn=sgn)
        else:
            _hand(d, k, wr, dir2)
        return wr

    arm("L", armL, elbowL)
    if not hand_over_mouth:
        arm("R", armR, elbowR, with_phone=(prop == "phone"))
    else:
        # sag kol kisaca: omuzdan dirsege, el agiza
        sh = (CX + 238, shoulder_y + 36)
        el = (CX + 330, 660)
        _seg(d, k, sh, el, 84, pal["arm_fore"] + (255,))

    # ---------- KAFA (egilebilir ayri katman) ----------
    back_layer = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    bhd = ImageDraw.Draw(back_layer, "RGBA")
    head_layer = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    hd = ImageDraw.Draw(head_layer, "RGBA")
    # boyun: genis ve cene altina gomulu (sakal gorunumu vermez)
    bhd.rounded_rectangle(S([CX - 52, 420, CX + 52, 500]), radius=20 * k, fill=(214, 164, 126, 255))
    bhd.polygon(P([(CX - 52, 420), (CX + 52, 420), (CX + 30, 446), (CX - 30, 446)]), fill=(190, 140, 106, 120))
    face_mask = Image.new("L", (W2, H2), 0)
    fmd = ImageDraw.Draw(face_mask)
    _draw_head(hd, bhd, fmd, k, mouth, eyes, brow, gaze, eyes_open, pal=pal)
    skin = _grad(W2, H2, SKIN_TOP, SKIN_BOT, left_boost=0.06)
    base_face = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    base_face.paste(skin, (0, 0), face_mask)
    head_layer = Image.alpha_composite(back_layer, Image.alpha_composite(base_face, head_layer))
    if abs(tilt) > 0.01:
        head_layer = head_layer.rotate(-tilt, resample=Image.BICUBIC, expand=False, center=(CX * k, 462 * k))
    base.alpha_composite(head_layer)
    d = ImageDraw.Draw(base, "RGBA")

    if hand_over_mouth:
        # el agzin uzerinde: avuc agizi kapatir, parmaklar asagi bakar
        _seg(d, k, (CX + 330, 660), (CX + 120, 430), 64, pal["arm_fore"] + (255,))
        mx, my = CX + 14, 420  # avuc cene altinda, parmaklar YUKARI agzin uzerine kapanir (sok jesti)
        hand_col = (212, 158, 118, 255)  # yuzden koyu: el golgede okunur
        d.ellipse(S([mx - 56, my - 30, mx + 56, my + 42]), fill=hand_col)
        d.ellipse(S([mx - 56, my - 30, mx + 56, my + 42]), outline=(170, 122, 90, 230), width=max(2, int(4 * k)))
        for i, fx in enumerate((mx - 40, mx - 14, mx + 13, mx + 39)):
            _seg(d, k, (fx, my - 14), (fx + (i - 1.5) * 7, my - 82), 15, hand_col)
        _seg(d, k, (mx - 52, my - 18), (mx - 88, my - 52), 18, hand_col)  # basparmak yana

    # temas golgesi (masa ustunde oturma hissi)
    sh_img = Image.new("RGBA", (W2, int(90 * k)), (0, 0, 0, 0))
    shd = ImageDraw.Draw(sh_img)
    shd.ellipse([int((CX - 285) * k), int(18 * k), int((CX + 285) * k), int(78 * k)], fill=(0, 0, 0, 120))
    base.alpha_composite(sh_img.filter(ImageFilter.GaussianBlur(10 * k)), (0, int(838 * k)))

    final = base.resize((int(CW * scale), int(CH * scale)), Image.LANCZOS)
    pivot = (CX * scale, 462 * scale)
    _cache[key] = (final, pivot)
    return final, pivot
