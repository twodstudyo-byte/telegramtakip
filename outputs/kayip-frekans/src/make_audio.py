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
import time
import traceback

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
        _gbody = ""
        try:
            _gbody = e.read().decode("utf-8", "replace")[:400]
        except Exception:
            pass
        print(f"[make_audio] HTTP {e.code} {method} {path}: {_gbody}")
        raise
    except Exception as e:
        print(f"[make_audio] AG HATASI {method} {path}: {type(e).__name__}: {e}")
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


_YEDEK_SESLER = {
    "mert": "fg8pljYEn5ahwjyOQaro",
    "dis_ses": "7VqWGAWwo2HMrylfKrcm",
    "bilinmeyen": "DpEiQMnL9WxMsymCsjPY",
    "zeynep": "fg8pljYEn5ahwjyOQaro",
}


def _yedek_sesler():
    return {r: {"id": v, "name": r, "labels": None} for r, v in _YEDEK_SESLER.items()}


def pick_voices(key):
    """Turkce tonlamasi en dogal ve dinamik sesleri sec (Mert, Dis Ses, Bilinmeyen).

    Onbellek bozuksa silinip yeniden cekilir; API erisilemezse/yoksa bilinen ses
    kimlikleriyle yedek sozluk doner (surec cokmez, edge-tts fallback devrededir).
    """
    cached = os.path.join(VOICE_DIR, "voices_v2.json")
    if os.path.exists(cached):
        try:
            _c = json.load(open(cached, encoding="utf-8"))
            if isinstance(_c, dict) and _c:
                return _cast_ses_override(_c, None)
            raise ValueError("bos/gecersiz voices onbellegi")
        except Exception as e:
            print(f"[make_audio] voices onbellegi bozuk ({e}); silinip yeniden cekiliyor...")
            try:
                os.remove(cached)
            except Exception:
                pass
    if not key:
        print("[make_audio] ElevenLabs anahtari yok; yedek ses kimlikleri kullaniliyor (edge-tts fallback aktif).")
        return _cast_ses_override(_yedek_sesler(), None)
    try:
        voices = json.loads(api(key, "GET", "/v2/voices?show_legacy=false"))["voices"]
    except Exception as e:
        print(f"[make_audio] ses listesi alinamadi ({type(e).__name__}: {e}); yedek ses kimlikleriyle devam ediliyor...")
        return _cast_ses_override(_yedek_sesler(), None)
    by_id = {v["voice_id"]: v for v in voices}

    # Oncelikli Turkce karakter sesleri (test edilmis, en dogal TR tonlamali)
    preferred = {
        "mert": "fg8pljYEn5ahwjyOQaro",       # Mustafa Silici - Voice Actor (TR)
        "dis_ses": "7VqWGAWwo2HMrylfKrcm",    # Fatih Yildirim - Deep, Clear and Rich (TR)
        "bilinmeyen": "DpEiQMnL9WxMsymCsjPY", # Emrullah Uzun - Storyteller (TR, derin/urpertici)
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
     "Saat gece yarısını geçtiğinde Sinan, atölyedeki antika polis telsizini ilk kez çalıştırdı.",
     "[whispers] Gece yarısını geçmişti. Sinan, atölyedeki antika polis telsizini İLK KEZ çalıştırdı.",
     0.30, 1.12),
    ("mert", 1,
     "Cihaz ısındı, cızırtının arasından yarının tarihini veren bir polis anonsu yükseldi.",
     "Cihaz ISINDI... cızırtının arasından yarının TARİHİNİ veren bir anons yükseldi.",
     0.30, 1.15),
    ("mert", 2,
     "Anonsta bir cinayet ihbarı vardı ve şüpheli olarak benim adım okunuyordu: Sinan!",
     "Anonsta bir cinayet ihbarı vardı... şüpheli olarak BENİM ADIM okunuyordu: SİNAN!",
     0.30, 1.12),
    ("mert", 3,
     "Kalbim hızlandı. Bu ses gelecekten geliyordu, tam yirmi dört saat sonrasından!",
     "[gasps] Kalbim HIZLANDI. Bu ses GELECEKTEN geliyordu... tam yirmi dört saat sonrasından!",
     0.30, 1.18),
    ("bilinmeyen", 4,
     "Tekrarı yok, Sinan. Yarın gece yarısı atölyende olacağız. Kimseye bir şey söyleme.",
     "[whispers] Tekrarı YOK, Sinan. Yarın gece yarısı atölyende OLACAĞIZ. Kimseye bir şey söyleme.",
     0.30, 1.05),
    ("dis_ses", 5,
     "Ve o an kapı üç kez çaldı. Kapıyı açıyor musunuz, yoksa telsizden kaçmaya mı çalışıyorsunuz? Yorumlara yaz!",
     "Ve o an kapı ÜÇ KEZ çaldı. Kapıyı AÇIYOR musunuz... yoksa KAÇIYOR musunuz? Yorumlara yaz!",
     0.30, 1.12),
]
_senaryo_path = os.path.join(EP, "senaryo.json")
if os.path.exists(_senaryo_path):
    try:
        _ham = json.load(open(_senaryo_path, encoding="utf-8"))
        _yuklenen = []
        for _i, d in enumerate(_ham if isinstance(_ham, list) else []):
            if not isinstance(d, dict):
                print(f"[make_audio] senaryo satir {_i} gecersiz (dict degil), atlandi.")
                continue
            _tts = str(d.get("tts") or d.get("text") or "").strip()
            _txt = str(d.get("text") or _tts).strip()
            if not _tts and not _txt:
                print(f"[make_audio] senaryo satir {_i} bos metin, atlandi.")
                continue
            try:
                _shot = int(d.get("shot"))
            except Exception:
                _shot = _i
            _yuklenen.append((str(d.get("speaker") or "dis_ses").strip() or "dis_ses",
                              _shot, _txt, _tts or _txt,
                              d.get("stab"), d.get("speed")))
        if _yuklenen:
            LINES = _yuklenen
            print("senaryo.json yuklendi:", len(LINES), "satir")
        else:
            print("senaryo.json bos/gecersiz; builtin kullaniliyor.")
    except Exception as _e:
        print("senaryo.json okunamadi, builtin kullaniliyor:", _e)

