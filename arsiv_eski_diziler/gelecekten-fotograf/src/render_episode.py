# -*- coding: utf-8 -*-
"""
Bolum 1 renderer: 1080x1920 @60fps, Pillow -> ffmpeg (H.264 + AAC).

Katmanlar: AI/painterly arka plan (kamera push + parallax kirpma) ->
Mert kukla (@mert_rig) -> sahne aksesuarlari (metal kutu, not karti, saat)
-> atmosfer (toz zerrecikleri, monitor parlamasi, isik titremesi)
-> altyazi / baslik / A-B panellari. Tum kritik icerik Instagram guvenli
bolgesinde: ust >=250px, alt <=1600px (1920-320), yanlar >=81px (max-width %85).
Ses: soundtrack.wav (ElevenLabs v3 + SFX ducking'li). Lip-sync: wav RMS zarfi.

Kullanim:
  python render_episode.py stills "0.8,2.0,6.0,..."   # QC kareleri + contact.jpg
  python render_episode.py render                      # tam film
"""
import json
import math
import os
import subprocess

def _ffmpeg_exe():
    import shutil as _sh
    _p = _sh.which("ffmpeg")
    if _p:
        return _p
    try:
        import imageio_ffmpeg as _iof
        return _iof.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


FFMPEG_EXE = _ffmpeg_exe()

import sys
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
EP = os.path.dirname(HERE)

# --- Dinamik bolum verisi: kartlar.json + hikaye_durumu.json profili (auto_producer yazar) ---
_KARTLAR = None
_DURUM = None


def _kartlar():
    global _KARTLAR
    if _KARTLAR is None:
        try:
            with open(os.path.join(EP, "kartlar.json"), encoding="utf-8") as _f:
                _KARTLAR = json.load(_f) or {}
        except Exception:
            _KARTLAR = {}
    return _KARTLAR


def _bolum_rozeti(fallback):
    k = _kartlar()
    n = k.get("bolum")
    if not n:
        return fallback
    adi = str(k.get("bolum_adi") or "").strip()
    if adi and "\u2022" in fallback:
        return "B\u00d6L\u00dcM %d \u2022 %s" % (int(n), adi.replace("i", "\u0130").replace("\u0131", "I").upper()[:26])
    return "B\u00d6L\u00dcM %d" % int(n)


def _durum():
    global _DURUM
    if _DURUM is None:
        try:
            with open(os.path.join(EP, "hikaye_durumu.json"), encoding="utf-8") as _f:
                _DURUM = json.load(_f) or {}
        except Exception:
            _DURUM = {}
    return _DURUM


def _hex_rgb(v, fallback):
    try:
        v = str(v or "").strip().lstrip("#")
        return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:
        return fallback


def _shade(rgb, f):
    return tuple(max(0, min(255, int(c * f))) for c in rgb)


def _rig_ayar():
    """hikaye_durumu karakter_profili -> (rig profil anahtari, pal_override dict)."""
    st = _durum()
    pal_state = st.get("sahne_paleti") or {}
    key = str(pal_state.get("rig_profil_anahtari") or "").strip()
    prof = st.get("karakter_profili") or {}
    ana = prof.get("ana_karakter") or {}
    if not ana and not key:
        return "", {}
    sac = _hex_rgb(ana.get("sac_rengi"), (52, 38, 30))
    kiy = _hex_rgb(ana.get("kiyafet_rengi"), (60, 87, 99))
    over = {"hair": sac, "hair_dark": _shade(sac, 0.72), "hair_light": _shade(sac, 1.45),
            "hood_top": kiy, "hood_bot": _shade(kiy, 0.62),
            "arm_dark": _shade(kiy, 0.78), "arm_mid": kiy, "arm_fore": _shade(kiy, 0.85)}
    aks = str(ana.get("aksesuar") or "").lower()
    if "sapka" in aks or "\u015fapka" in aks:
        over["cap"] = True
    _gri = (max(sac) - min(sac) <= 45) and min(sac) >= 110
    over["beard"] = bool(ana.get("yas_grubu") == "yasli" and _gri)
    return key, over


_RIG_KEY, _RIG_PAL = _rig_ayar()


def _tag_adi(speaker, fallback):
    """Konusma etiketi adi cast'tan (hikaye_durumu) gelir; yoksa kod ici varsayilan."""
    try:
        for ch in (_durum().get("cast") or []):
            if ch.get("id") == speaker and ch.get("name"):
                return str(ch["name"]).replace("i", "\u0130").replace("\u0131", "I").upper()[:18], fallback[1]
    except Exception:
        pass
    return fallback


_GRADE_LAYER = None
_GRADE_CACHED = False


def _sahne_grade(cv):
    """sahne_paleti renk derecesi: tek katman onbellek + hafif isik halesi."""
    global _GRADE_LAYER, _GRADE_CACHED
    if not _GRADE_CACHED:
        _GRADE_CACHED = True
        pal = (_durum().get("sahne_paleti") or {})
        ana_c = _hex_rgb(pal.get("ana_arka_plan_rengi"), None) if pal.get("ana_arka_plan_rengi") else None
        isik = _hex_rgb(pal.get("tek_isik_kaynagi_rengi"), (255, 217, 160))
        atm = str(pal.get("atmosfer_efekti") or "")
        if ana_c:
            layer = Image.new("RGBA", cv.size, (0, 0, 0, 0))
            layer.alpha_composite(Image.new("RGBA", cv.size, ana_c + (26,)))
            glow = Image.new("RGBA", cv.size, (0, 0, 0, 0))
            gd = ImageDraw.Draw(glow)
            r = 360 if atm == "fener" else 280
            a = 95 if atm == "fener" else 65
            cx, cy = int(W * 0.5), int(H * 0.38)
            gd.ellipse([cx - r, cy - r, cx + r, cy + r], fill=isik + (a,))
            layer.alpha_composite(glow.filter(ImageFilter.GaussianBlur(90)))
            if atm == "sis":
                layer.alpha_composite(Image.new("RGBA", cv.size, (190, 205, 225, 22)))
            _GRADE_LAYER = layer
    if _GRADE_LAYER is not None and cv.size == _GRADE_LAYER.size:
        out = cv.convert("RGBA")
        out.alpha_composite(_GRADE_LAYER)
        return out
    return cv


sys.path.insert(0, HERE)
import bg_painterly as bgp  # noqa: E402
from mert_rig import draw_mert  # noqa: E402

W, H, FPS = 1080, 1920, 30  # Faz-1 hiz: 30fps (uretim kalitesi crf17 ile korunur)
_FXB = os.path.join(EP, "assets", "fonts", "Montserrat-ExtraBold.ttf")
_FONT_BD = os.path.join(EP, "assets", "fonts", "Montserrat-Bold.ttf")
def _find_font(*cands):
    for c in cands:
        if c and os.path.exists(c):
            return c
    return cands[0]


FONT_B = _find_font(_FXB, "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", r"C:\Windows\Fonts\arialbd.ttf")
FONT_R = _find_font(_FONT_BD, "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", FONT_B)
BG_DIR = os.path.join(EP, "assets", "bg")


def font(sz, bold=True):
    return ImageFont.truetype(FONT_B if bold else FONT_R, sz)


def clamp(u, a=0.0, b=1.0):
    return max(a, min(b, u))


def ease(u):
    u = clamp(u)
    return u * u * (3 - 2 * u)


TL = json.load(open(os.path.join(EP, "timeline.json"), encoding="utf-8"))
ITEMS = TL["items"]
TOTAL = TL["total"]
EVENTS = TL["events"]
BY_SHOT = {it["shot"]: it for it in ITEMS}
SHOT_START = {}
for _it in ITEMS:
    if _it["shot"] not in SHOT_START:
        SHOT_START[_it["shot"]] = 0.0 if _it is ITEMS[0] else round(_it["start"] - _it["pre"], 3)
SHOT_END = {}
for s in sorted(BY_SHOT):
    nxt = [x for x in BY_SHOT if x > s]
    SHOT_END[s] = SHOT_START[min(nxt)] if nxt else TOTAL


def shot_at(t):
    s = 0
    for k in sorted(SHOT_START):
        if t >= SHOT_START[k]:
            s = k
    return s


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


# ---------- lip-sync zarfi ----------
def rms_env(it):
    with wave.open(os.path.join(EP, "assets", "voice", it["wav"])) as wf:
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
_mouth = {"m": "closed", "hold": 0}


def speaking(it, t):
    if it is None or it["speaker"] in ("dis_ses", "narrator"):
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


# ---------- kirpma / nefes ----------
def blink_schedule():
    rng = np.random.default_rng(14)
    iv, t = [], 1.1
    while t < TOTAL:
        iv.append((t, t + 0.15))
        t += 0.15 + rng.uniform(2.4, 5.0)
    return iv


BLINKS = blink_schedule()
SHOCK_WINDOWS = [(SHOT_START[3] - 0.2, SHOT_END[3] + 0.3), (SHOT_START[5] - 0.2, TOTAL)] if 3 in SHOT_START and 5 in SHOT_START else []


