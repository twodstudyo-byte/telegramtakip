# -*- coding: utf-8 -*-
"""
Telifsiz Gercek Muzikli, Karakter Tutarlilikli ve Muzik Yogunluklu
2D Cocuk Cizgi Film Ureticisi (1920x1080, 30 FPS, 5-7 dk).

- Karakter Kimlik Karti (Character Sheet Lock): 2 sevimli ana karakterin degismez
  gorunumu her sahne promptunun basina kilitlenir; yalnizca poz/ifade/mekan degisir.
  Karanlik/kasvetli ton kesinlikle yasak.
- Masal: ~4.500-5.500 karakter, 3 kafiyeli sarkı nakaratı, karaoke soz kartlari.
- Ses: edge-tts tr-TR-EmelNeural (ElevenLabs kotasi korunur); telifsiz cocuk
  muzigi (telifsiz_muzik_secici) yogun seviyede, ducking + nakaratlarda tam enerji.
- Yayin: youtube_yukleyici.yukle_uzun() (madeForKids=False; yorumlar acik kalir)
  + Telegram bildirimi (kapak + canli link).
"""
import argparse
import hashlib
import json
import math
import os
import re
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import belgesel_uretici as bu  # noqa: E402
import instagram_yoneticisi as ig  # noqa: E402
import telifsiz_muzik_secici as muzsec  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
GECMIS_YOL = os.path.join(ROOT, "data", "cizgi_film_gecmisi.json")
FPS = 30

TEMALAR = [
    "Renkli Balonlar ve Gokkuşagı Macerası",
    "Sayilarla Orman Yuruyusu",
    "Hayvan Dostlari ve Yardımlaşma Gunu",
    "Aydede'ye Uzay Yolculugu",
    "Yagmur Sonrasi Gökkuşagi ve Renk Avı",
    "Muzik Kutusu ve Dans Eden Meyveler",
]


def _norm(s):
    return re.sub(r"\s+", " ", str(s or "").strip().lower())


def _slugify(metin):
    return bu.slugify(metin)


# ---------------- karakter kimlik karti ----------------
_CIFT_KARAKTERLER = [
    ({"ad": "Pofuduk", "tur": "turuncu kedi yavrusu", "kurk_sac": "turuncu yumuşacık kürk",
      "goz": "kehribar rengi kocaman gözler", "kiyafet": "turkuaz tulum", "aksesuar": "yeşil fular"},
     {"ad": "Minnoş", "tur": "beyaz tavşan yavrusu", "kurk_sac": "bembeyaz yumuşacık tüyler",
      "goz": "masmavi kocaman gözler", "kiyafet": "sarı çiçekli elbise", "aksesuar": "kırmızı kurdele"}),
    ({"ad": "Balım", "tur": "kahverengi ayı yavrusu", "kurk_sac": "bal kahvesi yumuşacık kürk",
      "goz": "sıcak kahve rengi gözler", "kiyafet": "yeşil bahçıvan önlüğü", "aksesuar": "bal kavanozu şapkası"},
     {"ad": "Cıvırcık", "tur": "minik sarı kuş", "kurk_sac": "limon sarısı tüyler",
      "goz": "parlak siyah gözler", "kiyafet": "pembe küçük yelek", "aksesuar": "mavi bere"}),
    ({"ad": "Fındık", "tur": "kahverengi köpek yavrusu", "kurk_sac": "fındık kahvesi tüyler",
      "goz": "bal rengi gözler", "kiyafet": "kırmızı spor sweatshirt", "aksesuar": "mavi bandana"},
     {"ad": "Pembiş", "tur": "pembe fil yavrusu", "kurk_sac": "şeker pembesi yumuşacık deri",
      "goz": "pırıl pırıl koyu gözler", "kiyafet": "mor çiçekli tulum", "aksesuar": "yıldızlı toka"}),
]


def karakter_karti(konu, env=None, llm_fn=None):
    """2 ana karakter icin degismez fiziksel tanim (LLM -> deterministik ciftlerden biri)."""
    if llm_fn is not None:
        try:
            k = llm_fn()
            if k and len(k.get("karakterler") or []) == 2:
                return k
        except Exception:
            pass
    idx = int(hashlib.md5(str(konu).encode("utf-8")).hexdigest()[:4], 16) % len(_CIFT_KARAKTERLER)
    a, b = _CIFT_KARAKTERLER[idx]
    return {"karakterler": [dict(a), dict(b)],
            "stil": "Pixar ve 2D masal kitabı çizim stili, yuvarlak hatlar, parlak pastel renkler"}