# Satirlar arasi bekleme (shot 3 -> 4 arasi telefon titreme payi; toplam hedef 25-30 sn)
GAPS = [0.45, 0.40, 0.50, 0.80, 0.45]  # AGENTS 4.11 gerilim paylari (0.4-0.8sn)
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


_ELEVEN_KOTA = {"bakildi": False, "kalan": None}
_EDGE_SESLERI = {"mert": "tr-TR-AhmetNeural", "dis_ses": "tr-TR-AhmetNeural",
                 "bilinmeyen": "tr-TR-AhmetNeural", "zeynep": "tr-TR-EmelNeural"}
_SON_HATALAR = []


def _hiz_clamp(deger, varsayilan=1.0):
    """Hiz parametresini guvenli araliga (0.70-1.20) kelepcelelidir.

    Kabul edilen bicimler: 1.12, "1.12", "1.12x", "+12%", "-5%", 112 (yuzde).
    Gecersiz/None degerlerde varsayilan kullanilir. STT tekrar dongusu
    senaryo.json'a farkli hizlar yazsa da format bozuklugu sureci cokmez.
    """
    try:
        if deger is None or (isinstance(deger, str) and not deger.strip()):
            v = float(varsayilan)
        elif isinstance(deger, str):
            s = deger.strip().replace(",", ".")
            if s.endswith("%"):
                v = 100.0 + float(s[:-1])
                v = v / 100.0 if v > 2 else float(s[:-1]) / 100.0 + 1.0
            else:
                v = float(s.rstrip("xX"))
        else:
            v = float(deger)
        if v > 10.0:  # yuzde bicimi (orn. 112 -> 1.12); 2.5 gibi degerler asagi clamp'e gider
            v = v / 100.0
        if not math.isfinite(v):
            v = float(varsayilan)
    except Exception:
        v = float(varsayilan)
    return round(min(1.20, max(0.70, v)), 3)