def eyes_open(t, base=1.0):
    for a, b in SHOCK_WINDOWS:
        if a <= t <= b:
            return 1.0
    for a, b in BLINKS:
        if a <= t <= b:
            u = (t - a) / (b - a)
            return 1.0 - (0.92 * (u / 0.3) if u < 0.3 else 0.92 * (1 - (u - 0.3) / 0.7))
    return base


def breath_for(t, shot):
    period = 1.9 if shot >= 3 else 4.2
    amp = 0.55 if shot >= 3 else 1.0
    return math.sin(2 * math.pi * t / period) * amp


# ---------- arka planlar (kamera kirpmasi icin 1.2x buyutulmus) ----------
BG_BIG = {}
BG_SOURCE = {}
for _name in ("bg1_room", "bg2_desk", "bg3_window", "bg4_door"):
    _im, _src = bgp.get_bg(_name, BG_DIR)
    _big = _im.resize((int(W * 1.22), int(H * 1.22)), Image.LANCZOS)
    BG_BIG[_name] = _big
    BG_SOURCE[_name] = _src
    print("BG", _name, _src, _im.size)

# Faz-3 tam sahne kareleri (assets/sahne/shot{n}.png): varsa kukla yerine ana goruntu
SAHNE_BIG = {}
for _shot in range(6):
    for _ext in (".png", ".jpg", ".jpeg", ".webp"):
        _p = os.path.join(EP, "assets", "sahne", f"shot{_shot}{_ext}")
        if os.path.exists(_p):
            try:
                SAHNE_BIG[_shot] = bgp.cover(Image.open(_p), int(W * 1.22), int(H * 1.22))
                print("SAHNE", _shot, _p)
            except Exception:
                pass
            break


# shot -> (bg, focal_x 0..1, focal_y 0..1, push_in?)
SHOT_BG = {
    0: ("bg1_room", 0.5, 0.5, True),     # dis ses: ayna karsilasmasi
    1: ("bg1_room", 0.52, 0.5, True),    # Mert yansimasini fark eder
    2: ("bg1_room", 0.5, 0.5, True),     # ayna close-up (bugulu yazi)
    3: ("bg1_room", 0.5, 0.48, True),    # panik: aynadan nefes sesi
    4: ("bg1_room", 0.5, 0.5, True),     # bilinmeyen ses: Mert + yansima ikilisi
    5: ("bg1_room", 0.5, 0.5, False),    # final: catlayan ayna, A/B altta
}


_BG_FRAME_CACHE = {}


_YUZ_VERI = {}
_ON_YUZ_CASCADE = None
_PROFIL_CASCADE = None
_GOZ_CASCADE = None


def _yuz_bul(shot):
    """Sahne karesinde bir kez yuz/agiz/goz kutularini bulur (buyuk gorsel koordinatlari); yoksa None."""
    if shot in _YUZ_VERI:
        return _YUZ_VERI[shot]
    _YUZ_VERI[shot] = None
    try:
        import cv2 as _cv2
        global _ON_YUZ_CASCADE, _PROFIL_CASCADE, _GOZ_CASCADE
        if _ON_YUZ_CASCADE is None:
            _base = _cv2.data.haarcascades
            _ON_YUZ_CASCADE = _cv2.CascadeClassifier(os.path.join(_base, "haarcascade_frontalface_default.xml"))
            _PROFIL_CASCADE = _cv2.CascadeClassifier(os.path.join(_base, "haarcascade_profileface.xml"))
            _GOZ_CASCADE = _cv2.CascadeClassifier(os.path.join(_base, "haarcascade_eye.xml"))
            if _ON_YUZ_CASCADE.empty():
                raise RuntimeError("cascade yuklenemedi")
        _big = SAHNE_BIG[shot]
        _arr = np.asarray(_big.convert("RGB"))
        _gray = _cv2.cvtColor(_arr, _cv2.COLOR_RGB2GRAY)
        _gray = _cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(_gray)
        _gray = _cv2.GaussianBlur(_gray, (3, 3), 0)
        _Himg = max(1, _gray.shape[0])

        def _adaylar(gray, casc):
            r = casc.detectMultiScale(gray, scaleFactor=1.05, minNeighbors=3, minSize=(48, 48))
            return [tuple(int(v) for v in f) for f in (r.tolist() if hasattr(r, "tolist") else [])]

        _cands = _adaylar(_gray, _ON_YUZ_CASCADE) or _adaylar(_gray, _PROFIL_CASCADE)
        if not _cands:
            _gf = _cv2.flip(_gray, 1)
            _tw = _gray.shape[1]
            _cands = [(_tw - (x + w), y, w, h) for (x, y, w, h) in _adaylar(_gf, _PROFIL_CASCADE)]
        if not _cands:
            return None
        _en_iyi = None
        for (x, y, w, h) in sorted(_cands, key=lambda f: -(f[2] * f[3]))[:4]:
            _cy = (y + h / 2) / _Himg
            if _cy > 0.68:
                continue
            _eyes = []
            try:
                _roi = _gray[y:y + int(h * 0.55), x:x + w]
                _er = _GOZ_CASCADE.detectMultiScale(_roi, scaleFactor=1.1, minNeighbors=6,
                                                     minSize=(max(12, int(w * 0.08)), max(8, int(h * 0.05))))
                _eyes = [tuple(int(v) for v in e) for e in (_er.tolist() if hasattr(_er, "tolist") else [])]
            except Exception:
                pass
            _skor = w * h * (1.6 if _eyes else 1.0) * (1.0 - 0.4 * _cy)
            if _en_iyi is None or _skor > _en_iyi[0]:
                _en_iyi = (_skor, (x, y, w, h), _eyes)
        if _en_iyi is None:
            return None
        _skor, (x, y, w, h), _eyes = _en_iyi
        _agiz = (x + int(w * 0.22), y + int(h * 0.68), x + int(w * 0.78), y + int(h * 0.97))
        if _eyes:
            _gozler = [(x + ex, y + ey, x + ex + ew, y + ey + eh) for (ex, ey, ew, eh) in _eyes[:2]]
        else:
            _gozler = [(x + int(w * 0.16), y + int(h * 0.32), x + int(w * 0.42), y + int(h * 0.50)),
                       (x + int(w * 0.58), y + int(h * 0.32), x + int(w * 0.84), y + int(h * 0.50))]
        _ten = (214, 164, 128)
        try:
            _bolgeler = [_arr[y + int(h * 0.10):y + int(h * 0.30), x + int(w * 0.30):x + int(w * 0.70)],
                         _arr[y + int(h * 0.55):y + int(h * 0.75), x + int(w * 0.02):x + int(w * 0.20)],
                         _arr[y + int(h * 0.55):y + int(h * 0.75), x + int(w * 0.80):x + int(w * 0.98)]]
            _med = []
            for _b in _bolgeler:
                if _b.size <= 30:
                    continue
                _f = _b.reshape(-1, 3).astype(float)
                _lum = _f.sum(axis=1)
                _sec = _f[_lum >= np.percentile(_lum, 70)]
                if len(_sec):
                    _med.append(np.median(_sec, axis=0))
            if _med:
                _ten = tuple(int(v) for v in np.mean(_med, axis=0))
        except Exception:
            pass
        _YUZ_VERI[shot] = {"yuz": (x, y, w, h), "agiz": _agiz, "gozler": _gozler, "ten": _ten}
        print("YUZ", shot, _YUZ_VERI[shot])
    except Exception as e:
        print(f"UYARI: yuz tespiti basarisiz shot{shot} ({e}); animasyonsuz devam")
        _YUZ_VERI[shot] = None
    return _YUZ_VERI[shot]


def _kirpma_zarfi(t):
    """Her ~3,7 sn'de bir 140ms'lik yumusak kirpma zarfi (0..1)."""
    ph = t % 3.7
    return math.sin(ph / 0.14 * math.pi) if ph < 0.14 else 0.0


