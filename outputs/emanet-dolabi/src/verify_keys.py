# -*- coding: utf-8 -*-
"""Kök .env anahtar doğrulama + canlı bağlantı testleri (değerler maskeli)."""
import json
import os
import sys
import urllib.error
import urllib.request

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ENV_PATH = r"C:\Users\Ayas\Documents\Varsayılan Proje\.env"
env = {}
for line in open(ENV_PATH, encoding="utf-8"):
    line = line.strip()
    if "=" in line and not line.startswith("#"):
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")


def get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"raw": raw[:300]}


print("=== .env anahtar kontrolu ===")
for k in ["INSTAGRAM_ACCESS_TOKEN", "INSTAGRAM_ACCOUNT_ID", "ELEVENLABS_API_KEY",
          "OPENROUTER_API_KEY", "GEMINI_API_KEY"]:
    v = env.get(k)
    if v:
        print(f"{k}: TANIMLI len={len(v)} last4=...{v[-4:]}")
    else:
        print(f"{k}: EKSIK")

print()
print("=== INSTAGRAM canli test (beklenen: twodstudyo) ===")
tok = env.get("INSTAGRAM_ACCESS_TOKEN")
igid = env.get("INSTAGRAM_ACCOUNT_ID")
if tok and igid:
    st, d = get(f"https://graph.facebook.com/v21.0/{igid}?fields=id,username",
                {"Authorization": f"Bearer {tok}"})
    print("ONCE /me:")
    stm, dm2 = get("https://graph.facebook.com/v21.0/me?fields=id,username",
                   {"Authorization": f"Bearer {tok}"})
    print("HTTP", stm, json.dumps(dm2, ensure_ascii=False)[:300])
    print("HTTP", st)
    print(json.dumps(d, ensure_ascii=False)[:700])
    if d.get("username"):
        print("KULLANICI ESLESMESI:", "OK @twodstudyo" if d["username"] == "twodstudyo"
              else f"FARKLI: @{d['username']}")
    if st == 200:
        st2, dm = get(f"https://graph.facebook.com/v21.0/{igid}/media?fields=id,comments_count,timestamp,permalink&limit=3",
                      {"Authorization": f"Bearer {tok}"})
        print("MEDYA HTTP", st2)
        for m in (dm.get("data") or [])[:3]:
            print("  medya:", m.get("id"), "| yorum:", m.get("comments_count"), "|", m.get("timestamp"))
        if not (dm.get("data") or []):
            print("  medya listesi:", json.dumps(dm, ensure_ascii=False)[:300])
else:
    print("Test atlandi: INSTAGRAM_ACCESS_TOKEN / INSTAGRAM_ACCOUNT_ID eksik")

print()
print("=== ELEVENLABS ===")
k = env.get("ELEVENLABS_API_KEY")
if k:
    st, d = get("https://api.elevenlabs.io/v1/user/subscription", {"xi-api-key": k})
    print("HTTP", st, "| tier:", d.get("tier"), "| kullanilan:", d.get("character_count"),
          "| limit:", d.get("character_limit"))

print()
print("=== OPENROUTER ===")
k = env.get("OPENROUTER_API_KEY")
if k:
    st, d = get("https://openrouter.ai/api/v1/auth/key", {"Authorization": f"Bearer {k}"})
    print("auth/key HTTP", st, json.dumps(d, ensure_ascii=False)[:500])
    st2, d2 = get("https://openrouter.ai/api/v1/credits", {"Authorization": f"Bearer {k}"})
    print("credits HTTP", st2, json.dumps(d2, ensure_ascii=False)[:400])
else:
    print("OPENROUTER_API_KEY yok, test atlandi")
