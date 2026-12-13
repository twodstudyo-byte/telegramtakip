# -*- coding: utf-8 -*-
"""
YouTube kota kuyrugu: uploadLimitExceeded durumunda video kaybolmaz.

Belgesel/cizgi ureticileri yukleme kotasi hatasi alinca kaydi
data/yayin_kuyrugu.json'a yazar (video yolu + metadata). topluluk_yoneticisi
(otomatik.yml, her 30 dk) her calismada 6 saatten eski bekleyen kayitlari
yeniden yuklemeyi dener; basarili olursa kuyruktan cikarir ve Telegram'a
canli linki bildirir (best-effort).
"""
import json
import os
import sys
from datetime import datetime, timezone

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
KUYRUK_YOL = os.path.join(ROOT, "data", "yayin_kuyrugu.json")
MIN_YAS_SN = 6 * 3600


def _yukle_kuyruk():
    try:
        v = json.load(open(KUYRUK_YOL, encoding="utf-8")) or {}
        kayitlar = v.get("kayitlar") if isinstance(v, dict) else v
        return kayitlar if isinstance(kayitlar, list) else []
    except Exception:
        return []


def _kaydet_kuyruk(kayitlar):
    os.makedirs(os.path.dirname(KUYRUK_YOL), exist_ok=True)
    json.dump({"kayitlar": kayitlar, "updated_at": datetime.now(timezone.utc).isoformat()},
              open(KUYRUK_YOL, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


def sepete_ekle(video_yolu, baslik, aciklama="", kapak_yolu="", etiketler=None, tur="belgesel"):
    """Yuklenemeyen videoyu kuyruga ekler (ayni video+baslik tekrar eklenmez)."""
    try:
        _rel = os.path.relpath(os.path.abspath(str(video_yolu)), ROOT).replace("\\", "/")
    except Exception:
        _rel = str(video_yolu)
    kayitlar = _yukle_kuyruk()
    for k in kayitlar:
        if k.get("video_yolu") == _rel and k.get("baslik") == baslik and k.get("durum") == "bekliyor":
            return False
    kayitlar.append({
        "video_yolu": _rel, "baslik": baslik, "aciklama": aciklama or "",
        "kapak_yolu": kapak_yolu or "", "etiketler": list(etiketler or []),
        "tur": tur, "durum": "bekliyor",
        "ekleme_at": datetime.now(timezone.utc).isoformat()})
    _kaydet_kuyruk(kayitlar)
    print(f"Yayin kuyrugu: kota nedeniyle beklemeye alindi -> {_rel}", flush=True)
    return True


def _yas_sn(kayit, simdi_ts):
    try:
        t = datetime.fromisoformat(str(kayit.get("ekleme_at") or "").replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return simdi_ts - t.timestamp()
    except Exception:
        return 0


def bekleyenler(min_yas_sn=MIN_YAS_SN, simdi_ts=None):
    import time as _time
    simdi = float(simdi_ts if simdi_ts is not None else _time.time())
    return [k for k in _yukle_kuyruk()
            if k.get("durum") == "bekliyor" and _yas_sn(k, simdi) >= min_yas_sn]


def kuyruktan_cikar(kayit):
    kayitlar = [k for k in _yukle_kuyruk()
                if not (k.get("video_yolu") == kayit.get("video_yolu")
                        and k.get("baslik") == kayit.get("baslik")
                        and k.get("ekleme_at") == kayit.get("ekleme_at"))]
    _kaydet_kuyruk(kayitlar)


def isle_kuyruk(env=None, bildir_fn=None):
    """6 saati gecmis bekleyen kayitlari yuklemeyi dener; basarilari kuyruktan cikarir.

    bildir_fn(kapak, baslik, url) opsiyonel Telegram bildirimi (best-effort).
    Donus: {"denenen": n, "yuklendi": [...url], "atlandi": [...neden]}
    """
    import time as _time
    sys.path.insert(0, HERE)
    try:
        import youtube_yukleyici as _yt
    except Exception as e:
        print(f"Yayin kuyrugu: yukleyici yuklenemedi ({e})", flush=True)
        return {"denenen": 0, "yuklendi": [], "atlandi": [str(e)]}
    sonuc = {"denenen": 0, "yuklendi": [], "atlandi": []}
    for kayit in bekleyenler(simdi_ts=_time.time()):
        sonuc["denenen"] += 1
        video = kayit.get("video_yolu") or ""
        tam = video if os.path.isabs(video) else os.path.join(ROOT, video)
        if not os.path.exists(tam):
            print(f"Yayin kuyrugu: video bulunamadi, atlandi -> {video}", flush=True)
            sonuc["atlandi"].append(f"dosya yok: {video}")
            continue
        kapak = kayit.get("kapak_yolu") or ""
        tam_kapak = kapak if os.path.isabs(kapak) else os.path.join(ROOT, kapak)
        r = _yt.yukle_uzun(tam, kayit.get("baslik") or "", kayit.get("aciklama") or "",
                           etiketler=kayit.get("etiketler") or None,
                           thumbnail_path=tam_kapak if os.path.exists(tam_kapak) else None)
        if (r or {}).get("durum") == "yuklendi":
            kuyruktan_cikar(kayit)
            sonuc["yuklendi"].append(r.get("url") or "")
            print(f"Yayin kuyrugu: yuklendi -> {r.get('url')}", flush=True)
            if bildir_fn is not None:
                try:
                    bildir_fn(tam_kapak if os.path.exists(tam_kapak) else kapak,
                              kayit.get("baslik") or "", r.get("url") or "")
                except Exception:
                    pass
        else:
            sonuc["atlandi"].append(f"{(r or {}).get('durum')}: {(r or {}).get('neden') or (r or {}).get('hata') or ''}")
            print(f"Yayin kuyrugu: yine yuklenemedi -> {r}", flush=True)
    return sonuc
