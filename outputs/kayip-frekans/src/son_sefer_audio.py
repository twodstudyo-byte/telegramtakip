# -*- coding: utf-8 -*-
"""
SON SEFER: 04:12 - Bolum 1 ses uretimi (ElevenLabs v3 + sinematik SFX).
 -> assets/son_sefer/voice/*.wav + timeline_son_sefer.json + soundtrack_son_sefer.wav

Satirlar ekrandaki altyaziyla BIREBIR ayni tam cumledir (AGENTS 2/4.2):
  dis_ses (fisilti), arda (nefes nefese sok), anons (mekanik),
  selim (sert supheci), defne (titrek fisilti), dis_ses (final cagrisi)

Miksaj (AGENTS 4.1):
  tren yolu ambiyansi + gerilim dronu = konusma RMS'inin %12'si, ducking'li.
Kullanim: python son_sefer_audio.py
"""
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
import wave

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
EP = os.path.dirname(HERE)
VOICE_DIR = os.path.join(EP, "assets", "son_sefer", "voice")
os.makedirs(VOICE_DIR, exist_ok=True)
SR = 44100


def find_key():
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


# Rol -> voice (ses-yonetimi: once sesleri listele, karaktere uygun sec, hikaye_durumuna yaz)
VOICES = {
    # dis ses: derin, fisiltili gece anlaticisi (Fatih Yildirim - Deep, Clear and Rich)
    "dis_ses": {"id": "7VqWGAWwo2HMrylfKrcm", "name": "Fatih Yildirim - Deep, Clear and Rich"},
    # arda: panikli, enerjik genc erkek (Mustafa Silici - Energetic Commercial)
    "arda": {"id": "uxXY4QvpsdWFe6Yigtlq", "name": "Mustafa Silici - Energetic Commercial"},
    # anons: mekanik, otoriter anons (Emrullah Uzun - Storyteller + islemeli vagon efekti)
    "anons": {"id": "DpEiQMnL9WxMsymCsjPY", "name": "Emrullah Uzun - Storyteller"},
    # selim: sert, otoriter kontrolor (Mustafa Silici - Voice Actor)
    "selim": {"id": "fg8pljYEn5ahwjyOQaro", "name": "Mustafa Silici - Voice Actor"},
    # defne: genc kadin, titrek fisilti (Irem - Social Media)
    "defne": {"id": "R0D8QjgVyRju4HRoCrIC", "name": "Irem - Social Media"},
}

# (speaker, hedef_baslangic_sn, gorunen_altyazi, tts_metni, stability, style, speed)
# GORUNEN METIN = TTS METNI (etiketler disinda birebir ayni tam cumle)
LINES = [
    ("dis_ses", 0.30,
     "Gece 04:12... Son metroya bindin ama tren hiçbir durakta durmuyor.",
     "[whispers] Gece dört on iki... Son metroya BİNDİN ama tren hiçbir durakta DURMUYOR.",
     0.24, 0.78, 1.20),
    ("arda", 5.10,
     "Ne oluyor lan?! Kadıköy durağını çoktan geçtik... Neden durmuyoruz?!",
     "[gasps] Ne oluyor LAN?! Kadıköy durağını çoktan GEÇTİK... Neden DURMUYORUZ?!",
     0.24, 0.78, 1.20),
    ("anons", 9.60,
     "Sayın Arda Yılmaz... Bu trenden sağ inmek için aranızdaki sahtekarı bulmalısınız.",
     "Sayın Arda Yılmaz... Bu trenden sağ İNMEK için aranızdaki SAHTEKARI bulmalısınız.",
     0.24, 0.78, 1.20),
    ("selim", 14.85,
     "O kadına sakın yaklaşma evlat! Biletinde isim bile yazmıyor!",
     "O KADINA sakın yaklaşma EVLAT! Biletinde isim bile YAZMIYOR!",
     0.24, 0.78, 1.20),
    ("defne", 18.90,
     "Yalan söylüyor! O üniforma ona ait değil, cebinde kanlı bir anahtar var!",
     "[whispers] Yalan SÖYLÜYOR! O üniforma ona ait DEĞİL, cebinde KANLI bir anahtar var!",
     0.24, 0.78, 1.20),
    ("dis_ses", 23.40,
     "Tünel bitiyor! Selim'e mi inanacaksın, Defne'ye mi? Yorumlara yaz!",
     "Tünel BİTİYOR! Selim'e mi İNANACAKSIN, Defne'ye mi? Yorumlara yaz!",
     0.24, 0.78, 1.20),
]