def _stab_clamp(deger, varsayilan=None):
    """Stability degerini 0.0-1.0 araligina kelepcelelidir."""
    try:
        v = float(STABILITY if varsayilan is None else varsayilan) if deger is None else float(deger)
        if not math.isfinite(v):
            v = float(STABILITY)
    except Exception:
        v = float(STABILITY)
    return round(min(1.0, max(0.0, v)), 3)


def _eleven_hizi(hiz_clampli):
    """Satir hizini (1.0 referans) Eleven taban hizi 0.94'un cevresine bindirir."""
    return round(min(1.20, max(0.70, 0.94 * float(hiz_clampli))), 3)


def _mp3_gecerli_mi(data):
    if not data or len(data) <= 2000:
        return False
    return data[:3] == b"ID3" or data[0] == 0xFF and (data[1] & 0xE0) == 0xE0


def _hata_kodu(e):
    kod = getattr(e, "code", None)
    if kod is None:
        kod = getattr(getattr(e, "response", None), "status_code", None)
    return kod


def _gecici_hata_mi(e):
    kod = _hata_kodu(e)
    if kod in (408, 425, 429) or (isinstance(kod, int) and kod >= 500):
        return True
    s = str(e).lower()
    return any(k in s for k in ("timeout", "timed out", "temporarily", "connection",
                                "reset by peer", "unavailable", "try again"))


def _eleven_kalan(key):
    """Kalan ElevenLabs karakter kotasi (proses basina 1 kez sorulur)."""
    if not key:
        return None
    if _ELEVEN_KOTA["bakildi"]:
        return _ELEVEN_KOTA["kalan"]
    _ELEVEN_KOTA["bakildi"] = True
    try:
        j = json.loads(api(key, "GET", "/v1/user/subscription"))
        _ELEVEN_KOTA["kalan"] = max(0, int(j.get("character_limit") or 0) - int(j.get("character_usage") or 0))
    except Exception as e:
        print(f"  [kota] subscription kontrolu atlandi: {e}")
        _ELEVEN_KOTA["kalan"] = None
    return _ELEVEN_KOTA["kalan"]


def _edge_mp3(text, sp, hiz=1.0):
    """Ucretsiz edge-tts (tr-TR-AhmetNeural) ile mp3 baytlarina cevirir."""
    import asyncio
    import edge_tts
    ses = _EDGE_SESLERI.get(sp, "tr-TR-AhmetNeural")
    _oran = _hiz_clamp(hiz)
    _yuzde = int(round((_oran - 1.0) * 100))
    _rate = f"{_yuzde:+d}%"

    async def _topla():
        buf = bytearray()
        async for parca in edge_tts.Communicate(text, ses, rate=_rate).stream():
            if parca.get("type") == "audio":
                buf.extend(parca.get("data") or b"")
        return bytes(buf)
    return asyncio.run(_topla()), f"edge-tts:{ses}"


def _edge_fallback(clean, sp, hiz=1.0, deneme_sayisi=3):
    """ElevenLabs basarisiz/alternatif yoksa edge-tts'i retry ile dener.

    Gecici aksakliklarda surec cokmez: her deneme loglanir, gecerli mp3
    bulunamazsa son hata detayiyla RuntimeError firlatilir (main yakalar).
    """
    son_hata = None
    for den in range(1, int(deneme_sayisi) + 1):
        try:
            mp3, model = _edge_mp3(clean, sp, hiz)
            if _mp3_gecerli_mi(mp3):
                if den > 1:
                    print(f"[make_audio] edge-tts fallback {den}. denemede basarili ({sp}).")
                return mp3, model
            son_hata = RuntimeError(f"edge-tts gecersiz mp3 dondu ({len(mp3 or b'')} bayt)")
            print(f"[make_audio] edge-tts deneme {den} gecersiz mp3 ({sp}): {son_hata}")
        except Exception as e:
            son_hata = e
            print(f"[make_audio] edge-tts deneme {den} basarisiz ({sp}): {type(e).__name__}: {str(e)[:300]}")
        if den < deneme_sayisi:
            time.sleep(min(2 * den, 8))
    raise RuntimeError(f"TTS fallback tukendi ({sp}): {type(son_hata).__name__}: {son_hata}") from son_hata


