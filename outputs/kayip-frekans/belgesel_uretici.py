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
SAHNE_DAGILIM = [8, 8, 8, 8, 8, 8]  # 6 bolum, toplam 48 sahne (sahne basina ~11 sn)
_GEMINI_429 = {"var": False}  # ilk 429'dan sonra kalan sahnelerde Gemini denenmez (hiz korumasi)


def _ffmpeg():
    import shutil
    return shutil.which("ffmpeg") or "ffmpeg"


def _temiz_baslik(baslik):
    """Basliktan teknik eki sondajlari temizler: (Yeni Kurgu), (Test), v2 vb. asla baslikta kalmaz."""
    t = str(baslik or "").strip()
    for _ in range(3):
        t2 = re.sub(r"\s*[\(\[]\s*(yeni kurgu|test|deneme|teknik|revize|final|v\d+)[^)\]]*[\)\]]\s*$",
                    "", t, flags=re.IGNORECASE).strip().rstrip("|-–—").strip()
        if t2 == t:
            break
        t = t2
    return t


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


def _dinamik_bolum_basliklari(konu):
    """Konuya birebir bagli 6 bolum basligi (sabit sablon yok)."""
    kav = _anahtar_kavramlar(konu, 4)
    k1 = kav[0] if kav else str(konu).split()[0]
    k2 = kav[1] if len(kav) > 1 else k1
    return [
        f"{konu} Merakı: Bilinmeyene Açılan Kapı",
        f"{k1} Hikâyesi Nasıl Başladı?",
        f"Perde Arkası: {k2} Kanıtları ve {k1}",
        f"Uzmanlar {k1} Hakkında Ne Diyor?",
        f"{k1} Hayatımızı Nasıl Etkileyecek?",
        f"{konu}: Sırada Ne Var?",
    ]


def senaryo_yedek(konu, aci=""):
    """LLM yoksa deterministik 6 bolumlu belgesel metni (konuya ozgu basliklar/giris/final)."""
    baslik = konu
    bolum_basliklari = _dinamik_bolum_basliklari(konu)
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
        "KRİTİK: 6 bölüm başlığının TAMAMINI doğrudan bu konuya ve bölüm içeriğine özel, birbirinden "
        "farklı merak uyandıran başlıklar olarak yaz; sabit/genel şablon başlık (ör. 'Türkiye İçin Ne "
        "İfade Ediyor?') KESİNLİKLE kullanma. "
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
    env = env if isinstance(env, dict) else ig.load_env()
    fn = llm_fn or (lambda: llm_senaryo(konu, aci, env))
    try:
        s = fn()
    except Exception:
        s = None
    if not s or len(s.get("bolumler") or []) != 6:
        print("Senaryo: LLM zinciri yetersiz, deterministik yedege dusuluyor.", flush=True)
        s = senaryo_yedek(konu, aci)
    # Baslik kilidi: sabit/sablon veya tekrarli basliklar konuya ozgu basliklarla degisir.
    _sabit = ("türkiye için ne ifade ediyor", "her şey nasıl başladı", "perde arkası: bilinmeyenler",
              "sonuç ve gelecek", "uzmanlar ne söylüyor")
    _dinamik = _dinamik_bolum_basliklari(konu)
    _gorulen = set()
    for _i, _b in enumerate(s.get("bolumler") or []):
        _bt = str(_b.get("baslik") or "").strip()
        _bt_norm = _bt.replace("İ", "i").replace("I", "ı").lower()  # Turkce I/İ tuzagi
        if (not _bt or _bt_norm in _gorulen or any(x in _bt_norm for x in _sabit)) and _i < len(_dinamik):
            _b["baslik"] = _dinamik[_i]
            _bt = _b["baslik"]
            _bt_norm = _bt.replace("İ", "i").replace("I", "ı").lower()
        _gorulen.add(_bt_norm)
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
    # Kota korumasi: haftalik belgesellerde dogrudan edge-tts; ElevenLabs yalnizca
    # BELGESEL_ELEVEN=1 acikca verilirse kullanilir (kota gunluk dizilere saklanir).
    use_edge = not key or str(env.get("BELGESEL_ELEVEN") or "").strip() != "1"
    if use_edge:
        print("  [tts] Haftalik belgesel: edge-tts tr-TR-AhmetNeural (ElevenLabs kotasi korunuyor).", flush=True)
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
_DUR_KELIMELER = {
    "ve", "bir", "bu", "da", "de", "ki", "için", "çok", "gibi", "sonra", "önce", "kadar",
    "daha", "olan", "olarak", "ise", "ne", "her", "şey", "şeyi", "ama", "fakat", "çünkü",
    "ile", "tarafından", "yüzden", "rağmen", "kendi", "kendini", "insanlar", "insanın",
    "the", "and", "with", "from", "that", "this",
}
_SAHNE_ACILARI = [
    "aerial view", "macro close-up", "surreal dreamscape composition", "historical archive photography",
    "wide cinematic establishing shot", "top-down flat lay", "low-angle hero shot", "drone tracking shot",
    "symmetrical corridor composition", "extreme close-up detail", "panoramic vista", "over-the-shoulder desk view",
    "long-exposure night shot", "golden-hour silhouette composition",
]


def _anahtar_kavramlar(cumle, ust_sinir=5):
    """Cumleden gorsel anahtar kavramlari cikarir (stopword'ler elenir)."""
    kelimeler = re.findall(r"[A-Za-zÇÖÜĞŞİıçöüğş]+", str(cumle or ""))
    gorulen, out = set(), []
    for w in kelimeler:
        lw = w.lower()
        if len(lw) < 4 or lw in _DUR_KELIMELER or lw in gorulen:
            continue
        gorulen.add(lw)
        out.append(w)
        if len(out) >= ust_sinir:
            break
    return out


