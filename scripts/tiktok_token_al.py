# -*- coding: utf-8 -*-
"""TikTok Device Login (RFC 8628) ile token alma.

Akis:
  1) POST /v2/oauth/device/code/  (client_key + scope) -> verification_uri(_complete) + user_code
  2) Kullaniciya dogrulama baglantisi + kod gosterilir, tarayicida acilir
  3) POST /v2/oauth/token/ grant_type=urn:ietf:params:oauth:grant-type:device_code ile yoklama
  4) Gelen access_token (+ refresh_token) .env dosyasina yazilir

Not: www.tiktok.com authorize yolu Akamai WAF'a takildigi icin tarayici redirect'i
yerine cihaz kodu akisi kullanilir (API hostu: open.tiktokapis.com; apex tiktokapis.com
DNS'te cozulemedigi icin taban adres TIKTOK_API_BASE ile degistirilebilir).
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(ROOT, ".env")
SCOPE = "user.info.basic,video.upload,video.publish"


def _env_oku(name):
    v = (os.environ.get(name) or "").strip()
    if v:
        return v
    if os.path.exists(ENV_PATH):
        for line in open(ENV_PATH, encoding="utf-8"):
            if line.startswith(name + "="):
                return line.strip().split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def _env_yaz(name, value):
    lines, found = [], False
    if os.path.exists(ENV_PATH):
        for line in open(ENV_PATH, encoding="utf-8"):
            if line.startswith(name + "="):
                lines.append(f"{name}={value}\n")
                found = True
            else:
                lines.append(line if line.endswith("\n") or not line.strip() else line + "\n")
    if not found:
        lines.append(f"{name}={value}\n")
    with open(ENV_PATH, "w", encoding="utf-8") as f:
        f.writelines(lines)
    print(f"Kaydedildi: .env -> {name}=*** (uzunluk {len(value)})")


def _post(url, data_dict, timeout=60):
    """Form-encoded POST; JSON dondurur. HTTP hatasinda govdeyi ayrica firlatir."""
    body = urllib.parse.urlencode(data_dict).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {e.code}: {raw[:300]}") from None


def main():
    ckey = _env_oku("TIKTOK_CLIENT_KEY").strip()
    csecret = _env_oku("TIKTOK_CLIENT_SECRET").strip()
    if not ckey or not csecret:
        print("HATA: .env'de TIKTOK_CLIENT_KEY ve TIKTOK_CLIENT_SECRET gerekli.")
        return 2
    base = (_env_oku("TIKTOK_API_BASE") or "https://open.tiktokapis.com").strip().rstrip("/")
    dev_url = f"{base}/v2/oauth/device/code/"
    print(f"Cihaz kodu isteniyor: POST {dev_url}")
    try:
        payload = _post(dev_url, {"client_key": ckey, "scope": SCOPE})
    except Exception as e:
        print(f"HATA: cihaz kodu alinamadi: {e}")
        return 1
    d = payload.get("data") or payload
    device_code = d.get("device_code") or ""
    user_code = d.get("user_code") or ""
    veri_complete = d.get("verification_uri_complete") or ""
    veri_uri = d.get("verification_uri") or ""
    if not device_code or not (veri_complete or veri_uri):
        print(f"HATA: beklenmeyen cihaz yaniti (verification_uri_complete yok): {str(payload)[:300]}")
        return 1
    expires_in = int(d.get("expires_in") or 1800)
    interval = max(2, int(d.get("interval") or 5))
    hedef = veri_complete or veri_uri
    print("\n=== TikTok onayi gerekli ===")
    if veri_complete:
        print(f"Dogrulama baglantisi: {veri_complete}")
    else:
        print(f"Dogrulama baglantisi: {veri_uri}")
        if user_code:
            print(f"Kullanici kodu: {user_code}")
    if user_code and veri_complete:
        print(f"Kullanici kodu (gerekirse): {user_code}")
    print(f"Sure dolumu: ~{expires_in} sn. Tarayicida aciliyor...")
    try:
        webbrowser.open(hedef)
    except Exception:
        pass

    token_url = f"{base}/v2/oauth/token/"
    deadline = time.time() + expires_in
    while time.time() < deadline:
        time.sleep(interval)
        try:
            resp = _post(token_url, {
                "client_key": ckey,
                "client_secret": csecret,
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": device_code,
            }, timeout=60)
        except Exception as e:
            msg = str(e)
            if "authorization_pending" in msg:
                continue
            if "slow_down" in msg:
                interval += 5
                continue
            print(f"HATA: token yoklama basarisiz: {msg[:300]}")
            return 1
        rd = resp.get("data") or resp
        atok = rd.get("access_token") or ""
        if atok:
            print("\nTIKTOK_ACCESS_TOKEN alindi.")
            _env_yaz("TIKTOK_ACCESS_TOKEN", atok)
            if rd.get("refresh_token"):
                print("TIKTOK_REFRESH_TOKEN alindi.")
                _env_yaz("TIKTOK_REFRESH_TOKEN", rd["refresh_token"])
            print("Tamam. Artık tiktok_yukleyici.py bu tokenlarla yukleme yapabilir.")
            return 0
        err = (resp.get("error") or {})
        ecode = str(err.get("code") or rd.get("error") or "")
        if "authorization_pending" in ecode:
            continue
        if "slow_down" in ecode:
            interval += 5
            continue
        if ecode and ecode not in ("ok", ""):
            print(f"HATA: TikTok token hatasi {ecode}: {str(err.get('message', ''))[:200]}")
            return 1
    print("HATA: cihaz kodu suresi doldu (onay gelmedi); tekrar calistirin.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
