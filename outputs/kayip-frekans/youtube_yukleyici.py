# -*- coding: utf-8 -*-
"""YouTube Shorts yukleyici (Data API v3).

Anahtarlar eksikse {"durum": "atlandi"} doner; asla istisna firlatmaz.
Gerekli env: YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN
(Token alma: python scripts/youtube_token_al.py)
"""
import json
import os
import re
from datetime import datetime, timezone

ETIKETLER = ["Shorts", "gerilim", "interaktif", "twodstudyo"]


# ---------------- merkezi cift-yayin kilidi (ascilamaz, en basta) ----------------
def _hikaye_yolu():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "hikaye_durumu.json")


def _yayin_gecmisi_yolu():
    _kok = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(_kok, "data", "yayin_gecmisi.json")


def _son_yayinlanan_bolum():
    _son = 0
    try:
        _hd = json.load(open(_hikaye_yolu(), encoding="utf-8"))
        for _v in ((_hd.get("series_status") or {}).values()):
            try:
                _son = max(_son, int((_v or {}).get("son_yayinlanan_bolum") or 0))
            except Exception:
                pass
        for _p in (_hd.get("published_premieres") or []):
            if isinstance(_p, dict) and _p.get("bolum") is not None:
                try:
                    _son = max(_son, int(_p["bolum"]))
                except Exception:
                    pass
    except Exception:
        pass
    return _son


def _gecmis_oku():
    try:
        _v = json.load(open(_yayin_gecmisi_yolu(), encoding="utf-8"))
        return _v if isinstance(_v, list) else []
    except Exception:
        return []


def _bolum_no_bul(video_path, baslik, aciklama, bolum_no):
    if bolum_no:
        try:
            return int(bolum_no)
        except Exception:
            pass
    for _metin in (os.path.basename(str(video_path or "")), str(baslik or ""), str(aciklama or "")):
        _m = re.search(r"(?i)bolum[-_ ]?(\d+)", _metin) or re.search(r"(?i)bölüm\s*(\d+)", _metin)
        if _m:
            return int(_m.group(1))
    return 0


def _kilit_kontrol(video_path=None, baslik="", aciklama="", bolum_no=None):
    """Yayinlanmis bolum tekrar yuklenemez: kilitliyse neden sozlugu, degilse None.

    1) bolum_no <= hikaye son_yayinlanan_bolum ise kesin kilit.
    2) Ayni platformda ayni bolum/baslik son 24 saatte yuklendiyse kilit.
    API'ye hic istek atmadan, fonksiyonun en basinda calisir.
    """
    _ep = _bolum_no_bul(video_path, baslik, aciklama, bolum_no)
    _son = _son_yayinlanan_bolum()
    if _ep and _son and _ep <= _son:
        return {"durum": "kilitli",
                "neden": f"Zaten yayinlandi - kilitli (bolum {_ep} <= son_yayinlanan_bolum {_son})",
                "bolum_no": _ep}
    _now = datetime.now(timezone.utc)
    _baslik_norm = " ".join(str(baslik or "").lower().split())
    for _e in _gecmis_oku():
        if not isinstance(_e, dict) or str(_e.get("platform") or "") != "youtube":
            continue
        try:
            _t = datetime.fromisoformat(str(_e.get("yukleme_at") or "").replace("Z", "+00:00"))
            if _t.tzinfo is None:
                _t = _t.replace(tzinfo=timezone.utc)
        except Exception:
            continue
        if (_now - _t).total_seconds() > 24 * 3600:
            continue
        _ayni_bolum = _ep and _e.get("bolum_no") is not None and int(_e["bolum_no"]) == _ep
        _ayni_baslik = _baslik_norm and " ".join(str(_e.get("baslik") or "").lower().split()) == _baslik_norm
        if _ayni_bolum or _ayni_baslik:
            return {"durum": "kilitli",
                    "neden": f"Zaten yayinlandi - kilitli (son 24 saatte yuklendi: {_e.get('baslik') or _ep})",
                    "bolum_no": _ep}
    return None