def karakter_kilidi(kart):
    """Her promptun basina konan sabit karakter tanimi metni."""
    ks = (kart or {}).get("karakterler") or []
    parcalar = []
    for k in ks:
        parcalar.append(
            f"{k.get('ad')} the {k.get('tur')}, {k.get('kurk_sac')}, {k.get('goz')}, "
            f"wearing {k.get('kiyafet')}, {k.get('aksesuar')}")
    return (
        "CHARACTER SHEET LOCK (identical in EVERY frame, never redesign): "
        + "; ".join(parcalar)
        + ". Style: Pixar and 2D storybook illustration, soft rounded shapes, "
          "bright pastel colors, cheerful warm sunlight, cute smiling faces, "
          "only pose, expression and bright fairytale place may change. "
          "STRICTLY NO dark, gloomy, scary, horror or nightmarish elements. ")


# ---------------- masal ----------------
def _sarki_yedekleri(konu, karakterler):
    a = (karakterler[0].get("ad") if karakterler else "Pofuduk")
    b = (karakterler[1].get("ad") if len(karakterler) > 1 else "Minnoş")
    return [
        {"baslik": "Renklerle Dans", "sozler": [
            "Kırmızı balon uçuyor gökte,", "Turuncu güneş gülümsüyor bize.",
            "Sarı yıldızlar parlıyor gece,", "Yeşil yapraklar dans ediyor rüzgarla.",
            f"{a} ile {b} el ele,", "Renkler şarkısı hep dilimizde.",
            "Birlikte söyleyelim neşeyle,", "Gökkuşağı açıyor üstümüzde."]},
        {"baslik": "Sayılar Şarkısı", "sozler": [
            "Bir, iki, üç adım attık,", "Dört ve beşle yola çıktık.",
            "Altı, yedi, sekiz, dokuz,", "On sayalım hepimiz.",
            f"{a} sayıyor parmağıyla,", f"{b} eşlik ediyor şarkıyla.",
            "Sayılar dans eder meydanda,", "Neşemiz taşar her anda."]},
        {"baslik": "Dostluk Marşı", "sozler": [
            "Bir dost yeter bazen gülümsemeye,", "İki dost koşar yardıma hemen.",
            f"{a} uzatır patisini,", f"{b} sarılır kalpten sevgiyi.",
            "Birlikte güçlüyüz, hep güleriz,", "Zorlukları sevgiyle yeneriz.",
            "Dostluk şarkımız hiç bitmesin,", "Neşemiz dünyayı aydınlatsın."]},
    ]


def masal_yedek(konu, karakterler):
    a = (karakterler[0].get("ad") if karakterler else "Pofuduk")
    b = (karakterler[1].get("ad") if len(karakterler) > 1 else "Minnoş")
    baslik = konu
    bolum_basliklari = bu._dinamik_bolum_basliklari(konu)
    govde = [
        f"Bir varmış bir yokmuş; {a} ve {b} adında iki sevimli dost, rengarenk çiçeklerin arasında yaşarmış. O sabah {konu} günüymüş ve kalbeleri merakla çarpıyormuş. Önce gökyüzüne bakmışlar, sonra birbirlerine gülümsemişler.",
        f"Yola koyulmuşlar el ele. {a} meraklı gözlerle etrafı izliyor, {b} şarkı mırıldanıyormuş. Yol boyunca renkler, sayılar ve yeni arkadaşlarla karşılaşmışlar. Her adımda gülümsemeleri biraz daha büyümüş.",
        "Yolda küçük bir sorun çıkmış ama dostlar hemen yardımlaşmış. Biri düşünmüş, öbürü cesaret vermiş. Birlikte çalışınca her şey kolaylaşmış. O an anlamışlar ki en güzel macera, paylaşılan maceraymış.",
        f"Sonra gökyüzünde parlak bir iz belirlemiş. {a} ve {b} şaşkınlıkla birbirine bakmış. Heyecanla o izin peşine düşmüşler. Kalpleri sevinçle çarparken adımları dans eder gibi hafiflemiş.",
        f"Ve masal mutlu sonla bitmiş. {a} ve {b}, yaşadıkları güzellikleri evlerine taşımış. O günden sonra her sabah birbirlerine gülümseyerek 'bugün ne keşfedeceğiz?' diye sormuşlar. Sen de yarın yeni bir macerada bize katıl!",
    ]
    ekler = [
        "Çiçekler kokusunu salmış, kuşlar cıvıldamış, güneş içlerini ısıtmış.",
        "Adım adım ilerlerken sayılar bir, iki, üç diye şarkı söylemiş adeta.",
        "Renkler birbirine karışmış; kırmızı, mavi ve sarı gökkuşağında buluşmuş.",
        "Dostlar birbirine sarılmış, kahkahaları çayırlara yayılmış.",
    ]
    bolumler = []
    for idx, (bt, gv) in enumerate(zip(bolum_basliklari, govde)):
        metin = gv
        j = 0
        while len(metin) < 780:
            metin += " " + ekler[(idx + j) % len(ekler)]
            j += 1
        bolumler.append({"baslik": bt, "metin": metin})
    senaryo = {"baslik": baslik, "bolumler": bolumler, "sarkilar": _sarki_yedekleri(konu, karakterler)}
    return _masal_uzunluk_duzelt(senaryo)