def _kota_hatasi_mi(e):
    if _hata_kodu(e) in (401, 403, 429):
        return True
    s = str(e).lower()
    return ("401" in s or "429" in s or "quota" in s or "insufficient" in s
            or "invalid api key" in s or "unauthorized" in s)


def tts_once(key, vid, tts_text, stab, speed, sp):
    """Model sabit: eleven_multilingual_v2 (dogal Turkce tonlama).

    Sertlestirme: metin/hiz/stability dogrulanir (clamp), gecici hatalar
    (5xx/zaman asimi/baglanti) artan beklemeyle 3 kez yeniden denenir;
    kota/401/429 ve kalici hatalarda edge-tts fallback'ine gecilir. Bos
    metin ValueError olarak isaretlenir (cagri tarafi satiri atlar).
    """
    model = "eleven_multilingual_v2"
    clean = _tts_temizle(_tts_duzelt(re.sub(r"\[[^\]]+\]", "", str(tts_text or "")).strip()))
    if not clean:
        raise ValueError(f"bos TTS metni ({sp})")
    hiz = _hiz_clamp(speed)
    if speed is not None and str(speed) != str(hiz):
        print(f"[make_audio] hiz clamp: {speed!r} -> {hiz} ({sp})")
    _stab_clamp(stab)  # dogrulanir; govdedeki stability globalden gelir (mevcut davranis)
    if not key:
        print(f"[make_audio] ElevenLabs anahtari yok; edge-tts fallback ({sp})...")
        return _edge_fallback(clean, sp, hiz)
    _kalan = _eleven_kalan(key)
    if _kalan is not None and _kalan < len(clean) + 500:
        print(f"  [kota] ElevenLabs kalan {_kalan} yetersiz; edge-tts'e geciliyor...")
        return _edge_fallback(clean, sp, hiz)
    body = {
        "text": clean,
        "model_id": model,
        "voice_settings": {
            "stability": STABILITY,
            "similarity_boost": 0.78,
            "style": 0.35,
            "use_speaker_boost": True,
            "speed": _eleven_hizi(hiz),
        },
    }
    son_hata = None
    for den in range(1, 4):
        try:
            mp3 = api(key, "POST", f"/v1/text-to-speech/{vid}", body)
            if not _mp3_gecerli_mi(mp3):
                raise RuntimeError(f"gecersiz mp3 yaniti ({len(mp3 or b'')} bayt)")
            _MODEL_OK[sp] = model
            if den > 1:
                print(f"[make_audio] ElevenLabs {den}. denemede basarili ({sp}).")
            return mp3, model
        except Exception as e:
            son_hata = e
            print(f"[make_audio] ElevenLabs deneme {den}/3 basarisiz ({sp}, kod={_hata_kodu(e)}): "
                  f"{type(e).__name__}: {str(e)[:300]}")
            if _kota_hatasi_mi(e):
                print(f"  [kota] ElevenLabs hata ({e}); edge-tts yedegine geciliyor...")
                return _edge_fallback(clean, sp, hiz)
            if den < 3 and _gecici_hata_mi(e):
                time.sleep(min(2 * den, 8))
                continue
            # Kalici hata (orn. 422): ayni istegi tekrarlamak yerine edge-tts'e dus.
            print(f"[make_audio] kalici ElevenLabs hatasi; edge-tts fallback deneniyor ({sp})...")
            return _edge_fallback(clean, sp, hiz)
    raise RuntimeError(f"ElevenLabs tukendi ({sp}): {son_hata}") from son_hata