def _gecmise_yaz(baslik, bolum_no, video_id):
    try:
        _yol = _yayin_gecmisi_yolu()
        os.makedirs(os.path.dirname(_yol), exist_ok=True)
        _liste = _gecmis_oku()
        _liste.append({"platform": "youtube", "bolum_no": int(bolum_no or 0), "baslik": str(baslik or ""),
                       "video_id": video_id, "yukleme_at": datetime.now(timezone.utc).isoformat()})
        json.dump(_liste, open(_yol, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    except Exception:
        pass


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
    for k in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN",
              "GEMINI_API_KEY", "POLLINATIONS_API_KEY"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    return env


KAPAK_MODEL_VARSAYILAN = "imagen-4.0-generate-001"


def _youtube_servis(env=None):
    """Mevcut YouTube kimlik bilgileriyle Data API v3 servisi kurar (eksikse exception)."""
    env = env or _env_oku()
    cid = (env.get("YOUTUBE_CLIENT_ID") or "").strip()
    csec = (env.get("YOUTUBE_CLIENT_SECRET") or "").strip()
    rtok = (env.get("YOUTUBE_REFRESH_TOKEN") or "").strip()
    if not (cid and csec and rtok):
        raise RuntimeError("YOUTUBE_CLIENT_ID/SECRET/REFRESH_TOKEN eksik")
    from google.auth.transport.requests import Request as _Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    creds = Credentials(token=None, refresh_token=rtok, client_id=cid,
                        client_secret=csec, token_uri="https://oauth2.googleapis.com/token")
    creds.refresh(_Request())
    return build("youtube", "v3", credentials=creds)


def kanal_videolari(svc=None, env=None):
    """Kanaldaki TUM videolari (videoId, title) olarak listeler.

    channels().list(mine=True, part="contentDetails") -> uploads playlist ->
    playlistItems().list (sayfali). Donus: [{"video_id":..., "title":...}, ...]
    """
    svc = svc or _youtube_servis(env)
    ch = svc.channels().list(mine=True, part="contentDetails").execute()
    items = (ch or {}).get("items") or []
    if not items:
        return []
    uploads = (((items[0].get("contentDetails") or {}).get("relatedPlaylists") or {})
               .get("uploads") or "")
    if not uploads:
        return []
    out, gorulen, token, kullanilan_tokenlar = [], set(), None, set()
    while True:
        if token in kullanilan_tokenlar:  # ayni sayfa token'i tekrar: sonsuz dongu engeli
            break
        kullanilan_tokenlar.add(token)
        kw = {"playlistId": uploads, "part": "snippet,contentDetails", "maxResults": 50}
        if token:
            kw["pageToken"] = token
        resp = svc.playlistItems().list(**kw).execute() or {}
        for it in (resp.get("items") or []):
            snip = it.get("snippet") or {}
            det = it.get("contentDetails") or {}
            vid = str(det.get("videoId") or ((snip.get("resourceId") or {}).get("videoId") or "")).strip()
            if not vid or vid in gorulen:
                continue
            gorulen.add(vid)
            out.append({"video_id": vid, "title": str(snip.get("title") or vid)})
        token = resp.get("nextPageToken")
        if not token:
            return out


def _belgesel_kapak_fn():
    """belgesel_uretici.kapak_uret'i ayni dizinden importlib ile yukler."""
    import importlib.util as _ilu
    _p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "belgesel_uretici.py")
    _spec = _ilu.spec_from_file_location("belgesel_kapak", _p)
    _m = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_m)
    return _m.kapak_uret