def sahne_promptlari(senaryo, konu):
    """Her sahne dogrudan o sahnedeki anlatim cumlesine/kavramlarina baglidir.

    Rastgele mekan listesi yok: prompt, sahnenin cumlesi + anahtar kavramlari +
    konudan turetilir; kamera acisi sahneye gore doner, seed benzersizdir.
    Toplam 48 sahne (bolum basina 8; sahne basina ~11 sn, surekli zoom/pan).
    """
    prompts = []
    global_idx = 0
    for bi, b in enumerate(senaryo.get("bolumler") or []):
        cumleler = _cumleler(b.get("metin")) or [""]
        adet = SAHNE_DAGILIM[bi] if bi < len(SAHNE_DAGILIM) else 8
        for si in range(adet):
            ci = int(si * max(len(cumleler) - 1, 0) / max(adet - 1, 1)) if adet > 1 else 0
            cumle = cumleler[min(ci, len(cumleler) - 1)]
            kavramlar = ", ".join(_anahtar_kavramlar(cumle)) or konu
            aci = _SAHNE_ACILARI[(global_idx * 5) % len(_SAHNE_ACILARI)]
            seed = 2000 + global_idx * 137 + bi * 17
            prompts.append({
                "bolum": bi, "sira": si, "seed": seed, "aci": aci, "kavramlar": kavramlar,
                "prompt": (
                    f"Cinematic documentary still directly visualizing this narration moment about {konu}: "
                    f"\"{cumle[:180]}\". Key visuals to include: {kavramlar}. "
                    f"Camera: {aci}. Chapter: {b.get('baslik')}. "
                    "Photorealistic, dramatic natural light, rich detail, subject-true composition "
                    "derived only from the sentence above, no unrelated locations, "
                    "no text, no letters, no watermark, no captions")})
            global_idx += 1
    return prompts


def _gorseli_kaydet(data, cikti):
    """Gorsel uretim donusunu guvenli bicimde dosyaya kaydeder.

    bytes/bytearray, str (dosya yolu veya http URL), dict, PIL.Image ve
    numpy.ndarray donuslerinin tamami desteklenir; hicbiri '.get' hatasi
    vermez. Donus: kaydedilen yol.
    """
    import shutil
    if data is None:
        raise ValueError("gorsel donusu None")
    if isinstance(data, dict):
        for _k in ("data", "bytes", "content", "image", "url", "path", "file"):
            if data.get(_k) is not None:
                return _gorseli_kaydet(data[_k], cikti)
        raise ValueError(f"gorsel dict icinde bilinmeyen anahtarlar: {list(data)[:8]}")
    if isinstance(data, (tuple, list)) and len(data) == 2 and isinstance(data[1], str):
        return _gorseli_kaydet(data[0], cikti)
    if isinstance(data, str):
        s = data.strip()
        if s.startswith("http://") or s.startswith("https://"):
            import requests as _rq
            r = _rq.get(s, timeout=300)
            r.raise_for_status()
            data = r.content
        elif os.path.exists(s):
            os.makedirs(os.path.dirname(cikti), exist_ok=True)
            shutil.copyfile(s, cikti)
            return cikti
        else:
            import base64 as _b64
            data = _b64.b64decode(s)
    if isinstance(data, (bytes, bytearray)):
        if len(data) < 100:
            raise ValueError(f"gorsel verisi cok kucuk ({len(data)} bayt)")
        os.makedirs(os.path.dirname(cikti), exist_ok=True)
        open(cikti, "wb").write(bytes(data))
        return cikti
    # PIL.Image veya numpy.ndarray
    try:
        from PIL import Image as _PILImage
        if hasattr(data, "save") and hasattr(data, "size"):  # PIL.Image
            os.makedirs(os.path.dirname(cikti), exist_ok=True)
            data.convert("RGB").save(cikti, quality=92)
            return cikti
    except Exception:
        pass
    try:
        import numpy as _np
        from PIL import Image as _PILImage
        arr = _np.asarray(data)
        if arr.dtype.kind == "f":
            arr = _np.clip(arr * 255, 0, 255).astype("uint8") if float(_np.max(arr)) <= 1.5 else _np.clip(arr, 0, 255).astype("uint8")
        elif arr.dtype != _np.uint8:
            arr = _np.clip(arr, 0, 255).astype("uint8")
        if arr.ndim == 2:
            img = _PILImage.fromarray(arr, mode="L").convert("RGB")
        elif arr.ndim == 3 and arr.shape[2] >= 3:
            img = _PILImage.fromarray(arr[:, :, :3])
        else:
            raise ValueError(f"desteklenmeyen ndarray bicimi: {arr.shape}")
        os.makedirs(os.path.dirname(cikti), exist_ok=True)
        img.save(cikti, quality=92)
        return cikti
    except Exception as e:
        raise TypeError(f"gorsel donusu kaydedilemedi (tip={type(data).__name__}): {e}") from e


def _parlaklik_olce(data):
    """Gorsel verisinin ortalama parlakligi (0-255 Luma ortalamasi)."""
    try:
        import numpy as _np
        from PIL import Image as _PI
        if isinstance(data, (bytes, bytearray)):
            import io as _io
            im = _PI.open(_io.BytesIO(bytes(data))).convert("L")
            return float(_np.asarray(im, dtype=_np.float32).mean())
        arr = _np.asarray(data.convert("L") if hasattr(data, "convert") else data, dtype=_np.float32)
        return float(arr.mean())
    except Exception:
        return 0.0


def _parlaklik_kontrol(data, esik=20.0):
    deger = _parlaklik_olce(data)
    if deger < esik:
        raise ValueError(f"karanlik/siyah gorsel reddedildi (ortalama parlaklik {deger:.1f} < {esik})")
    return deger