def gen_lines(key, voices):
    """Her satiri ayri try/except ile uretir: tek satirdaki TTS aksakligi
    (bos metin, gecersiz mp3, saglayici hatasi) tum sureci cokmez; satir
    atlanir ve hata _SON_HATALAR'a + loga islenir (STT kapisi bunu gorur)."""
    counters, files = {}, []
    _SON_HATALAR.clear()
    for sp0, shot, display, tts_text, stab, speed in LINES:
        sp = str(sp0 or "").strip() or "dis_ses"
        counters[sp] = counters.get(sp, 0) + 1
        voice = (voices or {}).get(sp) or (voices or {}).get("dis_ses")
        if voice is None and voices:
            voice = next(iter(voices.values()))
        if voice is None:
            voice = _yedek_sesler().get(sp) or _yedek_sesler()["dis_ses"]
            print(f"[make_audio] konusmacin sesi yok ({sp}); yedek ses kimligine dusuldu.")
        elif sp not in (voices or {}):
            print(f"[make_audio] tanimsiz konusmacin ({sp}); dis_ses sesine eslendi.")
        _temiz = _tts_temizle(_tts_duzelt(re.sub(r"\[[^\]]+\]", "", str(tts_text or "")).strip()))
        if not _temiz:
            _hata = f"bos TTS metni atlandi (shot={shot}, konusmacin={sp})"
            print(f"[make_audio] HATA: {_hata}")
            _SON_HATALAR.append(_hata)
            continue
        hiz = _hiz_clamp(speed)
        # cache key includes voice_id + settings + text so voice/style updates regenerate cleanly
        sig = f"{voice['id']}|{STABILITY}|{hiz}|{tts_text}"
        _h = hashlib.sha256(sig.encode("utf-8")).hexdigest()[:8]
        fname = f"{sp}-{counters[sp]:02d}-{_h}.mp3"
        path = os.path.join(VOICE_DIR, fname)
        try:
            _onbellegec = False
            if os.path.exists(path) and os.path.getsize(path) > 2000:
                try:
                    _onbellegec = _mp3_gecerli_mi(open(path, "rb").read())
                except Exception:
                    _onbellegec = False
                if not _onbellegec:
                    print(f"[make_audio] bozuk onbellek mp3 siliniyor: {fname}")
                    try:
                        os.remove(path)
                    except Exception:
                        pass
            if not _onbellegec:
                mp3, model = tts_once(key, voice["id"], tts_text, stab, speed, sp)
                if not _mp3_gecerli_mi(mp3):
                    raise RuntimeError(f"uretilen mp3 gecersiz ({len(mp3 or b'')} bayt, {fname})")
                _tmp = path + ".tmp"
                open(_tmp, "wb").write(mp3)
                os.replace(_tmp, path)
                print("generated", fname, len(mp3), "B", model)
            else:
                print("exists", fname)
        except Exception as e:
            _hata = (f"shot={shot} konusmacin={sp}: {type(e).__name__}: {str(e)[:300]}")
            print(f"[make_audio] HATA satir atlandi ({_hata})")
            _SON_HATALAR.append(_hata)
            continue
        files.append((sp, shot, display, fname))
    if _SON_HATALAR:
        print(f"[make_audio] UYARI: {len(_SON_HATALAR)} satir uretilemedi: {_SON_HATALAR}")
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
    """mp3 -> wav donusumu; ffmpeg cikisi loglanir, cikti dogrulanir."""
    r = subprocess.run([FFMPEG_EXE, "-y", "-v", "error", "-i", mp3, "-ar", str(SR), "-ac", "1", wav],
                       capture_output=True, text=True)
    if r.returncode != 0 or not (os.path.exists(wav) and os.path.getsize(wav) > 1000):
        raise RuntimeError(f"ffmpeg donusumu basarisiz ({os.path.basename(mp3)} -> {os.path.basename(wav)}, "
                           f"kod={r.returncode}): {(r.stderr or '')[-400:]}")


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