def tum_kapaklari_yenile(svc=None, env=None, kapak_fn=None, tmpdir=None, videolar=None,
                         model=KAPAK_MODEL_VARSAYILAN, bildir_fn=None):
    """Kanallaki tum videolarin kapagini saf gorsel (yazisiz) olarak yeniler.

    Her video icin imagen-4.0-generate-001 oncelikli kapak uretilir ve
    thumbnails().set ile aninda guncellenir. Bir videoda kota/hata olursa
    digerlerine gecilir; gecici dosyalar her durumda silinir.
    Donus: {"toplam": n, "guncellendi": k, "hatalar": [...], "sonuclar": [...]}
    """
    import tempfile as _tf
    env = env or _env_oku()
    svc = svc or _youtube_servis(env)
    kapak_fn = kapak_fn or _belgesel_kapak_fn()
    liste = videolar if videolar is not None else kanal_videolari(svc=svc, env=env)
    from googleapiclient.http import MediaFileUpload
    kendi_tmp = tmpdir is None
    tmpdir = tmpdir or _tf.mkdtemp(prefix="yt_kapak_yenile_")
    sonuclar, hatalar = [], []
    try:
        for v in liste:
            vid = str(v.get("video_id") or "").strip()
            baslik = str(v.get("title") or vid)
            if not vid:
                continue
            kapak = os.path.join(tmpdir, f"kapak_{vid}.jpg")
            try:
                kapak_fn(baslik,
                         f"Extreme cinematic hero image visualizing '{baslik}', one dramatic "
                         "focal subject, high-contrast cinematic lighting, photorealistic, "
                         "wide 16:9 full-bleed composition, no text, no letters, no typography",
                         kapak, env, model=model)
                svc.thumbnails().set(videoId=vid,
                                     media_body=MediaFileUpload(kapak, mimetype="image/jpeg")).execute()
                sonuclar.append({"video_id": vid, "title": baslik, "durum": "guncellendi",
                                  "url": f"https://www.youtube.com/watch?v={vid}"})
                print(f"Kapak guncellendi: {vid} - {baslik[:60]}", flush=True)
                if bildir_fn is not None:
                    try:
                        bildir_fn(f"Kapak güncellendi: {baslik[:80]}\nhttps://www.youtube.com/watch?v={vid}")
                    except Exception:
                        pass
            except Exception as e:
                hata = f"{type(e).__name__}: {str(e)[:220]}"
                hatalar.append({"video_id": vid, "title": baslik, "hata": hata})
                sonuclar.append({"video_id": vid, "title": baslik, "durum": "hata", "hata": hata})
                print(f"Kapak hatasi ({vid}), diger videoya geciliyor: {hata}", flush=True)
            finally:
                for _f in (kapak, kapak + ".ham.jpg"):
                    try:
                        if os.path.exists(_f):
                            os.remove(_f)
                    except Exception:
                        pass
    finally:
        if kendi_tmp:
            try:
                os.rmdir(tmpdir)
            except Exception:
                pass
    return {"toplam": len(sonuclar),
            "guncellendi": sum(1 for s in sonuclar if s["durum"] == "guncellendi"),
            "hatalar": hatalar, "sonuclar": sonuclar}


def yukle(video_path, baslik, aciklama=None, etiketler=None, gizlilik="public", bolum_no=None):
    """Videoyu Shorts olarak yukler. Donus: {"durum": "yuklendi"|"atlandi"|"hata"|"kilitli", ...} (asla raise etmez).

    Merkezi cift-yayin kilidi EN BASTA calisir: bolum hikayede yayinlanmis
    (bolum_no <= son_yayinlanan_bolum) veya ayni baslik/bolum son 24 saatte
    yuklenmisse API'ye hic istek atmadan {"durum": "kilitli"} doner.
    """
    baslik = _temiz_baslik(baslik)
    _kilit = _kilit_kontrol(video_path, baslik, aciklama, bolum_no)
    if _kilit:
        print(f"Zaten yayinlandi - kilitli: {_kilit['neden']}", flush=True)
        return _kilit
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
        _gecmise_yaz(baslik, _bolum_no_bul(video_path, baslik, aciklama, bolum_no), vid)
        return {"durum": "yuklendi", "video_id": vid, "url": f"https://youtu.be/{vid}" if vid else ""}
    except Exception as e:
        return {"durum": "hata", "hata": f"{type(e).__name__}: {str(e)[:300]}"}


