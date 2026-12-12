# -*- coding: utf-8 -*-
"""
Bolum 1 ses uretimi: ElevenLabs v3 Turkce seslendirme + sinematik SFX karisimi
-> soundtrack.wav + timeline.json (renderer bunu okur).

Satirlar (ekranda gorunen altyazi ile birebir ayni metin):
  dis_ses (anlatici), mert, bilinmeyen (10 yil sonraki ses / telefon)
Zamanlama: satirlar wav surelerine gore dizilir; timeline.json
hangi satirin hangi saniyede basladigini saklar (lip-sync buradan gelir).
SFX: yagmur ambiyansi (%12), fon muzigi (%12), gok gurultusu, metal kutu tikirtisi,
telefon titresi, mesaj "ping", gerilim dronu, kapi kolu tikirtisi.

Kullanim:  python make_audio.py
"""
import hashlib
import json
import math
import os
import re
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
import urllib.error
import urllib.request
import wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
EP = os.path.dirname(HERE)                       # outputs/bolum-1
VOICE_DIR = os.path.join(EP, "assets", "voice")
os.makedirs(VOICE_DIR, exist_ok=True)
SR = 44100
STABILITY = 0.45  # AGENTS: dengeli stability (tum replikler, onbellek anahtarina dahil)


def find_key():
    _ek = os.environ.get('ELEVENLABS_API_KEY')
    if _ek:
        return _ek.strip()
    d = HERE
    for _ in range(6):
        p = os.path.join(d, ".env")
        if os.path.exists(p):
            for line in open(p, encoding="utf-8"):
                if line.startswith("ELEVENLABS_API_KEY="):
                    return line.strip().split("=", 1)[1].strip()
        d = os.path.dirname(d)
    return None


def api(key, method, path, body=None):
    req = urllib.request.Request("https://api.elevenlabs.io" + path, method=method)
    req.add_header("xi-api-key", key)
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, data=data, timeout=180) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        print(f"HTTP {e.code} {path}: {e.read().decode('utf-8', 'replace')[:400]}")
        raise


def _cast_ses_override(chosen, by_id):
    """hikaye_durumu cast'taki elevenlabs_voice_id tanimliysa rol sesini onunla degistirir."""
    try:
        st = json.load(open(os.path.join(EP, "hikaye_durumu.json"), encoding="utf-8"))
    except Exception:
        return chosen
    by_id = by_id or {}
    for ch in (st.get("cast") or []):
        role = ch.get("id")
        vid = ch.get("elevenlabs_voice_id") or ch.get("ses_id")
        if vid and role:
            info = by_id.get(str(vid)) or {}
            chosen[role] = {"id": str(vid), "name": info.get("name") or ch.get("name") or chosen.get(role, {}).get("name"),
                            "labels": info.get("labels")}
            print(f"Cast sesi [{role}]: {chosen[role]['name']} ({vid})")
    return chosen