def _yumusak_yapistir(cv, parca, x, y):
    from PIL import ImageChops
    _m = Image.new("L", parca.size, 0)
    _md = ImageDraw.Draw(_m)
    _md.rounded_rectangle([0, 0, parca.width, parca.height],
                          radius=max(1, min(parca.width, parca.height) // 3), fill=255)
    _m = _m.filter(ImageFilter.GaussianBlur(3))
    _p = parca.convert("RGBA")
    _p.putalpha(ImageChops.multiply(_p.split()[3], _m))
    cv.alpha_composite(_p, (int(x), int(y)))
    return cv


def _yuz_animasyonu(cv, shot, t, xform, amp, blink, freeze=False):
    """Agiz bolgesine jaw-drop + ic golge, gozlere kirpma bandi (feather maskeli, komsu karelerle uyumlu)."""
    from PIL import ImageChops
    yuz = _yuz_bul(shot)
    if yuz is None:
        return cv
    x0, y0, ww, wh = xform

    def _cev(box):
        bx0, by0, bx1, by1 = box
        return (int((bx0 - x0) * W / ww), int((by0 - y0) * H / wh),
                int((bx1 - x0) * W / ww), int((by1 - y0) * H / wh))

    if amp > 0.03 and not freeze:
        mx0, my0, mx1, my1 = _cev(yuz["agiz"])
        _fx, _fy, _fw, _fh = yuz["yuz"]
        _fy1 = min(H, int((_fy + _fh - y0) * H / wh))
        mx0 = max(0, mx0); my0 = max(0, my0); mx1 = min(W, mx1)
        if mx1 - mx0 > 10 and _fy1 - my0 > 14:
            _dy = int(17 * amp)
            _cy0 = my1 - max(4, int((my1 - my0) * 0.25))
            if _fy1 - _cy0 > 8 and _dy > 1:
                _cene = cv.crop((mx0, _cy0, mx1, _fy1))
                _yumusak_yapistir(cv, _cene, mx0, _cy0 + _dy)
            _ew = max(8, int((mx1 - mx0) * 0.62))
            _eh = max(4, int((my1 - my0) * (0.35 + 0.85 * amp)))
            _cxm = (mx0 + mx1) // 2
            _cym = (my0 + my1) // 2
            _golge = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            _gd = ImageDraw.Draw(_golge)
            _gd.ellipse([_cxm - _ew // 2, _cym - _eh // 2, _cxm + _ew // 2, _cym + _eh // 2],
                        fill=(24, 9, 9, int(235 * min(1.0, amp + 0.15))))
            cv.alpha_composite(_golge.filter(ImageFilter.GaussianBlur(3)))
    if blink > 0.05 and not freeze:
        _ten = yuz.get("ten", (214, 164, 128))
        for _g in yuz["gozler"]:
            gx0, gy0, gx1, gy1 = _cev(_g)
            gx0 = max(0, gx0); gy0 = max(0, gy0); gx1 = min(W, gx1); gy1 = min(H, gy1)
            if gx1 - gx0 > 8 and gy1 - gy0 > 5:
                _lh = max(4, int((gy1 - gy0) * 0.62))
                _ly = gy0 + ((gy1 - gy0) - _lh) // 2
                _kapak = Image.new("RGBA", (gx1 - gx0, _lh),
                                   (int(_ten[0] * 0.82), int(_ten[1] * 0.82), int(_ten[2] * 0.82), int(215 * blink)))
                _kd = ImageDraw.Draw(_kapak)
                _kd.line([(2, _lh // 2), ((gx1 - gx0) - 2, _lh // 2)],
                         fill=(42, 28, 20, int(205 * blink)), width=max(2, _lh // 6))
                _m = Image.new("L", _kapak.size, 0)
                _md = ImageDraw.Draw(_m)
                _md.rounded_rectangle([0, 0, _kapak.width, _kapak.height],
                                      radius=min(_kapak.width, _kapak.height) // 2, fill=255)
                _m = _m.filter(ImageFilter.GaussianBlur(3))
                _kapak.putalpha(ImageChops.multiply(_kapak.split()[3], _m))
                cv.alpha_composite(_kapak, (gx0, _ly))
    return cv


_DIS_CACHE = {}


def _dis_mekan_mi(shot):
    """Sahne dis mekan mi? (metin + sahne paleti ipucuyla; ic mekan oncelikli)"""
    if shot in _DIS_CACHE:
        return _DIS_CACHE[shot]
    _DIS_CACHE[shot] = False
    try:
        _metin = " ".join(str(_i.get("text", "")) for _i in ITEMS if _i.get("shot") == shot).lower()
        _mekan = str((_durum().get("sahne_paleti") or {}).get("mekan_adi") or "").lower()
        _birlesik = _metin + " " + _mekan
        _ic = ("atölye", "oda", "masa", "telsiz", "içeri", "içerde", "icerde", "ev ", "dükkan", "ofis")
        _dis = ("sokak", "kapı önü", "kapi önü", "dışarı", "disari", "cadde", "yağmurda", "yagmurda")
        _sonuc = any(k in _birlesik for k in _dis) and not any(k in _birlesik for k in _ic)
    except Exception:
        _sonuc = False
    _DIS_CACHE[shot] = _sonuc
    return _sonuc


_YAGMUR_KATMAN = None


def _yagmur_katmani(t):
    """Dis mekan yagmur katmani (onbellekli cizgi deseni, dikey kayan)."""
    global _YAGMUR_KATMAN
    if _YAGMUR_KATMAN is None:
        import random as _rnd
        _rng = _rnd.Random(7)
        _kat = Image.new("RGBA", (W, H + 400), (0, 0, 0, 0))
        _d = ImageDraw.Draw(_kat)
        for _ in range(900):
            _x = _rng.uniform(-50, W)
            _y = _rng.uniform(0, H + 400)
            _l = _rng.uniform(18, 46)
            _d.line([(_x, _y), (_x - 6, _y + _l)], fill=(170, 205, 230, _rng.randint(35, 95)), width=2)
        _YAGMUR_KATMAN = _kat
    _off = int((t * 650) % H)
    _out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    _out.alpha_composite(_YAGMUR_KATMAN, (0, -_off))
    _out.alpha_composite(_YAGMUR_KATMAN, (0, H - _off))
    return _out



_TH_CACHES = {}


def _talking_kare(shot, t, active):
    """HF talking-head klibi varsa o anki kareyi dondurur; yoksa None (OpenCV fallback)."""
    if active is None or active.get("speaker") in ("dis_ses", "narrator"):
        return None
    _p = os.path.join(EP, "assets", "talkhead", f"shot{shot}.mp4")
    if not os.path.exists(_p):
        return None
    try:
        import cv2 as _cv2
    except Exception:
        return None
    _cap = _TH_CACHES.get(shot)
    if _cap is None:
        _cap = _cv2.VideoCapture(_p)
        if not _cap.isOpened():
            return None
        _TH_CACHES[shot] = _cap
    _fps = _cap.get(_cv2.CAP_PROP_FPS) or 25.0
    _idx = max(0, int((t - SHOT_START[shot]) * _fps))
    _cur = int(_cap.get(_cv2.CAP_PROP_POS_FRAMES))
    if abs(_cur - _idx) > 1:
        _cap.set(_cv2.CAP_PROP_POS_FRAMES, _idx)
    _ok, _fr = _cap.read()
    if not _ok:
        return None
    _im = Image.fromarray(_cv2.cvtColor(_fr, _cv2.COLOR_BGR2RGB)).convert("RGBA")
    return bgp.cover(_im, W, H).convert("RGBA")


def _sahne_kare(shot, t, u):
    """Tam sahne karesinde motion-comic kamera: push-in/pan + gerilimde mikro el kamerasi salinimi."""
    big = SAHNE_BIG[shot]
    bw, bh = big.size
    span_x, span_y = bw - W, bh - H
    zoom = 0.86 + 0.28 * float(u)
    win_w, win_h = min(int(W / zoom * 1.22), bw), min(int(H / zoom * 1.22), bh)
    _shake = 3.5 if shot == 3 else 1.2
    _sx = math.sin(t * 13.7) * _shake + math.sin(t * 7.3) * _shake * 0.6
    _sy = math.cos(t * 11.3) * _shake * 0.7
    _pan = (float(u) - 0.5) * span_x * 0.08
    x0 = int(clamp(span_x / 2 + _pan + _sx - win_w / 2, 0, bw - win_w))
    y0 = int(clamp(span_y / 2 + _sy - win_h / 2, 0, bh - win_h))
    return big.crop((x0, y0, x0 + win_w, y0 + win_h)).resize((W, H), Image.LANCZOS).convert("RGBA"), (x0, y0, win_w, win_h)


def bg_frame(*a, **k):
    # Sahne ici onbellek: ayni (bg, odak, u-adimi) icin crop+resize+grade bir kez hesaplanir;
    # donen gorsel her zaman kopya (cagiran uzerine cizdigi icin asil onbellek bozulmaz).
    try:
        _name = a[0] if a else k.get("name")
        _fx = a[1] if len(a) > 1 else k.get("fx", 0.5)
        _fy = a[2] if len(a) > 2 else k.get("fy", 0.5)
        _u = a[3] if len(a) > 3 else k.get("u", 0.0)
        _key = (_name, round(float(_fx), 2), round(float(_fy), 2), int(round(float(_u) * 50)))
    except Exception:
        return _sahne_grade(_bg_frame_ham(*a, **k))
    _hit = _BG_FRAME_CACHE.get(_key)
    if _hit is not None:
        return _hit.copy()
    _img = _sahne_grade(_bg_frame_ham(*a, **k))
    if len(_BG_FRAME_CACHE) >= 12:
        _BG_FRAME_CACHE.pop(next(iter(_BG_FRAME_CACHE)))
    _BG_FRAME_CACHE[_key] = _img
    return _img.copy()


def _bg_frame_ham(name, fx, fy, u):
    big = BG_BIG[name]
    bw, bh = big.size
    # u=0 genis, u=1 yakin (push_in) veya tersi; kirpma penceresi kayar
    span_x, span_y = bw - W, bh - H
    cx = (span_x / 2) + (fx - 0.5) * span_x * 0.55
    cy = (span_y / 2) + (fy - 0.5) * span_y * 0.55
    zoom = 0.86 + 0.28 * u  # 0.86..1.14 kirpma carpani hissi: pencere daralir
    win_w, win_h = int(W / zoom * 1.22), int(H / zoom * 1.22)
    win_w, win_h = min(win_w, bw), min(win_h, bh)
    x0 = int(clamp(cx - win_w / 2 + span_x * 0.0, 0, bw - win_w))
    y0 = int(clamp(cy - win_h / 2, 0, bh - win_h))
    return big.crop((x0, y0, x0 + win_w, y0 + win_h)).resize((W, H), Image.LANCZOS).convert("RGBA")


# ---------- aksesuarlar ----------
def draw_shadow(d, cx, cy, rx, ry, alpha=150):
    d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=(0, 0, 0, alpha))


_tick_times = []
_t = EVENTS["tick_start"]
_iv = 0.62
while _t < EVENTS["freeze"]:
    _tick_times.append(_t)
    _iv = max(0.16, _iv * 0.90)
    _t += _iv


def tick_jitter(t):
    j = 0.0
    for tt in _tick_times:
        dt = t - tt
        if 0 <= dt < 0.3:
            j = max(j, math.exp(-dt * 22))
    return j


def draw_metal_box(cv, cx, bottom, w, h, t, with_plate=True):
    d = ImageDraw.Draw(cv, "RGBA")
    jit = tick_jitter(t) * 4
    top_y = bottom - h
    lid_h = int(h * 0.30)
    draw_shadow(d, cx, bottom + 8, int(w * .58), int(h * .14), 150)
    # govde
    x0, x1 = cx - w // 2, cx + w // 2
    for i in range(24):
        yy = top_y + lid_h + int((h - lid_h) * i / 24)
        shade = int(58 + 34 * (1 - i / 24))
        d.line([(x0, yy), (x1, yy + int(h * .01))], fill=(shade + 34, shade + 14, shade - 8, 255), width=max(2, h // 22))
    d.rounded_rectangle([x0, top_y + lid_h, x1, bottom], radius=10, outline=(28, 20, 14, 255), width=5)
    # kapak (titreme offsetiyle)
    ly = top_y + jit
    d.rounded_rectangle([x0 - 8, ly, x1 + 8, ly + lid_h], radius=12, fill=(104, 80, 52, 255))
    for i in range(8):
        yy = ly + int(lid_h * i / 8)
        d.line([(x0 - 6, yy), (x1 + 6, yy)], fill=(128, 102, 64, 160), width=3)
    d.rounded_rectangle([x0 - 8, ly, x1 + 8, ly + lid_h], radius=12, outline=(36, 26, 16, 255), width=5)
    d.line([(x0 - 8, ly + lid_h), (x1 + 8, ly + lid_h)], fill=(20, 14, 10, 255), width=6)
    # koseler + perçinler
    for px, py in [(x0 + 14, top_y + lid_h + 16), (x1 - 14, top_y + lid_h + 16), (x0 + 14, bottom - 16), (x1 - 14, bottom - 16)]:
        d.ellipse([px - 7, py - 7, px + 7, py + 7], fill=(172, 140, 84, 255), outline=(60, 44, 24, 255), width=2)
    # mandal
    d.rounded_rectangle([cx - 17, ly + lid_h - 16, cx + 17, ly + lid_h + 30], radius=6, fill=(178, 146, 90, 255), outline=(60, 44, 24, 255), width=3)
    d.ellipse([cx - 8, ly + lid_h + 6, cx + 8, ly + lid_h + 22], fill=(70, 50, 28, 255))
    # isim plakasi
    if with_plate:
        pw, ph = int(w * .52), int(h * .30)
        py0 = top_y + lid_h + int((h - lid_h) * .28)
        d.rounded_rectangle([cx - pw // 2, py0, cx + pw // 2, py0 + ph], radius=8, fill=(186, 154, 96, 255), outline=(66, 48, 26, 255), width=3)
        # AGENTS 4.11 hikaye tutarliligi: kutu uzerinde rastgele isim yok - bos plaka + cizik izleri
        d.line([(cx - pw // 3, py0 + ph // 2 - 4), (cx - pw // 6, py0 + ph // 2 + 5)], fill=(96, 72, 40, 200), width=3)
        d.line([(cx + pw // 8, py0 + ph // 2 - 6), (cx + pw // 3, py0 + ph // 2 + 4)], fill=(96, 72, 40, 200), width=3)
    # cizikler
    for (sx, sy, ln, ang) in [(x0 + 26, bottom - 40, 44, .3), (x1 - 70, top_y + lid_h + 30, 36, -.4)]:
        d.line([(sx, sy), (sx + ln * math.cos(ang), sy + ln * math.sin(ang))], fill=(196, 168, 118, 120), width=2)
    # metal parlamasi (tık anında yanıp söner)
    if jit > 0.25:
        d.line([(x0 + 18, ly + 8), (x1 - 30, ly + 6)], fill=(255, 240, 200, int(170 * jit)), width=5)
    return jit


def _hand_font(sz):
    for p in (r"C:\Windows\Fonts\segoeprb.ttf", r"C:\Windows\Fonts\segoepr.ttf",
              os.path.join(EP, "assets", "fonts", "Montserrat-Bold.ttf")):
        if os.path.exists(p):
            return ImageFont.truetype(p, sz)
    return font(sz)


def draw_note_card(cv, cx, cy, w, h, angle):
    card = Image.new("RGBA", (w + 40, h + 40), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle([24, 30, w + 16, h + 32], radius=8, fill=(0, 0, 0, 90))
    d.rounded_rectangle([20, 20, w + 12, h + 24], radius=8, fill=(238, 228, 200, 255), outline=(168, 150, 116, 255), width=3)
    for doc_id, yy in enumerate(range(58, h, 34)):
        d.line([(36, yy), (w - 8, yy)], fill=(150, 165, 190, 70), width=2)
    lines = [("Sakın ışığı açma,", 40, (150, 34, 28)), ("seni izliyorlar!", 40, (60, 48, 36))]
    yy = h * .30 + 20
    for txt, sz, col in lines:
        d.text((w // 2 + 16, yy), txt, fill=col + (255,), font=_hand_font(sz), anchor="mm")
        yy += sz + 22
    card = card.rotate(angle, resample=Image.BICUBIC, expand=True)
    cv.alpha_composite(card, (int(cx - card.width / 2), int(cy - card.height / 2)))


def draw_note_closeup(cv, t, u=1.0):
    """AGENTS 4.5: ekran kararmasi YOK - el yazisi nota dogrudan yakin plan."""
    w, h = 780, 470
    card = Image.new("RGBA", (w + 90, h + 90), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle([34, 44, w + 30, h + 48], radius=14, fill=(0, 0, 0, 130))
    d.rounded_rectangle([26, 26, w + 22, h + 30], radius=14, fill=(242, 232, 204, 255),
                        outline=(170, 152, 118, 255), width=4)
    for yy in range(150, h - 10, 62):
        d.line([(58, yy), (w - 24, yy)], fill=(140, 158, 188, 95), width=3)
    d.line([(150, 34), (150, h + 22)], fill=(214, 120, 120, 110), width=3)
    lines = ["Sakın ışığı açma,", "seni izliyorlar!"]
    yy = 205
    for ln in lines:
        d.text((416, yy), ln, fill=(52, 40, 34, 255), font=_hand_font(70), anchor="mm")
        yy += 118
    # imza karalamasi
    d.arc([500, yy - 30, 760, yy + 26], start=200, end=520, fill=(52, 40, 34, 220), width=5)
    d.line([(520, yy + 6), (740, yy - 10)], fill=(52, 40, 34, 200), width=4)
    # sol ustte bant + tutan parmaklar (alt kose)
    d.rectangle([120, 8, 250, 58], fill=(214, 196, 140, 220))
    card = card.rotate(-4, resample=Image.BICUBIC, expand=True)
    cx, cy = 565, 1015
    cv.alpha_composite(card, (int(cx - card.width / 2), int(cy - card.height / 2)))
    # alt kenari kavrayan parmak uclari (el yaziyi tutuyor hissi)
    d2 = ImageDraw.Draw(cv, "RGBA")
    for i, fx in enumerate((300, 365, 430, 495)):
        d2.rounded_rectangle([fx, 1196, fx + 52, 1252], radius=24, fill=(214, 164, 126, 255),
                             outline=(176, 128, 92, 255), width=3)
        d2.ellipse([fx + 10, 1204, fx + 34, 1224], fill=(232, 192, 152, 255))


def draw_clock_chip(cv, t):
    d = ImageDraw.Draw(cv, "RGBA")
    txt = "03:03"
    f = font(74)
    tw = d.textlength(txt, font=f)
    cw, chh = int(tw + 120), 118
    x0, y0 = (W - cw) // 2, 272
    d.rounded_rectangle([x0, y0, x0 + cw, y0 + chh], radius=22, fill=(8, 10, 14, 215), outline=(150, 170, 190, 160), width=3)
    d.text((W // 2, y0 + chh // 2 + 2), txt, fill=(235, 244, 252, 255), font=f, anchor="mm")
    if int(t * 1.4) % 2 == 0:
        d.ellipse([x0 + 26, y0 + 24, x0 + 38, y0 + 36], fill=(230, 64, 64, 255))


def draw_title(cv, t):
    d = ImageDraw.Draw(cv, "RGBA")
    a = 255
    d.text((W // 2, 302), "03:03 · GELECEKTEN FOTOĞRAF", fill=(255, 255, 255, a), font=font(46), anchor="mm",
           stroke_width=2, stroke_fill=(0, 0, 0, a))
    d.text((W // 2, 356), _bolum_rozeti("BÖLÜM 1"), fill=(255, 214, 140, a), font=font(30), anchor="mm",
           stroke_width=2, stroke_fill=(0, 0, 0, a))


SPEAKER_TAG = {
    "mert": ("MERT", (64, 130, 230)),
    "dis_ses": ("DIŞ SES", (150, 110, 230)),
    "bilinmeyen": ("BİLİNMEYEN NUMARA", (220, 62, 62)),
}


HIGHLIGHT = {"03:03", "fotoğraf", "fotoğrafta", "uyuyordum", "yatağımda", "çekti", "kilitliydi",
             "kapalıydı", "karşısı", "kamera", "bakıyor", "gözleri", "açık", "kapalıydı", "kıpırdadı",
             "başını", "kaldırdı", "dakika", "sonra", "çekeceksin", "kalkacak", "kurtulacağım",
             "yükleniyor", "bakıyor", "kırıp", "kaçıyor"}
HIGHLIGHT_COL = (255, 214, 10)  # #FFD60A


def _tr_lower(s):
    return s.replace("I", "ı").replace("İ", "i").lower()


def _clean_word(w):
    return _tr_lower(w.strip(".,!?;:—-…\"'()"))


def subtitle_chunks(text):
    """Metni 3-4 kelimelik dengeli bloklara boler (viral karaoke altyazi)."""
    words = text.split()
    n = len(words)
    if n <= 4:
        return [" ".join(words)]
    nch = -(-n // 4)
    base, rem = divmod(n, nch)
    sizes = [base + 1] * rem + [base] * (nch - rem)
    out, i = [], 0
    for sz in sizes:
        out.append(" ".join(words[i:i + sz]))
        i += sz
    return out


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


_SUB_SHADOW_CACHE = {}


def draw_subtitle(cv, it, t, y0=1460):
    """Dinamik blok altyazi: metni maks 880px'e sarar (en fazla 2 satir), kutu yuksekligi satir sayisina gore.

    Hapin alt kenari y0+118'de sabitlenir; satir arttikca hap yukari buyur (alt guvenli alan korunur).
    """
    if it is None:
        return
    chunk, age = _chunk_for(it, t)
    pop = 0.92 + 0.08 * ease(age / 0.14) if age >= 0 else 0.92
    d = ImageDraw.Draw(cv, "RGBA")
    words = chunk.split()
    if not words:
        return
    # --- otomatik satir kaydirma (piksel olcumuyle, maks 2 satir) ---
    size = 58
    lines = [chunk]
    f = font(size)
    while size >= 36:
        f = font(size)
        lines, cur = [], ""
        for wd in words:
            trial = (cur + " " + wd).strip()
            if d.textlength(trial, font=f) <= 880 or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = wd
        if cur:
            lines.append(cur)
        if len(lines) <= 2:
            break
        size -= 3
    size = int(size * min(pop, 1.0))
    f = font(max(34, size))
    line_h = int(size * 1.28)
    pill_h = 30 + line_h * len(lines) + 22
    pill_y1 = y0 + 118
    pill_y0 = pill_y1 - pill_h
    text_w = max((d.textlength(ln, font=f) for ln in lines), default=0)
    pill_x0 = max(24, int((W - text_w) / 2 - 30))
    pill_x1 = min(W - 24, int((W + text_w) / 2 + 30))
    # konusmacı etiketi (hapin sol ustunde)
    tag_txt, tag_col = _tag_adi(it["speaker"], SPEAKER_TAG.get(it["speaker"], (str(it["speaker"]).upper(), (140, 140, 140))))
    tf = font(23, False)
    tw = d.textlength(tag_txt, font=tf) + 26
    d.rounded_rectangle([pill_x0 + 6, pill_y0 - 46, pill_x0 + 6 + tw, pill_y0 - 8], radius=16, fill=tag_col + (245,))
    d.text((pill_x0 + 6 + tw / 2, pill_y0 - 27), tag_txt, fill=(255, 255, 255), font=tf, anchor="mm")
    # cam hap (glass): yukseklik satir sayisina gore dinamik
    d.rounded_rectangle([pill_x0, pill_y0, pill_x1, pill_y1], radius=min(59, pill_h // 2), fill=(10, 12, 18, 165),
                        outline=(255, 255, 255, 70), width=2)
    sw = max(6, size // 9)
    space_w = d.textlength(" ", font=f)
    # yumusak golge katmani (blur) — satirlar+boyut basina onbellek
    _skey = (tuple(lines), size)
    _cached_sh = _SUB_SHADOW_CACHE.get(_skey)
    if _cached_sh is None:
        sh_layer = Image.new("RGBA", (W, 240), (0, 0, 0, 0))
        sd = ImageDraw.Draw(sh_layer)
        for _li, _ln in enumerate(lines):
            _lw = d.textlength(_ln, font=f)
            x = (W - _lw) / 2
            _sy = 62 + _li * line_h
            for wd in _ln.split():
                sd.text((x, _sy), wd, fill=(0, 0, 0, 175), font=f, anchor="lm", stroke_width=sw, stroke_fill=(0, 0, 0, 175))
                x += d.textlength(wd, font=f) + space_w
        _cached_sh = sh_layer.filter(ImageFilter.GaussianBlur(5))
        if len(_SUB_SHADOW_CACHE) >= 32:
            _SUB_SHADOW_CACHE.pop(next(iter(_SUB_SHADOW_CACHE)))
        _SUB_SHADOW_CACHE[_skey] = _cached_sh
    cv.alpha_composite(_cached_sh, (5, int(pill_y0 + 30 + line_h // 2 - 62 + 6)))
    # ana metin: satir satir, kelime kelime (vurgular sari)
    for _li, _ln in enumerate(lines):
        _cy = pill_y0 + 30 + line_h // 2 + _li * line_h
        _lw = d.textlength(_ln, font=f)
        x = (W - _lw) / 2
        for wd in _ln.split():
            cw = _clean_word(wd)
            hl = cw in HIGHLIGHT or cw.split("'")[0] in HIGHLIGHT
            col = HIGHLIGHT_COL if hl else (255, 255, 255)
            d.text((x, _cy), wd, fill=col + (255,), font=f, anchor="lm", stroke_width=sw, stroke_fill=(20, 22, 30, 255))
            x += d.textlength(wd, font=f) + space_w


def draw_phone_ui(cv, t, it):
    # AGENTS 4.5: siyah bosluk yok; mevcut oda karesinin uzerine yumusak karartma + telefon
    d = ImageDraw.Draw(cv, "RGBA")
    d.rectangle([0, 0, W, H], fill=(4, 6, 12, 30))
    g = Image.new("RGBA", (900, 900), (0, 0, 0, 0))
    gd = ImageDraw.Draw(g)
    for r in range(440, 0, -18):
        gd.ellipse([450 - r, 450 - r, 450 + r, 450 + r], fill=(90, 160, 210, int(58 * (1 - r / 440))))
    cv.alpha_composite(g, (90, 420))
    px0, py0, px1, py1 = 190, 340, 890, 1565
    d = ImageDraw.Draw(cv, "RGBA")
    d.rounded_rectangle([px0 + 14, py0 + 18, px1 + 14, py1 + 18], radius=52, fill=(0, 0, 0, 160))
    d.rounded_rectangle([px0, py0, px1, py1], radius=52, fill=(16, 20, 28, 255), outline=(150, 165, 180, 255), width=5)
    d.rounded_rectangle([px0 + 24, py0 + 24, px1 - 24, py0 + 170], radius=36, fill=(24, 32, 44, 255))
    d.ellipse([px0 + 48, py0 + 52, px0 + 138, py0 + 142], fill=(220, 62, 62, 255))
    d.text((px0 + 93, py0 + 100), "?", fill=(255, 255, 255), font=font(56), anchor="mm")
    d.text((px0 + 166, py0 + 84), "Kendi Numaram", fill=(255, 255, 255), font=font(40), anchor="lm")
    d.text((px0 + 166, py0 + 128), "+7 dk sonra • sesli mesaj", fill=(160, 175, 190), font=font(27, False), anchor="lm")
    # mesaj balonu (tam metin, pop animasyonuyla; yukseklik metne gore dinamik)
    start = it["start"] if it else 0
    pop = ease((t - start + 0.15) / 0.25) if it else 1.0
    bw = int(615 * (0.85 + 0.15 * pop))
    bx0, by0 = px0 + 40, py0 + 215
    f = font(35)
    words, lines, cur = it["text"].split(), [], ""
    tmp = ImageDraw.Draw(cv)
    for wd in words:
        trial = (cur + " " + wd).strip()
        if tmp.textlength(trial, font=f) > bw - 58 and cur:
            lines.append(cur)
            cur = wd
        else:
            cur = trial
    if cur:
        lines.append(cur)
    bh = 150 + len(lines) * 50
    d.rounded_rectangle([bx0, by0, bx0 + bw, by0 + bh], radius=30, fill=(38, 48, 62, 255), outline=(110, 130, 155, 120), width=2)
    d.text((bx0 + 30, by0 + 34), "03:33", fill=(150, 175, 200), font=font(26), anchor="lm")
    ty = by0 + 92
    for ln in lines[:8]:
        d.text((bx0 + 30, ty), ln, fill=(245, 248, 252), font=f, anchor="lm")
        ty += 50
    d.text((bx0 + 30, by0 + bh - 34), "okundu ✓✓", fill=(120, 210, 160), font=font(26), anchor="lm")
    # ping halkasi
    pr = ((t - EVENTS["ping"]) % 1.2) / 1.2
    if 0 <= t - EVENTS["ping"] < 1.6:
        rr = int(60 + pr * 240)
        d.ellipse([px0 + 93 - rr, py0 + 97 - rr, px0 + 93 + rr, py0 + 97 + rr],
                  outline=(220, 62, 62, int(160 * (1 - pr))), width=4)


def draw_mirror_panel(cv, x, y, w, h, t, refl_mouth="smile", arms=(45, 45), alpha=195, cracked=False):
    """Ayna paneli: icinde yansima (aynali Mert) - yansima her zaman gulumser."""
    d = ImageDraw.Draw(cv, "RGBA")
    d.rounded_rectangle([x - 12, y - 12, x + w + 12, y + h + 12], radius=20, fill=(22, 18, 14, 255))
    d.rounded_rectangle([x - 5, y - 5, x + w + 5, y + h + 5], radius=16, fill=(132, 106, 70, 255))
    glass = bgp.vgrad(w, h, (52, 78, 96), (24, 38, 52))
    cv.alpha_composite(glass, (x, y))
    layer, _piv = draw_mert(head_w=int(w * 0.68), mouth=refl_mouth, eyes="wide", brow="surprised",
                            gaze=(0.0, 0.1), tilt=0, breath=math.sin(t * 0.8) * 0.3,
                            armL=arms[0], armR=arms[1], elbowL=22, elbowR=22)
    layer = ImageOps.mirror(layer)
    alpha = min(255, alpha + 35)  # yansima daha okunakli (soluklasma yok)
    if alpha < 255:
        layer.putalpha(layer.split()[3].point(lambda v: int(v * alpha / 255)))
    temp = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    px = int(w / 2 - layer.width / 2)
    py = int(h * 0.05 - layer.height * 0.03)
    temp.alpha_composite(layer, (px, py))
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, w, h], radius=12, fill=255)
    arr = (np.asarray(temp.split()[3]).astype(np.float32) * np.asarray(mask).astype(np.float32) / 255).astype(np.uint8)
    temp.putalpha(Image.fromarray(arr))
    cv.alpha_composite(temp, (x, y))
    # hafif cam parlamasi + alt sis (blob yok: overlay uzerinde gercek alpha birlesimi)
    ov = Image.new("RGBA", cv.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    od.polygon([(x + int(w * .18), y), (x + int(w * .26), y), (x + int(w * .08), y + h), (x + int(w * .03), y + h)],
               fill=(255, 255, 255, 18))
    for i in range(70):
        yy = y + h - 1 - i * 2
        a = int(85 * (1 - i / 70))
        od.line([(x + 2, yy), (x + w - 2, yy)], fill=(210, 228, 240, a), width=2)
    cv.alpha_composite(ov)
    d = ImageDraw.Draw(cv, "RGBA")
    if cracked:
        cxp, cyp = x + int(w * .55), y + int(h * .38)
        rng = np.random.default_rng(4)
        for i in range(9):
            ang = i * (2 * math.pi / 9) + rng.uniform(-.2, .2)
            ln = rng.uniform(w * .45, w * .85)
            x1, y1 = cxp + math.cos(ang) * ln * .55, cyp + math.sin(ang) * ln * .55
            x2, y2 = cxp + math.cos(ang) * ln, cyp + math.sin(ang) * ln
            d.line([(cxp, cyp), (x1, y1), (x2, y2)], fill=(235, 248, 255, 210), width=3)
        d.ellipse([cxp - 16, cyp - 16, cxp + 16, cyp + 16], fill=(235, 248, 255, 220))


def draw_mirror_closeup(cv, t, it):
    """Shot2: buyuk ayna + bugulu uzerinde MERT yazisi (kararma yok)."""
    draw_mirror_panel(cv, 150, 330, 780, 1120, t, refl_mouth="smile", arms=(35, 35), alpha=210)
    # bugulu sis katmani + ad yazisi
    fog = Image.new("RGBA", (780, 260), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fog)
    rng = np.random.default_rng(8)
    for _ in range(26):
        fx, fy = rng.uniform(0, 700), rng.uniform(20, 200)
        r = rng.uniform(30, 90)
        fd.ellipse([fx - r, fy - r * .4, fx + r, fy + r * .4], fill=(225, 240, 250, 46))
    txt = "12"
    f = font(140)
    total_w = sum(fd.textlength(ch, font=f) for ch in txt) + 30 * (len(txt) - 1)
    xx = (780 - total_w) // 2
    for ch in txt:
        cw = fd.textlength(ch, font=f)
        fd.text((xx, 70), ch, fill=(255, 255, 255, 165), font=f, anchor="lm")
        xx += cw + 30
    cv.alpha_composite(fog.filter(ImageFilter.GaussianBlur(5)), (150, 1010))


def draw_photo_inside(w, h, eyes_open=0.1, gaze=(0.0, 0.0)):
    """Telefonla cekilmis kare: yatakta uyuyan Mert (gozler parametrik)."""
    img = bgp.vgrad(w, h, (28, 42, 60), (10, 16, 26))
    d = ImageDraw.Draw(img, "RGBA")
    # pencere isigi seridi (solda)
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    od.rectangle([0, 0, int(w * .20), h], fill=(100, 150, 200, 42))
    od.polygon([(int(w * .55), int(h * .05)), (int(w * .72), int(h * .05)), (int(w * .45), int(h * .8)),
                (int(w * .30), int(h * .8))], fill=(180, 210, 235, 20))
    img.alpha_composite(ov)
    d = ImageDraw.Draw(img, "RGBA")
    # yatak: yastik + ortu
    d.rounded_rectangle([int(w * .07), int(h * .60), int(w * .94), int(h * .99)], radius=26, fill=(34, 48, 62, 255))
    d.rounded_rectangle([int(w * .13), int(h * .56), int(w * .54), int(h * .76)], radius=20, fill=(206, 198, 180, 255))
    d.polygon([(int(w * .40), int(h * .99)), (int(w * .94), int(h * .72)), (int(w * .94), int(h * .99))],
              fill=(44, 82, 90, 255))
    # uyuyan Mert basi (yastigin ustunde)
    layer, piv = draw_mert(head_w=int(w * 0.52), mouth="closed",
                           eyes="wide" if eyes_open > 0.5 else "normal",
                           brow="surprised" if eyes_open > 0.5 else "normal",
                           gaze=gaze, tilt=-9, armL=8, armR=8, elbowL=10, elbowR=10,
                           eyes_open=eyes_open)
    img.paste(layer, (int(w * .34 - piv[0]), int(h * .60 - piv[1])), layer)
    d = ImageDraw.Draw(img, "RGBA")
    # flas parlamasi + damga
    d.ellipse([int(w * .78), int(h * .06), int(w * .92), int(h * .16)], fill=(255, 255, 255, 34))
    d.text((24, 16), "03:03", fill=(255, 255, 255, 235), font=font(max(20, int(h * .035))), anchor="la",
           stroke_width=2, stroke_fill=(0, 0, 0, 200))
    if eyes_open > 0.5:
        d.ellipse([w - 46, 20, w - 26, 40], fill=(235, 70, 60, 255))
        d.text((w - 58, 30), "CANLI", fill=(255, 255, 255, 235), font=font(max(18, int(h * .03))), anchor="rm")
    return img


def draw_photo_phone(cv, t, eyes_open, label, sub, px0, py0, px1, py1):
    d = ImageDraw.Draw(cv, "RGBA")
    d.rounded_rectangle([px0 + 12, py0 + 16, px1 + 12, py1 + 16], radius=48, fill=(0, 0, 0, 150))
    d.rounded_rectangle([px0, py0, px1, py1], radius=48, fill=(16, 20, 28, 255), outline=(150, 165, 180, 255), width=5)
    hy1 = py0 + 150
    d.rounded_rectangle([px0 + 22, py0 + 22, px1 - 22, hy1], radius=34, fill=(24, 32, 44, 255))
    d.ellipse([px0 + 44, py0 + 48, px0 + 126, py0 + 130], fill=(220, 62, 62, 255))
    d.text((px0 + 85, py0 + 92), "◉", fill=(255, 255, 255), font=font(44), anchor="mm")
    d.text((px0 + 148, py0 + 76), label, fill=(255, 255, 255), font=font(36), anchor="lm")
    d.text((px0 + 148, py0 + 116), sub, fill=(160, 175, 190), font=font(24, False), anchor="lm")
    pw, ph = px1 - px0 - 48, py1 - hy1 - 96
    photo = draw_photo_inside(pw, ph, eyes_open=eyes_open)
    cv.alpha_composite(photo, (px0 + 24, hy1 + 20))
    d = ImageDraw.Draw(cv, "RGBA")
    d.rounded_rectangle([px0 + 24, hy1 + 20, px1 - 24, hy1 + 20 + ph], radius=18, outline=(255, 255, 255, 90), width=3)
    d.text(((px0 + px1) // 2, py1 - 48), "az önce • 03:03", fill=(170, 185, 200), font=font(26, False), anchor="mm")
    return cv


AB_Y0 = 1212  # AGENTS 4.5: butonlar alt-orta guvenli alan (1100-1550), karakterin/kutunun uzerine binmez


def draw_ab(cv, t, alpha):
    """Glassmorphism A/B kartlari: bulanik arka plan + koyu cam + parlak kenar."""
    if alpha <= 0:
        return
    layer = Image.new("RGBA", (W, 360), (0, 0, 0, 0))
    pulse = 1.0 + 0.018 * math.sin(t * 3.4)
    bw, bh = int(880 * pulse), int(150 * pulse)
    x0 = (W - bw) // 2
    _k = _kartlar()
    specs = [
        ("A", str(_k.get("A") or 'FOTOĞRAFA BAK!'), str(_k.get("A_aciklama") or 'Gelen kareye bakmaya devam et!'), (255, 84, 64)),
        ("B", str(_k.get("B") or 'TELEFONU KIR VE KAÇ!'), str(_k.get("B_aciklama") or 'Telefonu kır, odadan kaç!'), (72, 160, 255)),
    ]
    y = 4
    for idx, (letter, big, small, accent) in enumerate(specs):
        gy = AB_Y0 + y
        # --- buzlu cam: arkadaki kareyi bulaniklastir + koyulastir ---
        region = cv.crop((x0, gy, x0 + bw, gy + bh)).filter(ImageFilter.GaussianBlur(9))
        dark = Image.new("RGBA", region.size, (12, 16, 24, 150))
        region = Image.alpha_composite(region.convert("RGBA"), dark)
        mask = Image.new("L", region.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, bw, bh], radius=34, fill=int(255 * alpha))
        region.putalpha(mask)
        layer.alpha_composite(region, (x0, y))
        d = ImageDraw.Draw(layer, "RGBA")
        # kenar isigi (pulse)
        ea = int(alpha * (170 + 70 * (0.5 + 0.5 * math.sin(t * 3.4 + idx * 1.6))))
        d.rounded_rectangle([x0, y, x0 + bw, y + bh], radius=34, outline=(255, 255, 255, ea), width=3)
        # sol vurgu cubugu
        d.rounded_rectangle([x0 + 3, y + 14, x0 + 17, y + bh - 14], radius=7, fill=accent + (int(240 * alpha),))
        # harf rozeti (cam halka)
        d.ellipse([x0 + 36, y + 26, x0 + 118, y + bh - 26], fill=(255, 255, 255, int(38 * alpha)),
                  outline=accent + (int(235 * alpha),), width=4)
        d.text((x0 + 77, y + bh // 2 + 2), letter, fill=(255, 255, 255, int(255 * alpha)), font=font(56), anchor="mm",
               stroke_width=5, stroke_fill=(10, 12, 18, int(200 * alpha)))
        bsz = 52
        bf_big = font(bsz)
        while bsz > 30 and d.textlength(big, font=bf_big) > bw - 185:
            bsz -= 2
            bf_big = font(bsz)
        d.text((x0 + 146, y + bh // 2 - 27), big, fill=(255, 255, 255, int(255 * alpha)), font=bf_big, anchor="lm",
               stroke_width=5, stroke_fill=(10, 12, 18, int(200 * alpha)))
        d.text((x0 + 148, y + bh // 2 + 35), small, fill=(255, 255, 255, int(225 * alpha)), font=font(33, False), anchor="lm",
               stroke_width=3, stroke_fill=(10, 12, 18, int(180 * alpha)))
        y += bh + 20
    # Final soru basligi: son replikteki soru cumlesi kartlarin hemen ustunde (temiz Turkce, emoji yok)
    try:
        _son_metin = ITEMS[-1].get("text", "") if ITEMS else ""
        _soru = ""
        if "?" in _son_metin:
            _once = _son_metin[:_son_metin.find("?")]
            _soru = ((_once[_once.rfind(". ") + 2:].strip() + "?") if ". " in _once else (_once.strip() + "?"))
        # Emoji/ozel karakter temizligi: yalnizca Turkce harf, rakam, bosluk ve temel noktalama kalir
        _soru = "".join(c for c in _soru if c.isalnum() or c in " .,'?!-")
        _soru = " ".join(_soru.split()).strip()
        if _soru:
            _dq = ImageDraw.Draw(cv, "RGBA")
            _qsz, _qlines, _qf = 40, [_soru], font(40)
            while _qsz >= 30:
                _qf = font(_qsz)
                _qlines, _cur = [], ""
                for _wd in _soru.split():
                    _trial = (_cur + " " + _wd).strip()
                    if _dq.textlength(_trial, font=_qf) <= 880 or not _cur:
                        _cur = _trial
                    else:
                        _qlines.append(_cur)
                        _cur = _wd
                if _cur:
                    _qlines.append(_cur)
                if len(_qlines) <= 2:
                    break
                _qsz -= 2
            _qlh = int(_qsz * 1.22)
            _qy0 = AB_Y0 - _qlh * len(_qlines) - 14
            for _qi, _ql in enumerate(_qlines):
                _dq.text((W // 2, _qy0 + _qlh // 2 + _qi * _qlh), _ql,
                         fill=(255, 255, 255, int(255 * alpha)), font=_qf, anchor="mm",
                         stroke_width=5, stroke_fill=(10, 12, 18, int(210 * alpha)))
    except Exception:
        pass
    cv.alpha_composite(layer, (0, AB_Y0))


# ---------- karakter pozlari ----------
POSES = {
    # AGENTS 4.5: goz takibi - Mert nesnelere bakar (not/kutu/mesaj), yalniz finalde (shot5) kameraya doner
    1: dict(hw=470, neck=(500, 1015), armL=34, armR=92, elbowL=24, elbowR=52, brow="surprised", eyes="wide", gaze=(0.5, 0.6), tilt=3, prop="phone", hom=False),
    2: dict(hw=360, neck=(265, 930), armL=22, armR=40, elbowL=20, elbowR=32, brow="worried", eyes="worried", gaze=(0.5, 0.4), tilt=6, prop=None, hom=False),
    3: dict(hw=480, neck=(520, 1030), armL=56, armR=62, elbowL=22, elbowR=26, brow="surprised", eyes="wide", gaze=(-0.55, -0.2), tilt=-2, prop=None, hom=False),  # panik: eller acik, goz aynada
    4: dict(hw=430, neck=(320, 1020), armL=18, armR=30, elbowL=18, elbowR=24, brow="worried", eyes="wide", gaze=(0.65, 0.0), tilt=2, prop=None, hom=False),
    5: dict(hw=340, neck=(540, 690), armL=28, armR=32, elbowL=18, elbowR=22, brow="worried", eyes="wide", gaze=(0.0, 0.0), tilt=0, prop=None, hom=False),  # final: ust yarida, dogrudan kameraya
}


def pose_lerp(a, b, u):
    out = {}
    for k in a:
        va, vb = a[k], b.get(k, a[k])
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
            out[k] = va + (vb - va) * u
        else:
            out[k] = vb if u > 0.45 else va
    return out


def dust_layer(t, seed=3):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    rng = np.random.default_rng(seed)
    for i in range(42):
        bx = rng.uniform(80, W - 80)
        by = rng.uniform(300, 1500)
        ph = rng.uniform(0, 6.28)
        x = bx + math.sin(t * 0.22 + ph) * 26
        y = by + math.cos(t * 0.17 + ph * 1.7) * 20 - (t * 3 + i * 7) % 60
        r = rng.uniform(1.2, 2.8)
        a = int(50 + 60 * (0.5 + 0.5 * math.sin(t * 0.9 + ph * 3)))
        d.ellipse([x - r, y - r, x + r, y + r], fill=(215, 232, 250, a))
    return img


def monitor_flicker(cv, t, shot):
    # AGENTS 4.5: ekran kararmasi yasak - tam ekran karartma kaldirildi (no-op)
    return


def draw_frame(t):
    shot = shot_at(t)
    it = BY_SHOT[shot]
    pre_u = ease((t - SHOT_START[shot]) / max(it["pre"], .01)) if t < it["start"] else 1.0
    active = active_item(t)
    if shot in SAHNE_BIG:
        _bgname_s, _fxs, _fys, _pushs = SHOT_BG[shot]
        _spans = max(SHOT_END[shot] - SHOT_START[shot], .01)
        _us = clamp((t - SHOT_START[shot]) / _spans)
        _ucam = ease(_us) if _pushs else 1 - ease(_us)
        _img_s, _xform_s = _sahne_kare(shot, t, _ucam)
        cv = _sahne_grade(_img_s)
        _th = _talking_kare(shot, t, active)
        if _th is not None:
            cv = _sahne_grade(_th)
        else:
            _amp_s = 0.0
            if active is not None and active.get("speaker") not in ("dis_ses", "narrator") and shot != 5:
                _rel_s = t - active["start"]
                if 0 <= _rel_s <= active["dur"]:
                    _envs = ENVS[active["i"]]
                    _amp_s = min(1.0, float(_envs[min(int(_rel_s * FPS), len(_envs) - 1)]) * 1.25)
            _blink_s = 0.0 if shot == 5 else _kirpma_zarfi(t)
            if _amp_s > 0.03 or _blink_s > 0.05:
                cv = _yuz_animasyonu(cv, shot, t, _xform_s, _amp_s, _blink_s, freeze=(shot == 5))
        if shot != 0:
            draw_title(cv, t)
        if shot == 5:
            draw_ab(cv, t, ease((t - (it["start"] - 0.25)) / 0.45))
        monitor_flicker(cv, t, shot)
        cv.alpha_composite(dust_layer(t))
        if _dis_mekan_mi(shot):
            cv.alpha_composite(_yagmur_katmani(t))
        _subs = subtitle_item(t)
        if not (shot == 5 and _subs is not None and _subs is ITEMS[-1]):
            draw_subtitle(cv, _subs, t)
        return cv
    if shot == 0:
        # Acilis hook'u: uyuyan Mert'in fotografi telefonda (ilk saniyede kilitlenme)
        bg0, fx0, fy0, _p0 = SHOT_BG[0]
        span0 = max(SHOT_END[shot] - SHOT_START[shot], .01)
        cv = bg_frame(bg0, fx0, fy0, ease(clamp((t - SHOT_START[shot]) / span0)))
        draw_photo_phone(cv, t, 0.08, "Gelen Fotoğraf", "az önce • 03:03", 230, 300, 850, 1420)
        draw_subtitle(cv, it, t, y0=1450)
        return cv
    if shot == 2:
        # Fotograf close-up: gozleri acik bakan Mert (kararma yok, AGENTS 4.5)
        bg2, fx2, fy2, _p2 = SHOT_BG[2]
        span2 = max(SHOT_END[shot] - SHOT_START[shot], .01)
        cv = bg_frame(bg2, fx2, fy2, ease(clamp((t - SHOT_START[shot]) / span2)))
        photo = draw_photo_inside(900, 1120, eyes_open=1.0, gaze=(0.0, 0.0))
        cv.alpha_composite(photo, (90, 330))
        d2 = ImageDraw.Draw(cv, "RGBA")
        d2.rounded_rectangle([90, 330, 990, 1450], radius=22, outline=(255, 255, 255, 110), width=4)
        draw_title(cv, t)
        draw_subtitle(cv, it, t, y0=1455)
        return cv
    if shot == 4:
        # Bilinmeyen ses: Mert (sol) + gozleri acik fotograf (sag telefon)
        bg_name4, fx4, fy4, _p4 = SHOT_BG[4]
        span4 = max(SHOT_END[shot] - SHOT_START[shot], .01)
        cv = bg_frame(bg_name4, fx4, fy4, ease(clamp((t - SHOT_START[shot]) / span4)))
        layer4, piv4 = draw_mert(head_w=430, mouth="closed", eyes="wide", brow="worried",
                                 gaze=(0.65, 0.0), tilt=2, breath=breath_for(t, 4),
                                 armL=18, armR=30, elbowL=18, elbowR=24)
        cv.alpha_composite(layer4, (int(320 - piv4[0]), int(1020 - piv4[1])))
        draw_photo_phone(cv, t, 1.0, "Gelen Fotoğraf", "az önce • 03:03", 600, 300, 1010, 1280)
        draw_title(cv, t)
        cv.alpha_composite(dust_layer(t))
        return cv
    bg_name, fx, fy, push = SHOT_BG[shot]
    span = max(SHOT_END[shot] - SHOT_START[shot], .01)
    u_time = clamp((t - SHOT_START[shot]) / span)
    u_cam = ease(u_time) if push else 1.0 - ease(u_time)
    cv = bg_frame(bg_name, fx, fy, u_cam)
    # karakter
    pass  # Faz-3: geometrik kukla kaldirildi; karakter tam sahne karesinin icindedir
    # aksesuarlar (Gelecekten Fotograff kurgusu)
    if shot == 1:
        draw_title(cv, t)  # telefon elde (POSES prop=phone)
    elif shot == 3:
        draw_title(cv, t)
    elif shot == 5:
        draw_title(cv, t)
        draw_photo_phone(cv, t, 1.0, "Gelen Fotoğraf", "yükleniyor…", 90, 375, 370, 940)
        d5 = ImageDraw.Draw(cv, "RGBA")
        _cx, _cy = 230, 660
        for _i in range(7):
            _ang = _i * (2 * math.pi / 7)
            d5.line([(_cx, _cy), (_cx + int(math.cos(_ang) * 190), _cy + int(math.sin(_ang) * 240))],
                    fill=(235, 248, 255, 200), width=3)
        a = ease((t - (it["start"] - 0.25)) / 0.45)
        draw_ab(cv, t, a)
    monitor_flicker(cv, t, shot)
    cv.alpha_composite(dust_layer(t))
    sub = subtitle_item(t)
    # AGENTS 4.5 final duzeni: shot5'te altyazi GIZLI (A/B kartlariyla cakisma yok)
    if shot == 5 and sub is not None and sub is ITEMS[-1]:
        pass
    elif shot == 5:
        draw_subtitle(cv, sub, t)
    elif shot == 0:
        draw_subtitle(cv, sub, t, y0=1460)  # kutunun altina tasmasin
    elif shot == 4:
        pass  # mesaj zaten telefon ekraninda tam gorunur
    else:
        draw_subtitle(cv, sub, t)
    return cv


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    mode = sys.argv[1] if len(sys.argv) > 1 else "render"
    if mode == "stills":
        times = [float(x) for x in sys.argv[2].split(",")]
        out = os.path.join(EP, "qc")
        os.makedirs(out, exist_ok=True)
        thumbs = []
        for tt in sorted(times):
            reset_mouth()
            fr = draw_frame(tt)
            p = os.path.join(out, f"t{tt:05.1f}.png")
            fr.convert("RGB").save(p)
            thumbs.append(fr.resize((270, 480)))
            print("still", tt, "shot", shot_at(tt))
        cols = 5
        rows = (len(thumbs) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * 270, rows * 480), (20, 20, 24))
        for i, th in enumerate(thumbs):
            sheet.paste(th.convert("RGB"), ((i % cols) * 270, (i // cols) * 480))
        sheet.save(os.path.join(out, "contact.jpg"), quality=90)
        print("contact saved")
        return 0
    # tam render
    out_mp4 = os.path.join(EP, sys.argv[2] if len(sys.argv) > 2 else "bolum-1-03-14-isimsiz-kutu.mp4")
    cmd = [FFMPEG_EXE, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
           "-r", str(FPS), "-i", "-", "-i", os.path.join(EP, "soundtrack.wav"),
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", out_mp4]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    n = int(TOTAL * FPS)
    for f in range(n):
        t = f / FPS
        if f % 300 == 0:
            print(f"frame {f}/{n} t={t:.1f}s shot={shot_at(t)}", flush=True)
        fr = draw_frame(t)
        proc.stdin.write(fr.convert("RGB").tobytes())
    proc.stdin.close()
    proc.wait()
    print("done:", out_mp4)
    return 0


if __name__ == "__main__":
    sys.exit(main())
