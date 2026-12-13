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


def _masalsi_basliklar(konu, karakterler):
    """Bolum basliklari: tamamen masalsi (belgesel sablonlari yok)."""
    a = (karakterler[0].get("ad") if karakterler else "Pofuduk")
    b = (karakterler[1].get("ad") if len(karakterler) > 1 else "Minnoş")
    kav = bu._anahtar_kavramlar(konu, 3)
    k1 = kav[0] if kav else str(konu).split()[0]
    return [
        f"{a} ile {b}: Masal Başlıyor",
        f"{k1} Yolculuğu ve Yeni Dostlar",
        "Gökkuşağı Köprüsü",
        "Yıldızların Şarkısı",
        "Mutlu Son: Yarın Yeni Macera",
    ]


def masal_yedek(konu, karakterler):
    a = (karakterler[0].get("ad") if karakterler else "Pofuduk")
    b = (karakterler[1].get("ad") if len(karakterler) > 1 else "Minnoş")
    baslik = konu
    bolum_basliklari = _masalsi_basliklar(konu, karakterler)
    govde = [
        f"Bir varmış bir yokmuş; {a} ve {b} adında iki sevimli dost, rengarenk çiçeklerin arasında yaşarmış. O sabah {konu} günüymüş ve kalbeleri merakla çarpıyormuş. Önce gökyüzüne bakmışlar, sonra birbirlerine gülümsemişler.",
        f"Yola koyulmuşlar el ele. {a} meraklı gözlerle etrafı izliyor, {b} şarkı mırıldanıyormuş. Yol boyunca renkler, sayılar ve yeni arkadaşlarla karşılaşmışlar. Her adımda gülümsemeleri biraz daha büyümüş.",
        "Yolda küçük bir sorun çıkmış ama dostlar hemen yardımlaşmış. Biri düşünmüş, öbürü cesaret vermiş. Birlikte çalışınca her şey kolaylaşmış. O an anlamışlar ki en güzel macera, paylaşılan maceraymış.",
        f"Sonra gökyüzünde parlak bir iz belirlemiş. {a} ve {b} şaşkınlıkla birbirine bakmış. Heyecanla o izin peşine düşmüşler. Kalpleri sevinçle çarparken adımları dans eder gibi hafiflemiş.",
        f"Ve masal mutlu sonla bitmiş. {a} ve {b}, yaşadıkları güzellikleri evlerine taşımış. O günden sonra her sabah birbirlerine gülümseyerek 'bugün ne keşfedeceğiz?' diye sormuşlar. Sen de yarın yeni bir macerada bize katıl!",
    ]
    _kav = bu._anahtar_kavramlar(konu, 3)
    _k1 = _kav[0] if _kav else konu
    ek_sablonlari = [
        "{a} çiçeklerin arasında neşeyle koşmuş, {b} arkasından kahkahalarla gelmiş.",
        "{b} gökyüzündeki bulutlara bakıp 'ne kadar güzeller!' demiş gülümseyerek.",
        "{a} bir kelebeğin renkli kanatlarını saymış, hayran kalmış ona.",
        "Yolun kenarında {k1} ile ilgili parlak bir iz görmüşler ikisi de.",
        "{b} arkadaşına sımsıkı sarılmış, 'iyi ki varsın' demiş içtenlikle.",
        "{a} elini güneşe uzatmış, parmakları sıcacık olmuş gülümseyerek.",
        "İki dost birlikte bir, iki, üç diye sayarak zıplamış çimenlerde.",
        "{b} kırmızı bir balon bulmuş, {a} mavi balonu gökyüzüne bırakmış.",
        "Kuşlar başlarının üzerinde neşeyle ötüşmüş, dostlar şarkıya katılmış.",
        "{a} yere küçük taşlarla bir kalp yapmış, {b} üstüne çiçekler koymuş.",
        "Rüzgar tatlı tatlı esmiş, yapraklar dans etmiş dostların çevresinde.",
        "{b} gözlerini kapatıp dilek tutmuş, {a} sessizce eşlik etmiş ona.",
    ]
    bolumler = []
    _kullanilan = set()
    for idx, (bt, gv) in enumerate(zip(bolum_basliklari, govde)):
        metin = gv
        for _c in bu._cumleler(metin):
            _kullanilan.add(_norm(_c))
        j, deneme = 0, 0
        while len(metin) < 780 and deneme < 60:
            aday = ek_sablonlari[(idx * 3 + j) % len(ek_sablonlari)].format(a=a, b=b, k1=_k1)
            j += 1
            deneme += 1
            if _norm(aday) in _kullanilan:
                continue
            _kullanilan.add(_norm(aday))
            metin += " " + aday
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
    _kullanilan = {_norm(c) for b in (senaryo.get("bolumler") or []) for c in bu._cumleler(b.get("metin"))}
    _atlar = 0
    while toplam(senaryo) < 4600 and senaryo.get("bolumler"):
        b = senaryo["bolumler"][i % len(senaryo["bolumler"])]
        ek = ekler[i % len(ekler)]
        i += 1
        if _norm(ek) in _kullanilan:  # ayni cumle/paragraf tekrarlanmaz
            _atlar += 1
            if _atlar >= len(ekler):  # havuz tukendi: sonsuz dongu yerine kir
                break
            continue
        _atlar = 0
        _kullanilan.add(_norm(ek))
        b["metin"] = (b.get("metin") or "").rstrip() + " " + ek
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
        "karanlık/korkutucu hiçbir öge yok. Bölüm başlıkları konuya özel MASALSI başlıklar olsun "
        "('Gökkuşağı Köprüsü', 'Yıldızların Şarkısı' gibi); belgesel şablon başlıkları "
        "('Uzmanlar Ne Diyor?', 'Perde Arkası', 'Kanıtlar', 'Hayatımızı Nasıl Etkileyecek?', "
        "'Bilinmeyene Açılan Kapı', 'Sır') KESİNLİKLE "
        "kullanma. Aynı paragrafı/cümleyi farklı bölümlerde tekrarlama.")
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
    # Masalsi baslik + tekrar korumasi: belgesel sablonlari ve yinelenen paragraflar yedekle degisir.
    _belgesel_ifadeleri = ("uzmanlar ne diyor", "uzmanlar", "perde arkası", "perde arkasi", "kanıtlar", "kanitlar",
                           "kanıt", "kanit", "hayatımızı nasıl etkileyecek", "hayatimizi nasil etkileyecek",
                           "bilinmeyene açılan kapı", "bilinmeyene acilan kapi")
    _masalsi = _masalsi_basliklar(konu, karakterler)
    _gorulen_paragraf = set()
    _yedek_bolumler = masal_yedek(konu, karakterler).get("bolumler") or []
    for _i, _b in enumerate(s.get("bolumler") or []):
        _bt = str(_b.get("baslik") or "")
        _btn = _bt.replace("İ", "i").replace("I", "ı").lower()
        if (any(x in _btn for x in _belgesel_ifadeleri)
                or re.search(r"\b(sır|sir)\b", _btn)) and _i < len(_masalsi):
            _b["baslik"] = _masalsi[_i]
        _metin_norm = _norm(_b.get("metin") or "")
        if _metin_norm and _metin_norm in _gorulen_paragraf and _i < len(_yedek_bolumler):
            _b["metin"] = _yedek_bolumler[_i].get("metin") or _b.get("metin")
            _metin_norm = _norm(_b.get("metin") or "")
        if _metin_norm:
            _gorulen_paragraf.add(_metin_norm)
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