def pick_voices(key):
    """Turkce tonlamasi en dogal ve dinamik sesleri sec (Mert, Dis Ses, Bilinmeyen)."""
    cached = os.path.join(VOICE_DIR, "voices_v2.json")
    if os.path.exists(cached):
        return _cast_ses_override(json.load(open(cached, encoding="utf-8")), None)

    voices = json.loads(api(key, "GET", "/v2/voices?show_legacy=false"))["voices"]
    by_id = {v["voice_id"]: v for v in voices}

    # Oncelikli Turkce karakter sesleri (test edilmis, en dogal TR tonlamali)
    preferred = {
        "mert": "DpEiQMnL9WxMsymCsjPY",       # Emrullah Uzun - yasli bekci tonu (TR, derin)
        "dis_ses": "7VqWGAWwo2HMrylfKrcm",    # Fatih Yildirim - Deep, Clear and Rich (TR)
        "bilinmeyen": "NNn9dv8zq2kUo7d3JSGG", # Derya - torun sesi (TR, genc kadin)
    }
    chosen = {}
    for role, vid in preferred.items():
        if vid in by_id:
            v = by_id[vid]
            chosen[role] = {"id": v["voice_id"], "name": v["name"], "labels": v.get("labels")}

    if len(chosen) < 3:
        tr_males = [v for v in voices if (v.get("labels") or {}).get("language") == "tr"
                    and (v.get("labels") or {}).get("gender") == "male"]
        pool = tr_males or voices
        for idx, role in enumerate(("mert", "dis_ses", "bilinmeyen")):
            if role not in chosen:
                v = pool[idx % len(pool)]
                chosen[role] = {"id": v["voice_id"], "name": v["name"], "labels": v.get("labels")}

    chosen = _cast_ses_override(chosen, by_id)
    json.dump(chosen, open(cached, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for role, info in chosen.items():
        print(f"Ses [{role}]: {info['name']} ({info['id']})")
    return chosen


# (speaker, shot, gorunen_altyazi, tts_metni, stability, speed)
# Not: Altyazi metninde [whispers], [gasps] gibi etiketler ASLA yer almaz (AGENTS 2).
# Her cümle tam ve dil bilgisi bakımından eksiksizdir (AGENTS 4.2).
LINES = [
    ("dis_ses", 0,
     "Gece 04:44. Deniz feneri bekçisisiniz. Sis çanı sustu. Dalgalar bile sustu. Ve deniz tamamen sustu.",
     "[whispers] Gece dört kırk dört. Deniz feneri bekçisisiniz. Sis çanı sustu. Dalgalar bile sustu. Ve deniz... tamamen sustu.",
     0.32, 1.15),
    ("mert", 1,
     "Bu sessizlik doğru değil. Deniz nefes alır. Her gece alır. Bu gece almıyor. Fenerin lambası denizde tek ışık. Ve o ışık titriyor.",
     "Bu sessizlik... doğru değil. Deniz nefes alır. Her gece alır. Bu gece ALMIYOR. Fenerin lambası denizde tek ışık. Ve o ışık titriyor.",
     0.35, 1.18),
    ("mert", 2,
     "Torunum telsizden bağırıyor: 'Dede, ışığı kapatma!' Ama fenerin ışığı kendiliğinden sönüyor.",
     "Torunum telsizden bağırıyor: 'Dede, IŞIĞI KAPATMA!' Ama fenerin ışığı... kendiliğinden SÖNÜYOR.",
     0.35, 1.18),
    ("mert", 3,
     "Dur. Sisin içinde bir gemi var. Ama geminin ışıkları bize dönük. Hepsi bize bakıyor.",
     "[gasps] Dur. Sisın içinde bir GEMİ var. Ama geminin ışıkları bize dönük. Hepsi... BİZE BAKIYOR.",
     0.32, 1.20),
    ("bilinmeyen", 4,
     "Dede, sakın aşağıya inme. Merdivenin altında biri var. Sesi senin sesin. Sesi duydun mu? Merdiven senin adımlarını sayıyor.",
     "[whispers] Dede... sakın aşağı İNME. Merdivenin altında biri var. Sesi... SENİN SESİN. Sesi duydun mu? Merdiven senin adımlarını sayıyor.",
     0.30, 1.10),
    ("dis_ses", 5,
     "Merdiven gıcırdıyor! Aşağı iniyor musunuz, yoksa ışığı yakıp bekliyor musunuz? Yorumlara yaz!",
     "Merdiven GICIRDIYOR! Aşağı iniyor musunuz... yoksa ışığı yakıp BEKLİYOR musunuz? Yorumlara yaz!",
     0.32, 1.15),
]

_senaryo_path = os.path.join(EP, "senaryo.json")
if os.path.exists(_senaryo_path):
    try:
        LINES = [(d["speaker"], d["shot"], d["text"], d["tts"], d["stab"], d["speed"])
                 for d in json.load(open(_senaryo_path, encoding="utf-8"))]
        print("senaryo.json yuklendi:", len(LINES), "satir")
    except Exception as _e:
        print("senaryo.json okunamadi, builtin kullaniliyor:", _e)

# Satirlar arasi bekleme (shot 3 -> 4 arasi telefon titreme payi; toplam hedef 25-30 sn)
GAPS = [0.60, 0.55, 0.65, 0.95, 0.60]  # AGENTS 4.11 gerilim paylari (uzun bolum)
TEMPO = 1.0  # AGENTS 4.6: seslerde takilma yasak - tempo bukme varsayilan KAPALI

_MODEL_OK = {}


def _tts_duzelt(text):
    """TTS fonetik duzeltme: 'telsiz' kelimesini heceli yazarak akici okut (gorunen metin degismez)."""
    import re as _re2
    def _repl(m):
        w = m.group(0)
        return "Tel-siz" if w[0].isupper() else "tel-siz"
    return _re2.sub(r"\btelsiz\b", _repl, str(text), flags=_re2.IGNORECASE)


def _tts_temizle(text):
    """Noktalama/duraksama temizligi: uzun tireler ve noktali virgul dogal nefes bosluguna doner."""
    import re as _re3
    s = str(text or "")
    s = s.replace("\u2014", ", ").replace("\u2013", ", ").replace("\u2015", ", ")
    s = s.replace(";", ",")
    s = _re3.sub(r"\s+", " ", s).strip()
    s = _re3.sub(r"\s+([,.!?])", r"\1", s)
    return s


def tts_once(key, vid, tts_text, stab, speed, sp):
    """Model sabit: eleven_multilingual_v2 (dogal Turkce tonlama)."""
    order = ["eleven_multilingual_v2"]
    last_err = None
    for model in order:
        clean = _tts_temizle(_tts_duzelt(re.sub(r"\[[^\]]+\]", "", tts_text).strip()))
        # AGENTS 4.14: stability 0.25, style 0.75 (duygulu ama takilmasiz net tonlama)
        stab_v = STABILITY
        style_v = 0.35
        body = {
            "text": clean,
            "model_id": model,
            "voice_settings": {
                "stability": stab_v,
                "similarity_boost": 0.78,
                "style": style_v,
                "use_speaker_boost": True,
                "speed": 0.94,
            },
        }
        try:
            mp3 = api(key, "POST", f"/v1/text-to-speech/{vid}", body)
            _MODEL_OK[sp] = model
            return mp3, model
        except Exception as e:
            last_err = e
            print(f"  {model} olmadi ({sp}), siradaki deneniyor...")
    raise last_err


def gen_lines(key, voices):
    counters, files = {}, []
    for sp, shot, display, tts_text, stab, speed in LINES:
        counters[sp] = counters.get(sp, 0) + 1
        # cache key includes voice_id + settings + text so voice/style updates regenerate cleanly
        sig = f"{voices[sp]['id']}|{STABILITY}|{speed}|{tts_text}"
        _h = hashlib.sha256(sig.encode("utf-8")).hexdigest()[:8]
        fname = f"{sp}-{counters[sp]:02d}-{_h}.mp3"
        path = os.path.join(VOICE_DIR, fname)
        if not (os.path.exists(path) and os.path.getsize(path) > 2000):
            mp3, model = tts_once(key, voices[sp]["id"], tts_text, stab, speed, sp)
            open(path, "wb").write(mp3)
            print("generated", fname, len(mp3), "B", model)
        else:
            print("exists", fname)
        files.append((sp, shot, display, fname))
    return files


def compress_pauses(data, min_sil=0.18, keep=0.12, amp=0.04):
    """Satir ici asiri uzun sessizlikleri kirpar (tempo sikilasir, nefes korunur)."""
    if len(data) < SR:
        return data
    silent = (np.abs(data) < amp).astype(np.int8)
    d = np.diff(np.concatenate(([0], silent, [0])))
    starts = np.where(d == 1)[0]
    ends = np.where(d == -1)[0]
    if len(starts) == 0:
        return data
    min_n, keep_n = int(min_sil * SR), int(keep * SR)
    out, cursor = [], 0
    for s, e in zip(starts, ends):
        if e - s <= min_n or s == 0:
            continue
        out.append(data[cursor:s + keep_n])
        cursor = e
    out.append(data[cursor:])
    return np.concatenate(out).astype(np.float32)


def phone_eerie_fx(data):
    """Bilinmeyen ses icin urpertici telefon/echo tonlamasi (anlasilirlik tam)."""
    # Hafif 280Hz highpass + 3400Hz lowpass + ince yankı
    # Basit tek kutuplu filtreler
    hp = np.empty_like(data)
    acc = 0.0
    a_hp = 0.96
    for i, x in enumerate(data):
        acc = a_hp * (acc + x - (data[i - 1] if i > 0 else 0.0))
        hp[i] = acc
    lp = lowpass(hp, 0.35)
    delay = int(0.055 * SR)
    out = lp * 0.92
    if len(out) > delay:
        out[delay:] += lp[:-delay] * 0.16
    pk = float(np.max(np.abs(out))) or 1.0
    pk_in = float(np.max(np.abs(data))) or 1.0
    return (out * (pk_in / pk)).astype(np.float32)


def to_wav(mp3, wav):
    subprocess.run([FFMPEG_EXE, "-y", "-v", "error", "-i", mp3, "-ar", str(SR), "-ac", "1", wav], check=True)


def read_wav(path):
    with wave.open(path) as w:
        n = w.getnframes()
        data = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    return data


# ---------------- SFX sentezi ----------------
def lowpass(x, k):
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):
        acc += k * (v - acc)
        y[i] = acc
    return y


def rain_bed(dur, seed=7):
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    x = rng.normal(0, 1, n).astype(np.float32)
    x = lowpass(x, 0.08) * 5.0
    patter = rng.normal(0, 1, n).astype(np.float32) * 0.25
    patter = lowpass(patter, 0.5)
    drops = np.zeros(n, dtype=np.float32)
    idx = rng.integers(0, n, int(dur * 70))
    for i in idx:
        drops[i:i + 40] += rng.normal(0, 0.6, min(40, n - i)).astype(np.float32) * np.linspace(1, 0.2, min(40, n - i))
    return (x * 0.20 + patter * 0.5 + drops * 0.10).astype(np.float32)


def thunder(dur=2.6, seed=11):
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    x = rng.normal(0, 1, n).astype(np.float32)
    x = lowpass(x, 0.015) * 3.0
    env = np.exp(-np.linspace(0, 5, n)) * (1 - np.exp(-np.linspace(0, 40, n)))
    return (x * env).astype(np.float32)


def metal_tick(vol=0.55):
    n = int(0.11 * SR)
    t = np.arange(n) / SR
    sig = (np.sin(2 * np.pi * 1600 * t) * 0.6 + np.sin(2 * np.pi * 2400 * t) * 0.25 + np.sin(2 * np.pi * 180 * t) * 0.45) * np.exp(-t * 65)
    rng = np.random.default_rng(3)
    sig += rng.normal(0, 0.3, n) * np.exp(-t * 120)
    return (sig * vol).astype(np.float32)


def phone_buzz(dur=0.65):
    n = int(dur * SR)
    t = np.arange(n) / SR
    gate = (np.sin(2 * np.pi * 9 * t) > 0).astype(np.float32)
    return (0.35 * np.sign(np.sin(2 * np.pi * 125 * t)) * gate).astype(np.float32)


def ping():
    n = int(0.5 * SR)
    t = np.arange(n) / SR
    sig = np.sin(2 * np.pi * 1568 * t) * np.exp(-t * 9) * 0.5 + np.sin(2 * np.pi * 2093 * t) * np.exp(-t * 11) * 0.3
    return sig.astype(np.float32)


def door_handle_click(dur=0.65):
    """Kapi kolu inme / metalik mandal sesi."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    rng = np.random.default_rng(19)
    sig = np.zeros(n, dtype=np.float32)
    for t0, freq in ((0.05, 880), (0.28, 1320), (0.42, 620)):
        i0 = int(t0 * SR)
        m = int(0.12 * SR)
        if i0 + m < n:
            tt = np.arange(m) / SR
            cl = (np.sin(2 * np.pi * freq * tt) * 0.6 + rng.normal(0, 0.35, m)) * np.exp(-tt * 48)
            sig[i0:i0 + m] += cl.astype(np.float32)
    return sig * 0.7


def drone(n):
    t = np.arange(n) / SR
    swell = np.clip(t / 2.5, 0, 1) * np.clip((n / SR - t) / 1.5, 0, 1)
    return (0.14 * np.sin(2 * np.pi * 55 * t) + 0.09 * np.sin(2 * np.pi * 82.4 * t) + 0.04 * np.sin(2 * np.pi * 110 * t)) * swell


def freeze_sting(dur=1.1):
    n = int(dur * SR)
    rng = np.random.default_rng(5)
    t = np.arange(n) / SR
    x = rng.normal(0, 1, n).astype(np.float32) * np.exp(-t * 2.2) * (1 - np.exp(-t * 18))
    boom = np.sin(2 * np.pi * 48 * t) * np.exp(-t * 4) * 0.85
    return (x * 0.45 + boom).astype(np.float32)


def add(track, sig, at_sec, gain=1.0):
    s = int(at_sec * SR)
    e = min(len(track), s + len(sig))
    if s >= len(track) or e <= s:
        return
    track[s:e] += sig[:e - s] * gain


def validate_lines():
    """AGENTS 4.17 on uretim dogrulamasi: altyazi = seslendirme kelime kelime ayni mi?"""
    _NUM = {"bir": "1", "iki": "2", "üç": "3", "dört": "4", "beş": "5", "altı": "6", "yedi": "7",
            "sekiz": "8", "dokuz": "9", "on": "10", "oniki": "12", "onüç": "13", "kırk": "40",
            "kırkdört": "44", "elli": "50", "saat": "saat"}

    def norm_words(s):
        s = re.sub(r"\[[^\]]+\]", "", s).replace("İ", "i").replace("I", "ı").lower()
        s = re.sub(r"[^a-zçöüğşış0-9 ]+", " ", s)
        toks = [_NUM.get(w, w) for w in s.split()]
        # saat ifadeleri: "04 44" tokenlarini tekilleştir / "dört kırk dört" -> "4 44" eşlemesi
        out = []
        i = 0
        while i < len(toks):
            if toks[i] == "saat" and i + 1 < len(toks):
                # "saat 4 44" vs "04 44": saat kelimesini at, sayilari birak
                i += 1
                continue
            out.append(toks[i])
            i += 1
        # sayi tokenlarini at (yazilis farki: 04:44 <-> dort kirk dort ayni sayilir)
        return [t for t in out if not t.isdigit()]

    errs = []
    for sp, shot, disp, tts, stab, speed in LINES:
        if norm_words(disp) != norm_words(tts):
            errs.append(f"shot{shot} metin-ses uyumsuzlugu")
        if len(disp.split()) < 5:
            errs.append(f"shot{shot} cok kisa/anlamsiz")
    if errs:
        raise SystemExit("DOGRULAMA HATA: " + "; ".join(errs))
    print(f"Dogrulama OK: {len(LINES)} replik metin-ses birebir")


def main():
    validate_lines()
    key = find_key()
    if not key:
        print("HATA: ELEVENLABS_API_KEY bulunamadi (.env).")
        return 2
    voices = pick_voices(key)
    files = gen_lines(key, voices)

    items, total_cursor = [], 0.25
    wavs = []
    for pos, (sp, shot, text, fname) in enumerate(files):
        wav_name = fname[:-4] + ".wav"
        to_wav(os.path.join(VOICE_DIR, fname), os.path.join(VOICE_DIR, wav_name))
        wav_path = os.path.join(VOICE_DIR, wav_name)
        data = compress_pauses(read_wav(wav_path))
        if sp == "bilinmeyen":
            data = phone_eerie_fx(data)
        if TEMPO != 1.0 and len(data) > SR:  # hafif tempo (pitch hafif yukari, anlasilirlik tam)
            idx = np.linspace(0, len(data) - 1, int(len(data) / TEMPO))
            data = np.interp(idx, np.arange(len(data)), data).astype(np.float32)
        # AGENTS 4.17: ilk kelime korunur (basina 0.12sn) + sonuna 0.25sn padding (son hece kesilmez)
        data = np.concatenate([np.zeros(int(0.12 * SR), dtype=np.float32), data,
                               np.zeros(int(0.25 * SR), dtype=np.float32)])
        with wave.open(wav_path, "wb") as wf:
            wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(SR)
            wf.writeframes((np.clip(data, -1, 1) * 32767).astype(np.int16).tobytes())
        wavs.append(data)
        dur = len(data) / SR
        items.append({"i": pos, "speaker": sp, "shot": shot, "text": text,
                      "wav": wav_name, "start": round(total_cursor, 3),
                      "dur": round(dur, 3), "pre": 0.45})
        total_cursor += dur + (GAPS[pos] if pos < len(GAPS) else 0.45)

    # Final secim ekrani icin ekstra dusunme payi (toplam hedef 25-30 sn)
    total = round(max(25.5, total_cursor + 0.25), 3)
    print(f"Toplam sure: {total:.2f} sn | satir: {len(items)}")
    for it in items:
        print(f"  shot{it['shot']} {it['speaker']:11s} {it['start']:6.2f}s +{it['dur']:.2f}s  {it['text'][:54]}")

    by_shot = {it["shot"]: it for it in items}
    s3_end = by_shot[3]["start"] + by_shot[3]["dur"]
    s4_start = by_shot[4]["start"]
    s5_start = by_shot[5]["start"]

    events = {
        "thunder": [0.2, round(by_shot[1]["start"] - 0.15, 3)],
        "tick_start": round(by_shot[3]["start"] - 0.35, 3),
        "buzz": round(s3_end + 0.10, 3),
        "ping": round(s4_start - 0.25, 3),
        "door_handle": round(s5_start - 0.30, 3),
        "freeze": round(s5_start - 0.15, 3),
        "drone_start": round(by_shot[2]["start"], 3),
    }

    n = int(total * SR)
    track = np.zeros(n, dtype=np.float32)

    # Konusma katmani + ducking zarfi
    speech = np.zeros(n, dtype=np.float32)
    for it, data in zip(items, wavs):
        add(speech, data, it["start"], 1.0)
    blk = 1024
    nb = int(math.ceil(n / blk))
    pad = np.pad(np.abs(speech), (0, nb * blk - n))
    rms_blk = np.sqrt((pad.reshape(nb, blk) ** 2).mean(axis=1))
    ker = np.ones(9) / 9
    rms_smooth = np.convolve(np.pad(rms_blk, (4, 4), mode="edge"), ker, mode="valid")
    ref = np.percentile(rms_smooth[rms_smooth > 1e-4], 95) if np.any(rms_smooth > 1e-4) else 1.0
    env_blk = np.clip(rms_smooth / max(ref, 1e-6), 0, 1)
    xs = np.linspace(0, nb - 1, n)
    env = np.interp(xs, np.arange(nb), env_blk).astype(np.float32)

    # Yagmur: konusma RMS'inin %12 seviyesinde (approx -18.4 dB) + konusmada ekstra ducking
    rain_raw = rain_bed(total)[:n]
    rain_rms = float(np.sqrt((rain_raw ** 2).mean())) or 1.0
    rain_scaled = rain_raw * (float(ref) * 0.12 / rain_rms)
    rain_gain = (1.0 - 0.65 * env)
    add(track, rain_scaled * rain_gain, 0, 1.0)

    for tt in events["thunder"]:
        add(track, thunder(), tt, 0.35)

    # Kutu icinden hizlanan tikirtilar (shot 3'te zirve yapar)
    tcur, interval, k = events["tick_start"], 0.48, metal_tick(0.48)
    while tcur < events["buzz"] + 0.5:
        add(track, k, tcur, 1.0)
        interval = max(0.14, interval * 0.87)
        tcur += interval

    add(track, phone_buzz(), events["buzz"], 0.80)
    add(track, ping(), events["ping"], 0.85)
    add(track, door_handle_click(), events["door_handle"], 0.85)

    drone_len = int((total - events["drone_start"]) * SR)
    if drone_len > 0:
        add(track, drone(drone_len), events["drone_start"], 0.70)
    add(track, freeze_sting(), events["freeze"], 0.85)

    track += speech

    # Fon muzigi: konusma RMS'inin %12 seviyesinde + konusmada hafif ducking
    fon_path = next((os.path.join(EP, "assets", "music", fn) for fn in ("fon.mp3", "fon.wav", "fon.ogg")
                     if os.path.exists(os.path.join(EP, "assets", "music", fn))), None)
    if fon_path:
        tmp_wav = os.path.join(EP, "assets", "music", "_fon_tmp.wav")
        subprocess.run([FFMPEG_EXE, "-y", "-v", "error", "-i", fon_path, "-ar", str(SR), "-ac", "1", tmp_wav], check=False)
        if os.path.exists(tmp_wav):
            music = read_wav(tmp_wav)
            tiled = np.zeros(n, dtype=np.float32)
            pos = 0
            while pos < n:
                seg = music[:n - pos]
                tiled[pos:pos + len(seg)] += seg
                pos += len(music)
            tiled *= np.linspace(1.0, 0.85, n)
            mrms = float(np.sqrt((tiled ** 2).mean())) or 1.0
            music_gain = (1.0 - 0.35 * env)
            music_scaled = tiled * (float(ref) * 0.12 / mrms) * music_gain
            track += music_scaled
            print(f"Fon muzigi mikslendi: {fon_path} (konusmanin %12 RMS'i)")

    # Ani sessizlik kesmeleri (AGENTS 4.11): kritik oncesi zemin birden kisilir, sonra geri doner
    for _a, _b in ((events["buzz"] - 0.55, events["buzz"] - 0.08), (events["freeze"] - 0.60, events["freeze"] - 0.10)):
        _i0, _i1 = int(max(_a, 0) * SR), int(min(_b, total) * SR)
        if _i1 > _i0 + 2000:
            track[_i0:_i1] *= np.linspace(1.0, 0.06, _i1 - _i0)
            _i2 = min(len(track), _i1 + int(0.12 * SR))
            if _i2 > _i1:
                track[_i1:_i2] *= np.linspace(0.06, 1.0, _i2 - _i1)

    peak = float(np.max(np.abs(track))) or 1.0
    track = np.tanh(track * (0.92 / peak * 1.15)) * 0.95
    rms0 = float(np.sqrt((track ** 2).mean())) or 1.0
    gain = min(2.2, 10 ** ((-16.5 - 20 * math.log10(rms0)) / 20))
    track = np.tanh(track * gain) * 0.97

    out = os.path.join(EP, "soundtrack.wav")
    with wave.open(out, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes((np.clip(track, -1, 1) * 32767).astype(np.int16).tobytes())

    tl = {"total": total, "fps_hint": 60, "items": items, "events": events}
    json.dump(tl, open(os.path.join(EP, "timeline.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("Yazildi:", out, "ve timeline.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
