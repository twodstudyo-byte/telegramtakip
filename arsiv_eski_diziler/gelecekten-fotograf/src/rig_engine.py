# -*- coding: utf-8 -*-
"""
Eklem tabanli 2D karakter rig motoru (Faz-3).

Parametrik gorunumden (cast profili) katmanli grafik-roman parcalari uretir:
  body  : govde/kiyafet (cel-shading, katlanma cizgileri)
  head  : kafa (sac/sakal/kas/ten golgelemesi)
  eyes  : open | narrow | closed (blink)
  mouth : closed | slightly_open | open | wide_shock | tense (RMS genligine gore)

Tum parcalar buyuk cozunurlukte cache'lenir; render tarafi bu katmanlari
boyun pivotundan birlestirip nefes/nod/push-in ile canli tutar.
Bilinmeyen (siluet) parametresinde tum parcalar koyu golge + parlayan goz olur.
"""
import math

from PIL import Image, ImageDraw

_CACHE = {}


def _rgb(v, fallback=(120, 90, 70)):
    try:
        s = str(v or "").strip().lstrip("#")
        return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:
        return fallback


def _shade(c, f):
    return tuple(max(0, min(255, int(x * f))) for x in c)


def _key(params, part, state=""):
    return (tuple(sorted((str(k), str(v)) for k, v in params.items())), part, state)


def params_from_cast(ch, prof):
    """cast girdisi + karakter_profili -> rig parametreleri (yeni dizi otomatik uyumlanir)."""
    ch = ch or {}
    prof = prof or {}
    cid = str(ch.get("id") or ch.get("karakter_id") or "")
    name = str(ch.get("name") or "")
    if cid == "bilinmeyen" or name.lower().startswith("bilinmeyen"):
        return {"siluet": True, "cinsiyet": "erkek", "sac_rengi": "#14181F",
                "sakal": "", "kiyafet_rengi": "#14181F", "goz_rengi": "#7CF2FF"}
    if cid == "zeynep" or "zeynep" in name.lower():
        iki = prof.get("ikinci_karakter") or {}
        return {"cinsiyet": "kadin", "sac_stili": "kisa koyu bob", "sac_rengi": "#241A14",
                "sakal": "", "kiyafet_rengi": "#3A3F4A", "kiyafet_tipi": "trenckot",
                "goz_rengi": "#5A3A22", "yas": "30", "gorunum": iki.get("gorunum_ozeti", "")}
    ana = prof.get("ana_karakter") or {}
    return {"cinsiyet": ana.get("cinsiyet") or "erkek", "sac_stili": ana.get("sac_stili", ""),
            "sac_rengi": ana.get("sac_rengi") or "#2A1D16", "sakal": ana.get("sakal_biyik", ""),
            "kiyafet_rengi": ana.get("kiyafet_rengi") or "#2B2F36",
            "kiyafet_tipi": ana.get("kiyafet_tipi", ""), "goz_rengi": "#6B4423",
            "yas": ana.get("yas_grubu", "")}


def _ten(params):
    if params.get("siluet"):
        return (22, 26, 34)
    return (232, 190, 168) if str(params.get("cinsiyet", "")).lower().startswith("kad") else (214, 164, 128)


def _sac_rengi(params):
    if params.get("siluet"):
        return (18, 22, 30)
    return _rgb(params.get("sac_rengi"), (42, 29, 22))


