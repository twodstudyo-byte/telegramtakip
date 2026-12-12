# -*- coding: utf-8 -*-
"""
Turkiye Trend Odakli Yatay (16:9) Uzun Format Belgesel/Anlatim Motoru.

1) Konu: trend_arastirmaci (Google Trends TR + Turkce haber RSS, LLM secimi,
   data/belgesel_gecmisi.json tekrar kontrolu) - ya da --konu ile manuel.
2) Senaryo: 6 bolum, ~7.000-8.500 karakter Turkce anlatim (LLM zinciri:
   gemini-3.5-flash-lite -> Groq -> Cerebras; yedek deterministik sablon).
3) Ses: ElevenLabs (eleven_multilingual_v2, derin anlatici) + sinematik fon
   muzigi sidechain ducking ile -14 LUFS hedefi; toplam sure 8:10+ garantili.
4) Goruntu: 22-28 adet 1920x1080 sinematik sahne + 16:9 CTR kapak.
5) Kurgu: 1920x1080 30 FPS MP4; bolum kartlari + alt bant (lower-thirds),
   yavas belgesel kamera hareketleri, sahne gecislerinde yarim sn capraz gecis.
6) Yayin: youtube_yukleyici.yukle_uzun (#Shorts yok, chapters aciklama, kapak)
   - merkezi cift-yayin kilidiyle uyumlu (data/yayin_gecmisi.json).

Kullanim:
  python belgesel_uretici.py [--konu "..."] [--dry-run] [--yukle]
"""
import argparse
import json
import math
import os
import re
import sys
import wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))
import instagram_yoneticisi as ig  # noqa: E402
import trend_arastirmaci as trend  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SR = 44100
FPS = 30
GENISLIK, YUKSEKLIK = 1920, 1080
MIN_SURE_SN = 495.0      # 8:15 (mid-roll esigi 8:00'in guvenli ustu)
HEDEF_MIN_SN = 505.0
SAHNE_DAGILIM = [5, 4, 4, 5, 4, 4]  # 6 bolum, toplam 26 sahne (22-28 araligi)
_GEMINI_429 = {"var": False}  # ilk 429'dan sonra kalan sahnelerde Gemini denenmez (hiz korumasi)


def _ffmpeg():
    import shutil
    return shutil.which("ffmpeg") or "ffmpeg"


def slugify(metin):
    t = str(metin or "belgesel").replace("İ", "i").replace("I", "ı").lower()
    for a, b in (("ş", "s"), ("ğ", "g"), ("ü", "u"), ("ö", "o"), ("ç", "c"), ("ı", "i"), ("İ", "i")):
        t = t.replace(a, b)
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    return (t[:60] or "belgesel")


# ---------------- senaryo ----------------
def _cumleler(metin):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", str(metin or "")) if s.strip()]


def _uzunluk_duzelt(senaryo, konu):
    """Toplam anlatim uzunlugunu 7.000-8.500 karakter araligina ceker."""
    bolumler = senaryo.get("bolumler") or []
    ekler = [
        "Bu noktada kanıtların nasıl toplandığını ve uzmanların aynı veriye neden farklı baktığını görmek, konunun sandığımızdan çok daha katmanlı olduğunu gösteriyor.",
        "Olayın perde arkasındaki detaylar, ilk bakışta görünmeyen bağlantıları tek tek ortaya çıkarıyor ve tablo giderek netleşiyor.",
        "Araştırmacılar bu bulgular üzerinde çalışmayı sürdürürken, her yeni adım geçmişe dair bildiklerimizi yeniden sorgulatıyor.",
        "Türkiye açısından bakıldığında bu gelişme, hem bilimsel merakı hem de günlük hayatı doğrudan ilgilendiren sonuçlar doğuruyor.",
        "Verilerin işaret ettiği yön, tek bir cevaptan çok daha fazlasını vadediyor; çünkü her cevap yeni bir soruyu beraberinde getiriyor.",
    ]
    toplam = sum(len(b.get("metin") or "") for b in bolumler)
    i = 0
    while toplam < 7050 and bolumler:
        b = bolumler[i % len(bolumler)]
        ek = ekler[i % len(ekler)]
        b["metin"] = (b.get("metin") or "").rstrip() + " " + ek
        toplam += len(ek) + 1
        i += 1
    while toplam > 8450 and bolumler:
        en_uzun = max(bolumler, key=lambda b: len(b.get("metin") or ""))
        cs = _cumleler(en_uzun.get("metin"))
        if len(cs) <= 4:
            break
        toplam -= len(cs[-1]) + 1
        en_uzun["metin"] = " ".join(cs[:-1])
    return senaryo


