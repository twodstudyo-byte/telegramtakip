# -*- coding: utf-8 -*-
"""TikTok OAuth2: tarayicidan TIKTOK_ACCESS_TOKEN + TIKTOK_REFRESH_TOKEN alir, .env'e yazar.

- .env'deki TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET bilgilerini okur.
- Redirect URI: TIKTOK_REDIRECT_URI ortam degiskeni, yoksa http://127.0.0
  (TikTok uygulama ayarlarindaki Redirect URI ile BIREBIR ayni olmali).
- Tarayicida onay penceresini acar, yerel sunucuda ?code=... callback'ini bekler,
  kodu access/refresh token ile degistirip .env'e kaydeder.
"""
import os
import secrets
import sys
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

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


def main():
    ckey = _env_oku("TIKTOK_CLIENT_KEY").strip()
    csecret = _env_oku("TIKTOK_CLIENT_SECRET").strip()
    if not ckey or not csecret:
        print("HATA: .env'de TIKTOK_CLIENT_KEY ve TIKTOK_CLIENT_SECRET gerekli.")
        print("developers.tiktok.com > Uygulamaniz > Clients and Authentication Keys bolumunden alin;")
        print("Redirect URI alanina ayni degeri (varsayilan http://127.0.0:8080/) kaydedin.")
        return 2
    # Sandbox kaydi ile birebir: http://127.0.0:8080/ (sondaki / dahil)
    redirect_uri = (_env_oku("TIKTOK_REDIRECT_URI") or "http://127.0.0:8080/").strip()
    parsed = urllib.parse.urlparse(redirect_uri)
    port = parsed.port or 8080
    host = parsed.hostname or "127.0.0.1"
    state = secrets.token_hex(8)
    # PKCE (S256): Desktop OAuth v2 icin gerekli
    import base64 as _b64
    import hashlib as _hl
    code_verifier = secrets.token_urlsafe(64)[:96]
    code_challenge = _b64.urlsafe_b64encode(_hl.sha256(code_verifier.encode("utf-8")).digest()).decode("ascii").rstrip("=")
    qs = urllib.parse.urlencode({
        "client_key": ckey,
        "response_type": "code",
        "scope": SCOPE,
        "redirect_uri": redirect_uri,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    })
    auth_url = f"https://tiktok.com/v2/auth/authorize?{qs}"
    print("TikTok onay URL'si tarayicida aciliyor (acilmazsa kopyalayin):")
    print(auth_url)
    try:
        webbrowser.open(auth_url)
    except Exception:
        pass

    sonuc = {}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            sonuc["code"] = (q.get("code") or [""])[0]
            sonuc["state"] = (q.get("state") or [""])[0]
            sonuc["error"] = (q.get("error") or [""])[0]
            body = b"<h2>TikTok onayi alindi. Bu sayfayi kapatip terminale donebilirsiniz.</h2>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            threading.Thread(target=self.server.shutdown, daemon=True).start()

        def log_message(self, *a):
            pass

    # Redirect URI http://127.0.0 biciminde olabilir; bind icin tam adres gerekir (OAuth parametresi degismez)
    bind_host = "127.0.0.1" if host in ("127.0.0", "localhost", "") else host
    try:
        server = HTTPServer((bind_host, port), H)
    except OSError as e:
        print(f"HATA: yerel sunucu {bind_host}:{port} acilamadi ({e}).")
        print("Port dolu/yetki sorunu olabilir. TikTok uygulama ayarlarindaki Redirect URI ile ayni degeri")
        print("TIKTOK_REDIRECT_URI=http://127.0.0.1:8765 olarak .env'e yazip (uygulama ayarinda da ayni adresi kaydedin) tekrar deneyin.")
        return 1
    server.timeout = 240
    print(f"Yerel callback bekleniyor: {redirect_uri} (port {port}, 240 sn)...")
    try:
        server.handle_request()
    except Exception as e:
        print(f"HATA: yerel sunucu: {e}")
        return 1
    finally:
        try:
            server.server_close()
        except Exception:
            pass
    if sonuc.get("error"):
        print(f"HATA: TikTok onayi reddedildi/hata: {sonuc['error']}")
        return 1
    code = sonuc.get("code") or ""
    if not code:
        print("HATA: callback'te code alinamadi (sure dolmus olabilir); tekrar deneyin.")
        return 1
    if sonuc.get("state") != state:
        print("UYARI: state uyusmuyor; yine de kod degistirilecektir.")
    import requests
    r = requests.post(
        "https://open.tiktokapis.com/v1/oauth/token/",
        data={
            "client_key": ckey,
            "client_secret": csecret,
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=120,
    )
    r.raise_for_status()
    payload = r.json()
    d = payload.get("data") or payload
    atok = d.get("access_token") or ""
    rtok = d.get("refresh_token") or ""
    if not atok:
        print(f"HATA: token yaniti gecersiz: {str(payload)[:300]}")
        return 1
    print("\nTIKTOK_ACCESS_TOKEN alindi.")
    _env_yaz("TIKTOK_ACCESS_TOKEN", atok)
    if rtok:
        print("TIKTOK_REFRESH_TOKEN alindi.")
        _env_yaz("TIKTOK_REFRESH_TOKEN", rtok)
    print("Tamam. Artık tiktok_yukleyici.py bu tokenlarla yukleme yapabilir.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