def body_layer(params):
    """Govde: omuzlar + kiyafet (cel-shading: koyu yan golge + acik rim). Canvas 1000x760."""
    k = _key(params, "body")
    if k in _CACHE:
        return _CACHE[k]
    W, Hh = 1000, 760
    sil = bool(params.get("siluet"))
    kıy = _shade(_rgb(params.get("kiyafet_rengi"), (43, 47, 54)), 0.35 if sil else 1.0)
    koyu = _shade(kıy, 0.62)
    acik = _shade(kıy, 1.28)
    ten = _ten(params)
    im = Image.new("RGBA", (W, Hh), (0, 0, 0, 0))
    d = ImageDraw.Draw(im, "RGBA")
    # boyun
    d.rectangle([452, 0, 548, 150], fill=_shade(ten, 0.88) + (255,))
    d.rectangle([452, 90, 548, 150], fill=_shade(ten, 0.7) + (255,))
    # govde ana sekil: omuzlar genis, bele dogru daralir
    d.polygon([(200, 210), (340, 110), (660, 110), (800, 210), (860, Hh), (140, Hh)], fill=kıy + (255,))
    # yakalar / lapel
    tip = str(params.get("kiyafet_tipi", "")).lower()
    if "tren" in tip or "trenckot" in tip:
        d.polygon([(430, 100), (500, 300), (430, 380), (390, 180)], fill=koyu + (255,))
        d.polygon([(570, 100), (500, 300), (570, 380), (610, 180)], fill=koyu + (255,))
        d.rectangle([210, 430, 790, 472], fill=koyu + (255,))  # kemer
        d.rectangle([468, 430, 532, 472], outline=acik + (255,), width=6)
    else:
        d.polygon([(435, 95), (500, 260), (455, 330), (405, 170)], fill=koyu + (255,))
        d.polygon([(565, 95), (500, 260), (545, 330), (595, 170)], fill=koyu + (255,))
    # gomlek V (ten/koyu gomlek)
    d.polygon([(455, 105), (545, 105), (500, 250)], fill=_shade(ten, 0.94) + (255,))
    # dugmeler + orta cizgi
    d.line([(500, 250), (500, Hh)], fill=koyu + (220,), width=5)
    for _y in (330, 430, 530, 630):
        d.ellipse([488, _y, 512, _y + 24], fill=acik + (255,))
    # cel-shading: sag taraf golge, sol kenar rim isigi
    golge = Image.new("RGBA", (W, Hh), (0, 0, 0, 0))
    gd = ImageDraw.Draw(golge)
    gd.polygon([(620, 100), (820, 230), (875, Hh), (620, Hh)], fill=(8, 10, 16, 120))
    gd.line([(205, 220), (150, Hh)], fill=acik + (130,), width=7)
    im.alpha_composite(golge)
    # kumas kivrimlari
    d = ImageDraw.Draw(im, "RGBA")
    for _x0, _y0, _x1, _y1 in ((300, 300, 360, 520), (700, 300, 640, 520), (420, 560, 470, 720), (600, 560, 560, 720)):
        d.line([(_x0, _y0), (_x1, _y1)], fill=koyu + (150,), width=5)
    _CACHE[k] = im
    return im


def _sac_arka(im, params, W, Hh):
    """Arka sac kitle (yuzun arkasinda): uzun/bob stillerinde yan paneller."""
    d = ImageDraw.Draw(im, "RGBA")
    sac = _sac_rengi(params)
    stil = str(params.get("sac_stili", "")).lower()
    if "uzun" in stil or "bob" in stil:
        d.polygon([(150, 120), (670, 120), (700, 700), (600, 740), (560, 420), (260, 420), (220, 740), (120, 700)],
                  fill=sac + (255,))
        d.polygon([(150, 120), (300, 90), (260, 420), (170, 520)], fill=_shade(sac, 1.25) + (255,))