def senaryo_yedek(konu, aci=""):
    """LLM yoksa deterministik 6 bolumlu belgesel metni (konuya ozgu giris/final)."""
    baslik = konu
    bolum_basliklari = [
        f"Giriş: {konu} Neden Şimdi Gündemde?",
        "Her Şey Nasıl Başladı?",
        "Perde Arkası: Bilinmeyenler ve Kanıtlar",
        "Uzmanlar Ne Söylüyor?",
        "Türkiye İçin Ne İfade Ediyor?",
        "Sonuç ve Gelecek: Sırada Ne Var?",
    ]
    govde = [
        f"Bugün gündeme oturan konu {konu}. İlk bakışta sıradan bir haber gibi görünse de arkasında çok daha derin bir hikâye yatıyor. Bu bölümde {aci or 'bu konunun bilinmeyen yönlerini'} birlikte inceleyeceğiz.",
        "Her büyük gelişmenin bir başlangıcı vardır. Bu hikâyenin kökleri, yıllar öncesine dayanan bir dizi olaya ve gözden kaçan ayrıntılara uzanıyor. O günleri anlamadan bugünü kavramak mümkün değil.",
        "Şimdi eldeki kanıtlara yakından bakıyoruz. Belgeler, açıklamalar ve sahadan gelen bilgiler üst üste konduğunda tablo giderek netleşiyor. Bazı sorular hâlâ cevapsız, bazıları ise sandığımızdan çok daha yakında.",
        "Konunun uzmanları farklı cephelerden bakıyor. Kimisi temkinli iyimser, kimisi ise temkinli şüpheci. Ortak nokta ise şu: Bu konu, üzerinde daha çok konuşulacak ve araştırılacak bir konu.",
        "Peki bu gelişme Türkiye için ne anlama geliyor? Günlük hayatımızdan bilimsel çalışmalara kadar uzanan etkileri var. Ülkemizde bu alanda yapılan çalışmalar ve atılan adımlar, geleceğin rotasını belirleyecek.",
        "Son sözü söylemek için henüz erken. Ancak bir gerçek var: {konu} artık sadece bir başlık değil, hepimizi ilgilendiren uzun soluklu bir hikâyenin parçası. Gelişmeleri birlikte takip etmeye devam edeceğiz.",
    ]
    ekler = [
        "Burada durup düşünmek gerekiyor: Ekranlarda gördüğümüz özetin arkasında, çoğu zaman fark edilmeyen onlarca katman var.",
        "Araştırmacıların titiz çalışması, bu katmanları tek tek açığa çıkarıyor ve her katman yeni bir soruyu doğuruyor.",
        "Hikâyenin kahramanları için bu yalnızca bir merak konusu değil; gündelik hayatlarını doğrudan etkileyen bir gerçeklik.",
        "Ve belki de en çarpıcı nokta şu: Bugün küçük bir ayrıntı gibi görünen bir detay, yarının büyük resmi içinde kilit rol oynayabilir.",
    ]
    bolumler = []
    for idx, (bt, gv) in enumerate(zip(bolum_basliklari, govde)):
        metin = gv.format(konu=konu) if "{konu}" in gv else gv
        j = 0
        while len(metin) < 1180:
            metin += " " + ekler[(idx + j) % len(ekler)]
            j += 1
        bolumler.append({"baslik": bt, "metin": metin})
    return _uzunluk_duzelt({"baslik": baslik, "bolumler": bolumler}, konu)


def llm_senaryo(konu, aci, env):
    """LLM zinciri (gemini-3.5-flash-lite -> Groq -> Cerebras) ile 6 bolumlu senaryo."""
    prompt = (
        "8 dakikayı aşan yatay belgesel için Türkçe anlatım senaryosu yaz. Konu: "
        f"{konu}. Açı: {aci or 'derin merak uyandıran, kanıt odaklı anlatım'}. "
        "Sadece JSON döndür: {\"baslik\":\"...\",\"bolumler\":[{\"baslik\":\"...\",\"metin\":\"...\"}]}. "
        "Tam 6 bölüm olsun; her bölüm metni yaklaşık 1200 karakter (toplam 7000-8500 karakter). "
        "Akıcı, sürükleyici, tekrar olmayan anlatım; siyaset yok, sansasyon yok."
    )
    import requests as _rq

    def _parse(metin):
        s, e = str(metin).find("{"), str(metin).rfind("}")
        d = json.loads(str(metin)[s:e + 1])
        if len(d.get("bolumler") or []) != 6:
            raise ValueError("6 bolum gerekli")
        return d

    key = (env.get("GEMINI_API_KEY") or "").strip()
    if key:
        try:
            r = _rq.post("https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent",
                         headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                         json={"contents": [{"parts": [{"text": prompt}]}],
                               "generationConfig": {"maxOutputTokens": 6000, "temperature": 0.8}}, timeout=300)
            r.raise_for_status()
            return _uzunluk_duzelt(_parse(r.json()["candidates"][0]["content"]["parts"][0]["text"]), konu)
        except Exception as e:
            print(f"  [belgesel-llm] Gemini atlandi: {e}", flush=True)
    key = (env.get("GROQ_API_KEY") or "").strip()
    if key:
        for model in (env.get("GROQ_MODEL") or "llama-3.3-70b-versatile", "llama-3.1-8b-instant"):
            try:
                r = _rq.post("https://api.groq.com/openai/v1/chat/completions",
                             headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                             json={"model": model, "messages": [{"role": "user", "content": prompt}],
                                   "temperature": 0.8, "max_tokens": 6000}, timeout=300)
                r.raise_for_status()
                return _uzunluk_duzelt(_parse(r.json()["choices"][0]["message"]["content"]), konu)
            except Exception as e:
                print(f"  [belgesel-llm] Groq/{model} atlandi: {e}", flush=True)
    key = (env.get("CEREBRAS_API_KEY") or "").strip()
    if key:
        try:
            r = _rq.post("https://api.cerebras.ai/v1/chat/completions",
                         headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                         json={"model": "llama-3.3-70b",
                               "messages": [{"role": "user", "content": prompt}],
                               "temperature": 0.8, "max_tokens": 6000}, timeout=300)
            r.raise_for_status()
            return _uzunluk_duzelt(_parse(r.json()["choices"][0]["message"]["content"]), konu)
        except Exception as e:
            print(f"  [belgesel-llm] Cerebras atlandi: {e}", flush=True)
    return None