def _gemini_gorsel_uret(prompt, env, seed=None, tercih_model=None):
    """Google AI Studio: aktif gorsel modellerini kesfedip sirayla dener.

    Sira: once tercih_model (orn. imagen-4.0-generate-001), sonra
    client.models.list() icindeki imagen / gemini-*-image modelleri,
    ardindan sabit yedekler (imagen-3.0-generate-002, gemini-2.5-flash-image,
    gemini-2.0-flash-exp-image-generation).
    """
    key = (env.get("GEMINI_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("GEMINI_API_KEY yok")
    from google import genai
    from google.genai import types
    try:
        client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=60_000))
    except Exception:
        client = genai.Client(api_key=key)
    adaylar = []
    try:
        for m in client.models.list():
            ad = str(getattr(m, "name", "") or "").replace("models/", "")
            ln = ad.lower()
            if ad and ("imagen" in ln or "image" in ln):
                adaylar.append(ad)
    except Exception as e:
        print(f"  [gorsel] Gemini model listesi alinamadi ({e}); sabit modeller deneniyor.", flush=True)

    def _sira(n):
        ln = n.lower()
        if "imagen" in ln:
            return (0, ln)
        if "gemini-2.5-flash-image" in ln:
            return (1, ln)
        if "gemini-2.0-flash" in ln and "image" in ln:
            return (2, ln)
        if "gemini" in ln and "image" in ln:
            return (3, ln)
        return (4, ln)

    adaylar = sorted(set(adaylar), key=_sira)
    for sabit in ("imagen-3.0-generate-002", "gemini-2.5-flash-image",
                  "gemini-2.0-flash-exp-image-generation"):
        if sabit not in adaylar:
            adaylar.append(sabit)
    if tercih_model:
        adaylar = [tercih_model] + [a for a in adaylar if a != tercih_model]
    son_hata = None
    for model in adaylar[:5]:
        try:
            if "imagen" in model.lower():
                cfg_kw = {"number_of_images": 1, "aspect_ratio": "16:9"}
                if seed is not None:
                    cfg_kw["seed"] = int(seed)
                resp = client.models.generate_images(
                    model=model, prompt=prompt,
                    config=types.GenerateImagesConfig(**cfg_kw))
                imgeler = getattr(resp, "generated_images", None) or getattr(resp, "images", None) or []
                for im in imgeler:
                    bb = getattr(im, "image_bytes", None) or getattr(getattr(im, "image", None), "image_bytes", None)
                    if bb:
                        return bytes(bb)
                raise RuntimeError("Imagen yaniti bos dondu")
            resp = client.models.generate_content(
                model=model, contents=prompt,
                config=types.GenerateContentConfig(response_modalities=["TEXT", "IMAGE"]))
            for cand in (getattr(resp, "candidates", None) or []):
                parcalar = getattr(getattr(cand, "content", None), "parts", None) or []
                for parca in parcalar:
                    inline = getattr(parca, "inline_data", None)
                    bb = getattr(inline, "data", None) if inline is not None else None
                    if bb:
                        return bytes(bb)
            raise RuntimeError(f"{model} gorsel donmedi")
        except Exception as e:
            son_hata = e
            if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                raise
            print(f"  [gorsel] Gemini model {model} atlandi: {str(e)[:160]}", flush=True)
            continue
    raise RuntimeError(f"Gemini gorsel modelleri basarisiz: {son_hata}")


def _pollinations_flux(prompt, seed=None, env=None):
    """Pollinations flux ucu: https://gen.pollinations.ai/image/<prompt>?model=flux.

    Ana alan pollinations.ai/{prompt} 404 donuyor; yalnizca gen.pollinations.ai
    (anahtarli) kullanilir. POLLINATIONS_API_KEY havuzu (virgulle ayrili) sirayla
    denenir; 401/402/429 alinan anahtar sonraki anahtara devredilir.
    """
    import urllib.parse as _up
    import requests as _rq
    _anahtarlar = [a.strip() for a in str((env or {}).get("POLLINATIONS_API_KEY")
                                         or os.environ.get("POLLINATIONS_API_KEY") or "").split(",") if a.strip()]
    if not _anahtarlar:
        raise RuntimeError("POLLINATIONS_API_KEY yok; gen.pollinations.ai anahtarsiz kullanilamaz")
    enc = _up.quote(str(prompt), safe="")
    url = f"https://gen.pollinations.ai/image/{enc}?width=1920&height=1080&model=flux"
    if seed is not None:
        url += f"&seed={int(seed)}"
    son_hata = None
    for _anahtar in _anahtarlar:
        try:
            r = _rq.get(url, headers={"User-Agent": "Mozilla/5.0 bolum1-studio/1.0",
                                      "Accept": "image/*",
                                      "Authorization": f"Bearer {_anahtar}"}, timeout=300)
            r.raise_for_status()
            if len(r.content) < 8000 or r.content[:3] not in (b"\xff\xd8\xff", b"\x89PN", b"RIFF"):
                raise RuntimeError(f"Pollinations flux gecersiz yanit ({len(r.content)} bayt)")
            return r.content
        except Exception as e:
            son_hata = e
            if getattr(getattr(e, "response", None), "status_code", None) in (401, 402, 429):
                print("  [gorsel] Pollinations anahtari tukendi (401/402/429); sonraki anahtar deneniyor.", flush=True)
                continue
            raise
    raise son_hata or RuntimeError("Pollinations flux basarisiz")


def _videodan_kapak_karesi(video_yolu, cikti):
    """Videonun en parlak/renkli karesini secer; kontrast +%15, doygunluk +%20 uygular."""
    import subprocess as _sp
    import numpy as _np
    from PIL import Image as _PI, ImageEnhance as _PE
    if not video_yolu or not os.path.exists(str(video_yolu)):
        return None
    _ff = _ffmpeg()
    try:
        _pr = _sp.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                       "-of", "default=noprint_wrappers=1:nokey=1", str(video_yolu)],
                      capture_output=True, text=True, timeout=60)
        _sure = float((_pr.stdout or "0").strip().splitlines()[0])
    except Exception:
        _sure = 0.0
    if _sure <= 0:
        return None
    en_iyi, en_skor = None, -1.0
    for oran in (0.12, 0.25, 0.4, 0.55, 0.7, 0.85):
        _tmp = cikti + f".kare{int(oran * 100)}.jpg"
        try:
            _sp.run([_ff, "-y", "-v", "error", "-ss", str(_sure * oran), "-i", str(video_yolu),
                     "-frames:v", "1", "-vf", "scale=1280:720", _tmp], check=True, timeout=180)
            im = _PI.open(_tmp).convert("RGB")
            gri = _np.asarray(im.convert("L"), dtype=_np.float32)
            hsv = _np.asarray(im.convert("HSV"), dtype=_np.float32)
            skor = float(gri.mean()) + float(hsv[:, :, 1].mean()) * 0.6
            if skor > en_skor:
                en_skor, en_iyi = skor, _tmp
            else:
                try:
                    os.remove(_tmp)
                except Exception:
                    pass
        except Exception:
            continue
    if not en_iyi:
        return None
    im = _PI.open(en_iyi).convert("RGB")
    im = _PE.Contrast(im).enhance(1.15)
    im = _PE.Color(im).enhance(1.20)
    os.makedirs(os.path.dirname(cikti), exist_ok=True)
    im.save(cikti, quality=92)
    return cikti