_MIN_GAP = 0.32  # gerilim nefesi (AGENTS 4.11: kelimeler arasi 0.12sn altina inilmez)
# eleven_v3'te speed parametresi neredeyse etkisiz (0.7 vs 1.2 arasi ~%3 sure farki olculdu).
# Sure kontrolu ffmpeg WSOLA atempo ile: pitch degismez, kelime butunlugu bozulmaz,
# ic sessizlikler 0.12sn altina inmez (compress_pauses keep=0.15 ile korunur).
ATEMPO = float(os.environ.get("SON_SEFER_TEMPO", "1.19"))
_MODEL_OK = {}


def tts_once(key, vid, tts_text, stab, style, speed, sp):
    order = ["eleven_v3", "eleven_multilingual_v2"]
    if sp in _MODEL_OK:
        order = [_MODEL_OK[sp]] + [m for m in order if m != _MODEL_OK[sp]]
    last_err = None
    for model in order:
        clean = tts_text if model == "eleven_v3" else re.sub(r"\[[^\]]+\]", "", tts_text).strip()
        # speed icin geri dusus: 1.2 desteklenmezse 1.1 / 1.0
        for spd in (speed, 1.1, 1.0):
            body = {
                "text": clean,
                "model_id": model,
                "voice_settings": {
                    "stability": stab,
                    "similarity_boost": 0.80,
                    "style": style,
                    "use_speaker_boost": True,
                    "speed": spd,
                },
            }
            try:
                mp3 = api(key, "POST", f"/v1/text-to-speech/{vid}", body)
                _MODEL_OK[sp] = model
                if spd != speed:
                    print(f"  speed {speed} desteklenmedi, {spd} kullanildi ({sp})")
                return mp3, model
            except Exception as e:
                last_err = e
                continue
        print(f"  {model} olmadi ({sp}), siradaki deneniyor...")
    raise last_err


def gen_lines(key):
    counters, files = {}, []
    for sp, target, display, tts_text, stab, style, speed in LINES:
        counters[sp] = counters.get(sp, 0) + 1
        sig = f"{VOICES[sp]['id']}|{stab}|{style}|{speed}|{tts_text}"
        h = hashlib.sha256(sig.encode("utf-8")).hexdigest()[:8]
        fname = f"{sp}-{counters[sp]:02d}-{h}.mp3"
        path = os.path.join(VOICE_DIR, fname)
        if not (os.path.exists(path) and os.path.getsize(path) > 2000):
            mp3, model = tts_once(key, VOICES[sp]["id"], tts_text, stab, style, speed, sp)
            open(path, "wb").write(mp3)
            print("generated", fname, len(mp3), "B", model)
        else:
            print("exists", fname)
        files.append((sp, target, display, fname))
    return files


def compress_pauses(data, min_sil=0.20, keep=0.12, amp=0.04):
    """Satir ici asiri uzun sessizlikleri kirpar (kelime butunlugu bozulmaz)."""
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


def anons_fx(data):
    """Mekanik anons: bant gecisi + ince metalik yanki (anlasilirlik tam korunur)."""
    hp = np.empty_like(data)
    acc = 0.0
    a_hp = 0.94
    for i, x in enumerate(data):
        acc = a_hp * (acc + x - (data[i - 1] if i > 0 else 0.0))
        hp[i] = acc
    lp = lowpass(hp, 0.42)
    delay = int(0.048 * SR)
    out = lp * 0.95
    if len(out) > delay:
        out[delay:] += lp[:-delay] * 0.22
    # hafif metalik halka (2.4 kHz)
    t = np.arange(len(out)) / SR
    ring = 0.05 * np.sin(2 * np.pi * 2400 * t) * np.minimum(np.abs(lp), 1.0) * 4.0
    out = out + ring
    out = np.nan_to_num(out, nan=0.0, posinf=0.0, neginf=0.0)
    pk = float(np.max(np.abs(out))) or 1.0
    pk_in = float(np.max(np.abs(data))) or 1.0
    return (out * (pk_in / pk)).astype(np.float32)


def to_wav(mp3, wav):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", mp3, "-ar", str(SR), "-ac", "1", wav], check=True)


def read_wav(path):
    with wave.open(path) as w:
        n = w.getnframes()
        data = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    return data


