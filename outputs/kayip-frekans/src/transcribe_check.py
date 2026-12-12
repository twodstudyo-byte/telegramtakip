# -*- coding: utf-8 -*-
"""STT/Whisper ses dogrulama kapisi: timeline.json repliklerini yaziya dokup metinle karsilastirir.

Saglayici sirasi: Groq Whisper (whisper-large-v3-turbo) -> ElevenLabs Scribe (yedek).
Her replik icin normalize kelime dizisi benzerligi (SequenceMatcher) hesaplanir;
esik altindaki replik "hatali" sayilir. auto_producer bu kapaci ses adimindan sonra
calistirir: hatali replik varsa ilgili ses onbellegi silinip yeniden seslendirilir;
uc denemede de gecemezse render ASLA alinmaz (fail-closed).

Kullanim:  python transcribe_check.py [--rapor stt_raporu.json] [shot_no]
Cikis kodu: 0 = tum replikler gecti, 1 = hatali replik var, 2 = saglayici/veri hatasi.
"""
import difflib
import json
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import requests

EP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ESIK = 0.90


def env_deger(name):
    """Once gercek ortam degiskeni (GitHub Actions secret), sonra yukari .env dosyasi."""
    v = (os.environ.get(name) or "").strip()
    if v:
        return v
    d = EP
    for _ in range(6):
        p = os.path.join(d, ".env")
        if os.path.exists(p):
            for line in open(p, encoding="utf-8"):
                if line.startswith(name + "="):
                    return line.strip().split("=", 1)[1].strip().strip('"').strip("'")
        d = os.path.dirname(d)
    return None


def norm(s):
    s = s.replace("İ", "i").replace("I", "ı").lower()
    s = re.sub(r"[^a-zçöüğşış0-9 ]+", " ", s)
    return s.split()


def transcribe_groq(key, wav_path):
    with open(wav_path, "rb") as f:
        r = requests.post(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {key}"},
            files={"file": (os.path.basename(wav_path), f, "audio/wav")},
            data={"model": "whisper-large-v3-turbo", "language": "tr", "response_format": "json"},
            timeout=300,
        )
    r.raise_for_status()
    return r.json().get("text", "")


def transcribe_elevenlabs(key, wav_path):
    with open(wav_path, "rb") as f:
        r = requests.post(
            "https://api.elevenlabs.io/v1/speech-to-text",
            headers={"xi-api-key": key},
            files={"file": (os.path.basename(wav_path), f, "audio/wav")},
            data={"model_id": "scribe_v1", "language_code": "tur"},
            timeout=300,
        )
    r.raise_for_status()
    return r.json().get("text", "")


def saglayicilar():
    out = []
    gk = env_deger("GROQ_API_KEY")
    if gk:
        out.append(("groq-whisper", gk, transcribe_groq))
    ek = env_deger("ELEVENLABS_API_KEY")
    if ek:
        out.append(("elevenlabs-scribe", ek, transcribe_elevenlabs))
    return out


def transcribe(wav_path, providers):
    """Ilk basarili saglayicinin metnini (metin, saglayici_adi) doner; hepsi duserse RuntimeError."""
    errors = []
    for name, key, fn in providers:
        try:
            return fn(key, wav_path), name
        except Exception as e:
            errors.append(f"{name}: {e}")
    raise RuntimeError("; ".join(errors) or "STT anahtari yok (GROQ_API_KEY / ELEVENLABS_API_KEY)")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    rapor_path, only = None, None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--rapor" and i + 1 < len(argv):
            rapor_path = argv[i + 1]
            i += 2
            continue
        try:
            only = int(a)
        except ValueError:
            pass
        i += 1

    tl_path = os.path.join(EP, "timeline.json")
    if not os.path.exists(tl_path):
        print(f"STT kapisi: timeline.json yok ({tl_path})")
        return 2
    tl = json.load(open(tl_path, encoding="utf-8"))
    providers = saglayicilar()
    if not providers:
        print("STT kapisi: GROQ_API_KEY / ELEVENLABS_API_KEY bulunamadi; kapı fail-closed kapanıyor.")
        return 2

    rapor = {"ok": True, "esik": ESIK, "toplam_sure": tl.get("total"),
             "saglayici_kullanim": {}, "hatali": [], "kalemler": []}
    items = [it for it in tl.get("items", []) if only is None or it.get("shot") == only]
    for it in items:
        wav = os.path.join(EP, "assets", "voice", it["wav"])
        entry = {"shot": it.get("shot"), "speaker": it.get("speaker"),
                 "beklenen": it.get("text", ""), "duyulan": "", "ratio": 0.0, "ok": False}
        if not os.path.exists(wav):
            entry["hata"] = f"wav yok: {wav}"
            rapor["hatali"].append(entry)
            rapor["kalemler"].append(entry)
            rapor["ok"] = False
            print(f"\nshot{it.get('shot')} {it.get('speaker')} [HATA] wav yok: {it['wav']}")
            continue
        try:
            heard, prov = transcribe(wav, providers)
        except Exception as e:
            print(f"STT kapisi: tum saglayicilar basarisiz ({e}); fail-closed.")
            return 2
        rapor["saglayici_kullanim"][prov] = rapor["saglayici_kullanim"].get(prov, 0) + 1
        exp, got = norm(it["text"]), norm(heard)
        ratio = difflib.SequenceMatcher(a=exp, b=got).ratio() if (exp or got) else 1.0
        entry.update({"duyulan": heard.strip(), "ratio": round(ratio, 3), "ok": ratio >= ESIK, "saglayici": prov})
        if not entry["ok"]:
            rapor["hatali"].append(entry)
            rapor["ok"] = False
        rapor["kalemler"].append(entry)
        print(f"\nshot{it.get('shot')} {it.get('speaker')} [{'OK' if entry['ok'] else 'HATA'}] ratio={ratio:.3f} ({prov})")
        print("  beklenen:", it["text"])
        print("  duyulan :", heard.strip())

    print(f"\nToplam hatali replik: {len(rapor['hatali'])}/{len(items)} | sure: {tl.get('total')} sn | esik: {ESIK}")
    if rapor_path:
        with open(rapor_path, "w", encoding="utf-8") as f:
            json.dump(rapor, f, ensure_ascii=False, indent=1)
        print("Rapor yazildi:", rapor_path)
    return 0 if rapor["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
