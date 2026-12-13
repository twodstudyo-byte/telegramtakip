# -*- coding: utf-8 -*-
"""
Otomatik Reels Uretim Hatty (Bolum 1):
  1) Ses      : ElevenLabs v3 seslendirme + SFX (src/make_audio.py)
  2) Render   : 1080x1920 60fps MP4 (src/render_episode.py)
  3) Kapak    : En dramatik kareden 1080x1920 kapak.jpg
                (instagram_yoneticisi.kapak_olustur: rozet + vurucu baslik)
  4) Yayin    : (opsiyonel) Kapak + video gecici HTTPS host'a yuklenir,
                Graph API /media istegi "cover_url" ile gonderilir
                (instagram_yoneticisi.yayinla_akis)

Kullanim:
  python auto_producer.py                                  # ses (STT kapisi dahil) + render + kapak
  python auto_producer.py --sadece-kapak                   # yalniz kapak
  python auto_producer.py --yayinla --video-url https://... # + canli yayin
  python auto_producer.py --video-dosyasi bolum2_final.mp4 --yayinla
  python auto_producer.py --telegram-onay                  # Telegram'a onizleme gonder, yayini beklet
  python auto_producer.py --baslik "GELECEKTEN ANONS MU?" --seri-no 1 --bolum-no 1

Dinamik ilerleyis: --bolum-no verilmezse siradaki bolum hikaye_durumu.json'dan
(son yayinlanan bolum + 1) bulunur; --cikti verilmezse bolum{N}_final.mp4 uretilir.
Bolum >= 2 (veya --yeni-senaryo) icin Groq taze 45-55 sn'lik senaryo yazar:
acilis onceki A/B seciminin sonucundan devam eder, final yeni secimi sorar.
Ses adimindan sonra STT/Whisper kapisi (src/transcribe_check.py) calisir:
hatali replik yeniden seslendirilir, %100 gecmeden (ve sure 45-55 sn olmadan)
render alinmaz.
"""
import argparse
import json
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

# Instagram Reels kesin kabul standardi (render_episode.py ile ayni; container ERROR onlemi)
REELS_ENCODE = {
    "codec": "libx264", "profile": "main", "level": "4.0", "pix_fmt": "yuv420p",
    "crf": "23", "preset": "veryfast",
    "audio_codec": "aac", "sample_rate": "44100", "channels": "2", "audio_bitrate": "128k",
    "movflags": "+faststart",
}

import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(BASE, "src")
sys.path.insert(0, BASE)
import instagram_yoneticisi as ig  # noqa: E402


def step(cmd, label):
    print(f"\n=== {label} ===")
    print(">", " ".join(str(c) for c in cmd))
    r = subprocess.run([str(c) for c in cmd])
    if r.returncode != 0:
        raise SystemExit(f"Adim basarisiz ({label}), cikis kodu {r.returncode}")
    return r.returncode


def dramatic_frame(mp4, out_jpg):
    """En dramatik kare: shot3 (panik, eller acik) baslangici +0.8sn; yoksa shot4/13.5sn."""
    t = 13.5
    tl_path = os.path.join(BASE, "timeline.json")
    if os.path.exists(tl_path):
        tl = json.load(open(tl_path, encoding="utf-8"))
        for want in (3, 4, 1):
            hit = [it for it in tl.get("items", []) if it.get("shot") == want]
            if hit:
                t = hit[0]["start"] + 0.8
                break
    os.makedirs(os.path.dirname(out_jpg), exist_ok=True)
    # Temiz kaynak: altyazisiz kareyi render motorundan dogrudan uret (kapakta hap gorunmesin)
    try:
        sys.path.insert(0, SRC)
        import render_episode as _re  # noqa: PLC0415
        _orig = _re.draw_subtitle
        _re.draw_subtitle = lambda *a, **k: None
        try:
            fr = _re.draw_frame(float(t))
        finally:
            _re.draw_subtitle = _orig
        fr.convert("RGB").save(out_jpg, quality=92)
        print(f"Temiz kapak kaynagi @{t:.1f}s (altyazisiz) -> {out_jpg}")
        return out_jpg
    except Exception as e:
        print(f"Temiz kare uretilemedi ({e}); ffmpeg karesine dusuluyor.")
    r = subprocess.run([FFMPEG_EXE, "-y", "-v", "error", "-ss", str(t), "-i", mp4,
                        "-frames:v", "1", out_jpg])
    if r.returncode != 0 or not os.path.exists(out_jpg):
        return None
    print(f"Dramatik kare @{t:.1f}s -> {out_jpg}")
    return out_jpg


def find_mp4(preferred, bolum_no=1):
    # Bolum >= 2'de eski bolum1 dosyalarina dusme: kapak kaynagi yanlis bolumu gosterir.
    cands = [preferred] if (bolum_no or 1) > 1 else [
        preferred, os.path.join(BASE, "bolum1_viral.mp4"), os.path.join(BASE, "bolum1_final.mp4"),
        os.path.join(BASE, "bolum-1-03-14-isimsiz-kutu.mp4")]
    for cand in cands:
        if cand and os.path.exists(cand):
            return cand
    return None


def cozulen_video_dosyasi(args, mp4):
    """Yayinlanacak yerel MP4: --video-dosyasi > render ciktisi. args'ta ozellik yoksa da patlamaz."""
    vd = getattr(args, "video_dosyasi", None)
    if vd and not os.path.isabs(vd):
        vd = os.path.join(BASE, vd)
    if vd:
        return vd
    return None if getattr(args, "video_url", None) else mp4


def _norm_key(s):
    return " ".join(str(s or "").lower().split())


def siradaki_bolumu_bul(state, seri_adi=None):
    """Sıradaki bolum = son yayinlanan bolum + 1 (hikaye_durumu.json series_status)."""
    ss = (state or {}).get("series_status") or {}
    # 1) seri adi birebir / normalize eslesme
    for want in (seri_adi, (state or {}).get("seri")):
        if want and want in ss:
            return int(ss[want].get("son_yayinlanan_bolum") or 0) + 1
    # 2) normalize icerme eslesmesi (buyuk/kucuk harf ve noktalama farklari)
    wants = [_norm_key(seri_adi), _norm_key((state or {}).get("seri"))]
    for key, val in ss.items():
        nk = _norm_key(key)
        if any(w and (w == nk or w in nk or nk in w) for w in wants):
            return int((val or {}).get("son_yayinlanan_bolum") or 0) + 1
    # 3) tek seri kaydi varsa o seri, yoksa ust bolum alani
    if len(ss) == 1:
        return int(next(iter(ss.values())).get("son_yayinlanan_bolum") or 0) + 1
    return int((state or {}).get("bolum") or 0) + 1


def onceki_secimi_bul(state):
    """Onceki bolumun A/B sonucu: resmi kazanan > oy coklugu > varsayilan A dali."""
    state = state or {}
    kazanan = state.get("kazanan") if state.get("kazanan") in ("A", "B") else None
    oylar = state.get("oylar") or {}
    if not kazanan:
        a, b = int(oylar.get("A") or 0), int(oylar.get("B") or 0)
        if a > b:
            kazanan = "A"
        elif b > a:
            kazanan = "B"
    prev = int(state.get("bolum") or 0)
    dallar = state.get(f"bolum{prev + 1}_dallari") or {}
    if not dallar:
        for k, v in state.items():
            if str(k).endswith("_dallari") and isinstance(v, dict):
                dallar = v
                break
    harf = kazanan or "A"
    return {"kazanan": kazanan, "harf": harf, "oylar": {"A": int(oylar.get("A") or 0),
                                                        "B": int(oylar.get("B") or 0)},
            "dal_metni": str(dallar.get(harf, "")), "dallar": dallar}


def _kartlar_oku():
    try:
        return json.load(open(os.path.join(BASE, "kartlar.json"), encoding="utf-8")) or {}
    except Exception:
        return {}


def kartlari_yaz(meta, bolum_no):
    """Yeni bolumun A/B kartlari + bolum rozeti bilgisi (render_episode kartlar.json okur)."""
    sec = ((meta or {}).get("secenekler") or {})
    if not (sec.get("A") and sec.get("B")):
        return None
    acik = (meta or {}).get("secenekler_aciklama") or {}
    kartlar = {"bolum": int(bolum_no), "bolum_adi": (meta or {}).get("bolum_adi") or "",
               "A": sec.get("A"), "B": sec.get("B")}
    if acik.get("A"):
        kartlar["A_aciklama"] = acik.get("A")
    if acik.get("B"):
        kartlar["B_aciklama"] = acik.get("B")
    path = os.path.join(BASE, "kartlar.json")
    json.dump(kartlar, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"Kartlar yazildi: bolum {bolum_no} A={kartlar['A']!r} B={kartlar['B']!r}")
    return kartlar


def _builtin_lines():
    sys.path.insert(0, SRC)
    import make_audio as ma  # noqa: PLC0415 - LINES builtin kaynagi
    return [{"speaker": sp, "shot": shot, "text": display, "tts": tts, "stab": stab, "speed": speed}
            for sp, shot, display, tts, stab, speed in ma.LINES]


# Yeni bolum standardi: 9 replik, 45-55 sn. Gorsel sahneler 0-5 kalir; ayni gorsel
# sahne birden cok repligi tasiyabilir (shot numaralari azalmayan sirada tekrarlanir).
YENI_SEQ = [("dis_ses", 0), ("mert", 1), ("mert", 1), ("dis_ses", 2), ("mert", 3),
            ("dis_ses", 3), ("bilinmeyen", 4), ("mert", 5), ("dis_ses", 5)]
SURE_MIN, SURE_MAX = 45.0, 55.0


def _gemini_models_list(key, urllib_request):
    """Google /v1beta/models listesinden generateContent destekleyen aktif modeller (flash/gemma oncelikli)."""
    out = []
    try:
        req = urllib_request.Request(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": key,
                     "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0 Safari/537.36"})
        with urllib_request.urlopen(req, timeout=60) as r:
            data = json.loads(r.read())
        for m in data.get("models", []):
            if "generateContent" not in (m.get("supportedGenerationMethods") or []):
                continue
            nm = (m.get("name") or "").replace("models/", "")
            if nm:
                out.append(nm)
    except Exception:
        pass

    def _rk(nm):
        low = nm.lower()
        if nm == "gemini-flash-latest":
            return (0, low)
        if "flash" in low and "image" not in low and "preview" not in low:
            return (1, low)
        if "flash" in low:
            return (2, low)
        if "gemma" in low:
            return (3, low)
        return (4, low)

    out.sort(key=_rk)
    return out