def senaryo_uret(konu, aci="", env=None, llm_fn=None):
    env = env or ig.load_env()
    fn = llm_fn or (lambda: llm_senaryo(konu, aci, env))
    try:
        s = fn()
    except Exception:
        s = None
    if not s or len(s.get("bolumler") or []) != 6:
        print("Senaryo: LLM zinciri yetersiz, deterministik yedege dusuluyor.", flush=True)
        s = senaryo_yedek(konu, aci)
    return s


# ---------------- ses ----------------
def _wav_oku(yol):
    import numpy as np
    with wave.open(yol, "rb") as wf:
        data = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        return data, wf.getframerate()


def _wav_yaz(yol, veri, sr=SR):
    import numpy as np
    with wave.open(yol, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes((__import__("numpy").clip(veri, -1, 1) * 32767).astype("<i2").tobytes())


def _crossfade_birlestir(wavlar, ms=15):
    """Parcalari 15 ms mikro crossfade ile birlestirir (ton kaymasi/dikisti olmaz)."""
    import numpy as np
    if not wavlar:
        return np.zeros(1, dtype=np.float32)
    n = int(ms / 1000 * SR)
    sonuc = wavlar[0].astype(np.float32)
    for v in wavlar[1:]:
        v = v.astype(np.float32)
        if n <= 0 or len(sonuc) < n or len(v) < n:
            sonuc = np.concatenate([sonuc, v])
            continue
        ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)
        karm = sonuc[-n:] * (1 - ramp) + v[:n] * ramp
        sonuc = np.concatenate([sonuc[:-n], karm, v[n:]])
    return sonuc


class _KotaHatasi(RuntimeError):
    pass


def _parcala(metin):
    parcalar, cur = [], ""
    for c in _cumleler(metin):
        if len(cur) + len(c) > 700 and cur:
            parcalar.append(cur)
            cur = c
        else:
            cur = (cur + " " + c).strip()
    if cur:
        parcalar.append(cur)
    return parcalar


def _eleven_kota(env):
    """Kalan ElevenLabs karakter kotasi; alinamazsa None (normal akis denenir)."""
    key = (env.get("ELEVENLABS_API_KEY") or "").strip()
    if not key:
        return None
    try:
        import requests as _rq
        r = _rq.get("https://api.elevenlabs.io/v1/user/subscription",
                    headers={"xi-api-key": key}, timeout=60)
        r.raise_for_status()
        j = r.json()
        return max(0, int(j.get("character_limit") or 0) - int(j.get("character_usage") or 0))
    except Exception as e:
        print(f"  [tts] ElevenLabs kota kontrolu atlandi: {e}", flush=True)
        return None


def _edge_parca_wav(metin_parca, wavp, tmpdir, idx):
    """Ucretsiz edge-tts (tr-TR-AhmetNeural) ile tek parcayi wav'a cevirir."""
    import asyncio
    import subprocess
    mp3 = os.path.join(tmpdir, f"e{idx}.mp3")

    async def _uret():
        import edge_tts
        await edge_tts.Communicate(metin_parca, "tr-TR-AhmetNeural").save(mp3)
    asyncio.run(_uret())
    subprocess.run([_ffmpeg(), "-y", "-v", "error", "-i", mp3, "-ar", str(SR), "-ac", "1", wavp], check=True)
    veri, _sr = _wav_oku(wavp)
    return veri


def _kota_hatasi_mi(e):
    s = str(e)
    return "401" in s or "429" in s or "quota" in s.lower() or "insufficient" in s.lower() \
        or "character_limit" in s.lower()


