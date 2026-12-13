# -*- coding: utf-8 -*-
"""
Yayin kilidi + Telegram bildirim devre kesicisi (merkezi, kalici).

1) BildirimDevreKesici: ayni otomatik mesajin (hash bazli) 60 dakika icinde
   ikinci kez gonderilmesini engeller; kayitlar data/bildirim_gecmisi.json'a
   zaman damgasiyla yazilir (restart sonrasi da koruma surer).
2) guncel_son_yayinlanan(): GitHub'daki en guncel hikaye_durumu.json'dan
   son_yayinlanan_bolum'u okur (API -> raw fallback -> yerel dosya), 120 sn onbellekli.
"""
import base64
import hashlib
import json
import os
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
BILDIRIM_YOLU_VARSAYILAN = os.path.join(ROOT, "data", "bildirim_gecmisi.json")
HIKAYE_REL = "outputs/kayip-frekans/hikaye_durumu.json"
_UA = "Mozilla/5.0 bolum1-studio/1.0 yayin-kilidi/1.0"
_KILIT = threading.Lock()
_DEVRE = {"k": None}
_SON_CACHE = {"son": None, "ts": 0.0}
_SON_TTL_SN = 120


def mesaj_hash(metin):
    t = " ".join(str(metin or "").split()).strip().lower()
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


class BildirimDevreKesici:
    """Ayni otomatik bildirimin pencere icinde tekrar gonderilmesini engeller."""

    def __init__(self, yol=None, pencere_sn=3600):
        self.yol = yol or BILDIRIM_YOLU_VARSAYILAN
        self.pencere = int(pencere_sn)
        self._kayitlar = self._oku()

    def _oku(self):
        try:
            v = json.load(open(self.yol, encoding="utf-8")) or {}
            return {str(k): float(x) for k, x in ((v.get("kayitlar") or {}).items())}
        except Exception:
            return {}

    def _yaz(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.yol)), exist_ok=True)
        json.dump({"pencere_sn": self.pencere, "kayitlar": self._kayitlar},
                  open(self.yol, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    def _budak(self, simdi):
        eski = [k for k, ts in self._kayitlar.items() if simdi - ts >= self.pencere]
        for k in eski:
            del self._kayitlar[k]
        return len(eski)

    def gonderilebilir_mi(self, metin, simdi=None):
        simdi = float(simdi if simdi is not None else time.time())
        with _KILIT:
            self._budak(simdi)
            return mesaj_hash(metin) not in self._kayitlar

    def kaydet(self, metin, simdi=None):
        simdi = float(simdi if simdi is not None else time.time())
        with _KILIT:
            self._budak(simdi)
            self._kayitlar[mesaj_hash(metin)] = simdi
            try:
                self._yaz()
            except Exception:
                pass

    def dene_ve_kaydet(self, metin, simdi=None):
        """Gonderilebilirse kaydeder ve True doner; degilse False (sessizce atla)."""
        simdi = float(simdi if simdi is not None else time.time())
        with _KILIT:
            self._budak(simdi)
            h = mesaj_hash(metin)
            if h in self._kayitlar:
                return False
            self._kayitlar[h] = simdi
            try:
                self._yaz()
            except Exception:
                pass
            return True


def devre_kesici(yol=None):
    if _DEVRE["k"] is None or yol is not None:
        _DEVRE["k"] = BildirimDevreKesici(yol=yol)
    return _DEVRE["k"]


def bildirim_gonderilebilir(metin, simdi=None):
    return devre_kesici().gonderilebilir_mi(metin, simdi)


def bildirim_kaydet(metin, simdi=None):
    return devre_kesici().kaydet(metin, simdi)


def _hikaye_son_degeri(hd):
    son = 0
    try:
        for v in ((hd.get("series_status") or {}).values()):
            try:
                son = max(son, int((v or {}).get("son_yayinlanan_bolum") or 0))
            except Exception:
                pass
        for p in (hd.get("published_premieres") or []):
            if isinstance(p, dict) and p.get("bolum") is not None:
                try:
                    son = max(son, int(p["bolum"]))
                except Exception:
                    pass
        if hd.get("son_yayinlanan_bolum") is not None:
            son = max(son, int(hd["son_yayinlanan_bolum"]))
    except Exception:
        pass
    return son


def guncel_son_yayinlanan(hikaye_yolu=None):
    """GitHub'daki en guncel hikaye durumundan son yayinlanan bolumu doner (0/bilinmiyor olabilir).

    Sira: GitHub Contents API (token varsa) -> raw.githubusercontent.com -> yerel dosya.
    120 sn onbellek; hata durumunda son bilinen deger/yerel deger doner.
    """
    simdi = time.time()
    if _SON_CACHE["son"] is not None and simdi - _SON_CACHE["ts"] < _SON_TTL_SN:
        return _SON_CACHE["son"]
    sonuc = 0
    token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    repo = (os.environ.get("GITHUB_REPOSITORY") or "twodstudyo-byte/telegramtakip").strip()
    branch = (os.environ.get("GITHUB_REF_NAME") or "main").strip() or "main"
    try:
        import requests as _rq
        if token:
            r = _rq.get(f"https://api.github.com/repos/{repo}/contents/{HIKAYE_REL}",
                        params={"ref": branch}, headers={
                            "Authorization": f"Bearer {token}",
                            "Accept": "application/vnd.github+json",
                            "User-Agent": _UA}, timeout=60)
            if r.status_code == 200:
                j = r.json()
                sonuc = _hikaye_son_degeri(json.loads(base64.b64decode(j.get("content") or "").decode("utf-8")))
        if not sonuc:
            r = _rq.get(f"https://raw.githubusercontent.com/{repo}/{branch}/{HIKAYE_REL}",
                        headers={"User-Agent": _UA}, timeout=60)
            r.raise_for_status()
            sonuc = _hikaye_son_degeri(r.json())
    except Exception:
        sonuc = 0
    if not sonuc:
        yol = hikaye_yolu or os.path.join(HERE, "hikaye_durumu.json")
        try:
            sonuc = _hikaye_son_degeri(json.load(open(yol, encoding="utf-8")))
        except Exception:
            sonuc = 0
    if sonuc:
        _SON_CACHE["son"] = int(sonuc)
        _SON_CACHE["ts"] = simdi
    return int(sonuc or 0)