def _groq_modelleri(key):
    """Groq /v1/models listesinden aktif chat modellerini kesfeder (kadirlan model 404'lerine karsi)."""
    out = []
    try:
        import urllib.request as _urq
        req = _urq.Request("https://api.groq.com/openai/v1/models",
                           headers={"Authorization": f"Bearer {key}",
                                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0 Safari/537.36"})
        with _urq.urlopen(req, timeout=60) as r:
            data = json.loads(r.read())
        for m in data.get("data", []):
            mid = str(m.get("id") or "")
            low = mid.lower()
            if mid and not any(x in low for x in ("whisper", "tts", "image", "audio", "guard", "orpheus")):
                out.append(mid)
    except Exception as e:
        print(f"Groq model kesfi basarisiz ({e}); birincil model kullaniliyor.")

    def _rk(nm):
        low = nm.lower()
        if low == "llama-3.3-70b-versatile":
            return (0, low)
        if "gpt-oss-120b" in low:
            return (1, low)
        if "llama" in low and "70b" in low:
            return (2, low)
        if "gpt-oss" in low:
            return (3, low)
        if "llama" in low:
            return (4, low)
        if "qwen" in low or "gemma" in low:
            return (5, low)
        return (6, low)

    out.sort(key=_rk)
    return out


def _cerebras_modelleri(key):
    """Cerebras /v1/models listesinden aktif chat modellerini kesfeder."""
    out = []
    try:
        import urllib.request as _urc
        req = _urc.Request("https://api.cerebras.ai/v1/models",
                           headers={"Authorization": f"Bearer {key}",
                                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0 Safari/537.36"})
        with _urc.urlopen(req, timeout=60) as r:
            data = json.loads(r.read())
        for m in data.get("data", []):
            mid = str(m.get("id") or "")
            low = mid.lower()
            if mid and not any(x in low for x in ("whisper", "tts", "image", "audio", "guard", "orpheus")):
                out.append(mid)
    except Exception as e:
        print(f"Cerebras model kesfi basarisiz ({e}); birincil model kullaniliyor.")

    def _rk(nm):
        low = nm.lower()
        if low == "llama-3.3-70b":
            return (0, low)
        if "70b" in low:
            return (1, low)
        if "llama" in low:
            return (2, low)
        if "qwen" in low:
            return (3, low)
        return (4, low)

    out.sort(key=_rk)
    return out


def _sambanova_modelleri(key):
    """SambaNova /v1/models listesinden aktif chat modellerini kesfeder."""
    out = []
    try:
        import urllib.request as _urs
        req = _urs.Request("https://api.sambanova.ai/v1/models",
                           headers={"Authorization": f"Bearer {key}",
                                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0 Safari/537.36"})
        with _urs.urlopen(req, timeout=60) as r:
            data = json.loads(r.read())
        for m in data.get("data", []):
            mid = str(m.get("id") or "")
            low = mid.lower()
            if mid and not any(x in low for x in ("whisper", "tts", "image", "audio", "guard", "orpheus", "embedding")):
                out.append(mid)
    except Exception as e:
        print(f"SambaNova model kesfi basarisiz ({e}); birincil model kullaniliyor.")

    def _rk(nm):
        low = nm.lower()
        if low == "meta-llama-3.3-70b-instruct":
            return (0, low)
        if "llama-3.3" in low and "70b" in low:
            return (1, low)
        if "llama" in low and "70b" in low:
            return (2, low)
        if "llama" in low:
            return (3, low)
        if "deepseek" in low:
            return (4, low)
        if "qwen" in low:
            return (5, low)
        return (6, low)

    out.sort(key=_rk)
    return out


def _mistral_modelleri(key):
    """Mistral /v1/models listesinden aktif chat modellerini kesfeder."""
    out = []
    try:
        import urllib.request as _urm
        req = _urm.Request("https://api.mistral.ai/v1/models",
                           headers={"Authorization": f"Bearer {key}",
                                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0 Safari/537.36"})
        with _urm.urlopen(req, timeout=60) as r:
            data = json.loads(r.read())
        for m in data.get("data", []):
            mid = str(m.get("id") or "")
            low = mid.lower()
            if mid and any(low.startswith(p) for p in ("mistral-", "ministral-", "codestral", "magistral", "devstral")):
                out.append(mid)
    except Exception as e:
        print(f"Mistral model kesfi basarisiz ({e}); birincil model kullaniliyor.")

    def _rk(nm):
        low = nm.lower()
        if low == "mistral-large-latest":
            return (0, low)
        if "mistral-large" in low:
            return (1, low)
        if "mistral-medium" in low:
            return (2, low)
        if "mistral-small" in low:
            return (3, low)
        if "codestral" in low:
            return (4, low)
        if "ministral" in low:
            return (5, low)
        return (6, low)

    out.sort(key=_rk)
    return out


def senaryo_cilala(lines, bolum_no, onceki=None):
    """2. adim editor cilasi: taslak diyaloglari dogal, akici sinematik Turkce konusma diline cevirir.

    Zincir: Cerebras -> Groq -> SambaNova -> Mistral -> Gemini. Gecerli cikti yoksa None
    doner (cagiran taslagi korur). Donus: lines listesi (speaker/shot/text/tts).
    """
    import urllib.request as _ur
    env = ig.load_env()
    draft = [{"speaker": d.get("speaker"), "shot": d.get("shot"),
              "text": d.get("text"), "tts": d.get("tts")} for d in lines]
    _kaz = (onceki or {}).get("kazanan")
    prompt = (
        f"Sen deneyimli senaryo editorusun. Bolum {bolum_no} taslagini cilala.\n"
        f"TASLAK: {json.dumps(draft, ensure_ascii=False)}\n"
        "Kurallar: speaker/shot sirasi BIREBIR ayni kalsin; her metni anlamini ve olay akisini bozmadan "
        "dogal, akici, sinematik Turkce konusma diline cevir (kitabi/teknik ifadeleri gunluk konusma "
        "Turkcesine yaklastir, diyaloglari nefes alabilir tut); toplam 88-112 kelimeyi koru; "
        "son satir dogrudan soru + 'Yorumlara yaz!' ile bitsin; 'A mi B mi' kullanma; "
        "tts alanindaki duygu etiketlerini koru/gelistir, text'lerde etiket olmasin. "
        "Bakis acisi kurali: ucuncu sahis anlatim cumleleri (ornegin 'Sinan bakti', 'Kalbi hizlandi') speaker='dis_ses' olmali; "
        "karakterin kendi adi yalnizca birinci sahis dogrudan konusma repliklerinde kullanilmali; speaker eslemesini (mert/bilinmeyen/dis_ses) bozma."
        + (f" Birinci satir '{_kaz} dediniz' bicimini korusun." if _kaz else "")
        + "\nCikti SADECE su JSON biciminde olsun: {\"lines\":[{\"speaker\":...,\"shot\":...,\"text\":...,\"tts\":...}]}"
    )
    _UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
           "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
    saglayicilar = []
    for _ek, _me, _dm, _disc, _url in [
        ("CEREBRAS_API_KEY", "CEREBRAS_MODEL", "llama-3.3-70b", _cerebras_modelleri,
         "https://api.cerebras.ai/v1/chat/completions"),
        ("GROQ_API_KEY", "GROQ_MODEL", "llama-3.3-70b-versatile", _groq_modelleri,
         "https://api.groq.com/openai/v1/chat/completions"),
        ("SAMBANOVA_API_KEY", "SAMBANOVA_MODEL", "Meta-Llama-3.3-70B-Instruct", _sambanova_modelleri,
         "https://api.sambanova.ai/v1/chat/completions"),
        ("MISTRAL_API_KEY", "MISTRAL_MODEL", "mistral-large-latest", _mistral_modelleri,
         "https://api.mistral.ai/v1/chat/completions"),
    ]:
        _k = env.get(_ek)
        if _k:
            try:
                _ms = list(dict.fromkeys([env.get(_me) or _dm] + _disc(_k)))[:2]
            except Exception:
                _ms = [env.get(_me) or _dm]
            saglayicilar += [(_url, _k, _m) for _m in _ms]
    for _url, _k, _m in saglayicilar:
        for _fmt in (True, False):
            body = {"model": _m,
                    "messages": [{"role": "system", "content": "Sadece gecerli JSON dondur."},
                                 {"role": "user", "content": prompt}],
                    "temperature": 0.5, "max_tokens": 3072}
            if _fmt:
                body["response_format"] = {"type": "json_object"}
            req = _ur.Request(_url, data=json.dumps(body).encode("utf-8"), method="POST",
                              headers={"Authorization": f"Bearer {_k}", "Content-Type": "application/json",
                                       "User-Agent": _UA, "Accept": "application/json"})
            try:
                with _ur.urlopen(req, timeout=180) as r:
                    data = json.loads(r.read())
                content = data["choices"][0]["message"]["content"]
                parsed = json.loads(content[content.find("{"):content.rfind("}") + 1])
                out = parsed.get("lines") or []
                if len(out) == len(YENI_SEQ):
                    print(f"Senaryo cilasi: {_url.split('/')[2]}:{_m}")
                    return out
            except Exception:
                continue
    _gk = env.get("GEMINI_API_KEY")
    if _gk:
        try:
            _gmodels = list(dict.fromkeys([(env.get("GEMINI_MODEL") or "gemini-flash-latest"),
                                           "gemini-flash-latest"] + _gemini_models_list(_gk, _ur)))[:3]
        except Exception:
            _gmodels = ["gemini-flash-latest"]
        for _gm in _gmodels:
            try:
                _body = {"contents": [{"parts": [{"text": prompt}]}],
                         "generationConfig": {"responseMimeType": "application/json",
                                              "temperature": 0.5, "maxOutputTokens": 4096}}
                _req = _ur.Request(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{_gm}:generateContent",
                    data=json.dumps(_body).encode("utf-8"),
                    headers={"x-goog-api-key": _gk, "Content-Type": "application/json",
                             "User-Agent": _UA}, method="POST")
                with _ur.urlopen(_req, timeout=180) as _r:
                    _resp = json.loads(_r.read())
                _txt = "".join(p.get("text", "") for p in
                               _resp.get("candidates", [{}])[0].get("content", {}).get("parts", []))
                parsed = json.loads(_txt[_txt.find("{"):_txt.rfind("}") + 1])
                out = parsed.get("lines") or []
                if len(out) == len(YENI_SEQ):
                    print(f"Senaryo cilasi: gemini:{_gm}")
                    return out
            except Exception:
                continue
    return None


def groq_senaryo_uret(bolum_no, guest_name=None, yeni=False, onceki=None):
    """Yeni modda dogrulama gecemezse sikilastirilmis talimatla toplam 3 kez dener."""
    if not yeni:
        return _groq_senaryo_uret_tek(bolum_no, guest_name=guest_name, yeni=yeni, onceki=onceki)
    ek = ""
    for deneme in range(1, 4):
        res = _groq_senaryo_uret_tek(bolum_no, guest_name=guest_name, yeni=yeni, onceki=onceki,
                                     ek_talimat=ek)
        if res:
            return res
        print(f"Groq(yeni): deneme {deneme} dogrulanamadi; sikilastirilmis talimatla tekrar deneniyor...")
        ek = (" ONCEKI UYARI: onceki ciktida satir/kelime/final-sorusu bicimi tutmadi. Bu sefer TAM 9 satir yaz "
              "(hicbirini atlama), toplam 88-112 kelime, son satir soru isaretiyle biten dogrudan soru + "
              "'Yorumlara yaz!' ile bitsin, JSON'u tam kapat.")
    return None


def _groq_senaryo_uret_tek(bolum_no, guest_name=None, yeni=False, onceki=None, ek_talimat=""):
    """Birincil senaryo yazici zinciri: Cerebras -> Groq -> SambaNova -> Mistral -> Gemini -> OpenRouter.

    yeni=False (Bolum 1): kilitli viral metinleri BIREBIR korur; yalnizca tts duygu
    etiketlerini/vurguyu iyilestirir.
    yeni=True (Bolum 2+ / --yeni-senaryo): onceki A/B seciminin dalindan devam eden,
    45-55 sn'lik (88-112 kelime, 9 replik) taze senaryo + yeni A/B kartlari yazar.
    Dogrulama gecemezse None doner (builtin'e dusulur) - uretim asla bozulmaz.
    Basarida (satirlar, meta) doner; meta: bolum_adi/baslik/secenekler.
    """
    import urllib.request as _ur
    env = ig.load_env()
    key = env.get("GROQ_API_KEY")
    # Saglayici zinciri: Cerebras (1. sira) -> Groq -> Gemini -> OpenRouter
    _providers = []
    _ckey = env.get("CEREBRAS_API_KEY")
    if _ckey:
        _cprimary = env.get("CEREBRAS_MODEL") or "llama-3.3-70b"
        _providers.append(("https://api.cerebras.ai/v1/chat/completions", _ckey,
                           list(dict.fromkeys([_cprimary] + _cerebras_modelleri(_ckey)))[:3]))
    _primary = env.get("GROQ_MODEL") or "llama-3.3-70b-versatile"
    if key:
        _providers.append(("https://api.groq.com/openai/v1/chat/completions", key,
                           list(dict.fromkeys([_primary] + _groq_modelleri(key)))[:3]))
    _snkey = env.get("SAMBANOVA_API_KEY")
    if _snkey:
        _snprimary = env.get("SAMBANOVA_MODEL") or "Meta-Llama-3.3-70B-Instruct"
        _providers.append(("https://api.sambanova.ai/v1/chat/completions", _snkey,
                           list(dict.fromkeys([_snprimary] + _sambanova_modelleri(_snkey)))[:3]))
    _mkey = env.get("MISTRAL_API_KEY")
    if _mkey:
        _mprimary = env.get("MISTRAL_MODEL") or "mistral-large-latest"
        _providers.append(("https://api.mistral.ai/v1/chat/completions", _mkey,
                           list(dict.fromkeys([_mprimary] + _mistral_modelleri(_mkey)))[:3]))
    if not _providers:
        print("Cerebras/Groq: anahtar yok (.env), builtin senaryoya dusuluyor.")
        return None
    model = _providers[0][2][0] if _providers[0][2] else _primary
    expected = _builtin_lines()
    locked = [{"speaker": d["speaker"], "shot": d["shot"], "text": d["text"]} for d in expected]
    guest_note = (f"Konuk takipci @{guest_name} adini metinlerden BIRINE dogal bicimde BIR KEZ ekle."
                  if guest_name else "Konuk takipci ekleme; metinleri aynen birak.")
    if yeni:
        onceki = onceki or {}
        _harf = onceki.get("harf") or "A"
        _kaz = onceki.get("kazanan")
        _dal = onceki.get("dal_metni") or "onceki secimin sonucu sahnede devam eder"
        _seq = [{"speaker": sp, "shot": shot} for sp, shot in YENI_SEQ]
        _kar = (onceki or {}).get("karakter_profili") or {}
        _ana = (_kar.get("ana_karakter") or {})
        _iki = (_kar.get("ikinci_karakter") or {})
        _kar_txt = (f"Ana karakter: {_ana.get('isim', 'ana karakter')} ({_ana.get('kiyafet_tipi', '')}). "
                    f"Ikinci karakter: {_iki.get('isim', '')} - {_iki.get('rol', '')} ({_iki.get('gorunum_ozeti', '')}). "
                    "Iki karakter arasinda suphe/catisma olsun; isimleri metinde dogal gecsin."
                    if _ana.get("isim") else "")
        _acilis = (f"Birinci satir 'Siz {_harf} dediniz.' cumlesiyle baslasin VE secimin sonucunu "
                   "ilk satirda gostersin (buyuk hata / bedeli olacak tonunda)."
                   if _kaz else
                   "Birinci satir onceki bolumun dalindaki olayi dogrudan devam ettirsin; "
                   "kazanan harfi cumlede iddia etme.")
        prompt = (
            f"Sen viral dikey Reels senaryo yazarisisin. Bolum {bolum_no} icin 45-55 saniyelik "
            "SURUKLEYICI, diyaloglu, sok finalli YENI bir bolum yaz. 9 repliklik sira "
            f"BIREBIR su olsun: {json.dumps(_seq, ensure_ascii=False)}\n"
            f"ONCEKI BOLUM: kazanan secim={_kaz or 'henuz net degil (oy coklugu yok)'}.\n"
            f"DEVAM DALI ({_harf}): {_dal}\n"
            f"{_kar_txt}"
            f"{_acilis} Ilk 3 saniyedeki birinci satir GUCU BIR KANCAYLA (sok/iddia/sayisal detay) baslasin.\n"
            "Toplam 88-112 kelime; her satir 8-16 kelime, 1-3 TUM cumle, Turkce dil bilgisi eksiksiz. "
            "Iki karakter arasinda suphe/catisma (biri uyariyor, digeri inanmiyor/supheleniyor) olsun. "
            "KESIN KURAL (bakis acisi): Ucuncu sahis anlatim cumleleri (ornegin 'Sinan baktı', 'Kalbi hızlandı') MUTLAKA speaker='dis_ses' olmali; "
            "karakterin kendi adi (Sinan/Zeynep) yalnizca birinci sahis dogrudan konusma repliklerinde kullanilmali ('Bu ses gelecekten geliyor!' gibi); "
            "motor semasinda ana karakter speaker='mert', ikinci karakter='bilinmeyen', anlatici='dis_ses' olarak kodlanir, bu eslemeyi bozma.\n"
            "Son satir yeni ikilemi DOGRUDAN SORU cumlesiyle sorsun ve 'Yorumlara yaz!' ile bitsin; "
            "ORNEK BICIM: 'Kapiyi mi aciyorsunuz, yoksa bekleyip dinliyor musunuz? Yorumlara yaz!' "
            "'A mi B mi' kalibini ASLA kullanma.\n"
            "Cikti SADECE su JSON biciminde olsun: {\"bolum_adi\":\"BOLUM ADI\",\"baslik\":\"KAPAK BASLIGI "
            "en fazla 28 karakter BUYUK HARF soru\",\"secenekler\":{\"A\":\"KISA KART YAZISI en fazla 34 karakter\","
            "\"B\":\"KISA KART YAZISI en fazla 34 karakter\"},\"secenekler_aciklama\":{\"A\":\"kisa alt yazi\","
            "\"B\":\"kisa alt yazi\"},\"lines\":[{\"speaker\":...,\"shot\":...,\"text\":...,\"tts\":...,"
            "\"stab\":0.30,\"speed\":1.10}]}\n"
            "Son satirdaki soru, secenekler A ve B'nin sordugu iki secimi sorsun. Her satirin 'tts' alanina "
            "[whispers]/[gasps] etiketleri, ... duraklamalari ve BUYUK HARF vurgular ekle; ekrandaki 'text' "
            "alaninda etiket OLMASIN. Hizlar: bilinmeyen 1.05-1.10, digerleri 1.10-1.15. "
            f"{guest_note}\n"
            "URETIM TARZI (teknik - konular tamamen ozgun): Baska sayfalarin hikaye/konu/dizilerini KOPYALAMA; "
            "bu dizinin kendi hikayesini devam ettir. Anlatim: ikinci tekil sahis dis ses + karakterler arasi "
            "kisa keskin suphe diyaloglari."
        )
    else:
        prompt = (
            "Sen viral dikey Reels senaryo yazarisin. Asagidaki kilitli 6 sahnelik metinleri BIREBIR koru; "
            "yalnizca her satirin 'tts' alanina [whispers]/[gasps] etiketleri, ... duraklamalari ve BUYUK HARF "
            "vurgular ekleyerek duygu yonunu zenginlestir. Turkce dil bilgisi eksiksiz olsun. "
            f"{guest_note}\n"
            "Cikti SADECE su JSON biciminde olsun: {\"lines\":[{\"speaker\":...,\"shot\":...,\"text\":...,\"tts\":...,\"stab\":0.22,\"speed\":1.15}]}\n"
            f"Kilitli metinler: {json.dumps(locked, ensure_ascii=False)}"
            "URETIM TARZI (teknik - konular tamamen ozgun): Baska sayfalarin hikaye/konu/dizilerini KOPYALAMA; kendi ozgun hikayeni yaz. "
            "Anlatim: ikinci tekil sahis dis ses + karakterler arasi kisa keskin suphe diyaloglari. "
            "Bolum 2+ acilisi onceki secimin sonucunu hatirlatan bir cumleyle baslar. "
            "Final cagrisini A/B harfleriyle degil, dogrudan soru cumlesiyle yaz."
        )
    if ek_talimat:
        prompt += ek_talimat
    _UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
           "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
    lines, last_err, parsed_meta = [], None, {}
    _saglayicilar = [(_url, _pkey, _m) for (_url, _pkey, _ms) in _providers for _m in _ms]
    for _purl, _pkey, _model in _saglayicilar:
        for _fmt in (True, False):  # once json_object, olmazsa serbest cikti
            body_d = {
                "model": _model,
                "messages": [
                    {"role": "system", "content": "Sadece gecerli JSON dondur, baska metin yazma."},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.7,
                "max_tokens": 3072 if yeni else 2048,
            }
            if _fmt:
                body_d["response_format"] = {"type": "json_object"}
            req = _ur.Request(_purl,
                              data=json.dumps(body_d).encode("utf-8"), method="POST",
                              headers={"Authorization": f"Bearer {_pkey}", "Content-Type": "application/json",
                                       "User-Agent": _UA, "Accept": "application/json"})
            try:
                with _ur.urlopen(req, timeout=180) as r:
                    data = json.loads(r.read())
                content = data["choices"][0]["message"]["content"]
                s = content.find("{")
                e = content.rfind("}")
                parsed = json.loads(content[s:e + 1]) if s >= 0 else json.loads(content)
                parsed_meta = parsed if isinstance(parsed, dict) else parsed_meta
                lines = parsed.get("lines") or parsed.get("senaryo") or []
                if lines:
                    if yeni and len(lines) != len(YENI_SEQ):
                        last_err = RuntimeError(f"satir sayisi {len(lines)} != {len(YENI_SEQ)}")
                        lines = []
                        continue
                    model = _model
                    break
                last_err = RuntimeError("bos lines")
            except Exception as e:
                last_err = e
                continue
        if lines:
            break
    if not lines:
        # Gemini fallback: gemini-3-flash-preview -> gemma-4-31b-it (404/429 dahil her hatada siradakine gec)
        _gk = env.get("GEMINI_API_KEY")
        if _gk:
            import urllib.request as _ur2
            _gmodels = list(dict.fromkeys([(env.get("GEMINI_MODEL") or "gemini-flash-latest"), "gemini-flash-latest"]
                                           + _gemini_models_list(_gk, _ur2) + ["gemma-4-31b-it"]))[:8]
            for _gm in _gmodels:
                try:
                    _body = {"contents": [{"parts": [{"text": prompt}]}],
                             "generationConfig": {"responseMimeType": "application/json",
                                                  "temperature": 0.7, "maxOutputTokens": 4096}}
                    _req = _ur2.Request(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{_gm}:generateContent",
                        data=json.dumps(_body).encode("utf-8"),
                        headers={"x-goog-api-key": _gk, "Content-Type": "application/json",
                                 "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0 Safari/537.36"},
                        method="POST")
                    with _ur2.urlopen(_req, timeout=180) as _r:
                        _resp = json.loads(_r.read())
                    _parts = _resp.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                    _txt = "".join(p.get("text", "") for p in _parts)
                    _s, _e = _txt.find("{"), _txt.rfind("}")
                    _parsed = json.loads(_txt[_s:_e + 1]) if _s >= 0 else {}
                    parsed_meta = _parsed if isinstance(_parsed, dict) else parsed_meta
                    lines = _parsed.get("lines") or _parsed.get("senaryo") or []
                    if lines:
                        if yeni and len(lines) != len(YENI_SEQ):
                            last_err = RuntimeError(f"satir sayisi {len(lines)} != {len(YENI_SEQ)}")
                            lines = []
                            continue
                        model = _gm
                        break
                except Exception as _ge:
                    last_err = _ge
                    continue
        if not lines and env.get("OPENROUTER_API_KEY"):
            try:
                import urllib.request as _ur3
                _obody = {"model": "openrouter/free",
                          "messages": [{"role": "system", "content": "Sadece gecerli JSON dondur."},
                                       {"role": "user", "content": prompt}],
                          "temperature": 0.7, "max_tokens": 4096}
                _oreq = _ur3.Request(
                    "https://openrouter.ai/api/v1/chat/completions",
                    data=json.dumps(_obody).encode("utf-8"),
                    headers={"Authorization": f"Bearer {env.get('OPENROUTER_API_KEY')}",
                             "Content-Type": "application/json",
                             "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0 Safari/537.36"},
                    method="POST")
                with _ur3.urlopen(_oreq, timeout=180) as _or:
                    _oresp = json.loads(_or.read())
                _txt = _oresp["choices"][0]["message"]["content"]
                _s, _e = _txt.find("{"), _txt.rfind("}")
                _parsed = json.loads(_txt[_s:_e + 1]) if _s >= 0 else {}
                parsed_meta = _parsed if isinstance(_parsed, dict) else parsed_meta
                lines = _parsed.get("lines") or _parsed.get("senaryo") or []
                if lines:
                    model = "openrouter/free"
            except Exception as _oe:
                last_err = _oe
        if not lines:
            print(f"Cerebras+Groq+SambaNova+Mistral+Gemini+OpenRouter basarisiz ({last_err}); builtin senaryoya dusuluyor.")
            return None
    def _norm(s):
        return " ".join(str(s).replace("@", " @").split()).replace(" @ ", "@").strip().lower()

    if yeni:
        # --- yeni bolum dogrulamasi: 9 replik, 45-55 sn hedefi (88-112 kelime), A/B devami ---
        if len(lines) != len(YENI_SEQ):
            print(f"Groq(yeni): satir sayisi uyumsuz (model={model}, gelen={len(lines)} != {len(YENI_SEQ)}), "
                  "builtin kullaniliyor.")
            return None
        for got, (sp, shot) in zip(lines, YENI_SEQ):
            if got.get("speaker") != sp or got.get("shot") != shot:
                print(f"Groq(yeni): speaker/shot sirasi uyumsuz (beklenen {sp}/{shot}), builtin kullaniliyor.")
                return None
            tx = str(got.get("text", "")).strip()
            if not tx or "[" in tx or "]" in tx or tx[-1] not in ".!?":
                print(f"Groq(yeni): metin bicimi hatali (shot {shot}), builtin kullaniliyor.")
                return None
        words = sum(len(str(g.get("text", "")).split()) for g in lines)
        if not (88 <= words <= 115):
            print(f"Groq(yeni): kelime sayisi aralik disi ({words}, hedef 88-112), builtin kullaniliyor.")
            return None
        last = _norm(lines[-1].get("text", ""))
        if "?" not in str(lines[-1].get("text", "")) or "yorumlara yaz" not in last:
            print("Groq(yeni): final sorusu dogrudan soru + 'Yorumlara yaz!' olmali, builtin kullaniliyor.")
            return None
        if (onceki or {}).get("kazanan"):
            first = _norm(lines[0].get("text", ""))
            harf = str(onceki.get("kazanan")).lower()
            if f"{harf} dediniz" not in first and f"{harf} dedin" not in first:
                print("Groq(yeni): acilis onceki secimi hatirlatmiyor, builtin kullaniliyor.")
                return None
        if guest_name:
            joined = " ".join(str(g.get("text", "")) for g in lines)
            if joined.count(f"@{guest_name}") != 1:
                print(f"Groq(yeni): konuk @{guest_name} tam bir kez gecmeli, builtin kullaniliyor.")
                return None
        sec = parsed_meta.get("secenekler") or {}
        a_txt, b_txt = str(sec.get("A", "")).strip(), str(sec.get("B", "")).strip()
        if not a_txt or not b_txt or len(a_txt) > 40 or len(b_txt) > 40 or a_txt == b_txt:
            print("Groq(yeni): A/B kart metinleri gecersiz, builtin kullaniliyor.")
            return None
        # 2. ADIM (editor cilasi): taslak dogrulandiysa diyaloglari dogal konusma Turkcesine cilala
        try:
            _cilali = senaryo_cilala(lines, bolum_no, onceki)
        except Exception as _ce:
            print(f"Senaryo cilasi atlandi ({_ce}); taslak korunuyor.")
            _cilali = None
        if _cilali:
            _ok = len(_cilali) == len(YENI_SEQ)
            if _ok:
                for _g, (_sp, _shot) in zip(_cilali, YENI_SEQ):
                    if (_g.get("speaker") != _sp or _g.get("shot") != _shot
                            or "[" in str(_g.get("text", "")) or "]" in str(_g.get("text", ""))):
                        _ok = False
                        break
                _w = sum(len(str(_x.get("text", "")).split()) for _x in _cilali)
                _last = str(_cilali[-1].get("text", ""))
                if not (85 <= _w <= 115) or "?" not in _last or "yorumlara yaz" not in _last.lower():
                    _ok = False
                if _ok and (onceki or {}).get("kazanan"):
                    _first = _norm(_cilali[0].get("text", ""))
                    _harf = str(onceki.get("kazanan")).lower()
                    if f"{_harf} dediniz" not in _first and f"{_harf} dedin" not in _first:
                        _ok = False
            if _ok:
                lines = _cilali
                print("Senaryo 2. adim cilasi uygulandi.")
            else:
                print("Senaryo cilasi dogrulamayi gecemedi; taslak korunuyor.")
        out = []
        for got, (sp, shot) in zip(lines, YENI_SEQ):
            spd = 1.08 if sp == "bilinmeyen" else 1.12
            out.append({"speaker": sp, "shot": shot, "text": str(got.get("text", "")).strip(),
                        "tts": got.get("tts") or str(got.get("text", "")).strip(),
                        "stab": 0.30, "speed": spd})
        meta = {"bolum_adi": str(parsed_meta.get("bolum_adi") or "").strip(),
                "baslik": str(parsed_meta.get("baslik") or "").strip(),
                "secenekler": {"A": a_txt, "B": b_txt},
                "secenekler_aciklama": parsed_meta.get("secenekler_aciklama") or {}}
        print(f"Groq(yeni) senaryo dogrulandi ({model}): {len(out)} satir, {words} kelime, "
              f"A={a_txt!r} B={b_txt!r}.")
        return out, meta

    # --- dogrulama: speaker/shot/text kilitli metinle birebir (konuk eki haric) ---
    if len(lines) != len(expected):
        print(f"Groq: satir sayisi uyumsuz ({len(lines)} != {len(expected)}), builtin kullaniliyor.")
        return None
    for got, exp in zip(lines, expected):
        if got.get("speaker") != exp["speaker"] or got.get("shot") != exp["shot"]:
            print("Groq: speaker/shot uyumsuz, builtin kullaniliyor.")
            return None
        gt = _norm(got.get("text", ""))
        et = _norm(exp["text"])
        if guest_name:
            gt = gt.replace(f"@{guest_name.lower()}", "").replace(" ,", ",").strip()
            gt = " ".join(gt.split())
        if gt != et:
            print(f"Groq: metin dogrulamasi gecemedi (shot {exp['shot']}), builtin kullaniliyor.")
            return None
    out = []
    for got, exp in zip(lines, expected):
        # Bolum 1 kilidi: tum satirlar hizli (bilinmeyen 1.15, digerleri 1.20)
        spd = 1.15 if got["speaker"] == "bilinmeyen" else 1.20
        out.append({"speaker": got["speaker"], "shot": got["shot"],
                    "text": got.get("text", exp["text"]), "tts": got.get("tts") or exp["tts"],
                    "stab": 0.22, "speed": spd})
    print(f"Groq senaryo dogrulandi ({model}): {len(out)} satir.")
    return out, {}


def _konuk_enjekte(lines, name):
    """Takipci adini senaryoya BIR KEZ dogal bicimde ekler; eklenirse True doner."""
    if not name:
        return False
    joined = " ".join(d["text"] for d in lines)
    if f"@{name}" in joined:
        return False
    for d in lines:
        if d["speaker"] != "mert":
            continue
        if "bu benim el yazım!" in d["text"]:
            d["text"] = d["text"].replace("bu benim el yazım!", f"bu benim el yazım, @{name}!")
            d["tts"] = d["tts"].replace("EL YAZIM!", f"EL YAZIM, @{name}!")
            return True
        if "Kimsin sen?" in d["text"]:
            d["text"] = d["text"].replace("Kimsin sen?", f"Kimsin sen, @{name}?")
            d["tts"] = d["tts"].replace("Kimsin SEN?!", f"Kimsin sen, @{name}?!")
            return True
    return False


def senaryo_hazirla(bolum_no, groq=True, yeni=False, onceki=None):
    """Birincil: Groq senaryo motoru. Yedek: builtin LINES. Konuk takipci bir kez dahil edilir.

    Groq dogrularsa / konuk eklenirse senaryo.json yazilir (make_audio bunu okur);
    ikisi de yoksa senaryo.json kaldirilir (builtin). Donus: (dahil edilen guest|None, meta).
    Yeni modda meta'dan kartlar.json da yazilir (render A/B kartlari + bolum rozeti).
    """
    state = ig.load_state()
    guest = state.get("gunun_takipcisi") or {}
    name = str(guest.get("kullanici", "")).lstrip("@")
    senaryo_path = os.path.join(BASE, "senaryo.json")
    if name and guest.get("kullanildi_bolum") == bolum_no:
        if os.path.exists(senaryo_path):
            os.remove(senaryo_path)
        print(f"Senaryo: @{name} bu bolumde zaten kullanildi; konuk eklenmeyecek.")
        name = ""
        guest = {}
    res = groq_senaryo_uret(bolum_no, guest_name=name or None, yeni=yeni, onceki=onceki) if groq else None
    lines, meta = (res[0], res[1]) if res else (None, {})
    kaynak = "groq" if lines else "builtin"
    if not lines:
        lines = _builtin_lines()
        meta = {}
        if yeni:
            print("UYARI: yeni bolumde LLM senaryosu gelmedi, builtin'e dusuldu; "
                  "sure kapisi (45-55 sn) asilmazsa render engellenecek.")
    injected = _konuk_enjekte(lines, name) if name else False
    if kaynak == "builtin" and not injected:
        if os.path.exists(senaryo_path):
            os.remove(senaryo_path)
        print("Senaryo: builtin kullaniliyor (senaryo.json yok).")
        return None, meta
    json.dump(lines, open(senaryo_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if kaynak == "groq":
        arsiv = os.path.join(BASE, f"groq_senaryo_bolum{bolum_no}.json")
        json.dump(lines, open(arsiv, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if meta.get("secenekler"):
        kartlari_yaz(meta, bolum_no)
    if injected:
        print(f"Senaryo ({kaynak}): @{name} bir replikte dogal bicimde yer aldi -> senaryo.json")
        return guest, meta
    print(f"Senaryo ({kaynak}) -> senaryo.json")
    return None, meta


def konuk_isaretle(guest, bolum_no):
    if not guest:
        return
    state = ig.load_state()
    g = state.get("gunun_takipcisi") or {}
    if g.get("kullanici") == guest.get("kullanici"):
        g["kullanildi_bolum"] = bolum_no
        state["gunun_takipcisi"] = g
        state["son_konuk_kullanimi"] = {"kullanici": g.get("kullanici"), "bolum": bolum_no}
        ig.save_state(state, "konuk_takipci_senaryoda_kullanildi")
        print(f"Konuk {g.get('kullanici')} bolum {bolum_no} icin isaretlendi (tek kullanim).")


def _rig_profiller():
    """Bu klasordeki mert_rig.py'nin destekledigi profil anahtarlari (varsayilan/gorevli/pijama/fenerci...)."""
    try:
        txt = open(os.path.join(SRC, "mert_rig.py"), encoding="utf-8").read()
        import re as _re
        keys = _re.findall(r'"([a-z_]+)":\s*dict\(hair=', txt)
        return keys or ["varsayilan"]
    except Exception:
        return ["varsayilan"]


def _profil_gecerli(prof, available):
    try:
        ana, iki, mek = prof.get("ana_karakter") or {}, prof.get("ikinci_karakter") or {}, prof.get("mekan_paleti") or {}
        import re as _re
        hex_ok = lambda v: bool(_re.match(r"^#[0-9a-fA-F]{6}$", str(v or "")))
        sac_hex = str(ana.get("sac_rengi") or "")
        gri = False
        if _re.match(r"^#[0-9a-fA-F]{6}$", sac_hex):
            ch = [int(sac_hex[i:i + 2], 16) for i in (1, 3, 5)]
            gri = (max(ch) - min(ch) <= 45) and min(ch) >= 110
        tutarli = not (ana.get("yas_grubu") == "yasli" and not gri) \
            and not (prof.get("rig_profil_anahtari") == "fenerci"
                     and not (ana.get("yas_grubu") == "yasli" and gri))
        return bool(tutarli and
            str(ana.get("isim", "")).strip() and str(ana.get("isim", "")).strip().lower() != "mert"
            and ana.get("yas_grubu") in ("genc", "orta", "yasli")
            and all(str(ana.get(k, "")).strip() for k in ("cinsiyet", "sac_stili", "sakal_biyik", "kiyafet_tipi", "aksesuar"))
            and hex_ok(ana.get("sac_rengi")) and hex_ok(ana.get("kiyafet_rengi"))
            and all(str(iki.get(k, "")).strip() for k in ("isim", "rol", "gorunum_ozeti"))
            and str(mek.get("mekan_adi", "")).strip()
            and hex_ok(mek.get("ana_arka_plan_rengi")) and hex_ok(mek.get("tek_isik_kaynagi_rengi"))
            and mek.get("atmosfer_efekti") in ("yagmur", "sis", "ekran_pariltisi", "fener")
            and (prof.get("rig_profil_anahtari") in available))
    except Exception:
        return False


def _profil_yedek(state, seri_adi, available):
    """Deterministik yedek profil: seri adindan turetilir, sabit Mert/varsayilan kullanmaz."""
    import hashlib as _hl
    seed = int(_hl.md5(_norm_key(seri_adi or state.get("seri") or BASE).encode("utf-8")).hexdigest()[:8], 16)
    low = _norm_key(seri_adi or state.get("seri") or "")
    alt = [k for k in available if k != "varsayilan"] or available
    if "fener" in low and "fenerci" in available:
        rig, mek_adi, atm = "fenerci", "Deniz feneri kulesi ve isik odasi", "fener"
    elif any(w in low for w in ("dolap", "emanet", "istasyon")) and "gorevli" in available:
        rig, mek_adi, atm = "gorevli", "Istasyon emanet dolabi salonu", "ekran_pariltisi"
    elif "ayna" in low:
        rig, mek_adi, atm = alt[(seed // 13) % len(alt)], "Ayna karsisi los oda", "ekran_pariltisi"
    elif "foto" in low:
        rig, mek_adi, atm = alt[(seed // 17) % len(alt)], "Karanlik yatak odasi, telefon isigi", "ekran_pariltisi"
    elif "tren" in low and "gorevli" in available:
        rig, mek_adi, atm = "gorevli", "Gece treni koridoru ve kompartiman", "yagmur"
    elif "pijama" in alt:
        rig, mek_adi, atm = "pijama", "Gece koridoru ve masa sirasi", "yagmur"
    else:
        rig, mek_adi, atm = alt[(seed // 13) % len(alt)], "Gece koridoru ve masa sirasi", "yagmur"
    ana_adlar = [("Elif", "kadin"), ("Kerem", "erkek"), ("Selin", "kadin"), ("Arda", "erkek"),
                 ("Zeynep", "kadin"), ("Koray", "erkek"), ("Deniz", "kadin"), ("Murat", "erkek")]
    iki_adlar = [("Kaan", "telsizdeki supheli yardimci"), ("Leyla", "karsi dairedeki komsu"),
                 ("Amir", "ust amir / gizemli yetkili"), ("Seda", "gecen gecenin tanigi")]
    isim, cins = ana_adlar[seed % len(ana_adlar)]
    i_isim, i_rol = iki_adlar[(seed // 7) % len(iki_adlar)]
    yasli = rig == "fenerci"
    prof = {
        "ana_karakter": {"isim": isim, "yas_grubu": "yasli" if yasli else ("orta" if seed % 3 else "genc"),
                         "cinsiyet": cins, "sac_stili": "kisa kir daginik" if yasli else "kisa daginik",
                         "sac_rengi": "#A8A8AA" if yasli else "#34261E",
                         "sakal_biyik": "beyaz kir sakal ve biyik" if yasli else "yok",
                         "kiyafet_tipi": "kalin denizci montu" if yasli else ("reflektorlu gorevli yelekli uniforma" if rig == "gorevli" else "pijama takimi"),
                         "kiyafet_rengi": "#C6A63E" if yasli else ("#26344A" if rig == "gorevli" else "#60646C"),
                         "aksesuar": "yipranmis denizci sapkasi" if yasli else ("sapka ve telsiz" if rig == "gorevli" else "gozluk")},
        "ikinci_karakter": {"isim": i_isim, "rol": i_rol, "gorunum_ozeti": "sade koyu kiyafet, yorgun yuz"},
        "mekan_paleti": {"mekan_adi": mek_adi, "ana_arka_plan_rengi": "#14202E",
                         "tek_isik_kaynagi_rengi": "#FFD9A0" if atm == "fener" else "#9FC8E8",
                         "atmosfer_efekti": atm},
        "rig_profil_anahtari": rig, "uretim": "yedek-deterministik"}
    return prof if _profil_gecerli(prof, available) else None


def cast_sagla(state=None):
    """Coklu karakter kadrosu: hikaye_durumu.cast (id -> isim/ses/portre/rig).

    karakter_profili'nden turetilir; varsa dokunulmaz. Speaker id'leri mevcut
    mert/bilinmeyen/dis_ses uyumlulugu korur (isimler profilden gelir).
    """
    try:
        st = ig.load_state() if state is None else state
    except Exception:
        return []
    if st.get("cast"):
        _degisti = False
        for _ch in st["cast"]:
            if "portrait" in _ch:
                _ch.pop("portrait", None)
                _degisti = True
        if _degisti:
            try:
                ig.save_state(st, "cast_portre_temizlendi")
            except Exception:
                pass
        return st["cast"]
    prof = st.get("karakter_profili") or {}
    ana = prof.get("ana_karakter") or {}
    iki = prof.get("ikinci_karakter") or {}
    pal = st.get("sahne_paleti") or {}
    cast = [
        {"id": "mert", "name": ana.get("isim") or "Ana Karakter", "voice_role": "mert",
         "elevenlabs_voice_id": None, "rig_profile": pal.get("rig_profil_anahtari")},
        {"id": "bilinmeyen", "name": iki.get("isim") or "Bilinmeyen", "voice_role": "bilinmeyen",
         "elevenlabs_voice_id": None, "rig_profile": None},
        {"id": "dis_ses", "name": "Dış Ses", "voice_role": "dis_ses",
         "elevenlabs_voice_id": None, "rig_profile": None},
    ]
    st["cast"] = cast
    try:
        ig.save_state(st, "cast_uretildi")
    except Exception:
        pass
    print(f"Cast uretildi: {[c['name'] for c in cast]}")
    return cast


SAHNE_STIL = ("masterpiece 2D graphic novel thriller illustration, cinematic lighting, rich shadows, "
              "expressive character art, cohesive scene composition, no split screen, no floating head, 2D graphic novel neo-noir thriller illustration, moody rain, warm amber radio tubes vs cold cyan shadows")

_SAHNE_EYLEM = {
    0: "wide establishing shot, the character seen from behind entering the space, tense stillness",
    1: "the character discovers an important clue, shocked expression, leaning closer in dramatic light",
    2: "close view of the character frozen while listening to the radio announcement, shocked face lit by radio dial glow",
    3: "the character in a panic reaction, hands raised, wide eyes, dramatic shadows, unseen threat presence",
    4: "the character holding a smartphone, glowing phone screen lighting the face in darkness, anxious expression",
    5: "the character frozen in a decisive moment facing a dark doorway, dramatic rim light, choice instant",
}


def _cast_tarifi(ch_id, prof):
    if ch_id == "bilinmeyen":
        # Bilinmeyen konusurken kadin yuzu yerine telsiz/karartili siluet (profilin ikinci karakteri Zeynep ile karistirma)
        return ("unseen mysterious male voice, only a dark silhouetted figure in deep shadow beside "
                "vintage radio equipment, face obscured, never a visible woman's face")
    if ch_id == "zeynep":
        iki = prof.get("ikinci_karakter") or {}
        return f"{iki.get('isim') or 'Komiser Zeynep'}, {iki.get('gorunum_ozeti', '')}, {iki.get('rol', '')}"
    if ch_id in ("mert", "dis_ses"):
        a = prof.get("ana_karakter") or {}
        return (f"{a.get('isim') or 'main character'}, {a.get('cinsiyet', '')} {a.get('yas_grubu', '')} character, "
                f"{a.get('sac_stili', '')} {a.get('sac_rengi', '')} hair, {a.get('sakal_biyik', '')} beard, "
                f"wearing {a.get('kiyafet_tipi', '')} {a.get('kiyafet_rengi', '')}, {a.get('aksesuar', '')}")
    iki = prof.get("ikinci_karakter") or {}
    return f"{iki.get('isim') or 'mysterious figure'}, {iki.get('gorunum_ozeti', '')}, {iki.get('rol', '')}"


def _sahne_promptu(lin, prof, pal):
    """Tam sahne promptu: karakter mekanin icinde dogal oturur; konusan sahnede yuze donuk yakin plan."""
    shot = lin.get("shot", 0)
    eylem = _SAHNE_EYLEM.get(shot, "cinematic scene moment")
    tarif = _cast_tarifi(lin.get("speaker") or "mert", prof)
    mekan = pal.get("mekan_adi") or "dark cinematic interior"
    atm = pal.get("atmosfer_efekti") or "yagmur"
    _konusma = ""
    if lin.get("speaker") not in ("dis_ses", "narrator", None):
        _mekan_l = mekan.lower()
        _ic = "dry indoor workshop interior" if ("atölye" in _mekan_l or "workshop" in _mekan_l) else "dry indoor interior"
        _konusma = (", character facing towards camera, front-facing close-up portrait, clear visible mouth and eyes, "
                    + _ic + ", no rain inside")
    _a = prof.get("ana_karakter") or {}
    _i = prof.get("ikinci_karakter") or {}
    _kilit = (
        "CONSISTENCY LOCK (identical in EVERY frame): "
        f"main character {_a.get('isim') or 'main character'} — {_a.get('yas_grubu', '')} {_a.get('cinsiyet', '')}, "
        f"{_a.get('sac_stili', '')} {_a.get('sac_rengi', '')} hair, {_a.get('sakal_biyik', '')}, "
        f"wearing {_a.get('kiyafet_tipi', '')} {_a.get('kiyafet_rengi', '')}, {_a.get('aksesuar', '')}; "
        f"second character {_i.get('isim') or ''} — {_i.get('gorunum_ozeti', '')} ({_i.get('rol', '')}) if visible, same design; "
        f"location is always {mekan} with the same layout, palette {pal.get('ana_arka_plan_rengi', '')}, "
        f"single light source in {pal.get('tek_isik_kaynagi_rengi', '')}; "
        "same face, same proportions, same outfit and colors, graphic-novel ink outlines with cel shading, "
        "no redesign, no new characters, no costume or hairstyle changes between frames")
    return (f"{SAHNE_STIL}, {eylem}. Character in scene: {tarif}. "
            f"{_kilit}. "
            f"Story beat: {str(lin.get('text', ''))[:110]}. Setting: {mekan}. Atmosphere: {atm}, single light source{'' if _konusma else ''}. "
            "character fully integrated into the scene with natural shadows and lighting"
            f"{_konusma}, "
            "vertical full scene, no text, no letters, no words, no gibberish signs, blank signs, no watermark, no captions")


def sahne_kareleri_sagla(lines, cast=None, atla=False):
    """Her benzersiz shot icin tam sahne 2D grafik roman karesi uretir (assets/sahne/shot{n}.png).

    Pollinations anahtar havuzu (gemini_bg) + sahneler arasi 2,5 sn koruma kullanilir.
    Uretilemezse loglanir; render painterly arka plana duser.
    """
    import time as _time
    if atla:
        print("Sahne kare adimi atlandi (--sahne-atla).")
        return []
    sys.path.insert(0, SRC)
    try:
        import bg_painterly as _bgp
        import gemini_bg as _gb
    except Exception as e:
        print(f"UYARI: sahne motoru yuklenemedi ({e}); painterly arka planlarla devam ediliyor.")
        return []
    if not _gb.pollinations_keys():
        print("UYARI: POLLINATIONS_API_KEY yok; tam sahne kareleri atlaniyor.")
        return []
    try:
        _st = ig.load_state()
    except Exception:
        _st = {}
    prof = _st.get("karakter_profili") or {}
    pal = _st.get("sahne_paleti") or {}
    by_shot = {}
    for ln in lines or []:
        by_shot.setdefault(ln.get("shot", 0), ln)
    out_dir = os.path.join(BASE, "assets", "sahne")
    os.makedirs(out_dir, exist_ok=True)
    uretilen = []
    _son_ts = None
    for shot in sorted(by_shot):
        out_path = os.path.join(out_dir, f"shot{shot}.png")
        if os.path.exists(out_path):
            continue
        prompt = _sahne_promptu(by_shot[shot], prof, pal)
        if _son_ts is not None and _time.time() - _son_ts < 2.5:
            _time.sleep(2.5 - (_time.time() - _son_ts))
        try:
            data, src = _gb.gen_pollinations(prompt)
        except Exception as e:
            print(f"Sahne {shot} karesi uretilemedi ({e}); render painterly arka plana dusecek.")
            continue
        _son_ts = _time.time()
        try:
            import io as _io
            from PIL import Image as _PILImage
            im = _bgp.cover(_PILImage.open(_io.BytesIO(data)).convert("RGB"), 1080, 1920)
            try:
                im = _bgp.finish(im, seed=int(shot) * 13 + 3).convert("RGB")
            except Exception:
                pass
            im.save(out_path)
            uretilen.append(out_path)
            print(f"Sahne karesi hazir: shot{shot} -> {out_path} ({src})")
        except Exception as e:
            print(f"UYARI: sahne {shot} karesi kaydedilemedi ({e})")
    return uretilen


def talking_head_kareleri_sagla(lines, atla=False):
    """Konusan karakter sahneleri icin HF Talking-Head klipleri uretir (assets/talkhead/shot{n}.mp4).

    Yuz yoksa / Space kuyrugu takilirsa loglanir ve atlanir; render OpenCV fallback ile devam eder.
    """
    if atla:
        print("Talking-head adimi atlandi (--talkhead-atla).")
        return []
    sys.path.insert(0, SRC)
    try:
        import talking_head as _th
    except Exception as e:
        print(f"UYARI: talking_head modulu yuklenemedi ({e}); OpenCV fallback kullanilacak.")
        return []
    tl = _timeline_oku()
    items = tl.get("items") or []
    uretilen = []
    for shot in sorted({l.get("shot", 0) for l in (lines or [])}):
        _line = next((l for l in lines if l.get("shot") == shot), None)
        _sp = (_line or {}).get("speaker")
        if _sp in (None, "dis_ses", "narrator"):
            continue
        _img = os.path.join(BASE, "assets", "sahne", f"shot{shot}.png")
        _it = next((i for i in items if i.get("shot") == shot), None)
        _wav = os.path.join(BASE, "assets", "voice", _it["wav"]) if _it and _it.get("wav") else None
        _out = os.path.join(BASE, "assets", "talkhead", f"shot{shot}.mp4")
        if os.path.exists(_out):
            continue
        if not (_wav and os.path.exists(_img) and os.path.exists(_wav)):
            print(f"Talking-head shot{shot}: girdi eksik (img/wav/timeline), atlandi.")
            continue
        print(f"Talking-head uretiliyor: shot{shot} ({_sp}) ...")
        try:
            p = _th.talking_head_uret(_img, _wav, _out, timeout=90)
        except Exception as e:
            print(f"Talking-head shot{shot} basarisiz ({e}); OpenCV fallback kullanilacak.")
            p = None
        if p:
            uretilen.append(p)
    return uretilen


def _senaryo_satirlari():
    """Su anki senaryo satirlari: senaryo.json varsa o, yoksa builtin LINES."""
    p = os.path.join(BASE, "senaryo.json")
    if os.path.exists(p):
        try:
            return json.load(open(p, encoding="utf-8"))
        except Exception:
            pass
    return _builtin_lines()


def seri_profilini_sagla(seri_adi=None, groq=True):
    """hikaye_durumu.json'da karakter_profili + sahne_paleti yoksa uretir (LLM -> yedek).

    Profil senaryo promptuna ve render motoruna (rig paleti + sahne renk derecesi)
    dogrudan gider; render state dosyasini okur.
    """
    try:
        state = ig.load_state()
    except Exception:
        return {}
    mevcut = state.get("karakter_profili") or {}
    if (mevcut.get("ana_karakter") or {}).get("isim") and state.get("sahne_paleti"):
        cast_sagla(state)
        return mevcut
    available = _rig_profiller()
    prof = None
    if groq:
        try:
            import urllib.request as _ur
            env = ig.load_env()
            # Saglayici zinciri: Cerebras (1. sira) -> Groq -> deterministik yedek
            _saglayicilar = []
            _ckey = env.get("CEREBRAS_API_KEY")
            if _ckey:
                _saglayicilar += [("https://api.cerebras.ai/v1/chat/completions", _ckey, _m)
                                  for _m in list(dict.fromkeys([(env.get("CEREBRAS_MODEL") or "llama-3.3-70b")]
                                                               + _cerebras_modelleri(_ckey)))[:3]]
            key = env.get("GROQ_API_KEY")
            if key:
                _saglayicilar += [("https://api.groq.com/openai/v1/chat/completions", key, _m)
                                  for _m in list(dict.fromkeys([(env.get("GROQ_MODEL") or "llama-3.3-70b-versatile")]
                                                               + _groq_modelleri(key)))[:3]]
            _snkey = env.get("SAMBANOVA_API_KEY")
            if _snkey:
                _saglayicilar += [("https://api.sambanova.ai/v1/chat/completions", _snkey, _m)
                                  for _m in list(dict.fromkeys([(env.get("SAMBANOVA_MODEL") or "Meta-Llama-3.3-70B-Instruct")]
                                                               + _sambanova_modelleri(_snkey)))[:3]]
            _mkey = env.get("MISTRAL_API_KEY")
            if _mkey:
                _saglayicilar += [("https://api.mistral.ai/v1/chat/completions", _mkey, _m)
                                  for _m in list(dict.fromkeys([(env.get("MISTRAL_MODEL") or "mistral-large-latest")]
                                                               + _mistral_modelleri(_mkey)))[:3]]
            if _saglayicilar:
                prompt = (
                    "Dikey gerilim Reels dizisi icin yeni dizi karakter/sahne profili uret. Dizi: "
                    f"{seri_adi or state.get('seri')}. Mevcut baglam: {json.dumps({k: state.get(k) for k in ('seri', 'bolum_adi', 'secenekler')}, ensure_ascii=False)}. "
                    "Sadece JSON dondur: {\"ana_karakter\":{\"isim\":\"\",\"yas_grubu\":\"genc|orta|yasli\","
                    "\"cinsiyet\":\"\",\"sac_stili\":\"\",\"sac_rengi\":\"#RRGGBB\",\"sakal_biyik\":\"\","
                    "\"kiyafet_tipi\":\"\",\"kiyafet_rengi\":\"#RRGGBB\",\"aksesuar\":\"\"},"
                    "\"ikinci_karakter\":{\"isim\":\"\",\"rol\":\"\",\"gorunum_ozeti\":\"\"},"
                    "\"mekan_paleti\":{\"mekan_adi\":\"\",\"ana_arka_plan_rengi\":\"#RRGGBB\","
                    "\"tek_isik_kaynagi_rengi\":\"#RRGGBB\",\"atmosfer_efekti\":\"yagmur|sis|ekran_pariltisi|fener\"},"
                    f"\"rig_profil_anahtari\":\"{available} listesinden biri\"}} "
                    "Ana karakter adi 'Mert' OLMASIN; yasli ise sac/sakal tutarli olsun; renkler #RRGGBB hex olsun.")
                for _purl, _pkey, _pmodel in _saglayicilar:
                    try:
                        body = {"model": _pmodel,
                                "messages": [{"role": "system", "content": "Sadece gecerli JSON dondur."},
                                             {"role": "user", "content": prompt}],
                                "temperature": 0.7, "max_tokens": 1200,
                                "response_format": {"type": "json_object"}}
                        req = _ur.Request(_purl,
                                          data=json.dumps(body).encode("utf-8"),
                                          headers={"Authorization": f"Bearer {_pkey}", "Content-Type": "application/json",
                                                   "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0 Safari/537.36"},
                                          method="POST")
                        with _ur.urlopen(req, timeout=120) as r:
                            data = json.loads(r.read())
                        content = data["choices"][0]["message"]["content"]
                        s, e = content.find("{"), content.rfind("}")
                        aday = json.loads(content[s:e + 1]) if s >= 0 else {}
                        if _profil_gecerli(aday, available):
                            aday["uretim"] = f"llm:{_purl.split('/')[2]}:{_pmodel}"
                            prof = aday
                            break
                        print(f"Profil: {_pmodel} ciktisi dogrulanamadi, sonraki model deneniyor...")
                    except Exception as e:
                        print(f"Profil: LLM {_pmodel} basarisiz ({e}); sonraki model deneniyor...")
                        continue
        except Exception as e:
            print(f"Profil: LLM basarisiz ({e}); deterministik yedek kullaniliyor.")
    if not prof:
        prof = _profil_yedek(state, seri_adi, available)
    if not prof:
        print("UYARI: karakter profili uretilemedi; mevcut cizim varsayilanlari kullanilacak.")
        return mevcut or {}
    state["karakter_profili"] = {"ana_karakter": prof["ana_karakter"], "ikinci_karakter": prof["ikinci_karakter"],
                                 "mekan_paleti": prof["mekan_paleti"]}
    state["sahne_paleti"] = {**prof["mekan_paleti"], "rig_profil_anahtari": prof["rig_profil_anahtari"],
                             "uretim": prof.get("uretim", "yedek-deterministik")}
    ig.save_state(state, "karakter_profili_uretildi")
    cast_sagla(state)
    print(f"Profil uretildi ({prof.get('uretim')}): ana={prof['ana_karakter']['isim']} "
          f"rig={prof['rig_profil_anahtari']} mekan={prof['mekan_paleti']['mekan_adi']!r} "
          f"atmosfer={prof['mekan_paleti']['atmosfer_efekti']}")
    return state["karakter_profili"]


def _timeline_oku():
    try:
        return json.load(open(os.path.join(BASE, "timeline.json"), encoding="utf-8"))
    except Exception:
        return {}


def _hatali_ses_onbellegini_temizle(hatali, deneme):
    """Hatali repliklerin mp3/wav onbellegini siler; senaryo.json varsa hizini farkli cekime cevirir."""
    shots = {h.get("shot") for h in (hatali or [])}
    tl = _timeline_oku()
    for it in tl.get("items", []):
        if it.get("shot") in shots and it.get("wav"):
            kok = it["wav"][:-4] if it["wav"].endswith(".wav") else it["wav"]
            for fn in (it["wav"], kok + ".mp3"):
                p = os.path.join(BASE, "assets", "voice", fn)
                if os.path.exists(p):
                    os.remove(p)
                    print(f"  STT tekrar: onbellek silindi {os.path.basename(p)}")
    senaryo_path = os.path.join(BASE, "senaryo.json")
    if os.path.exists(senaryo_path):
        try:
            lines = json.load(open(senaryo_path, encoding="utf-8"))
            cands = [1.08, 1.00, 1.15]
            for d in lines:
                if d.get("shot") in shots:
                    yeni = cands[min(deneme - 1, len(cands) - 1)]
                    if abs(float(d.get("speed") or 0) - yeni) < 0.01:
                        yeni = round(min(1.20, yeni + 0.04), 2)
                    d["speed"] = yeni
                    d["stab"] = 0.30
            json.dump(lines, open(senaryo_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            print(f"  STT tekrar: senaryo.json hizlari guncellendi (shotlar: {sorted(str(s) for s in shots)})")
        except Exception as e:
            print(f"  STT tekrar: senaryo.json guncellenemedi ({e})")


def stt_ve_sure_kapisi(yeni_bolum, stt_atla=False, max_deneme=3):
    """Render oncesi kapi: STT %100 + (yeni bolumde) 45-55 sn. Donus: toplam sure.

    Kota/ag hatasi (returncode 2: Groq/ElevenLabs saglayici sorunu) uretimi
    tamamen durdurmaz; uyari loglanip mevcut timeline ile devam edilir.
    Telaffuz hatasi (returncode 1) varsa en fazla 2 kez yeniden seslendirilir
    (toplam 3 deneme); sure kapisi asimi fail-closed kalir.
    """
    rapor_path = os.path.join(BASE, "stt_raporu.json")
    for deneme in range(1, max_deneme + 1):
        if stt_atla:
            print("UYARI: STT kapisi --stt-atla ile geciliyor (sure kapisi uygulanacak).")
            rapor = {"ok": True, "hatali": []}
        else:
            r = subprocess.run([sys.executable, os.path.join(SRC, "transcribe_check.py"),
                                "--rapor", rapor_path])
            if r.returncode == 2:
                print("UYARI: STT saglayici/kota/ag hatasi (rc=2: Groq/ElevenLabs); uretim durdurulmuyor, "
                      "uyariyla devam ediliyor. STT raporu: stt_raporu.json", flush=True)
                return float(_timeline_oku().get("total") or 0)
            try:
                rapor = json.load(open(rapor_path, encoding="utf-8"))
            except Exception as e:
                print(f"UYARI: STT raporu okunamadi ({e}); uretim durdurulmuyor, uyariyla devam ediliyor.", flush=True)
                return float(_timeline_oku().get("total") or 0)
        total = float(_timeline_oku().get("total") or 0)
        if yeni_bolum and not (SURE_MIN <= total <= SURE_MAX):
            raise SystemExit(f"Sure kapisi: toplam sure {total:.1f} sn, hedef {SURE_MIN:.0f}-{SURE_MAX:.0f} sn "
                             "(yeni bolum). Senaryoyu duzeltmeden render alinmiyor.")
        if rapor.get("ok", True):
            print(f"STT kapisi GECTI (deneme {deneme}): tum replikler dogru, sure {total:.1f} sn.")
            return total
        hatali = rapor.get("hatali") or []
        shots = [h.get("shot") for h in hatali]
        if deneme >= max_deneme:
            raise SystemExit(f"STT kapisi: {len(hatali)} hatali replik (shotlar: {shots}) "
                             f"{max_deneme} denemede duzelemedi; render engellendi. Rapor: stt_raporu.json")
        print(f"STT kapisi: {len(hatali)} hatali replik (shotlar: {shots}); yeniden seslendiriliyor "
              f"(deneme {deneme + 1}/{max_deneme})...")
        _hatali_ses_onbellegini_temizle(hatali, deneme)
        step([sys.executable, os.path.join(SRC, "make_audio.py")], f"STT tekrar seslendir {deneme}")
    return float(_timeline_oku().get("total") or 0)


def yayin_sonrasi_guncelle(r, bolum_no, seri_adi, dosya_adi, meta):
    """Basarili canli yayin sonrasi hikaye_durumu.json ilerlet: siradaki bolum bunun uzerinden bulunur."""
    try:
        state = ig.load_state()
    except Exception as e:
        print(f"UYARI: yayin sonrasi durum guncellenemedi ({e}).")
        return
    mid = str(((r or {}).get("yayin") or {}).get("id") or "")
    kart = meta or {}
    if not kart.get("secenekler"):
        kfile = _kartlar_oku()
        if kfile.get("A"):
            kart = {"bolum_adi": kfile.get("bolum_adi", ""), "secenekler": {"A": kfile.get("A"), "B": kfile.get("B")},
                    "secenekler_aciklama": {"A": kfile.get("A_aciklama", ""), "B": kfile.get("B_aciklama", "")}}
    ss = state.get("series_status") or {}
    seri_key = seri_adi or state.get("seri") or "Dizi"
    for k in ss:
        if _norm_key(k) == _norm_key(seri_key) or _norm_key(k) in _norm_key(seri_key) or _norm_key(seri_key) in _norm_key(k):
            seri_key = k
            break
    prev = int(state.get("bolum") or 0)
    if prev and prev < int(bolum_no):
        gecmis = state.get("gecmis_bolumler") or []
        if not any(g.get("bolum") == prev for g in gecmis if isinstance(g, dict)):
            snap = {"bolum": prev, "bolum_adi": state.get("bolum_adi"), "kazanan": state.get("kazanan"),
                    "oylar": state.get("oylar"), "secenekler": state.get("secenekler")}
            for k in list(state.keys()):
                if str(k).endswith("_dallari"):
                    # Dallari kopyala ama state'te tut: sonraki bolumun devami buna bagli.
                    snap[k] = state[k]
            gecmis.append(snap)
            state["gecmis_bolumler"] = gecmis
    state["bolum"] = int(bolum_no)
    if kart.get("bolum_adi"):
        state["bolum_adi"] = kart.get("bolum_adi")
    if (kart.get("secenekler") or {}).get("A"):
        state["secenekler"] = kart.get("secenekler")
        if kart.get("secenekler_aciklama"):
            state["secenekler_aciklama"] = kart.get("secenekler_aciklama")
    state["oylar"] = {"A": 0, "B": 0}
    state["kazanan"] = None
    state["kullanici_oylari"] = {}
    state["toplam_yorum"] = 0
    state["gecersiz_sayisi"] = 0
    state["durum"] = "oylama_aktif"
    if mid:
        ids = state.get("published_media_ids") or []
        if mid not in ids:
            ids.append(mid)
        state["published_media_ids"] = ids
        prem = state.get("published_premieres") or []
        if not any(p.get("media_id") == mid for p in prem if isinstance(p, dict)):
            prem.append({"dizi": seri_key, "bolum": int(bolum_no), "media_id": mid, "dosya": dosya_adi})
        state["published_premieres"] = prem
    cur = ss.get(seri_key) or {}
    ss[seri_key] = {"son_yayinlanan_bolum": int(bolum_no),
                    "media_ids": sorted(set((cur.get("media_ids") or []) + ([mid] if mid else [])))}
    state["series_status"] = ss
    ig.save_state(state, f"yayinlandi_bolum_{bolum_no}")
    print(f"Durum guncellendi: {seri_key} bolum {bolum_no} yayinlandi (media_id={mid or '-'}), "
          "oylama yeni bolum icin sifirlandi.")


def _son_medya_kaydet(mp4, kapak, bolum_no, seri_adi, baslik):
    """Final videoyu/kapagi repo data/media_tmp/ altina kopyalar + onay kaydini yerel yazar.

    Boylece Render yeniden baslasa bile telegram_ajan depodaki kayit + medyayla
    onay akisini kurtarabilir (bkz. telegram_ajan._onay_kurtar_ve_indir).
    """
    try:
        import shutil as _sh
        from datetime import datetime as _dt, timedelta as _td
        _ust = os.path.dirname(BASE)
        _kok = os.path.dirname(_ust) if os.path.basename(_ust) == "outputs" else _ust
        _dizin = os.path.join(_kok, "data", "media_tmp")
        os.makedirs(_dizin, exist_ok=True)
        # Eski bolum dosyasini asla isaretleme: kaynak dosya bu bolume ait olmali.
        import re as _re_mp4
        _ad = os.path.basename(str(mp4 or ""))
        _m_ep = _re_mp4.search(r"bolum(\d+)_final", _ad)
        if _m_ep and int(_m_ep.group(1)) != int(bolum_no):
            print(f"UYARI: kaynak MP4 bolum uyumsuzlugu ({_ad} != bolum{bolum_no}); onay kaydi yazilmadi.")
            return None
        _mp4_rel, _kapak_rel = None, None
        if mp4 and os.path.exists(mp4):
            _sh.copyfile(mp4, os.path.join(_dizin, "son_bolum.mp4"))
            _mp4_rel = "data/media_tmp/son_bolum.mp4"
        if kapak and os.path.exists(kapak):
            _sh.copyfile(kapak, os.path.join(_dizin, "son_kapak.jpg"))
            _kapak_rel = "data/media_tmp/son_kapak.jpg"
        _kayit_yolu = os.path.join(_kok, "data", "onay_bekleyen.json")
        _mevcut = {}
        try:
            _mevcut = json.load(open(_kayit_yolu, encoding="utf-8")) or {}
        except Exception:
            pass
        _aciklama = f"{baslik or ''}".strip()
        try:
            _st = ig.load_state()
            _sec = _st.get("secenekler") or {}
            if _sec.get("A") and _sec.get("B"):
                _aciklama = (_aciklama + f"\nA) {_sec['A']}\nB) {_sec['B']}").strip()
        except Exception:
            pass
        _mevcut["durum"] = "bekliyor"
        _mevcut["pending"] = {
            "durum": "bekliyor",
            "folder": os.path.abspath(BASE), "mp4": _mp4_rel, "kapak": _kapak_rel,
            "video_yolu": _mp4_rel, "kapak_yolu": _kapak_rel,
            "seri_adi": seri_adi, "seri_no": 1, "bolum_no": int(bolum_no), "baslik": baslik or "",
            "aciklama": _aciklama,
            "created_at": _dt.now().isoformat(timespec="seconds"),
            "expires_at": (_dt.now() + _td(hours=2)).isoformat(timespec="seconds"),
            "kurtarma": "producer_son_medya"}
        os.makedirs(os.path.dirname(_kayit_yolu), exist_ok=True)
        json.dump(_mevcut, open(_kayit_yolu, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(f"Son medya kaydedildi: {_mp4_rel or '-'} + onay kaydi -> data/onay_bekleyen.json")
        return _mevcut["pending"]
    except Exception as e:
        print(f"UYARI: son medya/onay kaydi yazilamadi ({e})")
        return None


def son_uretim_yaz(bolum_no, seri_adi, baslik, mp4, kapak, mod):
    _kok = os.path.dirname(os.path.dirname(BASE)) if os.path.basename(os.path.dirname(BASE)) == "outputs" else BASE
    data = {"bolum_no": int(bolum_no), "seri_adi": seri_adi, "baslik": baslik,
            "mp4": os.path.basename(mp4) if mp4 else None,
            "kapak": os.path.basename(kapak) if kapak else None, "mod": mod,
            "dizi_klasoru": os.path.relpath(BASE, _kok).replace("\\", "/"),
            "sure": _timeline_oku().get("total")}
    path = os.path.join(BASE, "son_uretim.json")
    try:
        json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    except Exception as e:
        print(f"UYARI: son_uretim.json yazilamadi ({e}).")
    return data


FON_PROMPT_DEFAULT = ("dark cinematic ambient background music, slow minor piano notes, "
                      "subtle tension strings, rain-soaked night atmosphere, lo-fi tape hiss, "
                      "no vocals, loopable, very quiet and melancholic")


def muzik_uret(bolum_no, prompt=None, atla=False):
    """ElevenLabs sound-generation ile 30sn atmosfer muzigi; olmazsa sentetik pad fallback."""
    if atla:
        print("Muzik adimi atlandi (--muzik-atla).")
        return None
    import urllib.error as _ue
    import urllib.request as _ur
    prompt = prompt or FON_PROMPT_DEFAULT
    music_dir = os.path.join(BASE, "assets", "music")
    os.makedirs(music_dir, exist_ok=True)
    env = ig.load_env()
    key = env.get("ELEVENLABS_API_KEY")
    if key:
        try:
            body = json.dumps({"text": prompt, "duration_seconds": 30,
                               "prompt_influence": 0.35}).encode("utf-8")
            req = _ur.Request("https://api.elevenlabs.io/v1/sound-generation", data=body, method="POST",
                              headers={"xi-api-key": key, "Content-Type": "application/json",
                                       "Accept": "audio/mpeg"})
            with _ur.urlopen(req, timeout=300) as r:
                data = r.read()
            if len(data) > 10000:
                for fn in ("fon.mp3", "fon.wav"):
                    p = os.path.join(music_dir, fn)
                    if os.path.exists(p):
                        os.remove(p)
                out = os.path.join(music_dir, "fon.mp3")
                open(out, "wb").write(data)
                arch = os.path.join(music_dir, f"bolum{bolum_no}_fon.mp3")
                open(arch, "wb").write(data)
                print(f"Muzik (ElevenLabs sound-generation): {out} ({len(data)} B)")
                return out
            print("Muzik: kisa bos yanit, fallback senteze geciliyor.")
        except Exception as e:
            print(f"Muzik: ElevenLabs basarisiz ({e}); sentetik pad fallback kullaniliyor.")
    # --- sentetik pad fallback (Am - F - C - G, yumusak kup...) ---
    import wave as _wav
    import numpy as _np
    SR = 44100
    dur = 30
    t = _np.linspace(0, dur, SR * dur, endpoint=False)
    chords = [[110.0, 130.81, 164.81, 246.94], [87.31, 110.0, 130.81, 220.0],
              [130.81, 164.81, 196.0, 293.66], [98.0, 123.47, 146.83, 246.94]]
    sig = _np.zeros_like(t)
    seg = dur / len(chords)
    for ci, freqs in enumerate(chords):
        m = (t >= ci * seg) & (t < (ci + 1) * seg)
        env = _np.sin(_np.pi * (t[m] - ci * seg) / seg) ** 1.5
        for fi, f in enumerate(freqs):
            sig[m] += (0.22 / (fi + 1)) * _np.sin(2 * _np.pi * f * t[m]) * env
            sig[m] += (0.05 / (fi + 1)) * _np.sin(4 * _np.pi * f * t[m]) * env
    rng = _np.random.default_rng(7)
    noise = _np.cumsum(rng.normal(0, 1, len(sig))) * 0.002
    sig = sig + noise * _np.linspace(0, 1, len(sig))
    sig *= 1.0 / max(float(_np.max(_np.abs(sig))), 1e-6) * 0.5
    out = os.path.join(music_dir, "fon.wav")
    with _wav.open(out, "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(SR)
        wf.writeframes((sig * 32767).astype("int16").tobytes())
    arch = os.path.join(music_dir, f"bolum{bolum_no}_fon.wav")
    import shutil as _sh
    _sh.copyfile(out, arch)
    print(f"Muzik (sentetik fallback): {out}")
    return out


def main():
    ap = argparse.ArgumentParser(description="Otomatik Reels uretim hatty (ses+STT kapisi+render+kapak+yayin/onizleme)")
    ap.add_argument("--baslik", default=None, help="Kapak basligi (varsayilan: yeni senaryo basligi / KUTUDAN NE ÇIKTI?)")
    ap.add_argument("--seri-no", type=int, default=1)
    ap.add_argument("--seri-adi", default=None, help="Dizi adi (kapak rozeti dizi adini kullanir)")
    ap.add_argument("--bolum-no", type=int, default=None,
                    help="Bolum numarasi (varsayilan: hikaye_durumu.json'dan siradaki bolum)")
    ap.add_argument("--cikti", default=None, help="Render cikis MP4 adi (varsayilan: bolum{N}_final.mp4)")
    ap.add_argument("--yayinla", action="store_true", help="Kapak+video yukle ve Graph API ile yayinla (cover_url)")
    ap.add_argument("--video-dosyasi", default=None, help="Yayinlanacak yerel MP4 (varsayilan: render ciktisi)")
    ap.add_argument("--video-url", default=None, help="Yayinlanacak videonun herkese acik HTTPS URL'i")
    ap.add_argument("--yeni-senaryo", action="store_true",
                    help="Taze 45-55 sn'lik bolum senaryosu yazdir (Bolum 2+ otomatik yeni sayilir)")
    ap.add_argument("--sadece-profil", action="store_true",
                    help="Yalniz karakter_profili + sahne_paleti uret/guncelle ve cik")
    ap.add_argument("--stt-atla", action="store_true", help="STT/Whisper kapisini atla (sure kapisi yine uygulanir)")
    ap.add_argument("--sahne-atla", "--bg-atla", dest="sahne_atla", action="store_true", help="Tam sahne kare uretimini atla")
    ap.add_argument("--talkhead-atla", action="store_true", help="HF Talking-Head uretimini atla (OpenCV fallback)")
    ap.add_argument("--atla-ses", action="store_true")
    ap.add_argument("--atla-render", action="store_true")
    ap.add_argument("--sadece-kapak", action="store_true", help="Ses/render atla, yalniz kapak uret")
    ap.add_argument("--muzik-atla", action="store_true", help="Fon muzigi uretimini atla")
    ap.add_argument("--muzik-prompt", default=None, help="ElevenLabs fon muzigi promptu (varsayilan karanlik ambient)")
    ap.add_argument("--groq-atla", action="store_true", help="Groq senaryo/profil motorunu atla (builtin/yedek)")
    ap.add_argument("--telegram-onay", action="store_true", help="Videoyu Telegram'a onizleme gonder; onay gelene (veya 2 saate) kadar yayinlama")
    args = ap.parse_args()

    # --- dinamik ilerleyis: siradaki bolum + onceki A/B secimi hikaye_durumu.json'dan ---
    try:
        state0 = ig.load_state()
    except Exception:
        state0 = {}
    args.bolum_no = args.bolum_no or siradaki_bolumu_bul(state0, args.seri_adi)
    yeni = bool(args.yeni_senaryo or args.bolum_no >= 2)
    onceki = onceki_secimi_bul(state0)
    print(f"Hedef bolum: {args.bolum_no} (yeni senaryo: {yeni}); onceki kazanan: "
          f"{onceki.get('kazanan') or 'yok'} (oylar {onceki.get('oylar')}); devam dali harfi: {onceki.get('harf')}")
    args.cikti = args.cikti or f"bolum{args.bolum_no}_final.mp4"

    if args.sadece_profil:
        seri_profilini_sagla(args.seri_adi, groq=not args.groq_atla)
        print("TAMAM: profil adimi bitti.")
        return 0

    profil = {}
    guest, meta = None, {}
    if not args.sadece_kapak:
        profil = seri_profilini_sagla(args.seri_adi, groq=not args.groq_atla)
        _cast = cast_sagla()
        if profil:
            onceki["karakter_profili"] = {"ana_karakter": profil.get("ana_karakter") or {},
                                          "ikinci_karakter": profil.get("ikinci_karakter") or {}}
        guest, meta = senaryo_hazirla(args.bolum_no, groq=not args.groq_atla, yeni=yeni, onceki=onceki)
        muzik_uret(args.bolum_no, prompt=args.muzik_prompt, atla=args.muzik_atla)
    args.baslik = args.baslik or (meta or {}).get("baslik") or "GELECEKTEN ANONS MU?"
    if not args.sadece_kapak and not args.atla_ses:
        step([sys.executable, os.path.join(SRC, "make_audio.py")],
             "1/4 Ses (Groq senaryo + ElevenLabs + SFX + fon/yagmur %12)")
        stt_ve_sure_kapisi(yeni_bolum=yeni, stt_atla=args.stt_atla)
        konuk_isaretle(guest, args.bolum_no)
    elif args.atla_ses:
        print("UYARI: --atla-ses secildi; STT ve sure kapilari atlandi (mevcut timeline render edilecek).")
    mp4_path = os.path.join(BASE, args.cikti)
    if not args.sadece_kapak and not args.atla_render:
        sahne_kareleri_sagla(_senaryo_satirlari(), _cast, atla=args.sahne_atla)
        talking_head_kareleri_sagla(_senaryo_satirlari(), atla=args.talkhead_atla)
        # Reels encode standardini alt surece de isaretle (render_episode varsayilani zaten ayni)
        for _k, _v in REELS_ENCODE.items():
            os.environ.setdefault("REELS_" + _k.upper(), _v)
        step([sys.executable, os.path.join(SRC, "render_episode.py"), "render", args.cikti],
             "2/4 Render (1080x1920, Reels main@4.0 crf23)")

    print("\n=== 3/4 Kapak (thumbnail) ===")
    src_frame = None
    mp4 = find_mp4(mp4_path, args.bolum_no)
    if mp4:
        src_frame = dramatic_frame(mp4, os.path.join(BASE, "qc", "kapak_kaynak.jpg"))
    kapak = ig.kapak_olustur(seri_no=args.seri_no, bolum_no=args.bolum_no,
                             baslik=args.baslik, kaynak=src_frame, seri_adi=args.seri_adi)
    print("Kapak hazir:", kapak, f"({args.seri_adi or ('SERİ ' + str(args.seri_no))} • BÖLÜM {args.bolum_no} / {args.baslik})")

    mod = "telegram_onay" if args.telegram_onay else ("yayinla" if args.yayinla else "yerel")
    son_uretim_yaz(args.bolum_no, args.seri_adi, args.baslik, mp4, kapak, mod)

    if args.telegram_onay:
        print("\n=== 4/4 Telegram Onizleme ===")
        try:
            import telegram_ajan as _tg
            sonuc = _tg.izleme_kaydet_ve_gonder(BASE, mp4, kapak, seri_adi=args.seri_adi,
                                                 seri_no=args.seri_no, bolum_no=args.bolum_no, baslik=args.baslik)
            if not sonuc:
                raise SystemExit("Telegram onizleme gonderilemedi (TELEGRAM_BOT_TOKEN / TELEGRAM_ADMIN_ID yok).")
            _son_medya_kaydet(mp4, kapak, args.bolum_no, args.seri_adi, args.baslik)
            print("Onizleme Telegram'a gonderildi; 'Onayla' yazarsan yayinlanir (2 saatte yanit yoksa otomatik).")
        except SystemExit:
            raise
        except Exception as e:
            raise SystemExit(f"Telegram onizleme adimi basarisiz: {e}")
    elif args.yayinla:
        print("\n=== 4/4 Canli Yayin (cover_url ile) ===")
        video_dosyasi = cozulen_video_dosyasi(args, mp4)
        r = ig.yayinla_akis(video_dosyasi=video_dosyasi, video_url=getattr(args, "video_url", None),
                            baslik=args.baslik, seri_no=args.seri_no, bolum_no=args.bolum_no,
                            kaynak=src_frame, seri_adi=args.seri_adi,
                            caption=ig.dinamik_caption(bolum_no=args.bolum_no, baslik=args.baslik,
                                                       seri_adi=args.seri_adi,
                                                       aciklama=(meta or {}).get("aciklama") or (meta or {}).get("ozet"),
                                                       secenekler=(meta or {}).get("secenekler")))
        if r.get("dry_run"):
            print("Not: Token yok/kuru calisma - payload yukarida basilip birakildi. Yayin icin .env'e IG anahtarlari gerekli.")
        else:
            yayin_sonrasi_guncelle(r, args.bolum_no, args.seri_adi, os.path.basename(args.cikti), meta)
    else:
        print("\nYayin/onizleme adimi atlandi (--yayinla/--telegram-onay vermediniz).")
    print("\nTAMAM: auto_producer bitti.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