def video_renderle_cizgi(sahneeler, segment_baslangiclar, segmentler, mix_wav, cikti_mp4, kart=None):
    """Native vektorel renderer: her kare Pillow ile cizilir (harici gorsel API yok).

    Sahne secimi segment zamanlarindan; dudak senkronu miks RMS zarfindan;
    kirpma/ziplama/bulut/balon/nota hareketleri global zamana bagli.
    """
    import subprocess
    import numpy as _np
    from PIL import Image, ImageDraw
    toplam = sahneeler[-1][2] if sahneeler else 0
    # Dudak senkronu zarfi: miks wav'dan kare basina RMS (30fps)
    try:
        _ses, _sr = bu._wav_oku(mix_wav)
    except Exception:
        _ses, _sr = _np.zeros(1, dtype=_np.float32), bu.SR
    _hop = max(1, int(_sr / FPS))
    _zarf = []
    for _i in range(int(toplam * FPS) + 1):
        _seg = _ses[_i * _hop:(_i + 1) * _hop]
        _zarf.append(float(_np.sqrt((_seg ** 2).mean())) if len(_seg) else 0.0)
    _tepe = max(_zarf) if _zarf else 1.0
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
        seg_rel = t - seg_bas
        amp = (_zarf[f] / _tepe) if f < len(_zarf) and _tepe > 0 else 0.0
        sarki_satiri = None
        if seg.get("tip") == "sarki":
            sozler = seg.get("sozler") or []
            seg_dur = (segment_baslangiclar[bi + 1] - seg_bas) if bi + 1 < len(segment_baslangiclar) else dur
            if sozler and seg_dur > 0:
                si = min(len(sozler) - 1, int(seg_rel / seg_dur * len(sozler)))
                _satir_sure = seg_dur / max(len(sozler), 1)
                _satirici = seg_rel - si * _satir_sure
                _kelimeler = str(sozler[si]).split()
                _wi = min(len(_kelimeler) - 1, max(0, int(_satirici / max(_satir_sure, 0.01) * max(len(_kelimeler), 1)))) if _kelimeler else 0
                sarki_satiri = (list(sozler), si, _wi)
        kart_ = None
        altbant = None
        if seg.get("tip") != "sarki":
            if abs(a - seg_bas) < 0.05 and rel < 2.5:
                kart_ = {"bolum": f"BÖLÜM {bi + 1}", "baslik": seg.get("baslik", "")}
            elif abs(a - seg_bas) < 0.05 and 2.5 <= rel < 6.5:
                altbant = {"baslik": seg.get("baslik", ""), "alt": "TWOD STUDYO · ÇOCUK MASALI"}
        kare = _sahne_karesi_ciz(idx, seg, rel, dur, t, amp, kart or {}, kirp_seed=idx, sarki_satiri=sarki_satiri)
        # kart/altbant overlay (native kare uzerine)
        if kart_ or altbant:
            d = ImageDraw.Draw(kare, "RGBA")
            if kart_:
                d.rounded_rectangle([90, 110, 1350, 330], radius=28, fill=(255, 250, 225, 205),
                                    outline=(255, 159, 67, 255), width=5)
                d.text((140, 155), kart_["bolum"], fill=(232, 93, 4, 255), font=bu._font(36), anchor="la")
                d.text((140, 210), str(kart_["baslik"])[:55], fill=(38, 70, 83, 255), font=bu._font(52), anchor="la")
            if altbant:
                y0 = 1080 - 104
                d.rounded_rectangle([0, y0, 1920, 1080], radius=0, fill=(255, 248, 220, 185))
                d.rectangle([0, y0, 14, 1080], fill=(255, 140, 66, 255))
                d.text((42, y0 + 22), altbant["baslik"], fill=(38, 70, 83, 255), font=bu._font(36), anchor="la")
                d.text((42, y0 + 66), altbant["alt"], fill=(120, 90, 40, 255), font=bu._font(26, False), anchor="la")
        if rel < 0.5 and idx > 0:
            pdur = max(sahneeler[idx - 1][2] - sahneeler[idx - 1][1], 0.01)
            pseg = segmentler[sahneeler[idx - 1][3]] if sahneeler[idx - 1][3] < len(segmentler) else {}
            onceki = _sahne_karesi_ciz(idx - 1, pseg, max(pdur - 0.01, 0), pdur, t - rel - 0.01, amp, kart or {}, kirp_seed=idx - 1)
            u = bu._ease_in_out(rel / 0.5)
            tur = bu._gecis_turu(idx)
            if tur == "fadeblack":
                siyah = Image.new("RGBA", kare.size, (0, 0, 0, 255))
                kare = Image.blend(onceki, siyah, min(1.0, u * 2)) if u < 0.5 else Image.blend(siyah, kare, (u - 0.5) * 2)
            elif tur == "smoothleft":
                def _kay(img_, dx):
                    yeni = Image.new("RGBA", img_.size, (255, 248, 220, 255))
                    yeni.paste(img_, (int(dx), 0))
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


_YASAK_KAPAK_KELIMELERI = {"bilinmeyene", "açılan", "acilan", "kapı", "kapi", "uzmanlar", "perde",
                           "arkası", "arkasi", "kanıtlar", "kanitlar", "kanıt", "kanit", "sır", "sir"}


def _kapak_yazisi(baslik):
    """Kapak basligi: gerilim/belgesel yasak kelimeleri elenir, max 6 kelime."""
    kelimeler = []
    for w in str(baslik or "").split():
        wn = w.strip(" :!-").replace("İ", "i").replace("I", "ı").lower()
        if wn not in _YASAK_KAPAK_KELIMELERI:
            kelimeler.append(w.strip(" :!-"))
    return " ".join(kelimeler[:6]).upper() or bu._temiz_baslik(baslik).upper()