def tts_bolum(metin, cikti_wav, env):
    """ElevenLabs ile bolum seslendirir (cumle bazli parcalar -> tek wav)."""
    import subprocess
    import requests as _rq
    import numpy as np
    key = (env.get("ELEVENLABS_API_KEY") or "").strip()
    use_edge = not key  # anahtar yoksa dogrudan ucretsiz edge-tts (uretim kesilmez)
    ses_id = (env.get("BELGESEL_VOICE_ID") or env.get("ELEVENLABS_VOICE_ID") or "").strip()
    if not ses_id and not use_edge:
        try:
            ses_id = (((ig.load_state().get("sesler") or {}).get("dis_ses") or {}).get("id") or "").strip()
        except Exception:
            ses_id = ""
    if not ses_id and not use_edge:
        print("  [tts] Anlatici ses ID yok; edge-tts'e geciliyor.", flush=True)
        use_edge = True
    parcalar = _parcala(metin)
    if not use_edge:
        _kalan = _eleven_kota(env)
        if _kalan is not None and _kalan < len(metin) + 1000:
            print(f"  [tts] ElevenLabs kota yetersiz (kalan {_kalan}); edge-tts'e geciliyor.", flush=True)
            use_edge = True
    tmpdir = cikti_wav + ".parcalar"
    os.makedirs(tmpdir, exist_ok=True)
    wavlar = []
    for i, p in enumerate(parcalar):
        if use_edge:
            wavlar.append(_edge_parca_wav(p, os.path.join(tmpdir, f"e{i}.wav"), tmpdir, i))
            continue
        mp3 = os.path.join(tmpdir, f"p{i}.mp3")
        wavp = os.path.join(tmpdir, f"p{i}.wav")
        # Ton devamliligi: onceki/sonraki parca baglami (previous_text/next_text)
        govde = {"text": p, "model_id": "eleven_multilingual_v2",
                 "voice_settings": {"stability": 0.45, "similarity_boost": 0.78,
                                    "style": 0.35, "use_speaker_boost": True, "speed": 0.94}}
        if i > 0:
            govde["previous_text"] = parcalar[i - 1][-500:]
        if i + 1 < len(parcalar):
            govde["next_text"] = parcalar[i + 1][:500]
        try:
            r = _rq.post(f"https://api.elevenlabs.io/v1/text-to-speech/{ses_id}?output_format=mp3_44100_128",
                         headers={"xi-api-key": key, "Content-Type": "application/json"},
                         json=govde, timeout=300)
            r.raise_for_status()
        except Exception as e:
            if _kota_hatasi_mi(e):
                print(f"  [tts] ElevenLabs kota/401/429 hatasi ({e}); kalan parcalar edge-tts ile uretilecek.", flush=True)
                use_edge = True
                wavlar.append(_edge_parca_wav(p, os.path.join(tmpdir, f"e{i}.wav"), tmpdir, i))
                continue
            raise
        open(mp3, "wb").write(r.content)
        subprocess.run([_ffmpeg(), "-y", "-v", "error", "-i", mp3, "-ar", str(SR), "-ac", "1", wavp], check=True)
        veri, _ = _wav_oku(wavp)
        wavlar.append(veri)
    _wav_yaz(cikti_wav, _crossfade_birlestir(wavlar, ms=15))
    return cikti_wav


def _ambiyans(total_sn):
    """Sinematik fon: yumusak akor pedi + dusuk gurultu (numpy ile sentez)."""
    import numpy as np
    n = int(total_sn * SR)
    t = np.arange(n, dtype=np.float32) / SR
    akorlar = [(110.0, 165.0, 220.0), (87.3, 130.8, 174.6), (98.0, 146.8, 196.0), (110.0, 164.8, 220.0)]
    seg = int(18 * SR)
    yavas = np.zeros(n, dtype=np.float32)
    for si in range(int(math.ceil(n / max(seg, 1)))):
        a, b = si * seg, min(n, (si + 1) * seg)
        f1, f2, f3 = akorlar[si % len(akorlar)]
        tt = t[a:b]
        zarf = np.clip(np.sin(np.pi * np.clip((tt - tt[0]) / 18.0, 0, 1)), 0, None) ** 1.5
        yavas[a:b] = (np.sin(2 * np.pi * f1 * tt) * 0.5 + np.sin(2 * np.pi * f2 * tt) * 0.3
                      + np.sin(2 * np.pi * f3 * tt) * 0.2) * zarf
    rng = np.random.default_rng(7)
    gurultu = rng.normal(0, 1, n).astype(np.float32)
    gurultu = np.convolve(gurultu, np.ones(180) / 180, mode="same").astype(np.float32)
    return (yavas * 0.8 + gurultu * 0.35).astype(np.float32)


def karisimi_uret(bolum_wavlari, cikti_wav):
    """Anlatici + ducking'li muzik; sureyi 8:10+ garantiler. Donus: (sure, baslangiclar)."""
    import numpy as np
    parcalar = []
    for p in bolum_wavlari:
        v, _ = _wav_oku(p)
        parcalar.append(v)
    bosluk0 = 1.2
    toplam0 = sum(len(p) / SR for p in parcalar) + bosluk0 * (len(parcalar) - 1)
    bosluk = bosluk0
    if toplam0 < HEDEF_MIN_SN and len(parcalar) > 1:
        bosluk = bosluk0 + (HEDEF_MIN_SN - toplam0) / (len(parcalar) - 1)
    sessiz = np.zeros(int(bosluk * SR), dtype=np.float32)
    konusma = np.zeros(int(toplam0 * SR) + int(bosluk * SR) * max(0, len(parcalar) - 1), dtype=np.float32)
    baslangiclar, pos = [], 0
    for i, v in enumerate(parcalar):
        baslangiclar.append(pos / SR)
        konusma[pos:pos + len(v)] += v
        pos += len(v)
        if i < len(parcalar) - 1:
            pos += len(sessiz)
    konusma = konusma[:pos]
    toplam = len(konusma) / SR
    if toplam < MIN_SURE_SN:
        konusma = np.concatenate([konusma, np.zeros(int((MIN_SURE_SN - toplam + 1.0) * SR), dtype=np.float32)])
        toplam = len(konusma) / SR
    # sidechain ducking: konusma zarfina gore ambiyans kisilir (konusmada ~-24 dB)
    blk = 1024
    nb = int(math.ceil(len(konusma) / blk))
    pad = np.pad(np.abs(konusma), (0, nb * blk - len(konusma)))
    rms_blk = np.sqrt((pad.reshape(nb, blk) ** 2).mean(axis=1))
    ker = np.ones(9) / 9
    rms_s = np.convolve(np.pad(rms_blk, (4, 4), mode="edge"), ker, mode="valid")
    ref = float(np.percentile(rms_s[rms_s > 1e-4], 95)) if np.any(rms_s > 1e-4) else 1.0
    env = np.interp(np.linspace(0, nb - 1, len(konusma)), np.arange(nb),
                    np.clip(rms_s / max(ref, 1e-6), 0, 1)).astype(np.float32)
    amb = _ambiyans(toplam)
    amb = amb[:len(konusma)]
    amb_rms = float(np.sqrt((amb ** 2).mean())) or 1.0
    amb = amb * (float(ref) * 0.12 / amb_rms) * (1.0 - 0.475 * env)
    track = np.tanh((konusma + amb) * 1.05) * 0.95
    rms0 = float(np.sqrt((track ** 2).mean())) or 1.0
    gain = min(3.2, 10 ** ((-14.0 - 20 * math.log10(rms0)) / 20))
    track = np.tanh(track * gain) * 0.89  # -1 dB tepe tavani, -14 LUFS hedefi
    _wav_yaz(cikti_wav, track)
    print(f"Miks: sure={toplam:.1f}sn bolum_baslangic={[round(x, 1) for x in baslangiclar]} gain=x{gain:.2f}", flush=True)
    return toplam, baslangiclar