def _masal_uzunluk_duzelt(senaryo):
    """Anlatim+soz toplamini ~4.500-5.500 karakter araligina ceker (sarkilar sabit)."""
    def toplam(s):
        n = sum(len(b.get("metin") or "") for b in (s.get("bolumler") or []))
        n += sum(len(" ".join(sg.get("sozler") or [])) for sg in (s.get("sarkilar") or []))
        return n
    ekler = [
        "Çiçekler kokusunu salmış, kuşlar neşeyle cıvıldamış.",
        "Her adımda yeni bir renk, yeni bir sayı onları beklemiş.",
        "Dostlar kahkahalarla etrafa neşe saçmış.",
    ]
    i = 0
    while toplam(senaryo) < 4600 and senaryo.get("bolumler"):
        b = senaryo["bolumler"][i % len(senaryo["bolumler"])]
        ek = ekler[i % len(ekler)]
        b["metin"] = (b.get("metin") or "").rstrip() + " " + ek
        i += 1
    while toplam(senaryo) > 5450 and senaryo.get("bolumler"):
        en = max(senaryo["bolumler"], key=lambda x: len(x.get("metin") or ""))
        cs = bu._cumleler(en.get("metin"))
        if len(cs) <= 5:
            break
        en["metin"] = " ".join(cs[:-1])
    return senaryo


def llm_masal(konu, karakterler, env):
    """LLM zinciriyle 5 bolumlu masal + 3 kafiyeli sarki uretir (gemini->groq->cerebras)."""
    import requests as _rq
    kilit = karakter_kilidi({"karakterler": karakterler})
    prompt = (
        f"'{konu}' konulu, 5-7 dakikalık yatay çocuk masalı yaz. Karakterler: {kilit} "
        "Sadece JSON döndür: {\"baslik\":\"...\",\"bolumler\":[{\"baslik\":\"...\",\"metin\":\"...\"}],"
        "\"sarkilar\":[{\"baslik\":\"...\",\"sozler\":[\"8 satir\"]}]}. "
        "5 bölüm, toplam anlatım 4500-5500 karakter; 3 kafiyeli akılda kalıcı şarkı "
        "(her biri 8 satır, nakarat tekrarlı). Eğitici (renkler/sayılar/dostluk), neşeli, "
        "karanlık/korkutucu hiçbir öge yok. Bölüm başlıkları konuya özel ve farklı.")
    def _parse(t):
        s, e = str(t).find("{"), str(t).rfind("}")
        d = json.loads(str(t)[s:e + 1])
        if len(d.get("bolumler") or []) != 5 or len(d.get("sarkilar") or []) != 3:
            raise ValueError("5 bolum + 3 sarki gerekli")
        return d

    key = (env.get("GEMINI_API_KEY") or "").strip()
    if key:
        try:
            rr = _rq.post("https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent",
                          headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                          json={"contents": [{"parts": [{"text": prompt}]}],
                                "generationConfig": {"maxOutputTokens": 6000, "temperature": 0.85}}, timeout=300)
            rr.raise_for_status()
            return _masal_uzunluk_duzelt(_parse(rr.json()["candidates"][0]["content"]["parts"][0]["text"]))
        except Exception as e:
            print(f"  [masal-llm] Gemini atlandi: {e}", flush=True)
    key = (env.get("GROQ_API_KEY") or "").strip()
    if key:
        for model in (env.get("GROQ_MODEL") or "llama-3.3-70b-versatile", "llama-3.1-8b-instant"):
            try:
                rr = _rq.post("https://api.groq.com/openai/v1/chat/completions",
                              headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                              json={"model": model, "messages": [{"role": "user", "content": prompt}],
                                    "temperature": 0.85, "max_tokens": 6000}, timeout=300)
                rr.raise_for_status()
                return _masal_uzunluk_duzelt(_parse(rr.json()["choices"][0]["message"]["content"]))
            except Exception as e:
                print(f"  [masal-llm] Groq/{model} atlandi: {e}", flush=True)
    key = (env.get("CEREBRAS_API_KEY") or "").strip()
    if key:
        try:
            rr = _rq.post("https://api.cerebras.ai/v1/chat/completions",
                          headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                          json={"model": "llama-3.3-70b",
                                "messages": [{"role": "user", "content": prompt}],
                                "temperature": 0.85, "max_tokens": 6000}, timeout=300)
            rr.raise_for_status()
            return _masal_uzunluk_duzelt(_parse(rr.json()["choices"][0]["message"]["content"]))
        except Exception as e:
            print(f"  [masal-llm] Cerebras atlandi: {e}", flush=True)
    return None