def whoosh(dur=0.28):
    """Sahne gecisi gerilim vurusu: dusen frekansli gurultu supurmeli (whoosh)."""
    n = int(dur * SR)
    rng = np.random.default_rng(23)
    t = np.arange(n) / SR
    zarf = np.sin(np.pi * np.clip(t / dur, 0, 1)) ** 2  # yumuşak basla/bitir
    gurultu = rng.normal(0, 0.55, n).astype(np.float32)
    # gurultuyu basit integrasyonla yumusat (dusuk gecis hissi)
    gurultu = np.convolve(gurultu, np.ones(24) / 24, mode="same").astype(np.float32)
    chirp = np.sin(2 * np.pi * (760 * t - 1150 * t * t / max(dur, 0.01))).astype(np.float32) * 0.16
    return ((gurultu + chirp) * zarf).astype(np.float32)


def add(track, sig, at_sec, gain=1.0):
    s = int(at_sec * SR)
    e = min(len(track), s + len(sig))
    if s >= len(track) or e <= s:
        return
    track[s:e] += sig[:e - s] * gain


def _main_govde():
    key = find_key()
    if not key:
        print("[make_audio] UYARI: ELEVENLABS_API_KEY bulunamadi; edge-tts fallback ile devam ediliyor.")
    voices = pick_voices(key)
    files = gen_lines(key, voices)
    if not files:
        print(f"[make_audio] HATA: hicbir satir seslendirilemedi ({len(_SON_HATALAR)} hata). "
              "Saglayici/ag durumunu kontrol edin.")
        return 2
    if _SON_HATALAR:
        print(f"[make_audio] UYARI: {len(_SON_HATALAR)} satir eksik uretildi; STT kapisi bunu isaretleyecektir.")

    items, total_cursor = [], 0.25
    wavs = []
    for pos, (sp, shot, text, fname) in enumerate(files):
        wav_name = fname[:-4] + ".wav"
        wav_path = os.path.join(VOICE_DIR, wav_name)
        try:
            to_wav(os.path.join(VOICE_DIR, fname), wav_path)
            data = compress_pauses(read_wav(wav_path))
        except Exception as e:
            print(f"[make_audio] HATA wav donusumu atlandi ({fname}): {type(e).__name__}: {str(e)[:300]}")
            continue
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

    def _shot_bul(n, yedek_idx):
        # Shot numarasi eksikse (atlanmis satir / farkli senaryo) en yakin satira dus;
        # KeyError ile exit code 1 yerine loglu, guvenli devam.
        if n in by_shot:
            return by_shot[n]
        idx = min(max(int(yedek_idx), 0), len(items) - 1)
        print(f"[make_audio] UYARI: shot {n} bulunamadi; {items[idx]['shot']} kullaniliyor.")
        return items[idx]

    _s1, _s2, _s3, _s4, _s5 = (_shot_bul(1, 1), _shot_bul(2, 2), _shot_bul(3, 3),
                               _shot_bul(4, 4), _shot_bul(5, len(items) - 1))
    s3_end = _s3["start"] + _s3["dur"]
    s4_start = _s4["start"]
    s5_start = _s5["start"]

    events = {
        "thunder": [0.2, round(_s1["start"] - 0.15, 3)],
        "tick_start": round(_s3["start"] - 0.35, 3),
        "buzz": round(s3_end + 0.10, 3),
        "ping": round(s4_start - 0.25, 3),
        "door_handle": round(s5_start - 0.30, 3),
        "freeze": round(s5_start - 0.15, 3),
        "drone_start": round(_s2["start"], 3),
        # Sahne gecisleri + ilk-sahne hook kesmesi (2,8 sn) icin whoosh vurulari
        "whoosh": sorted({round(x["start"] - x["pre"], 3) for x in items[1:]} | {2.8}),
    }

    n = int(total * SR)
    track = np.zeros(n, dtype=np.float32)

    # Konusma katmani + ducking zarfi (kapanis replikleri seste vurgulanir)
    speech = np.zeros(n, dtype=np.float32)
    for it, data in zip(items, wavs):
        _kazanc = 1.12 if it["i"] == items[-1]["i"] else 1.0
        add(speech, data, it["start"], _kazanc)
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

    # Sidechain ducking (RMS zarf otomasyonu): ambiyans/muzik konusma aninda
    # taban %12 RMS'den 0.525 katina iner -> konusmayla birlikte yaklasik -24 dB.
    _DUCK = 0.475  # konusmada gain = 1-0.475*1 = 0.525 (-5,6 dB ek kisma)

    # Yagmur: konusma RMS'inin %12 seviyesinde + sidechain ducking
    rain_raw = rain_bed(total)[:n]
    rain_rms = float(np.sqrt((rain_raw ** 2).mean())) or 1.0
    rain_scaled = rain_raw * (float(ref) * 0.12 / rain_rms)
    rain_gain = (1.0 - _DUCK * env)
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
    for _wt in events.get("whoosh", []):
        add(track, whoosh(), _wt, 0.20)
    add(track, whoosh(), max(0.0, total - 4.05), 0.22)  # A/B final karti vurgusu

    track += speech

    # Fon muzigi: konusma RMS'inin %12 seviyesinde + sidechain ducking (yagmurla ayni zarf)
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
            music_gain = (1.0 - _DUCK * env)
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
    # -14 LUFS hedefi (RMS vekili) + -1 dB tepe tavani (0.89)
    rms0 = float(np.sqrt((track ** 2).mean())) or 1.0
    gain = min(3.2, 10 ** ((-14.0 - 20 * math.log10(rms0)) / 20))
    track = np.tanh(track * gain) * 0.89
    print(f"Ses miksaji: -14 LUFS hedefi, tepe tavani -1 dB (gain x{gain:.2f})")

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