# ---------------- gorsel ----------------
_SAHNE_MEKANLARI = [
    "aerial view of a misty coastline at dawn", "macro close-up of laboratory instruments and glassware",
    "surreal dreamscape with a floating staircase into clouds", "historical archive library with towering shelves",
    "wide cinematic shot of a mountain observatory under stars", "underwater deep-sea scene with god rays",
    "aerial drone over desert ruins and caravan tracks", "macro visualization of neural synapses firing",
    "night city timelapse with light trails from above", "drone flight over forest canopy in morning fog",
    "particle accelerator tunnel interior, symmetrical perspective", "ancient manuscript close-up by candlelight",
    "surreal endless corridor of doors in a dream", "top-down historical map table in an archive room",
    "aerial view of glacier calving into the ocean", "radio telescope array at dusk, aerial shot",
    "underground cave river lit by a single flashlight beam", "abandoned sanatorium corridor, peeling walls, window light",
    "arctic research station exterior in a blizzard", "futuristic laboratory interior with neon devices",
    "aerial golden-hour view of an ancient temple complex", "research vessel deck during an ocean storm",
    "snowy forest cabin window with warm light inside", "space station cupola window overlooking Earth",
    "macro volcanic crater lake with rising steam", "desert night sky with the Milky Way, long exposure",
]
_SAHNE_ACILARI = [
    "aerial view", "macro close-up", "surreal dreamscape composition", "historical archive photography",
    "wide cinematic establishing shot", "top-down flat lay", "low-angle hero shot", "drone tracking shot",
    "symmetrical corridor composition", "extreme close-up detail", "panoramic vista", "over-the-shoulder desk view",
    "long-exposure night shot", "golden-hour silhouette composition",
]


def sahne_promptlari(senaryo, konu):
    """Her sahneye OZEL metin cumlesi + farkli mekan/aci + benzersiz seed.

    Sabit karakter/oda tekrarı yok: her kare bolum metninden farkli bir cumleyi
    gorsellestirir, mekan ve kamera acisi sahne numarasina gore degisir.
    """
    prompts = []
    global_idx = 0
    for bi, b in enumerate(senaryo.get("bolumler") or []):
        cumleler = _cumleler(b.get("metin")) or [""]
        adet = SAHNE_DAGILIM[bi] if bi < len(SAHNE_DAGILIM) else 4
        for si in range(adet):
            # bolum metninden sahneye ozel farkli cumle sec (yayilmis aralik)
            ci = int(si * max(len(cumleler) - 1, 0) / max(adet - 1, 1)) if adet > 1 else 0
            cumle = cumleler[min(ci, len(cumleler) - 1)][:170]
            mekan = _SAHNE_MEKANLARI[global_idx % len(_SAHNE_MEKANLARI)]
            aci = _SAHNE_ACILARI[(global_idx * 5) % len(_SAHNE_ACILARI)]
            seed = 1000 + global_idx * 137 + bi * 17
            prompts.append({
                "bolum": bi, "sira": si, "seed": seed, "mekan": mekan, "aci": aci,
                "prompt": (
                    f"Cinematic documentary still about {konu}. Unique scene #{global_idx + 1}: {mekan}. "
                    f"Camera: {aci}. Chapter: {b.get('baslik')}. Visual beat from narration: {cumle}. "
                    "Photorealistic, dramatic natural light, rich detail, completely different composition "
                    "from every other scene, no text, no letters, no watermark, "
                    "no people close-up faces, wide establishing composition")})
            global_idx += 1
    return prompts