def _temiz_baslik(baslik):
    """Basliktan teknik eki sondajlarini temizler: (Yeni Kurgu)/(Test)/v2 vb. kalmaz."""
    t = str(baslik or "").strip()
    for _ in range(3):
        t2 = re.sub(r"\s*[\(\[]\s*(yeni kurgu|test|deneme|teknik|revize|final|v\d+)[^)\]]*[\)\]]\s*$",
                    "", t, flags=re.IGNORECASE).strip().rstrip("|-–—").strip()
        if t2 == t:
            break
        t = t2
    return t


def _slug(metin):
    t = str(metin or "").replace("İ", "i").replace("I", "ı").lower()
    for a, b in (("ş", "s"), ("ğ", "g"), ("ü", "u"), ("ö", "o"), ("ç", "c"), ("ı", "i")):
        t = t.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def _belgesel_kilit_kontrol(baslik):
    """Belgesel ayri kilidi: dizi bolum kilidi UYGULANMAZ.

    Yalnizca tam baslik eslesmesi (data/yayin_gecmisi.json, platform=youtube)
    veya belgesel slug/eslesmesi (data/belgesel_gecmisi.json konu/baslik)
    durumunda kilitler. Boylece "Bolum 1: Giris" iceren belgesel basliklari
    dizi bolum kilidine (bolum_no <= son) takilmaz.
    """
    _norm = " ".join(str(baslik or "").lower().split())
    _slug_b = _slug(baslik)
    if not _norm:
        return None
    for _e in _gecmis_oku():
        if str(_e.get("platform") or "") != "youtube":
            continue
        if " ".join(str(_e.get("baslik") or "").lower().split()) == _norm:
            return {"durum": "kilitli",
                    "neden": "Zaten yayinlandi - kilitli (belgesel tam baslik eslesmesi: yayin_gecmisi)",
                    "bolum_no": 0}
    # Not: data/belgesel_gecmisi.json konu SECIM gecmisidir (uretim oncesi yazilir);
    # yukleme kilidi yalnizca yayinlanmis kayitlara (yayin_gecmisi) bakar, yoksa
    # ayni kosudaki ilk yukleme de kendini kilitlerdi. Slug kontrolu bu yuzden
    # yayin_gecmisi basliklarina uygulanir.
    for _e in _gecmis_oku():
        if str(_e.get("platform") or "") != "youtube":
            continue
        if _slug(_e.get("baslik")) == _slug_b and _slug_b:
            return {"durum": "kilitli",
                    "neden": "Zaten yayinlandi - kilitli (belgesel slug eslesmesi: yayin_gecmisi)",
                    "bolum_no": 0}
    return None