def kapak_cizgi_uret(baslik, kart, cikti, env=None):
    """Native vektorel 1920x1080 kapak: karakterler + gokkusagi + kalin golgeli baslik."""
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (1920, 1080), (135, 206, 250)).convert("RGBA")
    _arkaplan_ciz(img, 7, 2.0, 1)
    kisiler = (kart or {}).get("karakterler") or []
    if len(kisiler) >= 1:
        _karakter_ciz(img, 700, 1010, 1.35, kisiler[0], 1.0, 0.55, False, 14, faz=0.0)
    if len(kisiler) >= 2:
        _karakter_ciz(img, 1240, 1010, 1.22, kisiler[1], 1.0, 0.75, False, 16, faz=1.2)
    # Saf gorsel kapak: baslik YAZISI YOK, yalnizca sag-altta zarif kucuk rozet.
    d = ImageDraw.Draw(img, "RGBA")
    _rozet = "2D STUDYO"
    _f = bu._font(34)
    _tw = d.textlength(_rozet, font=_f)
    _x0, _y0 = int(1920 - _tw - 88), int(1080 - 92)
    d.rounded_rectangle([_x0, _y0, 1920 - 32, _y0 + 60], radius=20, fill=(0, 0, 0, 145))
    d.text(((_x0 + 1920 - 32) // 2, _y0 + 30), _rozet, fill=(255, 255, 255, 240),
           font=_f, anchor="mm")
    os.makedirs(os.path.dirname(cikti), exist_ok=True)
    img.convert("RGB").save(cikti, quality=92)
    return cikti


# ---------------- native vektorel 2D animasyon motoru (Pillow, API'siz) ----------------
def _renk_bul(metin, varsayilan):
    t = str(metin or "").lower()
    tablo = [
        ("turuncu", (247, 147, 68)), ("turkuaz", (64, 196, 196)), ("sarı", (250, 205, 80)),
        ("sari", (250, 205, 80)), ("yeşil", (96, 197, 107)), ("yesil", (96, 197, 107)),
        ("kırmızı", (238, 84, 84)), ("kirmizi", (238, 84, 84)), ("pembe", (248, 168, 204)),
        ("mor", (168, 130, 245)), ("mavi", (92, 164, 240)), ("beyaz", (250, 248, 243)),
        ("kahve", (150, 98, 64)), ("bal", (222, 158, 74)), ("limon", (245, 220, 80)),
        ("kehribar", (230, 150, 40)),
    ]
    for ad, rgb in tablo:
        if ad in t:
            return rgb
    return varsayilan


def _koyult(rgb, oran=0.62):
    return tuple(int(c * oran) for c in rgb)


def _arkaplan_ciz(img, idx, t, variant):
    """Katmanli masal arka plani (variant: 0 cayir, 1 gokkusagi koprusu, 2 gece ormani,
    3 seker bulutlari, 4 deniz kiyisi). Koordlar img boyutuna gore olceklenir (SS uyumlu)."""
    import random as _rnd
    from PIL import ImageDraw
    d = ImageDraw.Draw(img, "RGBA")
    W, H = img.size
    u = W / 1920.0
    # --- gokyuzu + gun(es/ay ---
    if variant == 2:  # Yildizli Gece Ormani
        d.rectangle([0, 0, W, H], fill=(52, 68, 160))
        rng = _rnd.Random(900 + idx)
        for _ in range(90):
            x, y = rng.randint(0, W - 1), rng.randint(0, int(560 * u))
            parlak = 170 + int(80 * (0.5 + 0.5 * math.sin(t * 2 + x)))
            d.ellipse([x - 3 * u, y - 3 * u, x + 3 * u, y + 3 * u], fill=(255, 244, 180, parlak))
        d.ellipse([1560 * u, 90 * u, 1750 * u, 280 * u], fill=(255, 241, 170), outline=(240, 200, 90), width=max(3, int(6 * u)))
        d.ellipse([1620 * u, 130 * u, 1680 * u, 190 * u], fill=(245, 220, 140))
    elif variant == 3:  # Seker Bulutlari Ulkesi
        d.rectangle([0, 0, W, H], fill=(255, 205, 225))
        gx, gy = 1650 * u, 180 * u
        d.ellipse([gx - 80 * u, gy - 80 * u, gx + 80 * u, gy + 80 * u], fill=(255, 170, 200), outline=(240, 130, 170), width=max(3, int(6 * u)))
    elif variant == 4:  # Deniz Kiyisi
        d.rectangle([0, 0, W, int(620 * u)], fill=(140, 215, 250))
        gx, gy = 1700 * u, 160 * u
        d.ellipse([gx - 80 * u, gy - 80 * u, gx + 80 * u, gy + 80 * u], fill=(255, 214, 64), outline=(240, 170, 30), width=max(3, int(6 * u)))
    else:
        gokler = {0: (135, 206, 250), 1: (150, 215, 250)}
        d.rectangle([0, 0, W, H], fill=gokler.get(variant, (135, 206, 250)))
        gx, gy = 1680 * u, 170 * u
        for k in range(12):
            aa = t * 0.25 + k * (math.pi / 6)
            d.line([(gx + int(95 * u * math.cos(aa)), gy + int(95 * u * math.sin(aa))),
                    (gx + int(135 * u * math.cos(aa)), gy + int(135 * u * math.sin(aa)))],
                   fill=(255, 190, 60), width=max(3, int(13 * u)))
        d.ellipse([gx - 82 * u, gy - 82 * u, gx + 82 * u, gy + 82 * u], fill=(255, 214, 64), outline=(240, 170, 30), width=max(3, int(6 * u)))
        d.ellipse([gx - 30 * u, gy - 18 * u, gx - 12 * u, gy - 2 * u], fill=(90, 60, 20))
        d.ellipse([gx + 14 * u, gy - 18 * u, gx + 32 * u, gy - 2 * u], fill=(90, 60, 20))
        d.arc([gx - 34 * u, gy - 6 * u, gx + 34 * u, gy + 38 * u], start=15, end=165, fill=(90, 60, 20), width=max(3, int(7 * u)))
    # --- suruklenen bulutlar (seker bulutlarinda pembe/beyaz yumusak) ---
    for ci in range(5):
        hiz = 14 + ci * 5
        cx = int(((ci * 430 + t * hiz * u) % (W + 420 * u)) - 210 * u)
        cy = int((90 + (ci * 53) % 240) * u)
        beyaz = (255, 255, 255, 235) if variant != 2 else (205, 215, 255, 200)
        if variant == 3:
            beyaz = (255, 235, 245, 245)
        for (dx, dy, rx, ry) in [(0, 0, 92, 42), (-70, 14, 58, 32), (72, 14, 62, 34)]:
            d.ellipse([cx + (dx - rx) * u, cy + (dy - ry) * u, cx + (dx + rx) * u, cy + (dy + ry) * u], fill=beyaz)
    # --- gokkusagi: kopru variantinda merkezde buyuk, digerlerinde sagda ---
    if variant == 1:
        cxr, cyr = int(960 * u), int(860 * u)
        for ri, renk in enumerate([(255, 92, 92), (255, 166, 66), (255, 220, 80), (96, 197, 107), (92, 164, 240), (168, 130, 245)]):
            r = (620 - ri * 36) * u
            d.arc([cxr - r, cyr - r, cxr + r, cyr + r], start=180, end=360, fill=renk + (240,), width=max(4, int(30 * u)))
        # kopru govdesi
        d.rectangle([cxr - 620 * u, cyr - 26 * u, cxr + 620 * u, cyr + 16 * u], fill=(255, 248, 220), outline=(220, 170, 90), width=max(3, int(5 * u)))
        for kx in range(-600, 601, 90):
            d.line([(cxr + kx * u, cyr - 26 * u), (cxr + kx * u, cyr + 16 * u)], fill=(220, 170, 90), width=max(2, int(4 * u)))
    elif variant in (0, 3):
        cxr, cyr = int(1620 * u), int(760 * u)
        for ri, renk in enumerate([(255, 92, 92), (255, 166, 66), (255, 220, 80), (96, 197, 107), (92, 164, 240), (168, 130, 245)]):
            r = (560 - ri * 34) * u
            d.arc([cxr - r, cyr - r, cxr + r, cyr + r], start=180, end=360, fill=renk + (235,), width=max(4, int(30 * u)))
    # --- zemin katmanlari ---
    if variant == 4:  # deniz kiyisi: kum + dalgalar
        d.rectangle([0, int(620 * u), W, H], fill=(120, 200, 235))
        for wi in range(3):
            wy = int((680 + wi * 70) * u + 14 * math.sin(t * 1.6 + wi))
            d.arc([-60 * u, wy - 60 * u, W + 60 * u, wy + 90 * u], start=0, end=180, fill=(255, 255, 255, 220), width=max(3, int(9 * u)))
        d.rectangle([0, int(880 * u), W, H], fill=(250, 222, 158))
        rng_s = _rnd.Random(700 + idx)
        for _ in range(22):
            sx, sy = rng_s.randint(20, 1900), rng_s.randint(900, 1040)
            d.ellipse([(sx - 9) * u, (sy - 7) * u, (sx + 9) * u, (sy + 7) * u], fill=(255, 180, 150), outline=(220, 130, 100), width=max(2, int(3 * u)))
    elif variant == 2:  # gece ormani: koyu yesil katmanlar + agaclar on planda
        d.ellipse([-260 * u, 600 * u, 1100 * u, 1220 * u], fill=(52, 120, 72))
        d.ellipse([700 * u, 680 * u, 2200 * u, 1300 * u], fill=(38, 100, 60))
    elif variant == 3:  # seker bulutlari: pembe/beyaz yumusak zemin
        d.ellipse([-260 * u, 620 * u, 1100 * u, 1240 * u], fill=(255, 214, 232))
        d.ellipse([700 * u, 700 * u, 2200 * u, 1300 * u], fill=(255, 192, 220))
    else:
        d.ellipse([-220 * u, 600 * u, 1100 * u, 1240 * u], fill=(150, 218, 120))
        d.ellipse([700 * u, 680 * u, 2200 * u, 1300 * u], fill=(110, 200, 105))
        d.ellipse([-100 * u, 780 * u, 900 * u, 1250 * u], fill=(96, 190, 92))
    # --- agaclar (gece variantinda siluet tonunda) ---
    rng2 = _rnd.Random(400 + idx)
    for _ in range(4):
        tx = rng2.randint(80, 1840) * u
        ty = rng2.randint(750, 900) * u
        govde = (90, 70, 90) if variant == 2 else (146, 96, 58)
        yaprak = (48, 110, 70) if variant == 2 else (84, 180, 84)
        d.rectangle([tx - 13 * u, ty, tx + 13 * u, ty + 95 * u], fill=govde, outline=govde, width=max(2, int(4 * u)))
        for (dx, dy, rr) in [(0, -70, 78), (-55, -25, 52), (55, -25, 52)]:
            d.ellipse([(tx + dx - rr) * u, (ty + dy - rr) * u, (tx + dx + rr) * u, (ty + dy + rr) * u],
                      fill=yaprak, outline=_koyult(yaprak), width=max(2, int(5 * u)))
    # --- kuslar (gunduz variantlarinda) ---
    if variant != 2:
        for bi in range(3):
            bx = int(((bi * 620 + t * 26) % (W + 160 * u)) - 80 * u)
            by = int((150 + bi * 55) * u + 10 * u * math.sin(t * 1.7 + bi))
            d.arc([bx - 26 * u, by - 12 * u, bx, by + 14 * u], start=200, end=340, fill=(60, 80, 110), width=max(2, int(5 * u)))
            d.arc([bx, by - 12 * u, bx + 26 * u, by + 14 * u], start=200, end=340, fill=(60, 80, 110), width=max(2, int(5 * u)))
    # --- cicekler (kum/gece haric) ---
    if variant not in (2, 4):
        rng3 = _rnd.Random(800 + idx)
        for _ in range(36):
            fx = rng3.randint(20, 1900) * u
            fy = rng3.randint(880, 1040) * u + int(6 * u * math.sin(t * 1.8 + fx * 0.04))  # sallanan cicek
            renk = rng3.choice([(255, 110, 150), (255, 200, 80), (255, 255, 255), (200, 140, 255), (120, 210, 255)])
            for k in range(5):
                aa = k * (math.pi / 2.5)
                px_, py_ = fx + int(11 * u * math.cos(aa)), fy + int(11 * u * math.sin(aa))
                d.ellipse([px_ - 8 * u, py_ - 8 * u, px_ + 8 * u, py_ + 8 * u], fill=renk)
            d.ellipse([fx - 5 * u, fy - 5 * u, fx + 5 * u, fy + 5 * u], fill=(255, 170, 40))
    # --- ucan balonlar (gece haric) ---
    if variant != 2:
        balon_renkleri = [(255, 92, 92), (92, 164, 240), (255, 200, 80), (168, 130, 245), (96, 197, 107)]
        for bi in range(4):
            hiz = 22 + bi * 6
            bx = int((140 + bi * 450) * u + 60 * u * math.sin(t * 0.9 + bi * 1.7))
            by = int(H - ((t * hiz * u + bi * 260 * u) % (1250 * u)) + 120 * u)
            renk = balon_renkleri[(bi + idx) % len(balon_renkleri)]
            d.ellipse([bx - 34 * u, by - 44 * u, bx + 34 * u, by + 44 * u], fill=renk, outline=_koyult(renk), width=max(2, int(5 * u)))
            d.line([(bx, by + 44 * u), (bx + int(8 * u * math.sin(t * 2 + bi)), by + 108 * u)], fill=(110, 90, 80), width=max(2, int(3 * u)))
    # ucan renkli kelebekler (gunduz varyantlari; kanat cirpisi sin-sin)
    if variant != 2:
        kelebek_renkleri = [(255, 120, 180), (120, 190, 255), (255, 170, 60)]
        for bi in range(3):
            bx = int((300 + bi * 620 + 90 * math.sin(t * 0.7 + bi * 2.1)) * u)
            by = int((430 + bi * 90 + 55 * math.sin(t * 1.3 + bi * 1.4)) * u)
            renk = kelebek_renkleri[(bi + idx) % len(kelebek_renkleri)]
            kanat = int(26 * u * (0.45 + 0.55 * abs(math.sin(t * 9 + bi))))
            for yon in (-1, 1):
                d.ellipse([bx + yon * kanat - (30 if yon < 0 else 0) * u if False else bx - kanat, by - 20 * u,
                           bx, by + 22 * u] if yon < 0 else [bx, by - 20 * u, bx + kanat, by + 22 * u],
                          fill=renk + (235,), outline=_koyult(renk), width=max(2, int(4 * u)))
            d.ellipse([bx - 5 * u, by - 22 * u, bx + 5 * u, by + 22 * u], fill=(70, 50, 70))
    return img


def _muzik_notasi(drw, x, y, olcek, renk):
    drw.ellipse([x - 16 * olcek, y - 11 * olcek, x + 16 * olcek, y + 11 * olcek], fill=renk, outline=_koyult(renk, 0.5), width=max(2, int(3 * olcek)))
    drw.rectangle([x + 13 * olcek, y - 52 * olcek, x + 19 * olcek, y + 2 * olcek], fill=renk)
    drw.polygon([(x + 19 * olcek, y - 52 * olcek), (x + 42 * olcek, y - 44 * olcek),
                 (x + 42 * olcek, y - 22 * olcek), (x + 19 * olcek, y - 30 * olcek)], fill=renk)


def _karakter_ciz(img, cx, taban_y, olcek, kisi, t, agiz, kirp, zipla, faz=0.0, dinle=False):
    """Yuvarlak hatli sevimli 2D karakter (tur bazli kulak/agiz detaylari)."""
    from PIL import ImageDraw
    d = ImageDraw.Draw(img, "RGBA")
    tur = str(kisi.get("tur") or "").lower()
    kurk = _renk_bul(kisi.get("kurk_sac"), (247, 147, 68))
    kiyafet = _renk_bul(kisi.get("kiyafet"), (64, 196, 196))
    goz_r = _renk_bul(kisi.get("goz"), (80, 50, 30))
    koyu = _koyult(kurk)
    s = olcek
    bob = -abs(math.sin(t * 2.1 + faz)) * zipla
    cy = taban_y + bob
    govde_w, govde_h = int(150 * s), int(190 * s)
    # yumusak zemin golgesi (ziplamadan bagimsiz, taban_y'de sabit)
    d.ellipse([cx - 115 * s, taban_y - 16 * s, cx + 115 * s, taban_y + 18 * s], fill=(60, 95, 60, 75))
    # ayaklar
    d.ellipse([cx - 88 * s, cy - 26 * s, cx - 18 * s, cy + 6 * s], fill=koyu)
    d.ellipse([cx + 18 * s, cy - 26 * s, cx + 88 * s, cy + 6 * s], fill=koyu)
    # govde (tulum/elbise)
    d.rounded_rectangle([cx - govde_w // 2, cy - govde_h, cx + govde_w // 2, cy - 12 * s],
                        radius=int(48 * s), fill=kiyafet, outline=_koyult(kiyafet), width=max(3, int(5 * s)))
    d.ellipse([cx - 42 * s, cy - govde_h + 62 * s, cx + 42 * s, cy - govde_h + 150 * s],
              fill=(255, 250, 235), outline=_koyult(kiyafet), width=max(2, int(4 * s)))
    # yakali + dugmeli sevimli kiyafet detayi
    d.polygon([(cx - 34 * s, cy - govde_h + 6 * s), (cx, cy - govde_h + 44 * s), (cx - 14 * s, cy - govde_h + 2 * s)],
              fill=(255, 255, 255), outline=_koyult(kiyafet))
    d.polygon([(cx + 34 * s, cy - govde_h + 6 * s), (cx, cy - govde_h + 44 * s), (cx + 14 * s, cy - govde_h + 2 * s)],
              fill=(255, 255, 255), outline=_koyult(kiyafet))
    for _bi in range(3):
        _by = cy - govde_h + (70 + _bi * 38) * s
        d.ellipse([cx - 8 * s, _by - 8 * s, cx + 8 * s, _by + 8 * s], fill=(255, 255, 255), outline=_koyult(kiyafet))
    # omuz eklemleri (kollar govdeye dogal bagli)
    for _yon in (-1, 1):
        _sx = cx + _yon * (govde_w // 2 - 4 * s)
        _sy = cy - govde_h + 48 * s
        d.ellipse([_sx - 24 * s, _sy - 24 * s, _sx + 24 * s, _sy + 24 * s], fill=kurk, outline=koyu)
    # kollar (sallanir)
    sall = math.sin(t * 2.4 + faz) * 22 * s
    d.line([(cx - govde_w // 2 + 6 * s, cy - govde_h + 45 * s),
            (cx - govde_w // 2 - 52 * s, cy - govde_h + 120 * s + sall)], fill=kurk, width=max(6, int(26 * s)))
    d.line([(cx + govde_w // 2 - 6 * s, cy - govde_h + 45 * s),
            (cx + govde_w // 2 + 52 * s, cy - govde_h + 120 * s - sall)], fill=kurk, width=max(6, int(26 * s)))
    # bas
    bas_r = int(105 * s)
    bas_cy = cy - govde_h - bas_r + int(38 * s)
    if dinle:  # dinleyen karakter: basi hafifce sallar
        bas_cy += int(6 * s * math.sin(t * 2.3 + faz))
    # kulaklar (ture gore)
    kulak_sall = math.sin(t * 2.8 + faz) * 10 * s
    if "tavşan" in tur or "tavsan" in tur:
        for yon in (-1, 1):
            kx = cx + yon * 52 * s + yon * kulak_sall
            d.ellipse([kx - 26 * s, bas_cy - bas_r - 150 * s, kx + 26 * s, bas_cy - bas_r + 30 * s],
                      fill=kurk, outline=koyu, width=max(3, int(5 * s)))
            d.ellipse([kx - 13 * s, bas_cy - bas_r - 122 * s, kx + 13 * s, bas_cy - bas_r + 6 * s],
                      fill=(255, 190, 205))
    elif "kedi" in tur:
        for yon in (-1, 1):
            d.polygon([(cx + yon * 88 * s, bas_cy - bas_r + 18 * s),
                       (cx + yon * 30 * s, bas_cy - bas_r - 66 * s),
                       (cx + yon * 8 * s, bas_cy - bas_r + 34 * s)], fill=kurk, outline=koyu)
            d.polygon([(cx + yon * 66 * s, bas_cy - bas_r + 16 * s),
                       (cx + yon * 34 * s, bas_cy - bas_r - 34 * s),
                       (cx + yon * 22 * s, bas_cy - bas_r + 20 * s)], fill=(255, 190, 205))
    elif "köpek" in tur or "kopek" in tur:
        for yon in (-1, 1):
            d.ellipse([cx + yon * 78 * s - 30 * s, bas_cy - bas_r + 8 * s,
                       cx + yon * 78 * s + 30 * s, bas_cy - bas_r + 112 * s], fill=koyu)
    elif "fil" in tur:
        for yon in (-1, 1):
            d.ellipse([cx + yon * 84 * s - 44 * s, bas_cy - 52 * s, cx + yon * 84 * s + 44 * s, bas_cy + 52 * s],
                      fill=kurk, outline=koyu, width=max(3, int(5 * s)))
    elif "kuş" in tur or "kus" in tur or "papağan" in tur:
        for k in range(3):
            d.arc([cx - 30 * s + k * 18 * s, bas_cy - bas_r - 52 * s, cx + 10 * s + k * 18 * s, bas_cy - bas_r + 30 * s],
                  start=180, end=360, fill=kurk, width=max(4, int(9 * s)))
    else:  # ayi vb yuvarlak kulaklar
        for yon in (-1, 1):
            d.ellipse([cx + yon * 74 * s - 34 * s, bas_cy - bas_r - 34 * s,
                       cx + yon * 74 * s + 34 * s, bas_cy - bas_r + 34 * s], fill=kurk, outline=koyu, width=max(3, int(5 * s)))
            d.ellipse([cx + yon * 74 * s - 17 * s, bas_cy - bas_r - 17 * s,
                       cx + yon * 74 * s + 17 * s, bas_cy - bas_r + 17 * s], fill=(255, 200, 180))
    d.ellipse([cx - bas_r, bas_cy - bas_r, cx + bas_r, bas_cy + bas_r], fill=kurk, outline=koyu, width=max(3, int(5 * s)))
    # yanaklar
    for yon in (-1, 1):
        d.ellipse([cx + yon * 62 * s - 20 * s, bas_cy + 22 * s, cx + yon * 62 * s + 20 * s, bas_cy + 48 * s],
                  fill=(255, 150, 170, 160))
    # gozler (kirpma: ust kapak iner)
    for yon in (-1, 1):
        gx, gy = cx + yon * 38 * s, bas_cy - 8 * s
        if kirp:
            d.arc([gx - 17 * s, gy - 12 * s, gx + 17 * s, gy + 14 * s], start=15, end=165,
                  fill=(60, 40, 30), width=max(3, int(6 * s)))
        else:
            d.ellipse([gx - 19 * s, gy - 25 * s, gx + 19 * s, gy + 25 * s], fill=(255, 255, 255), outline=koyu, width=max(2, int(3 * s)))
            d.ellipse([gx - 10 * s, gy - 14 * s, gx + 10 * s, gy + 14 * s], fill=goz_r)
            d.ellipse([gx - 5 * s, gy - 10 * s, gx + 3 * s, gy - 2 * s], fill=(255, 255, 255))
            d.ellipse([gx + 4 * s, gy + 4 * s, gx + 9 * s, gy + 9 * s], fill=(255, 255, 255))  # cift catchlight
    # burun
    if "kuş" in tur or "kus" in tur or "papağan" in tur:
        d.polygon([(cx - 16 * s, bas_cy + 16 * s), (cx + 16 * s, bas_cy + 16 * s), (cx, bas_cy + 40 * s)],
                  fill=(255, 150, 40), outline=(210, 110, 20))
    elif "fil" in tur:
        d.line([(cx, bas_cy + 18 * s), (cx + 14 * s, bas_cy + 58 * s), (cx - 6 * s, bas_cy + 84 * s)],
               fill=koyu, width=max(4, int(13 * s)))
    else:
        d.ellipse([cx - 13 * s, bas_cy + 12 * s, cx + 13 * s, bas_cy + 32 * s], fill=(230, 110, 130), outline=(190, 80, 100))
        for _yon2 in (-1, 1):  # burun delikleri
            d.ellipse([cx + _yon2 * 6 * s - 2.5 * s, bas_cy + 19 * s, cx + _yon2 * 6 * s + 2.5 * s, bas_cy + 24 * s],
                      fill=(150, 60, 80))
    # agiz: genlige gore acilir (dudak senkronu)
    a = max(0.0, min(1.2, float(agiz)))
    if a > 0.07:
        aw, ah = int(52 * s * (0.5 + 0.5 * a)), max(6, int((12 + 44 * a) * s))
        my = bas_cy + 46 * s
        d.ellipse([cx - aw // 2, my, cx + aw // 2, my + ah], fill=(120, 35, 45), outline=(90, 25, 35))
        if ah > 18 * s:  # ust disler
            d.rounded_rectangle([cx - aw // 3, my + 2 * s, cx + aw // 3, my + ah * 0.42],
                                radius=max(2, int(4 * s)), fill=(255, 255, 255))
        d.ellipse([cx - aw // 3, my + ah * 0.55, cx + aw // 3, my + ah], fill=(255, 130, 160))
    else:
        d.arc([cx - 30 * s, bas_cy + 34 * s, cx + 30 * s, bas_cy + 78 * s], start=20, end=160,
              fill=(120, 60, 50), width=max(3, int(6 * s)))
    # aksesuar ipucu (fular/kurdele/sapka)
    aksesuar = str(kisi.get("aksesuar") or "").lower()
    if "kurdele" in aksesuar:
        akx, aky = cx + 62 * s, bas_cy - bas_r + 8 * s
        d.polygon([(akx, aky), (akx + 44 * s, aky - 20 * s), (akx + 44 * s, aky + 22 * s)], fill=(255, 92, 140))
        d.polygon([(akx, aky), (akx - 44 * s, aky - 20 * s), (akx - 44 * s, aky + 22 * s)], fill=(255, 92, 140))
        d.ellipse([akx - 10 * s, aky - 10 * s, akx + 10 * s, aky + 10 * s], fill=(220, 60, 110))
    elif "fular" in aksesuar:
        d.rounded_rectangle([cx - 52 * s, bas_cy + 62 * s, cx + 52 * s, bas_cy + 92 * s],
                            radius=int(14 * s), fill=(96, 197, 107), outline=(60, 150, 70), width=max(2, int(4 * s)))
    elif "şapka" in aksesuar or "sapka" in aksesuar or "bere" in aksesuar:
        d.pieslice([cx - 78 * s, bas_cy - bas_r - 34 * s, cx + 78 * s, bas_cy - bas_r + 66 * s],
                   start=180, end=360, fill=(255, 120, 90), outline=(210, 80, 50), width=max(2, int(4 * s)))
    return img


_SAYI_KELIMELERI = {"bir": 1, "iki": 2, "üç": 3, "uc": 3, "dört": 4, "dort": 4, "beş": 5, "bes": 5,
                    "altı": 6, "alti": 6, "yedi": 7, "sekiz": 8, "dokuz": 9, "on": 10}
_RENK_KELIMELERI = {"kırmızı": (238, 84, 84), "kirmizi": (238, 84, 84), "sarı": (250, 205, 80),
                    "sari": (250, 205, 80), "mavi": (92, 164, 240), "yeşil": (96, 197, 107),
                    "yesil": (96, 197, 107), "turuncu": (247, 147, 68), "pembe": (248, 120, 180),
                    "mor": (168, 130, 245), "beyaz": (250, 250, 250), "kahverengi": (160, 105, 70)}


def _cumle_konusani(metin, oran, karakterler):
    """Cümledeki karakter adina gore konusani bulur; yoksa cumle sirasina gore donusur."""
    import re as _re2
    cumleler = bu._cumleler(metin) or [str(metin or "")]
    si = min(len(cumleler) - 1, max(0, int(oran * len(cumleler))))
    cumle_norm = _norm(cumleler[si])
    for i, k in enumerate(karakterler or []):
        ad = _norm(k.get("ad") or "")
        if ad and ad in cumle_norm:
            return i
    return si % max(len(karakterler or [1]), 1)


def _egitici_kart_ciz(drw, metin, S=1):
    """Metindeki sayi/renk gecince buyuk egitici kart cizer; cizdiyse True."""
    import re as _re3
    t = _norm(metin)
    sayi = None
    m = _re3.search(r"\b(\d{1,2})\b", t)
    if m:
        sayi = m.group(1)
    else:
        for kelime, deger in _SAYI_KELIMELERI.items():
            if re.search(r"\b" + kelime + r"\b", t):
                sayi = str(deger)
                break
    renk_adi = renk_rgb = None
    for ad, rgb in _RENK_KELIMELERI.items():
        if re.search(r"\b" + ad + r"\b", t):
            renk_adi, renk_rgb = ad.upper(), rgb
            break
    if sayi is None and renk_adi is None:
        return False
    # Tam ust-orta bos alan (karakterlerin uzerine binmez)
    _toplam_w = int(((156 + 26) if sayi is not None else 0) * S) + (int(330 * S) if renk_adi is not None else 0)
    x0 = int((1920 * S - _toplam_w) / 2)
    y0 = int(36 * S)
    if sayi is not None:
        r = int(78 * S)
        drw.ellipse([x0, y0, x0 + 2 * r, y0 + 2 * r], fill=(255, 248, 220), outline=(255, 140, 66), width=max(3, int(7 * S)))
        drw.text((x0 + r, y0 + r), sayi, fill=(232, 93, 4), font=bu._font(int(105 * S)), anchor="mm")
        x0 += 2 * r + int(26 * S)
    if renk_adi is not None:
        w = int(330 * S)
        drw.rounded_rectangle([x0, y0 + int(28 * S), x0 + w, y0 + int(128 * S)], radius=int(28 * S),
                              fill=renk_rgb, outline=(255, 255, 255), width=max(3, int(6 * S)))
        drw.text((x0 + w // 2, y0 + int(78 * S)), renk_adi, fill=(255, 255, 255), font=bu._font(int(52 * S)),
                 anchor="mm", stroke_width=max(2, int(4 * S)), stroke_fill=(60, 50, 40))
    return True


def _sahne_karesi_ciz(sahne_idx, segment, t_rel, dur, t_global, agiz_amp, kart, kirp_seed=0,
                      sarki_satiri=None, konusani=None, egitim_metin=None):
    """Tek kare native vektorel sahne (2x supersampling + Lanczos kucultme).

    Konusmaci kilidi: anlatimda yalnizca cumlenin sahibi konusur (digeri dinler
    ve basi sallanir); yalnizca sarkida ikisi birden soyler.
    """
    from PIL import Image, ImageDraw
    SS = 2
    img = Image.new("RGB", (1920 * SS, 1080 * SS), (135, 206, 250)).convert("RGBA")
    variant = sahne_idx % 5
    _arkaplan_ciz(img, sahne_idx, t_global, variant)
    kisiler = (kart or {}).get("karakterler") or []
    zipla = 26 * SS if segment.get("tip") == "sarki" else 10 * SS
    if konusani is None:
        if segment.get("tip") == "sarki":
            konusani = "ikisi"
        else:
            _oran = min(1.0, max(0.0, t_rel / max(dur, 0.01)))
            konusani = _cumle_konusani(segment.get("metin") or "", _oran, kisiler)
    for ci, kisi in enumerate(kisiler[:2]):
        cx = (640 if ci == 0 else 1290) * SS
        olcek = (1.05 if ci == 0 else 0.95) * SS
        kirp = ((t_global + ci * 1.7 + kirp_seed) % 3.9) < 0.14
        konusan = (konusani == "ikisi" or konusani == ci)
        amp = agiz_amp if konusan else 0.0
        _karakter_ciz(img, cx, 1010 * SS, olcek, kisi, t_global, amp, kirp, zipla,
                      faz=ci * 1.3, dinle=not konusan)
    if segment.get("tip") == "sarki":
        dd = ImageDraw.Draw(img, "RGBA")
        renkler = [(255, 92, 140), (92, 164, 240), (255, 170, 40), (96, 197, 107), (168, 130, 245)]
        for ni in range(7):
            nx = int(((ni * 270 + t_global * 40) % 2000 - 40) * SS)
            ny = int((300 + 240 * math.sin(t_global * 1.4 + ni * 1.9) + (ni % 3) * 40) * SS)
            _muzik_notasi(dd, nx, ny, 1.1 * SS, renkler[ni % len(renkler)])
    # Buyuk karaoke karti (alt-orta): aktif kelime altin rengi + hafif buyutme ile vurgulanir
    if sarki_satiri:
        dd = ImageDraw.Draw(img, "RGBA")
        if isinstance(sarki_satiri, tuple) and len(sarki_satiri) == 3:
            satirlar, _li, _wi = list(sarki_satiri[0]), int(sarki_satiri[1]), int(sarki_satiri[2])
        elif isinstance(sarki_satiri, list):
            satirlar, _li, _wi = sarki_satiri, 0, 0
        else:
            satirlar, _li, _wi = [sarki_satiri], 0, 0
        y0 = int(600 * SS)
        _goster = satirlar[_li:_li + 2]
        dd.rounded_rectangle([int(200 * SS), y0, int(1720 * SS), y0 + int((70 + 92 * len(_goster)) * SS)],
                             radius=int(28 * SS), fill=(38, 70, 83, 200), outline=(255, 213, 79, 255), width=max(3, int(5 * SS)))
        _aktif_satir = str(satirlar[_li]) if _li < len(satirlar) else ""
        _kelimeler = _aktif_satir.split()
        _fbuyuk = bu._font(int(72 * SS))
        _fnormal = bu._font(int(62 * SS))
        _genislikler = []
        for _wi2, _w in enumerate(_kelimeler):
            _f = _fbuyuk if _wi2 == _wi else _fnormal
            _genislikler.append(dd.textlength(_w, font=_f))
        _bosluk = dd.textlength(" ", font=_fnormal)
        _toplam = sum(_genislikler) + _bosluk * max(0, len(_kelimeler) - 1)
        _x = int((1920 * SS - _toplam) / 2)
        _y = y0 + int(58 * SS)
        for _wi2, _w in enumerate(_kelimeler):
            _f = _fbuyuk if _wi2 == _wi else _fnormal
            dd.text((_x, _y), _w, fill=(255, 196, 40) if _wi2 == _wi else (255, 255, 255),
                    font=_f, anchor="lm", stroke_width=max(3, int(6 * SS)), stroke_fill=(20, 40, 60, 255))
            _x += int(_genislikler[_wi2] + _bosluk)
        if len(_goster) > 1:
            dd.text((960 * SS, y0 + int(150 * SS)), str(_goster[1])[:60],
                    fill=(220, 230, 240, 210), font=_fnormal, anchor="mm",
                    stroke_width=max(2, int(5 * SS)), stroke_fill=(20, 40, 60, 255))
    # Egitsel kart (sayi/renk) o anki cumle/satirdan
    _em = egitim_metin
    if _em is None:
        if sarki_satiri:
            if isinstance(sarki_satiri, tuple) and len(sarki_satiri) == 3 and sarki_satiri[0]:
                _satirlar_em = list(sarki_satiri[0])
                _em = str(_satirlar_em[min(int(sarki_satiri[1]), len(_satirlar_em) - 1)]) if _satirlar_em else ""
            else:
                _em = " ".join(str(x) for x in (sarki_satiri if isinstance(sarki_satiri, list) else [sarki_satiri]))
        else:
            _oran2 = min(1.0, max(0.0, t_rel / max(dur, 0.01)))
            _c = bu._cumleler(segment.get("metin") or "") or [""]
            _em = _c[min(len(_c) - 1, int(_oran2 * len(_c)))] if _c else ""
    if _em:
        _egitici_kart_ciz(ImageDraw.Draw(img, "RGBA"), _em, S=SS)
    # Supersampling: 2x cizimden 1920x1080'e Lanczos kucultme (puruzsuz kenarlar)
    return img.resize((1920, 1080), Image.LANCZOS).convert("RGBA")



# ---------------- ana akis ----------------
def _cocuk_aciklamasi(baslik, konu, bolum_basliklari, baslangiclar, seo, muzik):
    """Cocuklara/ebeveynlere uygun sicak masal aciklamasi + chapters + muzik kredisi."""
    giris = (f"Sevgili çocuklar ve değerli ebeveynler, '{baslik}' masalımıza hoş geldiniz! "
             f"Bu eğlenceli macerada {konu} dünyasında renkleri, sayıları ve dostluğun gücünü birlikte keşfedeceğiz.")
    paras = seo.get("paragraflar") if seo else []
    govde = " ".join(paras) if paras else ""
    soru = (seo or {}).get("soru") or "Sizce bu masalın en sevdiğiniz anı hangisiydi?"
    hashtagler = ((seo or {}).get("hashtagler") or
                  ["#cocukmasali", "#cizgifilm", "#masal", "#cocuk", "#aile", "#eglence", "#renkler", "#sayilar"])
    satirlar = [giris, ""]
    if govde:
        satirlar += [govde, ""]
    satirlar += ["Bölümler:", ""]
    for i, (b, bas) in enumerate(zip(bolum_basliklari, baslangiclar), 1):
        satirlar.append(f"{int(bas // 60):02d}:{int(bas % 60):02d} {b}")
    satirlar += ["",
                 f"Yorumlara yazın: {soru}",
                 "",
                 "TwoD Studyo'ya abone olun; her hafta renkli masallar ve neşeli şarkılarla buluşalım!",
                 "",
                 " ".join(str(h) if str(h).startswith("#") else f"#{str(h).replace(' ', '')}" for h in hashtagler),
                 "",
                 f"Müzik: {muzik.get('baslik')} — {muzik.get('lisans')} "
                 f"({muzik.get('kaynak')}: {muzik.get('kaynak_url')})"]
    return "\n".join(satirlar)


def _telegram_kota_bildir(env, kapak, baslik, yayin_sonucu):
    """YouTube kota/hata durumunda kapakla birlikte acik bildirim gonderir."""
    token = (env.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat = (env.get("TELEGRAM_CHAT_ID") or env.get("TELEGRAM_ADMIN_ID") or "").strip()
    if not token or not chat:
        return False
    hata = (yayin_sonucu or {}).get("neden") or (yayin_sonucu or {}).get("hata") or ""
    metin = (f"Çizgi film üretildi ancak YouTube günlük yükleme kotası dolduğu için yüklenemedi; "
             f"GitHub Artifacts'tan indirebilirsiniz.\nBaşlık: {baslik}\nHata: {str(hata)[:200]}")
    try:
        import requests as _rq
        if kapak and os.path.exists(kapak):
            with open(kapak, "rb") as f:
                r = _rq.post(f"https://api.telegram.org/bot{token}/sendPhoto",
                             data={"chat_id": chat, "caption": metin},
                             files={"photo": (os.path.basename(kapak), f, "image/jpeg")}, timeout=120)
        else:
            r = _rq.post(f"https://api.telegram.org/bot{token}/sendMessage",
                         json={"chat_id": chat, "text": metin}, timeout=60)
        r.raise_for_status()
        print("Telegram kota bildirimi gonderildi.", flush=True)
        return True
    except Exception as e:
        print(f"UYARI: Telegram kota bildirimi basarisiz: {e}", flush=True)
        return False


BIRLESIK_ANKET = ("🗳 Bölüm Sonu Anketi\n"
                  "A) Bu maceranın devamı gelsin mi? (A yaz)\n"
                  "B) Yeni bir konu mu anlatalım? (B yaz)\n"
                  "Yorumlara A mı B mi yazın!")


def cizgi_film_uret(konu=None, yukle=False, dry_run=False, env=None, anket_ekle=False):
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
    # Sahneler native vektorel motorla kare kare cizilir (harici gorsel API yok);
    # promptlar yalnizca plan metadatasi olarak tutulur.
    sahne_yollari = []
    for i, p in enumerate(prompts):
        yol = os.path.join(klasor, f"sahne_{i + 1:02d}.jpg")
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
    video_renderle_cizgi(sahneeler, baslangiclar, segmentler, mix_wav, mp4, kart=kart)
    seo = bu.seo_paketi_uret(baslik=baslik, konu=konu, bolum_basliklari=bolum_basliklari, env=env)
    aciklama = _cocuk_aciklamasi(baslik, konu, bolum_basliklari, baslangiclar, seo, muzik)
    if anket_ekle:  # birlesik 16:9 formati: bolum sonu A/B anketi aciklamaya eklenir
        aciklama = aciklama + "\n\n" + BIRLESIK_ANKET
    cocuk_etiketleri = list(dict.fromkeys(
        (seo.get("etiketler") or []) + ["cocuk masali", "cocuk sarkilari", "cocuk cizgi film",
                                        "masal anlatimi", "cocuklara ozel", "aile dostu", "kids story"]))
    sonuc_detay = {**plan, "mp4": mp4, "kapak": kapak, "aciklama": aciklama,
                   "sure_sn": round(toplam_sn, 1), "muzik": muzik,
                   "format": "birlesik-16x9" if anket_ekle else "cizgi-film-16x9",
                   "anket": BIRLESIK_ANKET if anket_ekle else None}
    if yukle:
        sys.path.insert(0, HERE)
        import youtube_yukleyici as yt
        sonuc_detay["yayin"] = yt.yukle_uzun(mp4, baslik, aciklama,
                                             etiketler=cocuk_etiketleri[:20], thumbnail_path=kapak)
        if (sonuc_detay["yayin"] or {}).get("durum") == "yuklendi":
            sonuc_detay["telegram_bildirimi"] = bu._telegram_bildir(
                env, kapak, baslik, sonuc_detay["yayin"].get("url") or "")
        else:
            if "uploadLimitExceeded" in str(sonuc_detay["yayin"]):
                try:
                    import yayin_kuyrugu as _kuyruk
                    _kuyruk.sepete_ekle(mp4, baslik, aciklama, kapak,
                                       cocuk_etiketleri[:20], tur="cizgi_film")
                except Exception as e:
                    print(f"UYARI: yayin kuyrugu kaydi basarisiz: {e}", flush=True)
            # Kota/hata: kapakla birlikte Telegram'a bildir (GitHub Artifacts yolu)
            sonuc_detay["telegram_bildirimi"] = _telegram_kota_bildir(
                env, kapak, baslik, sonuc_detay["yayin"])
    return sonuc_detay


def birlesik_uret(konu=None, yukle=False, dry_run=False, env=None):
    """Birlesik 16:9 formati: cizgi motoru (kalin cizgili minimalist 2D karakterler,
    dinamik sahne gecisleri, ekranda karaoke anahtar kelime vurgulari, akici dis
    ses) + bolum sonu A/B anketi. Salı/Cuma/Cumartesi 17:00 TR uretim hattidir."""
    sonuc = cizgi_film_uret(konu=konu, yukle=yukle, dry_run=dry_run, env=env, anket_ekle=True)
    if isinstance(sonuc, dict):
        sonuc.setdefault("format", "birlesik-16x9")
        if dry_run and not sonuc.get("anket"):
            sonuc["anket"] = BIRLESIK_ANKET
    return sonuc


def main(argv=None):
    ap = argparse.ArgumentParser(description="2D cocuk cizgi film ureticisi")
    ap.add_argument("--konu", default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yukle", action="store_true")
    ap.add_argument("--birlesik", action="store_true",
                    help="Birlesik 16:9 formati (bolum sonu A/B anketi dahil)")
    args = ap.parse_args(argv)
    if args.birlesik:
        sonuc = birlesik_uret(konu=args.konu, yukle=args.yukle, dry_run=args.dry_run)
    else:
        sonuc = cizgi_film_uret(konu=args.konu, yukle=args.yukle, dry_run=args.dry_run)
    print(json.dumps({k: v for k, v in sonuc.items() if k != "senaryo"}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