# ---------------- SFX sentezi ----------------
def lowpass(x, k):
    # tek kutuplu bir-pole: acc = k*(acc+v) (kararli; DC kazanci k/(1-k))
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):
        acc = k * (acc + v)
        y[i] = acc
    return y


def highpass(x, k):
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):
        acc = k * (acc + v - (x[i - 1] if i > 0 else 0.0))
        y[i] = acc
    return y


def train_bed(dur, seed=13):
    """Metro ambiyansi: dusuk frekansli ray tıklaması + vagon uğultusu + jiggle."""
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    rumble = lowpass(rng.normal(0, 1, n).astype(np.float32), 0.035) * 3.2
    hum = (0.35 * np.sin(2 * np.pi * 58 * t) + 0.2 * np.sin(2 * np.pi * 116.3 * t + 1.2)).astype(np.float32)
    # ray tikiri: 1.8 Hz ritim (tek kopya seker) + ikinci katman
    click = np.zeros(n, dtype=np.float32)
    c = np.zeros(int(0.09 * SR), dtype=np.float32)
    tt = np.arange(len(c)) / SR
    c = (np.sin(2 * np.pi * 900 * tt) * 0.5 + rng.normal(0, 0.5, len(c)).astype(np.float32)) * np.exp(-tt * 55)
    period = int(0.55 * SR)
    for s in range(0, n - len(c), period):
        off = int(rng.uniform(0, 0.03 * SR))
        e = min(n, s + off + len(c))
        click[s + off:e] += c[:e - s - off]
    # vagon sallanma (yavas AM)
    sway = (1.0 + 0.25 * np.sin(2 * np.pi * 0.35 * t)).astype(np.float32)
    return (rumble * 0.55 + hum * 0.10 + click * 0.45) * sway


def drone(n, seed=17):
    """Gerilim dronu: duser frekans + yavas nefes (AGENTS 4.11)."""
    rng = np.random.default_rng(seed)
    t = np.arange(n) / SR
    swell = np.clip(t / 2.0, 0, 1) * np.clip((n / SR - t) / 1.5, 0, 1)
    breathe = 0.6 + 0.4 * np.sin(2 * np.pi * 0.16 * t)
    sig = (0.16 * np.sin(2 * np.pi * 52 * t) + 0.10 * np.sin(2 * np.pi * 78.5 * t + 0.7)
           + 0.05 * np.sin(2 * np.pi * 104 * t + 2.1))
    sub = lowpass(rng.normal(0, 1, n).astype(np.float32), 0.012) * 1.6
    return ((sig * breathe + sub * 0.35) * swell).astype(np.float32)


def sting(dur=1.6, seed=23, pitch=52.0):
    """Anons onu gerilim vurusu: ani sessizlik + metalik darbe."""
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    x = rng.normal(0, 1, n).astype(np.float32) * np.exp(-t * 3.2) * (1 - np.exp(-t * 30))
    metal = (np.sin(2 * np.pi * 311 * t) * 0.3 + np.sin(2 * np.pi * 466 * t) * 0.2) * np.exp(-t * 7)
    boom = np.sin(2 * np.pi * pitch * t) * np.exp(-t * 3.4) * 0.9
    return (x * 0.5 + metal + boom).astype(np.float32)


def fluoro_buzz(dur=1.6, seed=29):
    """Floresan titreme vizesi (anons aninda)."""
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    gate = (np.sin(2 * np.pi * 47 * t) * 0.5 + 0.5 > rng.uniform(0.35, 0.75, n)).astype(np.float32)
    gate = lowpass(gate, 0.4)
    sig = np.sin(2 * np.pi * 6900 * t) * 0.12 + np.sin(2 * np.pi * 13800 * t) * 0.05
    return (sig * gate * np.clip(t / 0.05, 0, 1)).astype(np.float32)


def tunnel_whoosh(dur=2.2, seed=31):
    """Tunel agzi: hizlanan ruzgar + ray tikirlari hizlanir."""
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    # k = ornek-bazli (dizi) olabilen bir-pole lowpass
    y = np.empty(n, dtype=np.float32)
    acc = 0.0
    k_arr = 0.10 + 0.25 * (t / dur)
    x = rng.normal(0, 1, n).astype(np.float32)
    for i in range(n):
        acc = k_arr[i] * (acc + x[i])
        y[i] = acc
    wind = y
    env = np.clip(t / 0.4, 0, 1) * np.clip((dur - t) / 0.6, 0, 1)
    return (wind * env * 4.0).astype(np.float32)


