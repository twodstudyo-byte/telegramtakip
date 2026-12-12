# -*- coding: utf-8 -*-
"""TikTok yukleyici (Content Posting API v2).

TIKTOK_ACCESS_TOKEN yoksa {"durum": "atlandi"} doner; asla istisna firlatmaz.
Uygulama incelemesi onaylanmamis gizlilik reddinde otomatik SELF_ONLY'ye duser
ve videoyu yine de hesaba aktarir.
"""
import os
import time

API = "https://open.tiktokapis.com/v2"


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
    if os.environ.get("TIKTOK_ACCESS_TOKEN"):
        env["TIKTOK_ACCESS_TOKEN"] = os.environ["TIKTOK_ACCESS_TOKEN"]
    return env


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
    token = (_env_oku().get("TIKTOK_ACCESS_TOKEN") or "").strip()
    if not token:
        return {"durum": "atlandi", "neden": "TIKTOK_ACCESS_TOKEN eksik"}
    if not video_path or not os.path.exists(str(video_path)):
        return {"durum": "hata", "hata": f"video bulunamadi: {video_path}"}
    try:
        import requests
        size = os.path.getsize(str(video_path))
        chunk = 10 * 1024 * 1024
        nchunk = max(1, (size + chunk - 1) // chunk)
        title = str((aciklama or baslik or "KAYIP FREKANS")).strip()[:220]
        priv = gizlilik or "PUBLIC_TO_EVERYONE"
        try:
            publish_id, upload_url = _init(token, title, priv, size, chunk, nchunk)
        except Exception as e:
            if priv != "SELF_ONLY":
                print(f"tiktok_yukleyici: gizlilik/init reddi ({e}); SELF_ONLY ile tekrar deneniyor...")
                priv = "SELF_ONLY"
                publish_id, upload_url = _init(token, title, priv, size, chunk, nchunk)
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
        # Durum sorgula (en fazla ~2 dk)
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