def head_layer(params, emotion="worried"):
    """Kafa katmani: yuz + sac + sakal + kas + cel golge. Canvas 820x820 (boyun pivott alt ortada)."""
    k = _key(params, "head", emotion)
    if k in _CACHE:
        return _CACHE[k]
    W, Hh = 820, 820
    sil = bool(params.get("siluet"))
    ten = _ten(params)
    sac = _sac_rengi(params)
    im = Image.new("RGBA", (W, Hh), (0, 0, 0, 0))
    _sac_arka(im, params, W, Hh)
    d = ImageDraw.Draw(im, "RGBA")
    # kulaklar
    for _ex in (128, 640):
        d.ellipse([_ex, 360, _ex + 52, 480], fill=_shade(ten, 0.92) + (255,))
    # yuz: oval + cene daralmasi
    d.ellipse([170, 90, 650, 730], fill=ten + (255,))
    d.polygon([(230, 560), (590, 560), (500, 760), (320, 760)], fill=ten + (255,))
    # yuz cel golgesi (sag taraf) + sol rim
    golge = Image.new("RGBA", (W, Hh), (0, 0, 0, 0))
    gd = ImageDraw.Draw(golge)
    gd.polygon([(500, 120), (650, 300), (630, 700), (500, 760)], fill=(30, 18, 12, 85 if not sil else 140))
    gd.arc([185, 105, 635, 720], start=95, end=205, fill=_shade(ten, 1.18) + (140,), width=8)
    im.alpha_composite(golge)
    d = ImageDraw.Draw(im, "RGBA")
    # sakal (varsa): cene bolgesi + biyik
    sakal_txt = str(params.get("sakal", "")).lower()
    if sakal_txt and sakal_txt not in ("yok", "none", "-"):
        sak = _shade(sac, 0.85)
        d.polygon([(250, 520), (570, 520), (540, 740), (410, 790), (280, 740)], fill=sak + (255,))
        d.ellipse([340, 560, 480, 615], fill=sak + (255,))
    # on sac (percem): stile gore tepe sekli
    stil = str(params.get("sac_stili", "")).lower()
    if "bob" in stil or "kadin" in str(params.get("cinsiyet", "")).lower():
        d.pieslice([165, 60, 655, 430], start=180, end=360, fill=sac + (255,))
        d.rectangle([165, 230, 655, 300], fill=sac + (255,))
    elif "uzun" in stil:
        d.pieslice([165, 45, 655, 420], start=180, end=360, fill=sac + (255,))
    else:  # daginik/kisa: testere uclu percen
        pts = [(170, 330), (185, 180), (250, 240), (290, 120), (365, 205), (420, 85),
               (480, 190), (540, 115), (580, 220), (640, 180), (655, 330)]
        d.polygon(pts, fill=sac + (255,))
        d.polygon([(210, 260), (330, 150), (430, 130), (300, 300)], fill=_shade(sac, 1.3) + (200,))
    # kaslar (duygu)
    kas_c = _shade(sac, 0.8)
    for _cx, _yon in ((300, 1), (520, -1)):
        if emotion == "angry":
            _pts = [(_cx - 75, 330 + 26 * _yon), (_cx + 75, 330 - 6 * _yon)]
        elif emotion == "worried":
            _pts = [(_cx - 75, 322), (_cx + 75, 322 - 18 * _yon)]
        elif emotion == "surprised":
            _pts = [(_cx - 75, 300), (_cx + 75, 300)]
        else:
            _pts = [(_cx - 75, 322), (_cx + 75, 322)]
        d.line(_pts, fill=kas_c + (255,), width=13)
    # burun: L cizgi + golge
    d.line([(418, 460), (398, 560), (432, 578)], fill=_shade(ten, 0.72) + (255,), width=7)
    d.ellipse([388, 555, 448, 592], fill=_shade(ten, 0.8) + (160,))
    _CACHE[k] = im
    return im