def _zengin_gradyan_fallback(prompt, cikti, seed=None):
    """Konuya gore cok katmanli sinematik gradyan + isik pariltisi + vinyet (asla duz siyah degil)."""
    import random as _rnd
    import numpy as _np
    from PIL import Image as _PI, ImageDraw as _PD
    p = str(prompt or "").lower()
    if any(k in p for k in ("mars", "uzay", "planet", "rocket", "astronaut", "galaxy", "nebula")):
        ust, alt, glow = (24, 16, 68), (196, 84, 62), (255, 170, 90)
    elif any(k in p for k in ("tarih", "history", "antik", "ancient", "osmanlı", "ottoman", "ruin")):
        ust, alt, glow = (58, 36, 18), (214, 154, 74), (255, 200, 110)
    elif any(k in p for k in ("gizem", "mystery", "secret", "fog", "dark forest")):
        ust, alt, glow = (18, 34, 66), (64, 140, 160), (120, 230, 230)
    elif any(k in p for k in ("çocuk", "cocuk", "kids", "cute", "storybook", "masal")):
        ust, alt, glow = (120, 200, 250), (255, 210, 170), (255, 240, 190)
    else:
        ust, alt, glow = (18, 28, 60), (214, 154, 74), (255, 190, 90)
    W, H = 1920, 1080
    yy, xx = _np.mgrid[0:H, 0:W].astype(_np.float32)
    oran = (yy / H)[..., None]
    arr = (_np.array(ust, dtype=_np.float32) * (1 - oran) + _np.array(alt, dtype=_np.float32) * oran)
    rng = _rnd.Random(int(seed or 42))
    gx, gy = rng.uniform(0.3, 0.7) * W, rng.uniform(0.3, 0.55) * H
    dist = _np.sqrt(((xx - gx) / W) ** 2 + ((yy - gy) / H) ** 2)
    parlama = _np.exp(-(dist ** 2) / 0.06)[..., None]
    arr += parlama * _np.array(glow, dtype=_np.float32) * 0.55
    # vinyet: kenarlar hafif koyulasir (merkez pariltisi korunur)
    vinyet = 1.0 - 0.42 * _np.clip(dist * 1.35 - 0.45, 0, 1) ** 2
    arr *= vinyet[..., None]
    img = _PI.fromarray(_np.clip(arr, 0, 255).astype("uint8"), mode="RGB")
    d = _PD.Draw(img, "RGBA")
    for _ in range(42):  # isik lekeleri / yildizlar / kivilcimlar
        x, y, rr = rng.randint(0, W), rng.randint(0, H), rng.randint(14, 120)
        d.ellipse([x - rr, y - rr // 2, x + rr, y + rr // 2], fill=glow + (36,))
    for _ in range(90):
        x, y = rng.randint(0, W - 1), rng.randint(0, H - 1)
        d.ellipse([x - 3, y - 3, x + 3, y + 3], fill=(255, 244, 200, 200))
    os.makedirs(os.path.dirname(cikti), exist_ok=True)
    img.save(cikti, quality=92)
    return cikti


def gorsel_uret(prompt, cikti, env, seed=None, force=False, model=None):
    """Google AI Studio (Imagen/Gemini image) -> Pollinations -> zengin gradyan fallback.

    Her uretilen gorsel ortalama parlaklik >= 20 kontrolunden gecer; siyah/karanlik
    goruntu reddedilir ve sonraki saglayici denenir. Hicbir yol duz siyah birakmaz.
    """
    if not force and os.path.exists(cikti) and os.path.getsize(cikti) > 8000:
        return cikti
    os.makedirs(os.path.dirname(cikti), exist_ok=True)
    sys.path.insert(0, os.path.join(HERE, "src"))
    key = (env.get("GEMINI_API_KEY") or "").strip() if isinstance(env, dict) else ""
    if key and not _GEMINI_429["var"]:
        try:
            data = _gemini_gorsel_uret(prompt, env, seed=seed, tercih_model=model)
            _parlaklik_kontrol(data)
            return _gorseli_kaydet(data, cikti)
        except Exception as e:
            print(f"  [gorsel] Google AI Studio atlandi: {e}", flush=True)
            if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e) or "Too Many Requests" in str(e):
                _GEMINI_429["var"] = True
                print("  [gorsel] Gemini 429 alindi; kalan sahneler dogrudan Pollinations ile uretilecek.", flush=True)
    elif _GEMINI_429["var"]:
        print("  [gorsel] Gemini 429 kilidi aktif; Pollinations'a geciliyor.", flush=True)
    try:
        try:
            data = _pollinations_flux(prompt, seed=seed, env=env)
        except Exception as e_flux:
            print(f"  [gorsel] Pollinations flux basarisiz ({e_flux}); gen alt alan deneniyor.", flush=True)
            import gemini_bg as gb
            data, _src = gb.gen_pollinations(prompt, width=1920, height=1080, seed=seed)
        _parlaklik_kontrol(data)
        return _gorseli_kaydet(data, cikti)
    except Exception as e:
        print(f"  [gorsel] Pollinations basarisiz ({e}); zengin gradyan fallback kullaniliyor.", flush=True)
    return _zengin_gradyan_fallback(prompt, cikti, seed=seed)



def _font(boyut, kalin=True):
    from PIL import ImageFont
    ad = "Montserrat-ExtraBold.ttf" if kalin else "Montserrat-Bold.ttf"
    p = os.path.join(HERE, "assets", "fonts", ad)
    if os.path.exists(p):
        return ImageFont.truetype(p, boyut)
    return ImageFont.load_default()


def _kapak_basligi(baslik):
    """Basliktan en fazla 3 kelimelik merak basligi (stopword'suz, ilk anlamli kelimeler)."""
    kelimeler = [w.strip(" :!-") for w in str(baslik or "").split()]
    anlamli = [w for w in kelimeler if w and w.lower() not in _DUR_KELIMELER] or kelimeler
    return " ".join(anlamli[:3]).upper()


def _kapak_satirlari(baslik, max_genislik=1024):
    """Basligi %10 guvenlik marjina (1024px) sigacak sekilde satirlara boler.

    Donus: (satirlar, font_boyutu, blok_genisligi). Font en buyukten kucule dogru
    denenir; tek basina sigmayan uzun kelimeler karakter karakter bolunur.
    """
    from PIL import Image as _PI
    kelimeler = _kapak_basligi(baslik).split()
    if not kelimeler:
        return [], 64, 0
    _dummy = _PI.new("RGB", (8, 8))
    from PIL import ImageDraw as _PD
    d = _PD.Draw(_dummy)
    for boyut in range(92, 33, -4):
        f = _font(boyut)
        satirlar, cur = [], ""
        for w in kelimeler:
            deneme = (cur + " " + w).strip()
            if d.textlength(deneme, font=f) <= max_genislik or not cur:
                cur = deneme
            else:
                satirlar.append(cur)
                cur = w
        if cur:
            satirlar.append(cur)
        if satirlar and all(d.textlength(s, font=f) <= max_genislik for s in satirlar):
            genislik = max(d.textlength(s, font=f) for s in satirlar)
            return satirlar, boyut, int(genislik)
    # En kucuk boyutta bile sigmiyorsa karakter bol
    f = _font(36)
    satirlar, cur = [], ""
    for w in kelimeler:
        while d.textlength(w, font=f) > max_genislik and len(w) > 1:
            kes = 1
            while kes < len(w) and d.textlength(w[:kes + 1], font=f) <= max_genislik:
                kes += 1
            satirlar.append(w[:kes])
            w = w[kes:]
        deneme = (cur + " " + w).strip()
        if d.textlength(deneme, font=f) <= max_genislik or not cur:
            cur = deneme
        else:
            satirlar.append(cur)
            cur = w
    if cur:
        satirlar.append(cur)
    genislik = max([d.textlength(s, font=f) for s in satirlar] or [0])
    return satirlar[:4], 36, int(genislik)


def kapak_uret(baslik, prompt, cikti, env, video_yolu=None, model=None):
    """Saf gorsel odakli kapak: baslik YAZISI YOK; EN FAZLA sag-altta kucuk "2D STUDYO" rozeti.

    Zincir: Google AI Studio (kesif) -> Pollinations flux -> videodan en parlak kare
    -> zengin gradyan. Son kapak parlakligi 25'in altindaysa acilir; asla siyah kalmaz.
    """
    ham = cikti + ".ham.jpg"
    metafor_prompt = (
        f"Extreme cinematic hero image visualizing the central visual metaphor of a documentary "
        f"titled '{baslik}'. One dramatic focal subject, high-contrast cinematic lighting, "
        "deep shadows, glowing rim light, photorealistic, awe and curiosity mood, "
        "wide 16:9 full-bleed composition, no text, no letters, no typography")
    _ham_ok = False
    try:
        gorsel_uret(metafor_prompt, ham, env, seed=777, force=True, model=model)
        _ham_ok = _parlaklik_olce(open(ham, "rb").read()) >= 25.0
    except Exception as e:
        print(f"  [kapak] AI/Pollinations basarisiz ({e}); video karesi deneniyor.", flush=True)
    if not _ham_ok and video_yolu:
        try:
            if _videodan_kapak_karesi(video_yolu, ham):
                _ham_ok = _parlaklik_olce(open(ham, "rb").read()) >= 25.0
        except Exception as e:
            print(f"  [kapak] video karesi basarisiz ({e}); gradyan fallback.", flush=True)
    if not _ham_ok:
        _zengin_gradyan_fallback(metafor_prompt, ham, seed=777)
    from PIL import Image, ImageDraw, ImageEnhance
    img = Image.open(ham).convert("RGB").resize((1280, 720), Image.LANCZOS)
    # Hafif kontrast/doygunluk dokunusu (saf gorsel, yazi yok)
    img = ImageEnhance.Contrast(img).enhance(1.08)
    img = ImageEnhance.Color(img).enhance(1.12)
    d = ImageDraw.Draw(img, "RGBA")
    # Zarif kucuk rozet (sag alt)
    _rozet = "2D STUDYO"
    _f = _font(30)
    _tw = d.textlength(_rozet, font=_f)
    _x0, _y0 = 1280 - int(_tw) - 64, 720 - 78
    d.rounded_rectangle([_x0, _y0, 1280 - 24, _y0 + 48], radius=16, fill=(0, 0, 0, 150))
    d.text(((1280 - 24 + _x0) // 2, _y0 + 24), _rozet, fill=(255, 255, 255, 235),
           font=_f, anchor="mm")
    os.makedirs(os.path.dirname(cikti), exist_ok=True)
    img.save(cikti, quality=92)
    return cikti



# ---------------- kurgu ----------------
_KAMERA_TURLERI = ["zoom_in", "pan_right", "zoom_out", "pan_down", "zoom_in", "pan_left", "pan_up", "zoom_out"]


def _kamera_turu(sahne_idx):
    return _KAMERA_TURLERI[int(sahne_idx) % len(_KAMERA_TURLERI)]


def _ease_in_out(u):
    u = min(1.0, max(0.0, float(u)))
    return u * u * (3 - 2 * u)


def _kare_temel(buyuk_img, t_rel, dur, hareket="zoom_in"):
    """2.5D sinematik kamera: ease-in-out zoom/pan (hareket turune gore)."""
    from PIL import Image
    bw, bh = buyuk_img.size
    u = _ease_in_out(t_rel / max(dur, 0.01))
    # zoom katsayisi kaynaga gore: 1.0 = tam kare pencere; pencere = boyut / katsayi
    if hareket == "zoom_out":
        zoom = 1.18 - 0.26 * u
        cx_o, cy_o = 0.5, 0.5
    elif hareket == "pan_left":
        zoom, cx_o, cy_o = 1.08, 0.72 - 0.44 * u, 0.5
    elif hareket == "pan_right":
        zoom, cx_o, cy_o = 1.08, 0.28 + 0.44 * u, 0.5
    elif hareket == "pan_up":
        zoom, cx_o, cy_o = 1.08, 0.5, 0.72 - 0.44 * u
    elif hareket == "pan_down":
        zoom, cx_o, cy_o = 1.08, 0.5, 0.28 + 0.44 * u
    else:  # zoom_in (varsayilan)
        zoom = 0.92 + 0.26 * u
        cx_o, cy_o = 0.5 + 0.06 * (u - 0.5), 0.5
    ww, hh = int(bw / zoom), int(bh / zoom)
    ww, hh = min(ww, bw), min(hh, bh)
    x0 = int((bw - ww) * cx_o)
    y0 = int((bh - hh) * cy_o)
    x0 = max(0, min(bw - ww, x0))
    y0 = max(0, min(bh - hh, y0))
    return buyuk_img.crop((x0, y0, x0 + ww, y0 + hh)).resize((1920, 1080), Image.LANCZOS).convert("RGBA")


_VINYET_ONBELLEK = {}


def _vinyet_katmani(seviye):
    """Atmosferik vinyet katmani (seviye: 0-100); onbellekli."""
    if seviye in _VINYET_ONBELLEK:
        return _VINYET_ONBELLEK[seviye]
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (1920, 1080), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    adim = 24
    for y in range(0, 1080, adim):
        for x in range(0, 1920, adim):
            dx = (x - 960) / 960
            dy = (y - 540) / 540
            dist = min(1.0, (dx * dx + dy * dy) ** 0.5)
            if dist > 0.55:
                a = int(seviye * ((dist - 0.55) / 0.45) ** 1.6)
                d.rectangle([x, y, x + adim, y + adim], fill=(0, 0, 0, a))
    _VINYET_ONBELLEK[seviye] = img
    return img


def _vinyet_nefesi(kare, t):
    """Hafif vinyet nefesi: karanlik kenarlar zamanla yumusakca nefes alir."""
    seviye = int(105 + 35 * math.sin(t * 0.45))
    return kare.copy(), seviye


_GECIS_TURLERI = ["fade", "fadeblack", "dissolve", "smoothleft"]


def _gecis_turu(sahne_idx):
    return _GECIS_TURLERI[max(0, int(sahne_idx) - 1) % len(_GECIS_TURLERI)] if sahne_idx else "fade"


def _kare_ciz(buyuk_img, t_rel, dur, bolum_kart=None, altbant=None, hareket="zoom_in", t=0.0):
    from PIL import Image, ImageDraw
    kare = _kare_temel(buyuk_img, t_rel, dur, hareket)
    _yenilmeyen, _seviye = _vinyet_nefesi(kare, t)
    kare.alpha_composite(_vinyet_katmani(_seviye))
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
            altbant = {"baslik": bolum_basliklari[bi], "alt": "TWOD STUDYO · ÖZEL DOSYA"}
        kare = _kare_ciz(buyukler[idx], rel, dur, kart, altbant, hareket=_kamera_turu(idx), t=t)
        if rel < 0.6 and idx > 0:
            _onceki_dur = max(sahneeler[idx - 1][2] - sahneeler[idx - 1][1], 0.01)
            onceki = _kare_temel(buyukler[idx - 1], max(_onceki_dur - 0.01, 0), _onceki_dur,
                                 _kamera_turu(idx - 1))
            _u = _ease_in_out(rel / 0.6)
            _tur = _gecis_turu(idx)
            if _tur == "fadeblack":
                siyah = Image.new("RGBA", kare.size, (0, 0, 0, 255))
                kare = Image.blend(onceki, siyah, min(1.0, _u * 2)) if _u < 0.5 else Image.blend(siyah, kare, (_u - 0.5) * 2)
            elif _tur == "smoothleft":
                def _kaydir(img, dx):
                    yeni = Image.new("RGBA", img.size, (0, 0, 0, 255))
                    yeni.paste(img, (int(dx), 0))
                    return yeni
                onceki_k = _kaydir(onceki, -_u * 240)
                aktif_k = _kaydir(kare, (1 - _u) * 240)
                kare = Image.blend(onceki_k, aktif_k, _u)
            elif _tur == "dissolve":
                hafif = onceki.filter(__import__("PIL.ImageFilter", fromlist=["GaussianBlur"]).GaussianBlur(6))
                kare = Image.blend(hafif, kare, _u)
            else:  # fade: blend + hafif parlaklik nefesi
                kare = Image.blend(onceki, kare, _u)
                _par = 1.0 - 0.12 * math.sin(math.pi * _u)
                kare = kare.point(lambda v: max(0, min(255, int(v * _par))))
        proc.stdin.write(kare.convert("RGB").tobytes())
        if f % 900 == 0:
            print(f"belgesel render kare {f}/{n} t={t:.0f}sn", flush=True)
    proc.stdin.close()
    proc.wait()
    return cikti_mp4


def aciklama_kur(baslik, konu, bolum_basliklari, baslangiclar, seo=None):
    """Profesyonel YouTube aciklamasi: 3 paragraf ozet + chapters + soru + hashtagler."""
    if seo and len(seo.get("paragraflar") or []) >= 3:
        paragraflar = [str(p).strip() for p in seo["paragraflar"][:3]]
    else:
        paragraflar = [
            (f"{baslik} — {konu} üzerine nefes kesen bir yolculuk. "
             "Bu belgeselde, gündemin yüzeyinde görünenin çok ötesine iniyor; kanıtların, "
             "uzmanların ve sahadaki izlerin peşine düşerek hikâyenin perde arkasını aralıyoruz."),
            ("Her bölümde yeni bir katman açılıyor: başlangıcın kökleri, çelişkili açıklamalar, "
             "Türkiye için sonuçları ve geleceğe dair sorular. Son dakikaya kadar merakınızı "
             "canlı tutacak sürükleyici bir anlatım sizleri bekliyor."),
            (f"Konunun uzmanları ve sahadan gelen izler bir araya geldiğinde ortaya çıkan tablo, "
             f"{konu} hakkında bildiklerimizi yeniden düşünmeye davet ediyor. "
             "Final bölümünde ise geleceğe dair en kritik sorulara yanıt aranıyor."),
        ]
    if seo and str(seo.get("soru") or "").strip():
        paragraflar[2] = paragraflar[2] + f" {str(seo['soru']).strip()}"
    satirlar = [paragraflar[0], "", paragraflar[1], "", paragraflar[2], "", "Bölümler:", ""]
    for i, (b, bas) in enumerate(zip(bolum_basliklari, baslangiclar), 1):
        dk = int(bas // 60)
        sn = int(bas % 60)
        satirlar.append(f"{dk:02d}:{sn:02d} Bölüm {i}: {b}")
    hashtagler = ((seo or {}).get("hashtagler") or []) if seo else []
    if not hashtagler:
        hashtagler = ["#belgesel", "#turkiye", "#bilim", "#tarih", "#kesif", "#gizem", "#merak", "#arastirma"]
    satirlar += ["",
                 "TwoD Studyo'ya abone olun; her hafta bilim, tarih ve gizem dolu "
                 "belgesellerle karşınızda olalım. Düşüncelerinizi yorumlara yazmayı unutmayın!",
                 "",
                 " ".join(str(h) if str(h).startswith("#") else f"#{str(h).replace(' ', '')}" for h in hashtagler)]
    return "\n".join(satirlar)


def seo_paketi_uret(baslik, konu, bolum_basliklari, env=None, llm_fn=None):
    """LLM ile 3 paragraf ozet + yorum sorusu + 8-10 hashtag + 15 SEO etiketi paketi."""
    env = env if isinstance(env, dict) else ig.load_env()
    if llm_fn is None:
        def llm_fn():
            import requests as _rq
            prompt = (
                f"'{baslik}' ({konu}) belgeseli için YouTube SEO paketi üret. Bölümler: "
                f"{'; '.join(bolum_basliklari or [])}. Sadece JSON döndür: "
                '{"paragraflar":["","",""],"soru":"izleyiciyi yoruma davet eden tek soru",'
                '"hashtagler":["#.."],"etiketler":[".."]}. '
                "Paragraflar sürükleyici ve özgün olsun, kopyala-yapıştır yok. "
                "3 paragraf, 8-10 Türkçe hashtag, 15-20 etiket (#Shorts yasak).")
            key = (env.get("GEMINI_API_KEY") or "").strip()
            if key:
                try:
                    r = _rq.post("https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent",
                                 headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                                 json={"contents": [{"parts": [{"text": prompt}]}],
                                       "generationConfig": {"maxOutputTokens": 1500, "temperature": 0.8}}, timeout=180)
                    r.raise_for_status()
                    t = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    s, e = t.find("{"), t.rfind("}")
                    return json.loads(t[s:e + 1])
                except Exception as ex:
                    print(f"  [seo-paket] Gemini atlandi: {ex}", flush=True)
            key = (env.get("GROQ_API_KEY") or "").strip()
            if key:
                for model in (env.get("GROQ_MODEL") or "llama-3.3-70b-versatile", "llama-3.1-8b-instant"):
                    try:
                        r = _rq.post("https://api.groq.com/openai/v1/chat/completions",
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                                     json={"model": model, "messages": [{"role": "user", "content": prompt}],
                                           "temperature": 0.8, "max_tokens": 1500}, timeout=180)
                        r.raise_for_status()
                        t = r.json()["choices"][0]["message"]["content"]
                        s, e = t.find("{"), t.rfind("}")
                        return json.loads(t[s:e + 1])
                    except Exception as ex:
                        print(f"  [seo-paket] Groq/{model} atlandi: {ex}", flush=True)
            key = (env.get("CEREBRAS_API_KEY") or "").strip()
            if key:
                try:
                    r = _rq.post("https://api.cerebras.ai/v1/chat/completions",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                                 json={"model": "llama-3.3-70b",
                                       "messages": [{"role": "user", "content": prompt}],
                                       "temperature": 0.8, "max_tokens": 1500}, timeout=180)
                    r.raise_for_status()
                    t = r.json()["choices"][0]["message"]["content"]
                    s, e = t.find("{"), t.rfind("}")
                    return json.loads(t[s:e + 1])
                except Exception as ex:
                    print(f"  [seo-paket] Cerebras atlandi: {ex}", flush=True)
            return {}
    try:
        ham = llm_fn() or {}
    except Exception:
        ham = {}
    paragraflar = [str(p).strip() for p in (ham.get("paragraflar") or []) if str(p).strip()]
    if len(paragraflar) < 3:
        paragraflar = [
            (f"{baslik} — {konu} üzerine hazırladığımız bu özel dosyada, gündemin yüzeyinde "
             f"görünenin çok ötesine iniyoruz. {'; '.join(bolum_basliklari or [])} başlıkları "
             "altında hikâyenin katmanlarını tek tek açıyoruz."),
            ("Kanıtlar, uzman görüşleri ve sahadan gelen izler bir araya geldiğinde tablo "
             "giderek netleşiyor. Bazı sorular hâlâ cevapsız kalsa da ortaya çıkan resim, "
             "konunun neden bu kadar çok konuşulduğunu açıkça gösteriyor."),
            (f"Finalde {konu} hakkında bildiklerimizi yeniden düşünmeye davet eden bir "
             "değerlendirme yapıyoruz. Siz de teorinizi yorumlarda paylaşın; bir sonraki "
             "bölümde en güçlü teoriyi birlikte inceleyelim."),
        ]
    soru = str(ham.get("soru") or "").strip() or f"Sizce {konu} hakkında en şaşırtıcı gerçek ne?"
    hashtagler, gorulen = [], set()
    for h in (ham.get("hashtagler") or []):
        hx = "#" + str(h).strip().lstrip("#").replace(" ", "")
        if hx.lower() != "#shorts" and hx.lower() not in gorulen:
            gorulen.add(hx.lower())
            hashtagler.append(hx)
    if len(hashtagler) < 8:
        for h in _anahtar_kavramlar(konu, 8):
            hx = "#" + h.replace(" ", "").lower()
            if hx not in gorulen:
                gorulen.add(hx)
                hashtagler.append(hx)
        for hx in ("#belgesel", "#turkiye", "#bilim", "#tarih", "#kesif", "#gizem", "#merak", "#arastirma", "#psikoloji", "#uzay"):
            if hx not in gorulen:
                gorulen.add(hx)
                hashtagler.append(hx)
            if len(hashtagler) >= 10:
                break
    hashtagler = hashtagler[:10]
    etiketler = [str(t).strip().lstrip("#") for t in (ham.get("etiketler") or [])
                 if str(t).strip() and str(t).strip().lower() != "shorts"]
    if len(etiketler) < 15:
        ek = seo_etiketleri_uret(baslik, konu, env, llm_fn=(lambda: []))
        for t in ek:
            if t.lower() not in {x.lower() for x in etiketler}:
                etiketler.append(t)
            if len(etiketler) >= 18:
                break
    return {"paragraflar": paragraflar[:3], "soru": soru,
            "hashtagler": hashtagler, "etiketler": etiketler[:20]}


def seo_etiketleri_uret(baslik, konu, env=None, llm_fn=None):
    """LLM ile konuya ozgu 15-20 SEO etiketi; olmazsa deterministik yedek liste."""
    env = env if isinstance(env, dict) else ig.load_env()
    if llm_fn is None:
        def llm_fn():
            import requests as _rq
            prompt = (f"'{baslik}' ({konu}) belgeseli icin YouTube SEO etiketi uret. "
                      "Sadece JSON dondur: {\"etiketler\": [\"...\"]} 15-20 etiket, Turkce+Ingilizce karisik, "
                      "buyuk/kucuk harf serbest, #Shorts ve spam YASAK.")
            key = (env.get("GEMINI_API_KEY") or "").strip()
            if key:
                try:
                    r = _rq.post("https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent",
                                 headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                                 json={"contents": [{"parts": [{"text": prompt}]}],
                                       "generationConfig": {"maxOutputTokens": 600, "temperature": 0.7}}, timeout=120)
                    r.raise_for_status()
                    t = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    s, e = t.find("{"), t.rfind("}")
                    return (json.loads(t[s:e + 1]) or {}).get("etiketler") or []
                except Exception as ex:
                    print(f"  [seo] Gemini atlandi: {ex}", flush=True)
            key = (env.get("GROQ_API_KEY") or "").strip()
            if key:
                for model in (env.get("GROQ_MODEL") or "llama-3.3-70b-versatile", "llama-3.1-8b-instant"):
                    try:
                        r = _rq.post("https://api.groq.com/openai/v1/chat/completions",
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                                     json={"model": model, "messages": [{"role": "user", "content": prompt}],
                                           "temperature": 0.7, "max_tokens": 600}, timeout=120)
                        r.raise_for_status()
                        t = r.json()["choices"][0]["message"]["content"]
                        s, e = t.find("{"), t.rfind("}")
                        return (json.loads(t[s:e + 1]) or {}).get("etiketler") or []
                    except Exception as ex:
                        print(f"  [seo] Groq/{model} atlandi: {ex}", flush=True)
            key = (env.get("CEREBRAS_API_KEY") or "").strip()
            if key:
                try:
                    r = _rq.post("https://api.cerebras.ai/v1/chat/completions",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                                 json={"model": "llama-3.3-70b",
                                       "messages": [{"role": "user", "content": prompt}],
                                       "temperature": 0.7, "max_tokens": 600}, timeout=120)
                    r.raise_for_status()
                    t = r.json()["choices"][0]["message"]["content"]
                    s, e = t.find("{"), t.rfind("}")
                    return (json.loads(t[s:e + 1]) or {}).get("etiketler") or []
                except Exception as ex:
                    print(f"  [seo] Cerebras atlandi: {ex}", flush=True)
            return []
    try:
        ham = llm_fn() or []
    except Exception:
        ham = []
    temiz, gorulen = [], set()
    for t in ham:
        t = str(t).strip().lstrip("#")
        if t and t.lower() != "shorts" and t.lower() not in gorulen:
            gorulen.add(t.lower())
            temiz.append(t)
    if len(temiz) < 15:
        yedek = ["belgesel", "turkiye", "bilim", "tarih", "kesif", "gizem", "turkce belgesel",
                 "documentary", "turkey documentary", "science documentary", "psikoloji", "zihin",
                 "bilinc", "beyin", "gece", "merak", "arastirma", "uzay", "teknoloji", "doga",
                 "insan beyin", "ruya tabirleri", "uyku bilimi"] + _anahtar_kavramlar(konu, 8)
        for t in yedek:
            if t.lower() not in gorulen:
                gorulen.add(t.lower())
                temiz.append(t)
            if len(temiz) >= 18:
                break
    return temiz[:20]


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
    env = env if isinstance(env, dict) else ig.load_env()
    if not konu:
        secim = trend.konu_sec(env=env, kaydet=False)
        konu, aci, kategori = secim["konu"], secim.get("aci", ""), secim.get("kategori", "")
        print(f"Trend konusu secildi: {konu} [{kategori}]", flush=True)
    if dry_run:
        senaryo = senaryo_yedek(konu, aci)
    else:
        senaryo = senaryo_uret(konu, aci, env)
    baslik = _temiz_baslik(senaryo.get("baslik") or konu)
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
    # Once video render edilir; kapak sonrasi (gerekirse videonun en parlak karesinden) uretilir.
    mp4 = os.path.join(klasor, "belgesel.mp4")
    bolum_basliklari = [b.get("baslik") or "" for b in senaryo.get("bolumler") or []]
    video_renderle(sahneeler, baslangiclar, bolum_basliklari, mix_wav, mp4)
    kapak = os.path.join(klasor, "kapak_16x9.jpg")
    kapak_uret(baslik, promptlar[0]["prompt"] + ", dramatic hero image, high contrast",
               kapak, env, video_yolu=mp4)
    seo = seo_paketi_uret(baslik, konu, bolum_basliklari, env)
    aciklama = aciklama_kur(baslik, konu, bolum_basliklari, baslangiclar, seo=seo)
    sonuc_detay = {**plan, "mp4": mp4, "kapak": kapak, "aciklama": aciklama,
                   "sure_sn": round(toplam_sn, 1), "bolum_baslangiclar": [round(x, 1) for x in baslangiclar]}
    if yukle:
        sys.path.insert(0, HERE)
        import youtube_yukleyici as yt
        sonuc_detay["yayin"] = yt.yukle_uzun(mp4, baslik, aciklama,
                                             etiketler=seo.get("etiketler") or seo_etiketleri_uret(baslik, konu, env),
                                             thumbnail_path=kapak)
        if (sonuc_detay["yayin"] or {}).get("durum") == "yuklendi":
            sonuc_detay["telegram_bildirimi"] = _telegram_bildir(
                env, kapak, baslik, sonuc_detay["yayin"].get("url") or "")
        elif "uploadLimitExceeded" in str(sonuc_detay["yayin"]):
            try:
                import yayin_kuyrugu as _kuyruk
                _kuyruk.sepete_ekle(mp4, baslik, aciklama, kapak,
                                   seo.get("etiketler") or [], tur="belgesel")
            except Exception as e:
                print(f"UYARI: yayin kuyrugu kaydi basarisiz: {e}", flush=True)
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