def key_jingle():
    """Anahtar metal pariltisi (Defne repligi oncesi)."""
    n = int(0.7 * SR)
    t = np.arange(n) / SR
    sig = np.zeros(n, dtype=np.float32)
    for f, a, d in ((2093, 0.5, 9.0), (2637, 0.35, 11.0), (3136, 0.25, 13.0)):
        sig += a * np.sin(2 * np.pi * f * t) * np.exp(-t * d)
    return sig


def add(track, sig, at_sec, gain=1.0):
    s = int(at_sec * SR)
    e = min(len(track), s + len(sig))
    if s >= len(track) or e <= s:
        return
    track[s:e] += sig[:e - s] * gain


def main():
    key = find_key()
    if not key:
        print("HATA: ELEVENLABS_API_KEY bulunamadi (.env).")
        return 2
    files = gen_lines(key)

    # Satirlari hedef baslangiclara gore diza (gerilim nefesi korunur, sikistirma yok)
    items, wavs = [], []
    cursor = None
    for pos, (sp, target, text, fname) in enumerate(files):
        wav_name = fname[:-4] + ".wav"
        wav_path = os.path.join(VOICE_DIR, wav_name)
        to_wav(os.path.join(VOICE_DIR, fname), wav_path)
        data = compress_pauses(read_wav(wav_path), min_sil=0.20, keep=0.15)
        if ATEMPO != 1.0 and len(data) > SR:
            # pitch korumali hizlandirma (WSOLA); sonradan hicbir sikistirma yapilmaz
            tmp_in = os.path.join(VOICE_DIR, "_tmp_in.wav")
            tmp_out = os.path.join(VOICE_DIR, "_tmp_out.wav")
            with wave.open(tmp_in, "wb") as wf:
                wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(SR)
                wf.writeframes((np.clip(data, -1, 1) * 32767).astype(np.int16).tobytes())
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", tmp_in,
                            "-filter:a", f"atempo={ATEMPO:.4f}", "-ar", str(SR), "-ac", "1",
                            tmp_out], check=True)
            data = read_wav(tmp_out)
            for _tp in (tmp_in, tmp_out):
                try:
                    os.remove(_tp)
                except OSError:
                    pass
        if sp == "anons":
            data = anons_fx(data)
        # AGENTS 4.2: her sesin sonuna 0.25 sn sessizlik padding
        data = np.concatenate([data, np.zeros(int(0.25 * SR), dtype=np.float32)])
        with wave.open(wav_path, "wb") as wf:
            wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(SR)
            wf.writeframes((np.clip(data, -1, 1) * 32767).astype(np.int16).tobytes())
        dur = len(data) / SR
        start = target if cursor is None else max(target, cursor + _MIN_GAP)
        items.append({"i": pos, "speaker": sp, "text": text, "wav": wav_name,
                      "start": round(start, 3), "dur": round(dur, 3), "pre": 0.45})
        wavs.append(data)
        cursor = start + dur

    total = round(max(28.0, cursor + 0.45), 3)
    print(f"Toplam sure: {total:.2f} sn | satir: {len(items)}")
    for it in items:
        print(f"  {it['speaker']:9s} {it['start']:6.2f}s +{it['dur']:.2f}s  {it['text'][:56]}")

    by_sp = {it["speaker"]: it for it in items}
    anons = by_sp["anons"]
    selim = by_sp["selim"]
    defne = by_sp["defne"]
    final = by_sp["dis_ses"]  # son dis ses (final cagrisi) - ilk dis ses ayri
    first = items[0]

    events = {
        "red_on": round(anons["start"] - 0.30, 3),          # vagon isiklari kirmiziya doner
        "sting": round(anons["start"] - 0.95, 3),           # anons onu gerilim vurusu
        "buzz": round(anons["start"] - 0.18, 3),            # floresan vizesi
        "key": round(defne["start"] - 0.55, 3),             # anahtar pariltisi
        "whoosh": round(final["start"] - 0.85, 3),          # tunel agzi
        "boom": round(final["start"] + 2.25, 3),           # A/B kartlari onu gerilim vurusu
        "drone_start": round(items[2]["start"] - 0.6, 3),   # anons esnasinda dron baslar
    }

    n = int(total * SR)
    track = np.zeros(n, dtype=np.float32)
    speech = np.zeros(n, dtype=np.float32)
    for it, data in zip(items, wavs):
        add(speech, data, it["start"], 1.0)

    # ducking zarfi (blok RMS)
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

    # --- TREN YOLU: konusma RMS'inin %12'si (AGENTS 4.1) + ducking ---
    train_raw = train_bed(total)[:n]
    tr_rms = float(np.sqrt((train_raw ** 2).mean())) or 1.0
    train_scaled = train_raw * (float(ref) * 0.12 / tr_rms)
    train_gain = (1.0 - 0.55 * env)
    add(track, train_scaled * train_gain, 0, 1.0)

    # --- GERILIM DRONU: yine %12 seviyesi ---
    d0 = events["drone_start"]
    i0 = int(d0 * SR)
    if i0 < n - SR:
        d_sig = drone(n - i0)
        d_rms = float(np.sqrt((d_sig ** 2).mean())) or 1.0
        d_scaled = d_sig * (float(ref) * 0.12 / d_rms) * (1.0 - 0.45 * env[i0:i0 + len(d_sig)])
        add(track, d_scaled, d0, 1.0)

    # --- anons onu: ani sessizlik kesmesi (AGENTS 4.11) ---
    for _a, _b in ((events["sting"] - 0.55, events["sting"] - 0.06),
                   (events["boom"] - 0.70, events["boom"] - 0.10)):
        _i0, _i1 = int(max(_a, 0) * SR), int(min(_b, total) * SR)
        if _i1 > _i0 + 2000:
            track[_i0:_i1] *= np.linspace(1.0, 0.05, _i1 - _i0)
            _i2 = min(len(track), _i1 + int(0.14 * SR))
            if _i2 > _i1:
                track[_i1:_i2] *= np.linspace(0.05, 1.0, _i2 - _i1)

    add(track, sting(), events["sting"], 0.80)
    add(track, fluoro_buzz(), events["buzz"], 0.55)
    add(track, key_jingle(), events["key"], 0.55)
    add(track, tunnel_whoosh(), events["whoosh"], 0.75)
    add(track, sting(dur=1.8, seed=41, pitch=44.0), events["boom"], 0.60)

    track += speech

    # fon muzigi (varsa %12 + ducking)
    fon_path = next((os.path.join(EP, "assets", "music", fn) for fn in ("fon.mp3", "fon.wav")
                     if os.path.exists(os.path.join(EP, "assets", "music", fn))), None)
    if fon_path:
        tmp_wav = os.path.join(EP, "assets", "son_sefer", "_fon_tmp.wav")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", fon_path, "-ar", str(SR), "-ac", "1", tmp_wav], check=False)
        if os.path.exists(tmp_wav):
            music = read_wav(tmp_wav)
            tiled = np.zeros(n, dtype=np.float32)
            pos = 0
            while pos < n:
                seg = music[:n - pos]
                tiled[pos:pos + len(seg)] += seg
                pos += len(music)
            mrms = float(np.sqrt((tiled ** 2).mean())) or 1.0
            music_scaled = tiled * (float(ref) * 0.12 / mrms) * (1.0 - 0.4 * env)
            track += music_scaled
            print("Fon muzigi mikslendi:", fon_path, "(konusmanin %12 RMS'i)")

    peak = float(np.max(np.abs(track))) or 1.0
    track = np.tanh(track * (0.92 / peak * 1.15)) * 0.95
    rms0 = float(np.sqrt((track ** 2).mean())) or 1.0
    gain = min(2.2, 10 ** ((-16.5 - 20 * math.log10(rms0)) / 20))
    track = np.tanh(track * gain) * 0.97

    out = os.path.join(EP, "soundtrack_son_sefer.wav")
    with wave.open(out, "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(SR)
        wf.writeframes((np.clip(track, -1, 1) * 32767).astype(np.int16).tobytes())

    tl = {"total": total, "fps_hint": 60, "items": items, "events": events}
    json.dump(tl, open(os.path.join(EP, "timeline_son_sefer.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    # ses yonetimi: secilen sesleri kalici kaydet (son bolumler ayni sesle)
    durum_path = os.path.join(EP, "son_sefer_durum.json")
    durum = {"dizi": "SON SEFER: 04:12", "bolum": 1, "voices": VOICES}
    if os.path.exists(durum_path):
        try:
            durum.update(json.load(open(durum_path, encoding="utf-8")))
            durum["voices"] = VOICES
        except Exception:
            pass
    json.dump(durum, open(durum_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("Yazildi:", out, "ve timeline_son_sefer.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