def gorsel_uret(prompt, cikti, env, seed=None, force=False):
    """Gemini (16:9) -> Pollinations (1920x1080, seed'li) -> degrade yedek ile gorsel."""
    if not force and os.path.exists(cikti) and os.path.getsize(cikti) > 8000:
        return cikti
    os.makedirs(os.path.dirname(cikti), exist_ok=True)
    sys.path.insert(0, os.path.join(HERE, "src"))
    try:
        import gemini_bg as gb
        key = (env.get("GEMINI_API_KEY") or "").strip()
        if key and not _GEMINI_429["var"]:
            try:
                _p2 = f"{prompt}, unique composition variation seed {seed}" if seed else prompt
                data, _src = gb.gen_gemini(key, _p2, "gemini-3-pro-image", "16:9")
                gb.save_bytes(data, os.path.join(os.path.dirname(cikti), "_g"))  # dogrula
                open(cikti, "wb").write(data)
                return cikti
            except Exception as e:
                print(f"  [gorsel] Gemini atlandi: {e}", flush=True)
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e) or "Too Many Requests" in str(e):
                    _GEMINI_429["var"] = True
                    print("  [gorsel] Gemini 429 alindi; kalan sahneler dogrudan Pollinations ile uretilecek.", flush=True)
        elif _GEMINI_429["var"]:
            print("  [gorsel] Gemini 429 kilidi aktif; Pollinations'a geciliyor.", flush=True)
        data, _src = gb.gen_pollinations(prompt, width=1920, height=1080, seed=seed)
        open(cikti, "wb").write(data)
        return cikti
    except Exception as e:
        print(f"  [gorsel] uretim basarisiz, degrade yedek: {e}", flush=True)
    # Son care: degrade + vinyet cizimi (asla cokmez)
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (1920, 1080))
    px = img.load()
    import random as _rnd
    rng = _rnd.Random(42)
    ust = (18, 28, 48)
    alt = (214, 154, 74)
    for y in range(1080):
        oran = y / 1080
        c = tuple(int(ust[i] + (alt[i] - ust[i]) * oran) for i in range(3))
        for x in range(0, 1920, 24):
            px[x, y] = c
    d = ImageDraw.Draw(img, "RGBA")
    for _ in range(26):
        x, y, rr = rng.randint(0, 1920), rng.randint(0, 1080), rng.randint(30, 160)
        d.ellipse([x - rr, y - rr // 2, x + rr, y + rr // 2], fill=(255, 190, 90, 26))
    img.save(cikti, quality=90)
    return cikti


def _font(boyut, kalin=True):
    from PIL import ImageFont
    ad = "Montserrat-ExtraBold.ttf" if kalin else "Montserrat-Bold.ttf"
    p = os.path.join(HERE, "assets", "fonts", ad)
    if os.path.exists(p):
        return ImageFont.truetype(p, boyut)
    return ImageFont.load_default()


def kapak_uret(baslik, prompt, cikti, env):
    """16:9 YouTube kapagi: dramatik gorsel + buyuk CTR basligi (1280x720)."""
    ham = cikti + ".ham.jpg"
    gorsel_uret(prompt, ham, env)
    from PIL import Image, ImageDraw, ImageFilter
    img = Image.open(ham).convert("RGB").resize((1280, 720), Image.LANCZOS)
    karanlik = Image.new("RGB", (1280, 720), (0, 0, 0))
    img = Image.blend(img, karanlik, 0.25)
    d = ImageDraw.Draw(img)
    # alt degrade bant
    for y in range(430, 720):
        oran = (y - 430) / 290
        d.line([(0, y), (1280, y)], fill=tuple(int(0 + (8 - 0) * oran) for _ in range(3)))
    kelimeler = str(baslik or "").split()
    satirlar, cur, f = [], "", _font(64)
    for w in kelimeler:
        deneme = (cur + " " + w).strip()
        if d.textlength(deneme, font=f) <= 1140 or not cur:
            cur = deneme
        else:
            satirlar.append(cur)
            cur = w
    if cur:
        satirlar.append(cur)
    satirlar = satirlar[:3]
    y = 720 - 40 - len(satirlar) * 78
    for s in satirlar:
        d.text((48, y), s.upper(), fill=(255, 255, 255), font=f,
               stroke_width=7, stroke_fill=(0, 0, 0))
        y += 78
    d.rounded_rectangle([0, 0, 1280, 64], radius=0, fill=(178, 34, 34))
    d.text((48, 32), "BELGESEL", fill=(255, 255, 255), font=_font(36), anchor="lm")
    img.save(cikti, quality=92)
    return cikti


# ---------------- kurgu ----------------
def _kare_temel(buyuk_img, t_rel, dur):
    """Yavas belgesel kamerasi: genis plandan yavas push-in + yatay pan."""
    from PIL import Image
    bw, bh = buyuk_img.size
    u = min(1.0, max(0.0, t_rel / max(dur, 0.01)))
    zoom = 0.88 + 0.2 * u
    ww, hh = int(1920 / zoom * 1.11), int(1080 / zoom * 1.11)
    ww, hh = min(ww, bw), min(hh, bh)
    x0 = int((bw - ww) * (0.5 + 0.18 * (u - 0.5)))
    y0 = int((bh - hh) * 0.5)
    x0 = max(0, min(bw - ww, x0))
    y0 = max(0, min(bh - hh, y0))
    return buyuk_img.crop((x0, y0, x0 + ww, y0 + hh)).resize((1920, 1080), Image.LANCZOS).convert("RGBA")


def _kare_ciz(buyuk_img, t_rel, dur, bolum_kart=None, altbant=None):
    from PIL import Image, ImageDraw
    kare = _kare_temel(buyuk_img, t_rel, dur)
    d = ImageDraw.Draw(kare, "RGBA")
    if bolum_kart:
        # bolum baslik karti (ilk ~2,8 sn): koyu panel + buyuk baslik
        d.rounded_rectangle([90, 120, 1250, 330], radius=24, fill=(6, 10, 18, 185),
                            outline=(255, 255, 255, 120), width=3)
        d.text((140, 175), bolum_kart.get("bolum", ""), fill=(255, 205, 90, 255), font=_font(34), anchor="la")
        d.text((140, 225), str(bolum_kart.get("baslik", ""))[:60], fill=(255, 255, 255, 255), font=_font(52), anchor="la")
    if altbant:
        y0 = 1080 - 118
        d.rounded_rectangle([0, y0, 1920, 1080], radius=0, fill=(5, 8, 14, 170))
        d.rectangle([0, y0, 14, 1080], fill=(214, 154, 74, 255))
        d.text((42, y0 + 26), altbant.get("baslik", ""), fill=(255, 255, 255, 255), font=_font(38), anchor="la")
        d.text((42, y0 + 76), altbant.get("alt", ""), fill=(210, 220, 235, 255), font=_font(27, False), anchor="la")
    return kare


def video_renderle(sahneeler, bolum_baslangiclar, bolum_basliklari, mix_wav, cikti_mp4):
    """sahneier: [(yol, baslangic, bitis, bolum_idx)] -> 1920x1080 30fps MP4."""
    import subprocess
    from PIL import Image
    buyukler = []
    for yol, _a, _b, _bi in sahneeler:
        im = Image.open(yol).convert("RGB")
        # 1.11x buyutulmus kaynak (kamera hareket payi)
        buyukler.append(im.resize((2132, 1200), Image.LANCZOS))
    toplam = sahneeler[-1][2] if sahneeler else 0
    cmd = [_ffmpeg(), "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"1920x1080", "-r", str(FPS), "-i", "-", "-i", mix_wav,
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", cikti_mp4]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    n = int(toplam * FPS)
    for f in range(n):
        t = f / FPS
        idx = 0
        for i, (_y, a, b, _bi) in enumerate(sahneeler):
            if a <= t < b:
                idx = i
                break
        else:
            idx = len(sahneeler) - 1
        yol, a, b, bi = sahneeler[idx]
        rel = t - a
        dur = max(b - a, 0.01)
        kart = None
        altbant = None
        bolum_bas = bolum_baslangiclar[bi] if bi < len(bolum_baslangiclar) else a
        if rel < 2.8 and abs(a - bolum_bas) < 0.05:
            kart = {"bolum": f"BÖLÜM {bi + 1}", "baslik": bolum_basliklari[bi]}
        if abs(a - bolum_bas) < 0.05 and 2.8 <= rel < 7.0:
            altbant = {"baslik": bolum_basliklari[bi], "alt": "KAYIP FREKANS BELGESEL"}
        kare = _kare_ciz(buyukler[idx], rel, dur, kart, altbant)
        if rel < 0.5 and idx > 0:
            onceki = _kare_temel(buyukler[idx - 1], max(sahneeler[idx - 1][2] - sahneeler[idx - 1][1] - 0.01, 0),
                                 max(sahneeler[idx - 1][2] - sahneeler[idx - 1][1], 0.01))
            alpha = min(1.0, rel / 0.5)
            kare = Image.blend(onceki, kare, alpha)
        proc.stdin.write(kare.convert("RGB").tobytes())
        if f % 900 == 0:
            print(f"belgesel render kare {f}/{n} t={t:.0f}sn", flush=True)
    proc.stdin.close()
    proc.wait()
    return cikti_mp4


def aciklama_kur(baslik, konu, bolum_basliklari, baslangiclar):
    satirlar = [f"{baslik} — {konu}", "",
                "8 dakikayı aşan yatay belgesel anlatımı. Bölümler:",
                ""]
    for i, (b, bas) in enumerate(zip(bolum_basliklari, baslangiclar), 1):
        dk = int(bas // 60)
        sn = int(bas % 60)
        satirlar.append(f"{dk:02d}:{sn:02d} Bölüm {i}: {b}")
    satirlar += ["", "#belgesel #turkiye #bilim #tarih #kesif"]
    return "\n".join(satirlar)


# ---------------- ana akis ----------------
def _telegram_bildir(env, kapak, baslik, url):
    """Yayinlanan belgeseli Telegram'a kapak + canli link ile bildirir (best-effort)."""
    token = (env.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat = (env.get("TELEGRAM_CHAT_ID") or env.get("TELEGRAM_ADMIN_ID") or "").strip()
    if not token or not chat:
        return False
    try:
        import requests as _rq
        metin = f"Belgesel yayınlandı: {baslik}\n{url}"
        if kapak and os.path.exists(kapak):
            with open(kapak, "rb") as f:
                r = _rq.post(f"https://api.telegram.org/bot{token}/sendPhoto",
                             data={"chat_id": chat, "caption": metin},
                             files={"photo": (os.path.basename(kapak), f, "image/jpeg")}, timeout=120)
        else:
            r = _rq.post(f"https://api.telegram.org/bot{token}/sendMessage",
                         json={"chat_id": chat, "text": metin}, timeout=60)
        r.raise_for_status()
        print("Telegram bildirimi gonderildi.", flush=True)
        return True
    except Exception as e:
        print(f"UYARI: Telegram bildirimi basarisiz: {e}", flush=True)
        return False


def belgesel_uret(konu=None, aci="", kategori="", yukle=False, dry_run=False, env=None):
    env = env or ig.load_env()
    if not konu:
        secim = trend.konu_sec(env=env, kaydet=False)
        konu, aci, kategori = secim["konu"], secim.get("aci", ""), secim.get("kategori", "")
        print(f"Trend konusu secildi: {konu} [{kategori}]", flush=True)
    if dry_run:
        senaryo = senaryo_yedek(konu, aci)
    else:
        senaryo = senaryo_uret(konu, aci, env)
    baslik = senaryo.get("baslik") or konu
    slug = slugify(baslik)
    klasor = os.path.join(HERE, "assets", "belgesel", slug)
    os.makedirs(klasor, exist_ok=True)
    toplam_karakter = sum(len(b.get("metin") or "") for b in senaryo.get("bolumler") or [])
    promptlar = sahne_promptlari(senaryo, konu)
    plan = {"konu": konu, "baslik": baslik, "slug": slug, "kategori": kategori,
            "bolumler": [b.get("baslik") for b in senaryo.get("bolumler") or []],
            "karakter": toplam_karakter, "sahne_sayisi": len(promptlar),
            "tahmini_sure_sn": round(toplam_karakter / 13.3, 1)}
    if dry_run:
        plan["dry_run"] = True
        plan["senaryo"] = senaryo
        return plan
    # Ses + miks (8:10+ garantili)
    bolum_wavlari = []
    for i, b in enumerate(senaryo.get("bolumler") or []):
        wp = os.path.join(klasor, f"bolum{i + 1}.wav")
        if not os.path.exists(wp):
            tts_bolum(b.get("metin") or "", wp, env)
        bolum_wavlari.append(wp)
    mix_wav = os.path.join(klasor, "miks.wav")
    toplam_sn, baslangiclar = karisimi_uret(bolum_wavlari, mix_wav)
    trend.gecmise_kaydet(konu, baslik, kategori)
    # Sahneler
    sahne_yollari = []
    for i, p in enumerate(promptlar):
        yol = os.path.join(klasor, f"sahne_{i + 1:02d}.jpg")
        gorsel_uret(p["prompt"], yol, env, seed=p.get("seed"))
        sahne_yollari.append((yol, p["bolum"]))
    # Zamanlanmis sahne listesi
    sahneeler = []
    sayac = {}
    for yol, bi in sahne_yollari:
        adet = SAHNE_DAGILIM[bi]
        bs = baslangiclar[bi]
        be = baslangiclar[bi + 1] if bi + 1 < len(baslangiclar) else toplam_sn
        k = sayac.get(bi, 0)
        a = bs + (be - bs) * k / adet
        b2 = bs + (be - bs) * (k + 1) / adet
        sahneeler.append((yol, round(a, 3), round(min(b2, toplam_sn), 3), bi))
        sayac[bi] = k + 1
    # Kapak
    kapak = os.path.join(klasor, "kapak_16x9.jpg")
    kapak_uret(baslik, promptlar[0]["prompt"] + ", dramatic hero image, high contrast",
               kapak, env)
    # Video
    mp4 = os.path.join(klasor, "belgesel.mp4")
    bolum_basliklari = [b.get("baslik") or "" for b in senaryo.get("bolumler") or []]
    video_renderle(sahneeler, baslangiclar, bolum_basliklari, mix_wav, mp4)
    aciklama = aciklama_kur(baslik, konu, bolum_basliklari, baslangiclar)
    sonuc_detay = {**plan, "mp4": mp4, "kapak": kapak, "aciklama": aciklama,
                   "sure_sn": round(toplam_sn, 1), "bolum_baslangiclar": [round(x, 1) for x in baslangiclar]}
    if yukle:
        sys.path.insert(0, HERE)
        import youtube_yukleyici as yt
        sonuc_detay["yayin"] = yt.yukle_uzun(mp4, baslik, aciklama, thumbnail_path=kapak)
        if (sonuc_detay["yayin"] or {}).get("durum") == "yuklendi":
            sonuc_detay["telegram_bildirimi"] = _telegram_bildir(
                env, kapak, baslik, sonuc_detay["yayin"].get("url") or "")
    return sonuc_detay


def main(argv=None):
    ap = argparse.ArgumentParser(description="16:9 uzun format belgesel uretici")
    ap.add_argument("--konu", default=None, help="Konu verilmezse trend arastirmaci secer")
    ap.add_argument("--dry-run", action="store_true", help="Sadece senaryo+plan (dis cagri yok)")
    ap.add_argument("--yukle", action="store_true", help="Uretim sonrasi YouTube uzun video yukle")
    args = ap.parse_args(argv)
    sonuc = belgesel_uret(konu=args.konu, yukle=args.yukle, dry_run=args.dry_run)
    if args.dry_run:
        print(json.dumps({k: v for k, v in sonuc.items() if k != "senaryo"}, ensure_ascii=False, indent=2))
    else:
        print(json.dumps({k: v for k, v in sonuc.items() if k != "senaryo"}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