def dogrula_satirlari():
    """Dry-run dogrulamasi: LINES'i API cagrisi yapmadan denetler.

    Donus: fatal sorun yoksa 0, bos metin/konusmacisiz satir varsa 2.
    (Hiz/stability bozuk bicimleri clamp ile raporlanip fatal sayilmaz.)
    """
    sorunlar = 0
    for i, (sp, shot, display, tts_text, stab, speed) in enumerate(LINES):
        _temiz = _tts_temizle(_tts_duzelt(re.sub(r"\[[^\]]+\]", "", str(tts_text or "")).strip()))
        _hiz = _hiz_clamp(speed)
        _mesaj = f"satir {i} shot={shot} sp={sp} hiz {speed!r}->{_hiz} stab={_stab_clamp(stab)}"
        if not str(sp or "").strip():
            print(f"[make_audio][dry-run] SORUN {_mesaj}: bos konusmacin")
            sorunlar += 1
        elif not _temiz:
            print(f"[make_audio][dry-run] SORUN {_mesaj}: bos TTS metni")
            sorunlar += 1
        else:
            print(f"[make_audio][dry-run] OK {_mesaj} ({len(_temiz)} karakter)")
    print(f"[make_audio][dry-run] toplam {len(LINES)} satir, sorun: {sorunlar}")
    return 2 if sorunlar else 0


def main():
    """Detayli hata loguyla calistirir; yakalanmayan hatada exit 1 yerine
    traceback + ozet loglanip 2 donulur (gecici TTS aksakligi sureci cokmez)."""
    if "--dry-run" in sys.argv:
        return dogrula_satirlari()
    try:
        return _main_govde()
    except Exception as e:
        print(f"[make_audio] KRITIK HATA: {type(e).__name__}: {e}")
        traceback.print_exc()
        print("[make_audio] Surec exit code 1 ile cokmek yerine detayli log ile sonlandi (kod 2).")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