def eyes_layer(params, state="open"):
    """Go z katmani: open | narrow | closed (ayni kanvas, head ile birebir ustuste biner)."""
    k = _key(params, "eyes", state)
    if k in _CACHE:
        return _CACHE[k]
    W, Hh = 820, 820
    sil = bool(params.get("siluet"))
    goz_r = (120, 242, 255) if sil else _rgb(params.get("goz_rengi"), (107, 68, 35))
    ten = _ten(params)
    im = Image.new("RGBA", (W, Hh), (0, 0, 0, 0))
    d = ImageDraw.Draw(im, "RGBA")
    for _cx in (279, 541):
        _cy = 361
        _ew, _eh = 150, 62
        if state == "closed":
            d.arc([_cx - _ew // 2, _cy - 26, _cx + _ew // 2, _cy + 30], start=15, end=165,
                  fill=(40, 26, 20, 255), width=9)
            d.arc([_cx - _ew // 2, _cy - 44, _cx + _ew // 2, _cy + 6], start=20, end=160,
                  fill=_shade(ten, 0.78) + (180,), width=5)
            continue
        if sil:
            _glow = Image.new("RGBA", (W, Hh), (0, 0, 0, 0))
            _gd = ImageDraw.Draw(_glow)
            _gd.ellipse([_cx - 95, _cy - 60, _cx + 95, _cy + 60], fill=(90, 220, 255, 70))
            im.alpha_composite(_glow.filter(__import__("PIL.ImageFilter", fromlist=["GaussianBlur"]).GaussianBlur(18)))
            d = ImageDraw.Draw(im, "RGBA")
        d.ellipse([_cx - _ew // 2, _cy - _eh // 2, _cx + _ew // 2, _cy + _eh // 2], fill=(245, 242, 235, 255))
        _ir = 27 if state == "open" else 23
        d.ellipse([_cx - _ir, _cy - _ir, _cx + _ir, _cy + _ir], fill=goz_r + (255,))
        d.ellipse([_cx - 12, _cy - 12, _cx + 12, _cy + 12], fill=(12, 10, 10, 255))
        d.ellipse([_cx - 14, _cy - 16, _cx - 2, _cy - 4], fill=(255, 255, 255, 235))
        if state == "narrow":
            d.polygon([(_cx - _ew // 2 - 4, _cy - _eh // 2 - 4), (_cx + _ew // 2 + 4, _cy - _eh // 2 - 4),
                       (_cx + _ew // 2 + 4, _cy - 2), (_cx - _ew // 2 - 4, _cy + 14)],
                      fill=_shade(ten, 0.92) + (255,))
        d.arc([_cx - _ew // 2 - 2, _cy - _eh // 2 - 6, _cx + _ew // 2 + 2, _cy + _eh // 2 + 4],
              start=185, end=355, fill=(30, 20, 16, 255), width=9)
    _CACHE[k] = im
    return im


def mouth_layer(params, shape="closed"):
    """Agiz katmani: closed | slightly_open | open | wide_shock | tense."""
    k = _key(params, "mouth", shape)
    if k in _CACHE:
        return _CACHE[k]
    W, Hh = 820, 820
    sil = bool(params.get("siluet"))
    cx, cy = 410, 640
    lip = (52, 34, 38) if sil else (128, 66, 60)
    im = Image.new("RGBA", (W, Hh), (0, 0, 0, 0))
    d = ImageDraw.Draw(im, "RGBA")
    if shape == "closed":
        d.arc([cx - 85, cy - 26, cx + 85, cy + 30], start=20, end=160, fill=lip + (255,), width=8)
        d.ellipse([cx - 34, cy + 8, cx + 34, cy + 26], fill=_shade(lip, 1.25) + (170,))
    elif shape == "slightly_open":
        d.ellipse([cx - 58, cy - 13, cx + 58, cy + 17], fill=(38, 16, 16, 255), outline=lip + (255,), width=4)
    elif shape == "open":
        d.ellipse([cx - 86, cy - 32, cx + 86, cy + 44], fill=(34, 12, 14, 255), outline=lip + (255,), width=5)
        d.rounded_rectangle([cx - 62, cy - 30, cx + 62, cy - 4], radius=8, fill=(240, 236, 224, 255))
    elif shape == "wide_shock":
        d.ellipse([cx - 95, cy - 58, cx + 95, cy + 72], fill=(30, 10, 12, 255), outline=lip + (255,), width=6)
        d.rounded_rectangle([cx - 66, cy - 54, cx + 66, cy - 20], radius=10, fill=(240, 236, 224, 255))
        d.ellipse([cx - 48, cy + 22, cx + 48, cy + 68], fill=(168, 84, 84, 255))
    else:  # tense: dis gri mas yokus (grimace)
        d.rounded_rectangle([cx - 88, cy - 26, cx + 88, cy + 28], radius=12, fill=(238, 232, 216, 255),
                            outline=lip + (255,), width=5)
        for _i in range(1, 6):
            _x = cx - 88 + _i * 29
            d.line([(_x, cy - 24), (_x, cy + 26)], fill=(150, 140, 120, 255), width=3)
        d.line([(cx - 88, cy + 1), (cx + 88, cy + 1)], fill=(150, 140, 120, 255), width=3)
    _CACHE[k] = im
    return im


def agiz_durumu(amp, panik=False):
    """RMS genliginden 5 agiz sekimden birini secer."""
    a = float(amp or 0.0)
    if panik and a < 0.30:
        return "tense"
    if a < 0.12:
        return "closed"
    if a < 0.30:
        return "slightly_open"
    if a < 0.62:
        return "open"
    if a < 0.85:
        return "wide_shock"
    return "tense"


def rig_boyutlari():
    return {"body": (1000, 760), "head": (820, 820)}
