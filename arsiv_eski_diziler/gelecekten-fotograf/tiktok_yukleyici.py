# -*- coding: utf-8 -*-
"""TikTok yukleyici (Content Posting API v2) + otomatik token yenileme.

TIKTOK_ACCESS_TOKEN yoksa ve yenileme bilgileri de yoksa {"durum": "atlandi"} doner.
Access token suresi dolduysa (401) TIKTOK_REFRESH_TOKEN + CLIENT_KEY/SECRET ile
bir kez yenileyip (yeni tokenlari .env'e yazarak) tekrar dener.
Uygulama incelemesi onaylanmamis gizlilik reddinde SELF_ONLY'ye duser.
Asla istisna firlatmaz.
"""
import os
import time

API = "https://open.tiktokapis.com/v2"
_TOKEN_URL = "https://open.tiktokapis.com/v1/oauth/token/"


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
    for k in ("TIKTOK_ACCESS_TOKEN", "TIKTOK_REFRESH_TOKEN", "TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    return env


def _env_yaz(name, value):
    """Degistirilen tokenlari .env dosyasina geri yazar (ilk bulunan .env)."""
    d = os.path.dirname(os.path.abspath(__file__))
    for _ in range(5):
        p = os.path.join(d, ".env")
        if os.path.exists(p):
            lines, found = [], False
            for line in open(p, encoding="utf-8"):
                if line.startswith(name + "="):
                    lines.append(f"{name}={value}\n")
                    found = True
                else:
                    lines.append(line if line.endswith("\n") or not line.strip() else line + "\n")
            if not found:
                lines.append(f"{name}={value}\n")
            with open(p, "w", encoding="utf-8") as f:
                f.writelines(lines)
            return p
        d = os.path.dirname(d)
    return None


def _token_yenile(env):
    """Refresh token ile yeni access token alir; .env'i gunceller. Donus: yeni access token."""
    import requests
    data = {
        "client_key": env.get("TIKTOK_CLIENT_KEY", ""),
        "client_secret": env.get("TIKTOK_CLIENT_SECRET", ""),
        "grant_type": "refresh_token",
        "refresh_token": env.get("TIKTOK_REFRESH_TOKEN", ""),
    }
    r = requests.post(_TOKEN_URL, data=data, timeout=60)
    r.raise_for_status()
    payload = r.json()
    d = payload.get("data") or payload
    yeni = d.get("access_token") or ""
    if not yeni:
        raise RuntimeError(f"TikTok token yenileme yaniti gecersiz: {str(payload)[:200]}")
    env["TIKTOK_ACCESS_TOKEN"] = yeni
    if d.get("refresh_token"):
        env["TIKTOK_REFRESH_TOKEN"] = d["refresh_token"]
        _env_yaz("TIKTOK_REFRESH_TOKEN", d["refresh_token"])
    _env_yaz("TIKTOK_ACCESS_TOKEN", yeni)
    print("tiktok_yukleyici: access token yenilendi (yeni token .env'e yazildi).")
    return yeni


def _init(token, title, privacy, size, chunk, nchunk):
    import requests
    body = {
        "post_info": {
            "title": str(title)[:220],
            "privacy_level": privacy,
            "disable_duplicate": False,
            "disable_comment": False,
            "disable_duet": False,
            "disable_stitch": False,
            "video_cover_timestamp_ms": 1000,
        },
        "source_info": {"source": "FILE_UPLOAD", "video_size": size,
                        "chunk_size": chunk, "total_chunk_count": nchunk},
    }
    r = requests.post(f"{API}/post/publish/video/init/",
                      json=body,
                      headers={"Authorization": f"Bearer {token}",
                               "Content-Type": "application/json; charset=UTF-8"},
                      timeout=120)
    r.raise_for_status()
    data = r.json()
    err = (data.get("error") or {})
    if err.get("code") not in ("ok", None):
        raise RuntimeError(f"TikTok init hata {err.get('code')}: {str(err.get('message', ''))[:200]}")
    d = data.get("data") or {}
    return d.get("publish_id"), d.get("upload_url")


def yukle(video_path, baslik, aciklama=None, gizlilik=None):
    """Videoyu TikTok'a yukler. Donus: {"durum": "yuklendi"|"atlandi"|"hata"|"zaman_asimi", ...}."""
    env = _env_oku()
    token = (env.get("TIKTOK_ACCESS_TOKEN") or "").strip()
    if not token:
        if env.get("TIKTOK_REFRESH_TOKEN") and env.get("TIKTOK_CLIENT_KEY") and env.get("TIKTOK_CLIENT_SECRET"):
            try:
                token = _token_yenile(env)
            except Exception as e:
                return {"durum": "hata", "hata": f"token yenileme basarisiz: {str(e)[:200]}"}
        else:
            return {"durum": "atlandi", "neden": "TIKTOK_ACCESS_TOKEN/REFRESH_TOKEN eksik"}
    if not video_path or not os.path.exists(str(video_path)):
        return {"durum": "hata", "hata": f"video bulunamadi: {video_path}"}
    try:
        import requests
        size = os.path.getsize(str(video_path))
        chunk = 10 * 1024 * 1024
        nchunk = max(1, (size + chunk - 1) // chunk)
        title = str((aciklama or baslik or "KAYIP FREKANS")).strip()[:220]
        priv = gizlilik or "PUBLIC_TO_EVERYONE"
        _yenilendi = [bool(env.get("TIKTOK_REFRESH_TOKEN")) and token == (env.get("TIKTOK_ACCESS_TOKEN") or "")]

        def _init_dene(p):
            nonlocal token
            try:
                return _init(token, title, p, size, chunk, nchunk)
            except Exception as e:
                if "401" in str(e) and env.get("TIKTOK_REFRESH_TOKEN") and env.get("TIKTOK_CLIENT_KEY") and env.get("TIKTOK_CLIENT_SECRET"):
                    print(f"tiktok_yukleyici: 401 (suresi dolmus token {e}); yenilenip tekrar deneniyor...")
                    token = _token_yenile(env)
                    return _init(token, title, p, size, chunk, nchunk)
                raise

        try:
            publish_id, upload_url = _init_dene(priv)
        except Exception as e:
            if priv != "SELF_ONLY":
                print(f"tiktok_yukleyici: gizlilik/init reddi ({e}); SELF_ONLY ile tekrar deneniyor...")
                priv = "SELF_ONLY"
                publish_id, upload_url = _init_dene(priv)
            else:
                raise
        if not publish_id or not upload_url:
            return {"durum": "hata", "hata": "TikTok init: publish_id/upload_url alinamadi"}
        with open(str(video_path), "rb") as f:
            for i in range(nchunk):
                part = f.read(chunk if i < nchunk - 1 else size - i * chunk)
                if not part:
                    break
                start = i * chunk
                end = start + len(part) - 1
                r = requests.put(upload_url, data=part, headers={
                    "Content-Type": "video/mp4",
                    "Content-Length": str(len(part)),
                    "Content-Range": f"bytes {start}-{end}/{size}",
                }, timeout=300)
                if r.status_code not in (200, 201, 206):
                    return {"durum": "hata", "hata": f"TikTok chunk {i + 1}/{nchunk} HTTP {r.status_code}: {r.text[:200]}"}
        for _ in range(24):
            time.sleep(5)
            r = requests.post(f"{API}/post/publish/status/fetch/",
                              json={"publish_id": publish_id},
                              headers={"Authorization": f"Bearer {token}",
                                       "Content-Type": "application/json; charset=UTF-8"},
                              timeout=60)
            r.raise_for_status()
            st = ((r.json().get("data") or {}).get("status") or "")
            if st == "PUBLISH_COMPLETE":
                print(f"tiktok_yukleyici OK: {publish_id} ({priv})")
                return {"durum": "yuklendi", "publish_id": publish_id, "gizlilik": priv}
            if st == "PUBLISH_FAILED":
                return {"durum": "hata", "hata": f"TikTok yayin basarisiz (publish_id={publish_id})"}
        return {"durum": "zaman_asimi", "publish_id": publish_id, "gizlilik": priv,
                "hata": "TikTok durum sorgusu zaman asimi (video yuklendi, isleniyor olabilir)"}
    except Exception as e:
        return {"durum": "hata", "hata": f"{type(e).__name__}: {str(e)[:300]}"}


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 3:
        print("Kullanim: python tiktok_yukleyici.py <video.mp4> <baslik>")
        raise SystemExit(2)
    print(yukle(sys.argv[1], sys.argv[2]))