def _ses_dogrula(video_path):
    """Ses akisinin duyulabilir oldugunu volumedetect ile dogrular.

    Donus: (okey_bool, mean_volume_db_veya_None). mean_volume <= -35 dB veya
    ses akisi yoksa False: yukleme hicbir API'ye gitmeden kesilir (ses kilidi).
    """
    import shutil
    import subprocess
    ff = shutil.which("ffmpeg") or "ffmpeg"
    try:
        r = subprocess.run([ff, "-i", str(video_path), "-vn", "-af", "volumedetect", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=600)
        cikis = (r.stderr or "") + (r.stdout or "")
    except Exception as e:
        return False, None, f"ffprobe/ffmpeg calistirilamadi: {e}"
    m = re.search(r"mean_volume:\s*(-?[\d.]+)\s*dB", cikis)
    if not m:
        return False, None, "ses akisi bulunamadi (volumedetect ciktisi yok)"
    deger = float(m.group(1))
    return (deger > -35.0), deger, ""


def yukle_uzun(video_path, baslik, aciklama="", etiketler=None, thumbnail_path=None, bolum_no=None):
    """Uzun format (belgesel) videosunu Shorts etiketi olmadan yukler.

    Aciklamaya zaman damgali chapters blogu aynen yazilir; thumbnail verilirse
    yukleme sonrasi thumbnails.set ile kapak atanir. Belgesel ayri kilidi en
    basta calisir: dizi bolum kilidi (bolum_no <= son) UYGULANMAZ, yalnizca
    belgesel slug / tam baslik eslesmesi kontrol edilir.
    Donus: {"durum": "yuklendi"|"atlandi"|"hata"|"kilitli", ...} (raise etmez).
    """
    baslik = _temiz_baslik(baslik)
    _kilit = _belgesel_kilit_kontrol(baslik)
    if _kilit:
        print(f"Zaten yayinlandi - kilitli: {_kilit['neden']}", flush=True)
        return _kilit
    env = _env_oku()
    cid = (env.get("YOUTUBE_CLIENT_ID") or "").strip()
    csec = (env.get("YOUTUBE_CLIENT_SECRET") or "").strip()
    rtok = (env.get("YOUTUBE_REFRESH_TOKEN") or "").strip()
    if not (cid and csec and rtok):
        return {"durum": "atlandi", "neden": "YOUTUBE_CLIENT_ID/SECRET/REFRESH_TOKEN eksik"}
    if not video_path or not os.path.exists(str(video_path)):
        return {"durum": "hata", "hata": f"video bulunamadi: {video_path}"}
    # Ses dogrulama kilidi: sessiz video API'ye hic gitmeden kesilir.
    _ses_ok, _ses_db, _ses_not = _ses_dogrula(video_path)
    print(f"youtube_yukleyici_uzun: ses dogrulama mean_volume={_ses_db} dB okey={_ses_ok}", flush=True)
    if not _ses_ok:
        return {"durum": "sessiz_reddedildi",
                "neden": f"Ses dogrulanamadi (mean_volume={_ses_db} dB <= -35 dB veya ses yok); yukleme iptal edildi. {_ses_not}",
                "mean_volume_db": _ses_db}
    try:
        from google.auth.transport.requests import Request as _Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload
        creds = Credentials(token=None, refresh_token=rtok, client_id=cid,
                            client_secret=csec, token_uri="https://oauth2.googleapis.com/token")
        creds.refresh(_Request())
        youtube = build("youtube", "v3", credentials=creds)
        tags = [t for t in list(etiketler or ["belgesel", "turkiye", "bilim", "tarih", "kesif"])
                if str(t).lower() != "shorts"]
        desc = (aciklama or "").replace("#Shorts", "").strip()
        body = {
            "snippet": {
                "title": str(baslik or "Belgesel")[:100],
                "description": desc[:5000],
                "tags": tags,
                "categoryId": "27",  # Egitim / belgesel
            },
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False,
                       "madeForKids": False},
        }
        media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True,
                                chunksize=8 * 1024 * 1024)
        req = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
        resp, done = None, False
        while not done:
            status, resp = req.next_chunk()
            if status:
                print(f"youtube_yukleyici_uzun: yukleme %{int(status.progress() * 100)}", flush=True)
            done = resp is not None
        vid = (resp or {}).get("id", "")
        sonuc = {"durum": "yuklendi", "video_id": vid,
                 "url": f"https://www.youtube.com/watch?v={vid}" if vid else ""}
        if thumbnail_path and os.path.exists(str(thumbnail_path)) and vid:
            try:
                youtube.thumbnails().set(
                    videoId=vid,
                    media_body=MediaFileUpload(str(thumbnail_path), mimetype="image/jpeg")).execute()
                sonuc["thumbnail"] = True
            except Exception as e:
                sonuc["thumbnail"] = False
                sonuc["thumbnail_hata"] = str(e)[:220]
        # Belgesel kaydi bolum numarasi tasimaz (0): dizi bolum kilidini kirletmez.
        _gecmise_yaz(baslik, 0, vid)
        print(f"youtube_yukleyici_uzun OK: {vid}")
        return sonuc
    except Exception as e:
        return {"durum": "hata", "hata": f"{type(e).__name__}: {str(e)[:300]}"}


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 3:
        print("Kullanim: python youtube_yukleyici.py <video.mp4> <baslik>")
        raise SystemExit(2)
    print(yukle(sys.argv[1], sys.argv[2]))
