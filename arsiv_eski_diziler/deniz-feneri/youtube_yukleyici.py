# -*- coding: utf-8 -*-
"""YouTube Shorts yukleyici (Data API v3).

Anahtarlar eksikse {"durum": "atlandi"} doner; asla istisna firlatmaz.
Gerekli env: YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN
(Token alma: python scripts/youtube_token_al.py)
"""
import os

ETIKETLER = ["Shorts", "gerilim", "interaktif", "twodstudyo"]


def _env_oku():
    env = {}
    d = os.path.dirname(os.path.abspath(__file__))
    for _ in range(5):
        p = os.path.join(d, ".env")
        if os.path.exists(p):
            for line in open(p, encoding="utf-8"):
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    env[k.strip()] = v.strip().strip('"').strip("'")
            break
        d = os.path.dirname(d)
    for k in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    return env


def yukle(video_path, baslik, aciklama=None, etiketler=None, gizlilik="public"):
    """Videoyu Shorts olarak yukler. Donus: {"durum": "yuklendi"|"atlandi"|"hata", ...} (asla raise etmez)."""
    env = _env_oku()
    cid = (env.get("YOUTUBE_CLIENT_ID") or "").strip()
    csec = (env.get("YOUTUBE_CLIENT_SECRET") or "").strip()
    rtok = (env.get("YOUTUBE_REFRESH_TOKEN") or "").strip()
    if not (cid and csec and rtok):
        return {"durum": "atlandi", "neden": "YOUTUBE_CLIENT_ID/SECRET/REFRESH_TOKEN eksik"}
    if not video_path or not os.path.exists(str(video_path)):
        return {"durum": "hata", "hata": f"video bulunamadi: {video_path}"}
    try:
        from google.auth.transport.requests import Request as _Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload
        creds = Credentials(token=None, refresh_token=rtok, client_id=cid,
                            client_secret=csec, token_uri="https://oauth2.googleapis.com/token")
        creds.refresh(_Request())
        youtube = build("youtube", "v3", credentials=creds)
        tags = list(etiketler or ETIKETLER)
        desc = (aciklama or "").strip()
        for t in tags:
            if f"#{t}" not in desc:
                desc = f"{desc} #{t}".strip()
        body = {
            "snippet": {
                "title": str(baslik or "KAYIP FREKANS")[:100],
                "description": desc[:5000],
                "tags": tags,
                "categoryId": "24",  # Eglence
            },
            "status": {"privacyStatus": gizlilik or "public", "selfDeclaredMadeForKids": False},
        }
        media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True,
                                chunksize=8 * 1024 * 1024)
        req = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
        resp, done = None, False
        while not done:
            status, resp = req.next_chunk()
            if status:
                print(f"youtube_yukleyici: yukleme %{int(status.progress() * 100)}", flush=True)
            done = resp is not None
        vid = (resp or {}).get("id", "")
        print(f"youtube_yukleyici OK: {vid}")
        return {"durum": "yuklendi", "video_id": vid, "url": f"https://youtu.be/{vid}" if vid else ""}
    except Exception as e:
        return {"durum": "hata", "hata": f"{type(e).__name__}: {str(e)[:300]}"}


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 3:
        print("Kullanim: python youtube_yukleyici.py <video.mp4> <baslik>")
        raise SystemExit(2)
    print(yukle(sys.argv[1], sys.argv[2]))
