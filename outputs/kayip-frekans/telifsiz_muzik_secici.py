# -*- coding: utf-8 -*-
"""
Otomatik telifsiz cocuk muzigi secici.

Wikimedia Commons API (CC0 / Public Domain: piyano, ukulele, ksilofon, neseli
cocuk melodileri) ve Internet Archive acik ses kaynaklarindan indirilebilir
telifsiz dosyalari (MP3/OGG/WAV) bulur, outputs/kayip-frekans/assets/
cocuk_muzikleri/ altina indirir/onbellekler. Indirme basarisiz olursa yerel
neseli melodi sentezine duser (telif yok).

Tekrar kontrolu: data/cizgi_film_gecmisi.json muzikler listesi - ayni muzik
ust uste kullanilmaz. Lisans bilgisi (CC0 / Public Domain) her secimde doner
ve video aciklamasinda kullanilir.
"""
import json
import os
import re
import sys
from datetime import datetime

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
MUZIK_KLASOR = os.path.join(HERE, "assets", "cocuk_muzikleri")
GECMIS_YOL = os.path.join(ROOT, "data", "cizgi_film_gecmisi.json")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 telifsiz-muzik/1.0"

SORGULAR = [
    "happy children piano melody",
    "ukulele happy children song",
    "xylophone children music",
    "nursery rhymes piano public domain",
    "cheerful kids background music piano",
]


def _norm(s):
    return re.sub(r"\s+", " ", str(s or "").strip().lower())


def _slug(s):
    t = str(s or "muzik").replace("İ", "i").replace("I", "ı").lower()
    for a, b in (("ş", "s"), ("ğ", "g"), ("ü", "u"), ("ö", "o"), ("ç", "c"), ("ı", "i")):
        t = t.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:60] or "muzik"


def gecmis_okunan_muzikler():
    try:
        v = json.load(open(GECMIS_YOL, encoding="utf-8")) or {}
        return {_norm(x) for x in (v.get("kullanilan_muzik_url") or []) if x}
    except Exception:
        return set()