def masal_uret(konu, karakterler, env=None, llm_fn=None):
    env = env if isinstance(env, dict) else ig.load_env()
    fn = llm_fn or (lambda: llm_masal(konu, karakterler, env))
    try:
        s = fn()
    except Exception:
        s = None
    if not s or len(s.get("bolumler") or []) != 5 or len(s.get("sarkilar") or []) != 3:
        print("Masal: LLM yetersiz, deterministik yedekteyiz.", flush=True)
        s = masal_yedek(konu, karakterler)
    return s


def tema_sec(env=None):
    """Gecmiste kullanilmamis temayi secer."""
    try:
        v = json.load(open(GECMIS_YOL, encoding="utf-8")) or {}
    except Exception:
        v = {}
    gecmis = {_norm(x) for x in (v.get("konular") or [])}
    for t in TEMALAR:
        if _norm(t) not in gecmis:
            return t
    return TEMALAR[0]


def gecmise_kaydet(konu, baslik):
    os.makedirs(os.path.dirname(GECMIS_YOL), exist_ok=True)
    try:
        v = json.load(open(GECMIS_YOL, encoding="utf-8")) or {}
    except Exception:
        v = {}
    konular = list(v.get("konular") or [])
    if _norm(konu) not in {_norm(x) for x in konular}:
        konular.append(konu)
    v["konular"] = konular
    v.setdefault("kayitlar", []).append(
        {"konu": konu, "baslik": baslik, "tarih": datetime.now().isoformat(timespec="seconds")})
    json.dump(v, open(GECMIS_YOL, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


# ---------------- ses ----------------
def _edge_seslendir(metin, cikti_wav, sarki=False):
    """edge-tts tr-TR-EmelNeural ile parcayi wav'a cevirir (sarkida yavas tempo)."""
    import asyncio
    import subprocess
    tmpdir = cikti_wav + ".parcalar"
    os.makedirs(tmpdir, exist_ok=True)
    mp3 = os.path.join(tmpdir, "edge.mp3")

    async def _uret():
        import edge_tts
        await edge_tts.Communicate(metin, "tr-TR-EmelNeural",
                                   rate="-12%" if sarki else "-2%").save(mp3)
    asyncio.run(_uret())
    subprocess.run([bu._ffmpeg(), "-y", "-v", "error", "-i", mp3, "-ar", str(bu.SR), "-ac", "1", cikti_wav], check=True)
    return cikti_wav


def _parilti():
    """Neseli parilti/zil efekti (sahne/nakarat gecisleri icin kisa sentez)."""
    import numpy as np
    sr = bu.SR
    n = int(0.5 * sr)
    t = np.arange(n) / sr
    gliss = np.sin(2 * np.pi * (900 + 1400 * t) * t) * np.exp(-t * 7) * 0.35
    zil = (np.sin(2 * np.pi * 1568 * t) * 0.25 + np.sin(2 * np.pi * 2093 * t) * 0.18) * np.exp(-t * 9)
    return (gliss + zil).astype(np.float32)


# ---------------- sahne promptlari ----------------
def sahne_promptlari(senaryo, konu, kart):
    """40 sahne: promptun en basi KARAKTER KILIDI, gerisi sahneye ozel cumle/kavram."""
    kilit = karakter_kilidi(kart)
    segmentler = []
    sarki_idx = 0
    for bi, b in enumerate(senaryo.get("bolumler") or []):
        segmentler.append({"tip": "anlatim", "baslik": b.get("baslik"), "metin": b.get("metin") or ""})
        if bi in (0, 2, 4) and sarki_idx < len(senaryo.get("sarkilar") or []):
            sg = senaryo["sarkilar"][sarki_idx]
            segmentler.append({"tip": "sarki", "baslik": sg.get("baslik"),
                               "metin": "\n".join(sg.get("sozler") or []),
                               "sozler": sg.get("sozler") or []})
            sarki_idx += 1
    prompts = []
    toplam_seg = max(len(segmentler), 1)
    for gi in range(40):
        seg_no = min(toplam_seg - 1, int((gi + 0.5) * toplam_seg / 40))
        seg = segmentler[seg_no] if segmentler else {"tip": "anlatim", "baslik": "", "metin": ""}
        cumleler = bu._cumleler(seg.get("metin")) or [seg.get("metin", "")]
        ci = gi % max(len(cumleler), 1)
        cumle = cumleler[min(ci, len(cumleler) - 1)] if cumleler else ""
        kavramlar = ", ".join(bu._anahtar_kavramlar(cumle, 5)) or konu
        aci = bu._SAHNE_ACILARI[(gi * 5) % len(bu._SAHNE_ACILARI)]
        seed = 3000 + gi * 149
        prompts.append({
            "bolum": seg_no, "sira": gi, "seed": seed, "kavramlar": kavramlar,
            "tip": seg.get("tip"),
            "prompt": (f"{kilit}"
                       f"Scene {gi + 1} of a cheerful kids story about {konu}. "
                       f"Bright fairytale place showing: {kavramlar}. "
                       f"Story moment: {cumle[:170]} Camera: {aci}. "
                       "Sunny, joyful, giggling mood, vivid pastel colors, "
                       "no dark, no gloomy, no scary, no nightmarish, no text, no watermark")})
    return prompts, segmentler


# ---------------- kurgu (karaoke kartlari) ----------------
def _kare_cizgi(buyuk_img, t_rel, dur, hareket="zoom_in", t=0.0, kart=None, altbant=None, sarki_satri=None):
    from PIL import Image, ImageDraw
    kare = bu._kare_temel(buyuk_img, t_rel, dur, hareket)
    _b, _sev = bu._vinyet_nefesi(kare, t)
    kare.alpha_composite(bu._vinyet_katmani(_sev))
    d = ImageDraw.Draw(kare, "RGBA")
    if kart:
        d.rounded_rectangle([90, 110, 1350, 330], radius=28, fill=(255, 250, 225, 200),
                            outline=(255, 159, 67, 255), width=5)
        d.text((140, 155), kart.get("bolum", ""), fill=(232, 93, 4, 255), font=bu._font(36), anchor="la")
        d.text((140, 210), str(kart.get("baslik", ""))[:55], fill=(38, 70, 83, 255), font=bu._font(52), anchor="la")
    if sarki_satri:
        satirlar = sarki_satri if isinstance(sarki_satri, list) else [sarki_satri]
        y0 = 690
        d.rounded_rectangle([160, y0 - 20, 1760, y0 + 60 + 86 * len(satirlar)], radius=28,
                            fill=(38, 70, 83, 185), outline=(255, 213, 79, 255), width=4)
        for j, s in enumerate(satirlar[:2]):
            d.text((960, y0 + 40 + j * 86), str(s)[:60], fill=(255, 235, 150, 255),
                   font=bu._font(58), anchor="mm", stroke_width=5, stroke_fill=(20, 40, 60, 255))
    if altbant:
        y0 = 1080 - 104
        d.rounded_rectangle([0, y0, 1920, 1080], radius=0, fill=(255, 248, 220, 180))
        d.rectangle([0, y0, 14, 1080], fill=(255, 140, 66, 255))
        d.text((42, y0 + 22), altbant.get("baslik", ""), fill=(38, 70, 83, 255), font=bu._font(36), anchor="la")
        d.text((42, y0 + 66), altbant.get("alt", ""), fill=(120, 90, 40, 255), font=bu._font(26, False), anchor="la")
    return kare


def video_renderle_cizgi(sahneeler, segment_baslangiclar, segmentler, mix_wav, cikti_mp4):
    """sahneeler: [(yol, baslangic, bitis, seg_idx)] -> 1920x1080 30fps MP4 (karaoke'li)."""
    import subprocess
    from PIL import Image
    buyukler = [Image.open(yol).convert("RGB").resize((2132, 1200), Image.LANCZOS)
                for yol, _a, _b, _bi in sahneeler]
    toplam = sahneeler[-1][2] if sahneeler else 0
    cmd = [bu._ffmpeg(), "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", "1920x1080", "-r", str(FPS), "-i", "-", "-i", mix_wav,
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", cikti_mp4]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    n = int(toplam * FPS)
    for f in range(n):
        t = f / FPS
        idx = len(sahneeler) - 1
        for i, (_y, a, b, _bi) in enumerate(sahneeler):
            if a <= t < b:
                idx = i
                break
        yol, a, b, bi = sahneeler[idx]
        rel, dur = t - a, max(b - a, 0.01)
        seg = segmentler[bi] if bi < len(segmentler) else {}
        seg_bas = segment_baslangiclar[bi] if bi < len(segment_baslangiclar) else a
        kart = altbant = sarki = None
        seg_rel = t - seg_bas
        if seg.get("tip") == "sarki":
            sozler = seg.get("sozler") or []
            if sozler:
                si = min(len(sozler) - 1, int(seg_rel / max(1.0, (segment_baslangiclar[bi + 1] - seg_bas if bi + 1 < len(segment_baslangiclar) else dur)) * len(sozler)))
                sarki = [sozler[si]]
        elif abs(a - seg_bas) < 0.05 and rel < 2.5:
            kart = {"bolum": f"BÖLÜM {bi + 1}", "baslik": seg.get("baslik", "")}
        elif abs(a - seg_bas) < 0.05 and 2.5 <= rel < 6.5:
            altbant = {"baslik": seg.get("baslik", ""), "alt": "TWOD STUDYO · ÇOCUK MASALI"}
        kare = _kare_cizgi(buyukler[idx], rel, dur, bu._kamera_turu(idx), t, kart, altbant, sarki)
        if rel < 0.5 and idx > 0:
            pdur = max(sahneeler[idx - 1][2] - sahneeler[idx - 1][1], 0.01)
            onceki = bu._kare_temel(buyukler[idx - 1], max(pdur - 0.01, 0), pdur, bu._kamera_turu(idx - 1))
            u = bu._ease_in_out(rel / 0.5)
            tur = bu._gecis_turu(idx)
            if tur == "fadeblack":
                siyah = Image.new("RGBA", kare.size, (0, 0, 0, 255))
                kare = Image.blend(onceki, siyah, min(1.0, u * 2)) if u < 0.5 else Image.blend(siyah, kare, (u - 0.5) * 2)
            elif tur == "smoothleft":
                def _kay(img, dx):
                    yeni = Image.new("RGBA", img.size, (255, 248, 220, 255))
                    yeni.paste(img, (int(dx), 0))
                    return yeni
                kare = Image.blend(_kay(onceki, -u * 240), _kay(kare, (1 - u) * 240), u)
            else:
                kare = Image.blend(onceki, kare, u)
        proc.stdin.write(kare.convert("RGB").tobytes())
        if f % 900 == 0:
            print(f"cizgi render kare {f}/{n} t={t:.0f}sn", flush=True)
    proc.stdin.close()
    proc.wait()
    return cikti_mp4


def kapak_cizgi_uret(baslik, kart, cikti, env):
    """Renkli sevimli 16:9 kapak: karakterler + buyuk baslik."""
    kilit = karakter_kilidi(kart)
    prompt = (f"{kilit}Two cute happy animal friends waving at camera in a sunny rainbow meadow, "
              "giant balloon and confetti, joyful celebration, ultra bright high contrast, "
              "wide 16:9 composition, empty sky space at top for title, no text")
    ham = cikti + ".ham.jpg"
    bu.gorsel_uret(prompt, ham, env, seed=99, force=True)
    from PIL import Image, ImageDraw
    img = Image.open(ham).convert("RGB").resize((1280, 720), Image.LANCZOS)
    d = ImageDraw.Draw(img, "RGBA")
    d.rounded_rectangle([40, 36, 1240, 150], radius=28, fill=(255, 248, 220, 215),
                        outline=(255, 140, 66, 255), width=5)
    d.text((640, 66), " ".join(bu._temiz_baslik(baslik).split()[:5]).upper(),
           fill=(38, 70, 83, 255), font=bu._font(52), anchor="ma",
           stroke_width=2, stroke_fill=(255, 248, 220, 255))
    img.save(cikti, quality=92)
    return cikti


# ---------------- ana akis ----------------
def cizgi_film_uret(konu=None, yukle=False, dry_run=False, env=None):
    env = env if isinstance(env, dict) else ig.load_env()
    if not konu:
        konu = tema_sec(env)
    kart = karakter_karti(konu, env)
    if dry_run:
        senaryo = masal_yedek(konu, kart["karakterler"])
    else:
        senaryo = masal_uret(konu, kart["karakterler"], env)
    baslik = bu._temiz_baslik(senaryo.get("baslik") or konu)
    slug = _slugify(baslik)
    klasor = os.path.join(HERE, "assets", "cizgi_film", slug)
    os.makedirs(klasor, exist_ok=True)
    prompts, segmentler = sahne_promptlari(senaryo, konu, kart)
    toplam_karakter = (sum(len(b.get("metin") or "") for b in senaryo.get("bolumler") or [])
                       + sum(len(" ".join(sg.get("sozler") or [])) for sg in (senaryo.get("sarkilar") or [])))
    plan = {"konu": konu, "baslik": baslik, "slug": slug, "karakterler": kart["karakterler"],
            "karakter": toplam_karakter, "sahne_sayisi": len(prompts),
            "sarki_sayisi": len(senaryo.get("sarkilar") or [])}
    if dry_run:
        plan["dry_run"] = True
        plan["senaryo"] = senaryo
        plan["prompt_ornek"] = prompts[0]["prompt"] if prompts else ""
        return plan
    # Muzik sec (telifsiz; gecmis tekrarini onler)
    muzik = muzsec.muzik_sec(indir=True)
    print(f"Muzik secildi: {muzik.get('baslik')} [{muzik.get('lisans')}]", flush=True)
    # Seslendirme (edge-tts EmelNeural; sarkilarda yavas tempo)
    seg_wavlari = []
    for i, seg in enumerate(segmentler):
        wp = os.path.join(klasor, f"seg{i + 1}.wav")
        if not os.path.exists(wp):
            _edge_seslendir(seg.get("metin") or "", wp, sarki=(seg.get("tip") == "sarki"))
        seg_wavlari.append(wp)
    # Miks: anlatimda ducking, nakaratta tam enerji; parilti SFX; -14 LUFS ustu
    import numpy as np
    parcalar = []
    for p in seg_wavlari:
        v, _ = bu._wav_oku(p)
        parcalar.append(v)
    toplam0 = sum(len(p) / bu.SR for p in parcalar) + 0.9 * (len(parcalar) - 1)
    bosluk_sn = 0.9
    if toplam0 < 310 and len(parcalar) > 1:
        bosluk_sn = 0.9 + (310 - toplam0) / (len(parcalar) - 1)
    konusma = np.zeros(int(toplam0 * bu.SR) + int(bosluk_sn * bu.SR) * max(0, len(parcalar) - 1), dtype=np.float32)
    baslangiclar, pos = [], 0
    nakarat_araliklari = []
    for i, v in enumerate(parcalar):
        baslangiclar.append(pos / bu.SR)
        if segmentler[i].get("tip") == "sarki":
            nakarat_araliklari.append((pos / bu.SR, (pos + len(v)) / bu.SR))
        konusma[pos:pos + len(v)] += v
        pos += len(v)
        if i < len(parcalar) - 1:
            pos += int(bosluk_sn * bu.SR)
    konusma = konusma[:pos]
    toplam_sn = len(konusma) / bu.SR
    if toplam_sn < 300:
        konusma = np.concatenate([konusma, np.zeros(int((305 - toplam_sn) * bu.SR), dtype=np.float32)])
        toplam_sn = len(konusma) / bu.SR
    # muzigi ayni sureye dongule/uzat
    muzik_wav = os.path.join(klasor, "_muzik.wav")
    import subprocess as _sp
    _sp.run([bu._ffmpeg(), "-y", "-v", "error", "-i", muzik["yol"], "-ar", str(bu.SR), "-ac", "1", muzik_wav], check=True)
    muz, _ = bu._wav_oku(muzik_wav)
    if len(muz) < len(konusma):
        muz = np.tile(muz, int(np.ceil(len(konusma) / max(len(muz), 1))))
    muz = muz[:len(konusma)]
    # ducking zarfi (konusma RMS) + nakaratlarda tam enerji
    blk = 1024
    nb = int(np.ceil(len(konusma) / blk))
    pad = np.pad(np.abs(konusma), (0, nb * blk - len(konusma)))
    rms_blk = np.sqrt((pad.reshape(nb, blk) ** 2).mean(axis=1))
    ker = np.ones(9) / 9
    rms_s = np.convolve(np.pad(rms_blk, (4, 4), mode="edge"), ker, mode="valid")
    ref = float(np.percentile(rms_s[rms_s > 1e-4], 95)) if np.any(rms_s > 1e-4) else 1.0
    env = np.interp(np.linspace(0, nb - 1, len(konusma)), np.arange(nb),
                    np.clip(rms_s / max(ref, 1e-6), 0, 1)).astype(np.float32)
    muz_rms = float(np.sqrt((muz ** 2).mean())) or 1.0
    # muzik tabani: konusma ref'inin ~-18 dB alti (0.126x) -> belirgin canli seviye
    muz_scaled = muz * (float(ref) * 0.126 / muz_rms)
    gain = (1.0 - 0.35 * env)  # konusmada yumusak ducking
    if nakarat_araliklari:
        maske = np.zeros(len(konusma), dtype=np.float32)
        for a, b in nakarat_araliklari:
            maske[int(a * bu.SR):int(b * bu.SR)] = 1.0
        maske = np.convolve(np.pad(maske, (bu.SR // 2, bu.SR // 2), mode="edge"),
                            np.ones(bu.SR) / bu.SR, mode="valid")[:len(konusma)]
        gain = gain * (1 - maske) + 1.35 * maske  # nakarat: tam enerji
    track = konusma + muz_scaled * gain
    # parilti/zil SFX: segment baslangiclari + her ~11 sn
    parilti = _parilti()
    for tt in baslangiclar[1:] + [x * 11.0 for x in range(1, int(toplam_sn // 11))]:
        s0 = int(tt * bu.SR)
        e0 = min(len(track), s0 + len(parilti))
        if e0 > s0:
            track[s0:e0] += parilti[:e0 - s0] * 0.10
    track = np.tanh(track * 1.05) * 0.95
    rms0 = float(np.sqrt((track ** 2).mean())) or 1.0
    kazanc = min(3.2, 10 ** ((-14.0 - 20 * math.log10(rms0)) / 20))
    track = np.tanh(track * kazanc) * 0.89
    mix_wav = os.path.join(klasor, "miks.wav")
    bu._wav_yaz(mix_wav, track)
    print(f"Cizgi miks: sure={toplam_sn:.1f}sn nakarat={nakarat_araliklari} gain=x{kazanc:.2f}", flush=True)
    gecmise_kaydet(konu, baslik)
    muzsec.gecmise_kaydet_muzik(muzik)
    # Sahneler (40): promptu segment suresine orantili dagit
    sahne_yollari = []
    for i, p in enumerate(prompts):
        yol = os.path.join(klasor, f"sahne_{i + 1:02d}.jpg")
        bu.gorsel_uret(p["prompt"], yol, env, seed=p.get("seed"))
        sahne_yollari.append((yol, p["bolum"]))
    sahneeler = []
    seg_sayac = {}
    for i, (yol, bi) in enumerate(sahne_yollari):
        seg_bas = baslangiclar[bi]
        seg_bit = baslangiclar[bi + 1] if bi + 1 < len(baslangiclar) else toplam_sn
        k = seg_sayac.get(bi, 0)
        adet = sum(1 for _y, b2 in sahne_yollari if b2 == bi)
        a = seg_bas + (seg_bit - seg_bas) * k / max(adet, 1)
        b2 = seg_bas + (seg_bit - seg_bas) * (k + 1) / max(adet, 1)
        sahneeler.append((yol, round(a, 3), round(min(b2, toplam_sn), 3), bi))
        seg_sayac[bi] = k + 1
    kapak = os.path.join(klasor, "kapak_16x9.jpg")
    kapak_cizgi_uret(baslik, kart, kapak, env)
    mp4 = os.path.join(klasor, "cizgi_film.mp4")
    bolum_basliklari = [s.get("baslik") or "" for s in segmentler]
    video_renderle_cizgi(sahneeler, baslangiclar, segmentler, mix_wav, mp4)
    seo = bu.seo_paketi_uret(baslik=baslik, konu=konu, bolum_basliklari=bolum_basliklari, env=env)
    aciklama = bu.aciklama_kur(baslik, konu, bolum_basliklari, baslangiclar, seo=seo)
    aciklama += (f"\n\nMüzik: {muzik.get('baslik')} — {muzik.get('lisans')} "
                 f"({muzik.get('kaynak')}: {muzik.get('kaynak_url')})")
    cocuk_etiketleri = list(dict.fromkeys(
        (seo.get("etiketler") or []) + ["cocuk masali", "cocuk sarkilari", "cocuk cizgi film",
                                        "masal anlatimi", "cocuklara ozel", "aile dostu", "kids story"]))
    sonuc_detay = {**plan, "mp4": mp4, "kapak": kapak, "aciklama": aciklama,
                   "sure_sn": round(toplam_sn, 1), "muzik": muzik}
    if yukle:
        sys.path.insert(0, HERE)
        import youtube_yukleyici as yt
        sonuc_detay["yayin"] = yt.yukle_uzun(mp4, baslik, aciklama,
                                             etiketler=cocuk_etiketleri[:20], thumbnail_path=kapak)
        if (sonuc_detay["yayin"] or {}).get("durum") == "yuklendi":
            sonuc_detay["telegram_bildirimi"] = bu._telegram_bildir(
                env, kapak, baslik, sonuc_detay["yayin"].get("url") or "")
    return sonuc_detay


def main(argv=None):
    ap = argparse.ArgumentParser(description="2D cocuk cizgi film ureticisi")
    ap.add_argument("--konu", default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yukle", action="store_true")
    args = ap.parse_args(argv)
    sonuc = cizgi_film_uret(konu=args.konu, yukle=args.yukle, dry_run=args.dry_run)
    print(json.dumps({k: v for k, v in sonuc.items() if k != "senaryo"}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
