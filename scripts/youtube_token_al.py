# -*- coding: utf-8 -*-
"""Google OAuth2 ile YOUTUBE_REFRESH_TOKEN uretir.

- .env'deki YOUTUBE_CLIENT_ID / YOUTUBE_CLIENT_SECRET'i okur.
- Yerel tarayicida Google onay penceresini acar (InstalledAppFlow.run_local_server).
- Onaylaninca refresh token'i ekrana yazdirir ve .env'e kaydeder.

On hazirlik: Google Cloud Console > APIs & Services > Credentials >
OAuth istemcisi (Tur: Masaustu uygulamasi) olusturup YouTube Data API v3'u etkinlestirin;
CLIENT_ID/SECRET'i .env'e yazin.
"""
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(ROOT, ".env")
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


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
    lines = []
    found = False
    if os.path.exists(ENV_PATH):
        for line in open(ENV_PATH, encoding="utf-8"):
            if line.startswith(name + "="):
                lines.append(f"{name}={value}\n")
                found = True
            else:
                lines.append(line if line.endswith("\n") or line == "" else line + "\n")
    if not found:
        lines.append(f"{name}={value}\n")
    with open(ENV_PATH, "w", encoding="utf-8") as f:
        f.writelines(lines)
    print(f"Kaydedildi: .env -> {name}=*** (uzunluk {len(value)})")


def main():
    cid = _env_oku("YOUTUBE_CLIENT_ID")
    csec = _env_oku("YOUTUBE_CLIENT_SECRET")
    if not cid or not csec:
        print("HATA: .env'de YOUTUBE_CLIENT_ID ve YOUTUBE_CLIENT_SECRET gerekli.")
        print("Google Cloud Console > APIs & Services > Credentials > OAuth istemcisi (Masaustu) olusturun;")
        print("YouTube Data API v3'u etkinlestirin. Degerleri .env'e yazip tekrar calistirin.")
        return 2
    from google_auth_oauthlib.flow import InstalledAppFlow
    info = {
        "installed": {
            "client_id": cid,
            "client_secret": csec,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["http://localhost"],
        }
    }
    _make = (getattr(InstalledAppFlow, "from_client_secrets_info", None)
             or getattr(InstalledAppFlow, "from_client_config"))
    flow = _make(info, SCOPES)
    print("Tarayicida Google onay penceresi aciliyor... onayi verin.")
    try:
        creds = flow.run_local_server(port=0, timeout_seconds=600)
    except TypeError:
        creds = flow.run_local_server(port=0)
    except Exception as e:
        print(f"HATA: onay tamamlanamadi ({e}). Tekrar calistirip tarayicidan onay verin.")
        return 1
    rtok = creds.refresh_token or ""
    if not rtok:
        print("HATA: refresh token alinamadi (onay sirasinda offline access istenmis olmali).")
        return 1
    print("\nYOUTUBE_REFRESH_TOKEN:")
    print(rtok)
    _env_yaz("YOUTUBE_REFRESH_TOKEN", rtok)
    print("Tamam. Artık youtube_yukleyici.py bu token ile yukleme yapabilir.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