def gecmise_kaydet_muzik(secim):
    os.makedirs(os.path.dirname(GECMIS_YOL), exist_ok=True)
    try:
        v = json.load(open(GECMIS_YOL, encoding="utf-8")) or {}
    except Exception:
        v = {}
    liste = list(v.get("kullanilan_muzik_url") or [])
    if secim.get("kaynak_url") and _norm(secim["kaynak_url"]) not in {_norm(x) for x in liste}:
        liste.append(secim["kaynak_url"])
    kayitlar = list(v.get("muzik_kayitlari") or [])
    kayitlar.append({"baslik": secim.get("baslik"), "lisans": secim.get("lisans"),
                     "kaynak_url": secim.get("kaynak_url"),
                     "tarih": datetime.now().isoformat(timespec="seconds")})
    v["kullanilan_muzik_url"] = liste
    v["muzik_kayitlari"] = kayitlar
    json.dump(v, open(GECMIS_YOL, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


def _http_json(url, params=None):
    import requests
    r = requests.get(url, params=params, headers={"User-Agent": UA}, timeout=60)
    r.raise_for_status()
    return r.json()


def _indir(url, cikti):
    import requests
    r = requests.get(url, headers={"User-Agent": UA}, timeout=300, stream=True)
    r.raise_for_status()
    os.makedirs(os.path.dirname(cikti), exist_ok=True)
    with open(cikti, "wb") as f:
        for parca in r.iter_content(65536):
            if parca:
                f.write(parca)
    return cikti


def _lisans_temizle(metin):
    t = re.sub(r"<[^>]+>", " ", str(metin or "")).strip()
    return re.sub(r"\s+", " ", t)[:80]


def wikimedia_ara(sorgu, limit=20):
    """Commons API'de CC0/Public Domain cocuk muzigi adaylarini doner."""
    j = _http_json("https://commons.wikimedia.org/w/api.php", params={
        "action": "query", "generator": "search", "gsrsearch": f"{sorgu} filetype:audio",
        "gsrnamespace": 6, "gsrlimit": limit, "prop": "imageinfo",
        "iiprop": "url|mime|extmetadata|size", "format": "json"})
    out = []
    for _pid, page in ((j.get("query") or {}).get("pages") or {}).items():
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        ii = infos[0]
        mime = str(ii.get("mime") or "")
        if not mime.startswith("audio"):
            continue
        ext = ii.get("url", "").rsplit(".", 1)[-1].lower().split("?")[0]
        if ext not in ("mp3", "ogg", "wav", "oga", "flac"):
            continue
        meta = ii.get("extmetadata") or {}
        lisans = _lisans_temizle(((meta.get("LicenseShortName") or {}).get("value") or ""))
        low = lisans.lower()
        if not ("cc0" in low or "public domain" in low or low.strip() == "pd"):
            continue
        out.append({"baslik": page.get("title", "").replace("File:", ""),
                    "url": ii.get("url"), "lisans": lisans or "CC0 / Public Domain",
                    "kaynak": "Wikimedia Commons", "kaynak_url": ii.get("descriptionurl") or ii.get("url"),
                    "uzantı": ext})
    return out


def archive_ara(sorgu="piano children public domain", limit=15):
    """Internet Archive acik ses adaylari (yalnizca lisansi acik PD/CC0 olanlar)."""
    try:
        j = _http_json("https://archive.org/advancedsearch.php", params={
            "q": sorgu, "fl[]": ["identifier", "title", "licenseurl"], "rows": limit,
            "page": 1, "output": "json"})
    except Exception as e:
        print(f"UYARI: Internet Archive aranamadi: {e}", flush=True)
        return []
    out = []
    for doc in (((j.get("response") or {}).get("docs") or [])):
        lic = str(doc.get("licenseurl") or "").lower()
        if not any(k in lic for k in ("publicdomain", "public_domain", "cc0", "creativecommons.org/publicdomain")):
            continue
        ident = doc.get("identifier")
        if not ident:
            continue
        try:
            meta = _http_json(f"https://archive.org/metadata/{ident}")
        except Exception:
            continue
        for f in (meta.get("files") or []):
            ad = str(f.get("name") or "")
            if ad.lower().endswith((".mp3", ".ogg", ".wav")) and int(f.get("size") or 0) > 50000:
                out.append({"baslik": doc.get("title") or ident,
                            "url": f"https://archive.org/download/{ident}/{ad}",
                            "lisans": "Public Domain (Internet Archive)",
                            "kaynak": "Internet Archive", "kaynak_url": f"https://archive.org/details/{ident}",
                            "uzantı": ad.rsplit(".", 1)[-1].lower()})
                break
    return out


def yerel_melodi_uret(cikti):
    """Yedek: neseli pentatonik melodi sentezi (telif yok)."""
    import numpy as np
    sr = 44100
    nota = [("C5", 523.25), ("E5", 659.25), ("G5", 783.99), ("A5", 880.0), ("G5", 783.99),
            ("E5", 659.25), ("D5", 587.33), ("E5", 659.25), ("C5", 523.25), ("D5", 587.33),
            ("E5", 659.25), ("G5", 783.99), ("A5", 880.0), ("G5", 783.99), ("E5", 659.25), ("D5", 587.33)]
    sure_not = 0.42
    parcalar = []
    rng = np.random.default_rng(11)
    for tur in range(3):  # 3 tur dongu
        for _ad, frek in nota:
            n = int(sure_not * sr)
            t = np.arange(n) / sr
            zarf = np.exp(-t * 6)
            ton = (np.sin(2 * np.pi * frek * t) * 0.7 + np.sin(2 * np.pi * frek * 2 * t) * 0.18) * zarf
            tetik = rng.normal(0, 0.05, n) * np.exp(-t * 40)
            parcalar.append((ton + tetik).astype(np.float32))
        parcalar.append(np.zeros(int(0.5 * sr), dtype=np.float32))
    import wave as _w
    veri = np.concatenate(parcalar)
    veri = veri / (np.max(np.abs(veri)) or 1.0) * 0.7
    os.makedirs(os.path.dirname(cikti), exist_ok=True)
    with _w.open(cikti, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes((np.clip(veri, -1, 1) * 32767).astype("<i2").tobytes())
    return cikti


def muzik_sec(indir=True):
    """Telifsiz cocuk muzigi secer; gecmiste kullanilmis URL tekrar secilmez.

    Donus: {yol, baslik, lisans, kaynak, kaynak_url}
    """
    kullanilan = gecmis_okunan_muzikler()
    adaylar = []
    for sorgu in SORGULAR:
        try:
            adaylar.extend(wikimedia_ara(sorgu, limit=15))
        except Exception as e:
            print(f"UYARI: Wikimedia '{sorgu}' aranamadi: {e}", flush=True)
    if not adaylar:
        adaylar = archive_ara()
    yeni = [a for a in adaylar if _norm(a.get("kaynak_url")) not in kullanilan and _norm(a.get("url")) not in kullanilan]
    havuz = yeni  # hepsi kullanilmissa ayni muzik tekrar secilmez; asagida sentez yedegine dusulur
    os.makedirs(MUZIK_KLASOR, exist_ok=True)
    for a in havuz:
        ext = (a.get("uzantı") or "ogg").replace("oga", "ogg")
        cikti = os.path.join(MUZIK_KLASOR, f"{_slug(a.get('baslik'))}.{ext}")
        if indir:
            try:
                _indir(a["url"], cikti)
            except Exception as e:
                print(f"UYARI: muzik indirilemedi ({a.get('baslik')}): {e}", flush=True)
                continue
        return {"yol": cikti, "baslik": a.get("baslik"), "lisans": a.get("lisans"),
                "kaynak": a.get("kaynak"), "kaynak_url": a.get("kaynak_url")}
    # Yedek: yerel sentez
    cikti = os.path.join(MUZIK_KLASOR, "yedek_neseli_melodi.wav")
    yerel_melodi_uret(cikti)
    return {"yol": cikti, "baslik": "Yerel Neşeli Melodi (sentez)",
            "lisans": "Yerel sentez - telif yok", "kaynak": "yerel-sentez", "kaynak_url": ""}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Telifsiz cocuk muzigi secici")
    ap.add_argument("--indir", action="store_true", help="Secilen muzigi indir")
    args = ap.parse_args(argv)
    secim = muzik_sec(indir=args.indir)
    print(json.dumps(secim, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
