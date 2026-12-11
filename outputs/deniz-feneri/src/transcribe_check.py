# -*- coding: utf-8 -*-
"""Gelecekten Fotograf ses denetimi: wav'lari STT ile yaziya dok, metinle karsilastir."""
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


def find_key():
    d = EP
    for _ in range(6):
        p = os.path.join(d, ".env")
        if os.path.exists(p):
            for line in open(p, encoding="utf-8"):
                if line.startswith("ELEVENLABS_API_KEY="):
                    return line.strip().split("=", 1)[1].strip()
        d = os.path.dirname(d)
    return None


def norm(s):
    s = s.replace("İ", "i").replace("I", "ı").lower()
    s = re.sub(r"[^a-zçöüğşış0-9 ]+", " ", s)
    return [w for w in s.split() if w]


def transcribe(key, wav_path):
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


def main():
    key = find_key()
    if not key:
        print("ELEVENLABS_API_KEY yok")
        return 2
    tl = json.load(open(os.path.join(EP, "timeline.json"), encoding="utf-8"))
    only = int(sys.argv[1]) if len(sys.argv) > 1 else None
    issues = 0
    for it in tl["items"]:
        if only is not None and it["shot"] != only:
            continue
        wav = os.path.join(EP, "assets", "voice", it["wav"])
        heard = transcribe(key, wav)
        exp, got = norm(it["text"]), norm(heard)
        sm = difflib.SequenceMatcher(a=exp, b=got)
        diffs = []
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag != "equal":
                diffs.append(f"{tag}: beklenen={' '.join(exp[i1:i2])!r} duyulan={' '.join(got[j1:j2])!r}")
        status = "OK" if not diffs else "HATA"
        if diffs:
            issues += 1
        print(f"\nshot{it['shot']} {it['speaker']} [{status}]")
        print("  beklenen:", it["text"])
        print("  duyulan :", heard.strip())
        for d in diffs:
            print("  fark   :", d)
    print(f"\nToplam hatali replik: {issues}/{len(tl['items'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
