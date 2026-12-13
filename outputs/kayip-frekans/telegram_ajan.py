# -*- coding: utf-8 -*-
"""
Tam Yetkili Telegram AI Ajani (2D Studyo) — 7/24 servis.

Calistirma (Render background worker):  python telegram_ajan.py
Gerekli .env: TELEGRAM_BOT_TOKEN, TELEGRAM_ADMIN_ID, GROQ_API_KEY (veya GEMINI_API_KEY),
              ELEVENLABS_API_KEY, INSTAGRAM_ACCESS_TOKEN, INSTAGRAM_ACCOUNT_ID

Ozellikler:
- Sadece TELEGRAM_ADMIN_ID mesajlari islenir.
- Dogal dil -> Groq (yedek Gemini) tool-calling: dosya_oku / dosya_yaz / komut_calistir / git_push
- Video onay akisi: auto_producer --telegram-onay ile pending kaydi + Telegram'a mp4/kapak;
  "Onayla/Yayinla" -> Instagram yayini; 2 saat yanit yoksa otomatik yayin.
- Arka planda 120sn'de bir comment_worker --canli --yanitla (spam filtreli, yapimci sesiyle).
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import requests  # noqa: E402

BASE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(BASE, "..", ".."))
STATE_PATH = os.path.join(BASE, "telegram_durum.json")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
try:
    import yayin_kilidi as _yk  # bildirim devre kesicisi + guncel son bolum
except Exception:
    _yk = None

try:
    import oto_onarim as _oto  # 7/24 insan onayli onarim modulu
except Exception:
    _oto = None

TG_API = "https://api.telegram.org/bot{token}/{method}"
GROQ_URL = "https://groq.com/openai/v1/chat/completions"  # tam URL, ikileme yok
GROQ_URLS = [GROQ_URL, "https://api.groq.com/openai/v1/chat/completions"]  # 405/404 donerse ayni saglayicinin diger hostu denenir


# ---------------- env / ig modulu ----------------
def _load_ig(folder):
    # Klasor JSON'dan gelen ham mutlak yol (/home/runner/work/...) olmamali:
    # dosya belirtilen yerde yoksa her zaman bu dosyanin yerel klasorunden yukle.
    from pathlib import Path as _Path
    _aday = _Path(str(folder or "")) / "instagram_yoneticisi.py"
    if not _aday.is_file():
        _aday = _Path(__file__).resolve().parent / "instagram_yoneticisi.py"
    path = str(_aday)
    name = "ig_" + re.sub(r"[^A-Za-z0-9]", "_", _aday.parent.name)
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _pend_yollarini_coz(pend):
    """pending kaydindaki ham yollari bu makinenin yerel yollarina cevirir.

    JSON'daki folder/mp4/kapak/module alanlari baska makineden (GitHub Actions
    /home/runner/work/...) gelebilir; Render'da gecersizdir. Bu yuzden her yol
    telegram_ajan.py'nin kendi konumu taban alinarak yeniden kurulur:
    yerel klasor = Path(__file__).resolve().parent, kok = onun iki ustu.
    Modul dosyalari yerel klasorden, medya dosyalari kok altindaki
    data/media_tmp/ (veya yerel klasor) altindan cozumlener.
    """
    if not pend:
        return pend
    from pathlib import Path as _Path
    _base_dir = _Path(__file__).resolve().parent
    _root = _base_dir.parent.parent

    def _coz(deger, varsayilan):
        if deger:
            _p = _Path(str(deger))
            # POSIX mutlak yollar (/home/runner/...) Windows'ta is_absolute sanilmaz;
            # "/" onehi de mutlak sayilir ki basename ile yerel karsiligi bulunsun.
            if _p.is_absolute() or str(deger).startswith("/"):
                for _c in (_root / "data" / "media_tmp" / _p.name, _base_dir / _p.name, _root / _p.name):
                    if _c.is_file():
                        return str(_c)
                return str(varsayilan)
            for _c in (_root / _p, _base_dir / _p):
                if _c.is_file():
                    return str(_c)
            return str(_root / _p)
        return str(varsayilan)

    cikti = dict(pend)
    cikti["folder"] = str(_base_dir)
    for _anahtar, _dosya in (
            ("instagram_yoneticisi.py", "instagram_yoneticisi.py"),
            ("instagram_yoneticisi_yolu", "instagram_yoneticisi.py"),
            ("youtube_yukleyici.py", "youtube_yukleyici.py"),
            ("youtube_yukleyici_yolu", "youtube_yukleyici.py"),
            ("tiktok_yukleyici.py", "tiktok_yukleyici.py"),
            ("tiktok_yukleyici_yolu", "tiktok_yukleyici.py")):
        if _anahtar in cikti:
            cikti[_anahtar] = str(_base_dir / _dosya)
    cikti.setdefault("instagram_yoneticisi_yolu", str(_base_dir / "instagram_yoneticisi.py"))
    cikti.setdefault("youtube_yukleyici_yolu", str(_base_dir / "youtube_yukleyici.py"))
    cikti.setdefault("tiktok_yukleyici_yolu", str(_base_dir / "tiktok_yukleyici.py"))
    _video = _coz(pend.get("video_yolu") or pend.get("mp4"),
                  _root / "data" / "media_tmp" / "son_bolum.mp4")
    _kapak = _coz(pend.get("kapak_yolu") or pend.get("kapak"),
                  _root / "data" / "media_tmp" / "son_kapak.jpg")
    cikti["mp4"] = _video
    cikti["video_yolu"] = _video
    cikti["kapak"] = _kapak
    cikti["kapak_yolu"] = _kapak
    return cikti


try:
    import instagram_yoneticisi as ig  # ayni klasor
except Exception:
    ig = _load_ig(BASE)


def env_cfg():
    env = ig.load_env()
    return {
        "token": env.get("TELEGRAM_BOT_TOKEN", ""),
        "admin": str(env.get("TELEGRAM_ADMIN_ID", "")).strip(),
        "cerebras": env.get("CEREBRAS_API_KEY", "").strip(),
        "cerebras_model": "llama-3.3-70b",
        "groq": env.get("GROQ_API_KEY", "").strip(),
        "groq_model": "llama-3.3-70b-versatile",
        "gemini": env.get("GEMINI_API_KEY", "").strip(),
        "gemini_model": "gemini-2.5-flash",
        "mistral": env.get("MISTRAL_API_KEY", "").strip(),
        "mistral_model": "mistral-large-latest",
        "openrouter": env.get("OPENROUTER_API_KEY", "").strip(),
    }


# ---------------- Telegram API ----------------
def tg_call(cfg, method, data=None, files=None, timeout=120):
    url = TG_API.format(token=cfg["token"], method=method)
    r = requests.post(url, data=data or {}, files=files,
                      headers={"User-Agent": UA}, timeout=timeout)
    r.raise_for_status()
    return r.json()


def send_message(cfg, chat_id, text):
    text = (text or "")[:4000]
    return tg_call(cfg, "sendMessage", {"chat_id": chat_id, "text": text})


def _oto_bildir(cfg, chat_id, text):
    """Otomatik bildirimler icin devre kesicili gonderim (ayni mesaj 60 dk icinde tekrar gitmez)."""
    if _yk is not None:
        try:
            if not _yk.devre_kesici().dene_ve_kaydet(text):
                print(f"Bildirim devre kesicisi: tekrar engellendi -> {str(text)[:80]!r}", flush=True)
                return False
        except Exception:
            pass
    try:
        send_message(cfg, chat_id, text)
        return True
    except Exception as e:
        print(f"Bildirim gonderilemedi: {e}", flush=True)
        return False


def send_video(cfg, chat_id, path, caption=""):
    with open(path, "rb") as f:
        return tg_call(cfg, "sendVideo",
                       {"chat_id": chat_id, "caption": caption[:1000], "supports_streaming": "true"},
                       files={"video": (os.path.basename(path), f, "video/mp4")}, timeout=900)


def send_photo(cfg, chat_id, path, caption=""):
    with open(path, "rb") as f:
        return tg_call(cfg, "sendPhoto",
                       {"chat_id": chat_id, "caption": caption[:1000]},
                       files={"photo": (os.path.basename(path), f, "image/jpeg")}, timeout=300)


def get_updates(cfg, offset, timeout=25):
    url = TG_API.format(token=cfg["token"], method="getUpdates")
    r = requests.get(url, params={"offset": offset, "timeout": timeout,
                                  "allowed_updates": '["message"]'},
                     headers={"User-Agent": UA}, timeout=timeout + 15)
    r.raise_for_status()
    return r.json().get("result") or []


# ---------------- onay (pending) durumu: yerel dosya + GitHub deposu (kalici) ----------------
_ONAY_REMOTE_PATH = "data/onay_bekleyen.json"
_ONAY_SHA = {"sha": None}
_GH_PUBLIC_REPO = "twodstudyo-byte/telegramtakip"  # repo cozulemeyince raw fallback icin son care
_GH_SON_HATA = {"mesaj": None}


def _gh_repo():
    repo = (os.environ.get("GITHUB_REPOSITORY") or "").strip()
    if repo.count("/") == 1:
        return repo
    try:
        import shutil as _sh
        import subprocess as _sp
        _git = _sh.which("git")
        if _git:
            _r = _sp.run([_git, "remote", "get-url", "origin"], cwd=PROJECT_ROOT,
                         capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            _m = re.search(r"github\.com[:/]([^/\s]+/[^/\s.]+)", _r.stdout or "")
            if _m:
                return _m.group(1)
    except Exception:
        pass
    return ""


def _gh_branch():
    return (os.environ.get("GITHUB_REF_NAME") or "main").strip() or "main"


def _gh_api(method, path, body=None):
    token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    repo = _gh_repo()
    if not token or not repo:
        return None
    url = f"https://api.github.com/repos/{repo}/contents/{path}"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
               "User-Agent": UA}
    if method == "GET":
        r = requests.get(url, params={"ref": _gh_branch()}, headers=headers, timeout=60)
        if r.status_code == 404:
            return {"__404__": True}
    else:
        r = requests.put(url, json=body, headers=headers, timeout=120)
    r.raise_for_status()
    return r.json()


def _gh_hata_metni(e, yol):
    """HTTP hatasini 'HTTP <kod> - <yol>' biciminde ayrintili metne cevirir."""
    _resp = getattr(e, "response", None)
    _kod = getattr(_resp, "status_code", None) if _resp is not None else None
    if _kod:
        return f"HTTP {_kod} - {yol}"
    return f"{type(e).__name__}: {e} - {yol}"


def _raw_url(uzak_yol):
    repo = _gh_repo() or _GH_PUBLIC_REPO
    return f"https://raw.githubusercontent.com/{repo}/{_gh_branch()}/{uzak_yol}"


def _raw_oku(uzak_yol):
    """Public repo raw URL fallback ile dosya baytlarini okur.

    GITHUB_TOKEN yokken de calisir. HTTP hatasinda ayrintili RuntimeError firlatir:
    "HTTP 404 - data/media_tmp/son_bolum.mp4 (raw fallback: <url>)".
    """
    _url = _raw_url(uzak_yol)
    try:
        r = requests.get(_url, headers={"User-Agent": UA}, timeout=600)
    except Exception as e:
        raise RuntimeError(_gh_hata_metni(e, uzak_yol)) from e
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code} - {uzak_yol} (raw fallback: {_url})")
    return r.content


def _yerel_yukle():
    if os.path.exists(STATE_PATH):
        try:
            return json.load(open(STATE_PATH, encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _gh_uzak_yukle():
    """Depodaki data/onay_bekleyen.json'i okur; erisilemiyorsa None.

    Token/repo yoksa veya API hata verirse public raw URL fallback denenir.
    Basarisizlikta ayrintili sebep _GH_SON_HATA'ya yazilir (kurtarma akisi
    bunu Telegram'a aynen bildirir; hata yutulmasi artik sessiz degil).
    """
    _hata = None
    try:
        import base64 as _b64
        resp = _gh_api("GET", _ONAY_REMOTE_PATH)
        if resp and not resp.get("__404__"):
            _ONAY_SHA["sha"] = resp.get("sha")
            _GH_SON_HATA["mesaj"] = None
            return json.loads(_b64.b64decode(resp.get("content") or "").decode("utf-8"))
        if resp and resp.get("__404__"):
            _hata = f"HTTP 404 - {_ONAY_REMOTE_PATH}"
        else:
            _hata = "GITHUB_TOKEN/repo yok (GitHub API kullanilamiyor)"
    except Exception as e:
        _hata = _gh_hata_metni(e, _ONAY_REMOTE_PATH)
    try:
        _veri = json.loads(_raw_oku(_ONAY_REMOTE_PATH).decode("utf-8"))
        print(f"Onay durumu raw URL'den okundu (API hatasi: {_hata}).")
        _GH_SON_HATA["mesaj"] = None
        return _veri
    except Exception as e:
        _GH_SON_HATA["mesaj"] = f"{_hata or 'GitHub API hatasi'}; raw fallback: {e}"
        print(f"UYARI: onay durumu GitHub'dan okunamadi ({_GH_SON_HATA['mesaj']}); yerel dosya kullaniliyor.")
        return None


def load_pending():
    yerel = _yerel_yukle()
    uzak = _gh_uzak_yukle()
    if uzak is None:
        return yerel
    if uzak.get("pending"):
        return uzak
    if yerel.get("pending"):
        birlesik = dict(uzak)
        birlesik["pending"] = yerel["pending"]
        return birlesik
    return uzak


def _gh_uzak_sha(yol):
    """Depodaki dosyanin guncel blob SHA'sini doner; erisilemiyorsa None."""
    try:
        _resp = _gh_api("GET", yol)
        if _resp and not _resp.get("__404__"):
            return _resp.get("sha")
    except Exception:
        pass
    return None


def save_pending(state):
    """Onay durumunu yerel dosyaya + GitHub reposundaki data/onay_bekleyen.json'a yazar.

    Uzak guncelleme SHA hassastir: guncel SHA bilinmiyorsa once GET ile alinir,
    PUT 409/422 ile duserse taze SHA ile 1 kez tekrar denenir. Boylece yayin/iptal
    sonrasi uzak kayit da kesin guncellenir; Render yeniden baslasa bile ayni
    kayit tekrar indirilip yayinlanmaz. Token yoksa durum loga acikca yazilir.
    """
    json.dump(state, open(STATE_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    try:
        import base64 as _b64
        _icerik = json.dumps(state, ensure_ascii=False, indent=2).encode("utf-8")

        def _put(_sha):
            _body = {"message": "otomat: onay bekleyen video durumu guncelleme",
                     "content": _b64.b64encode(_icerik).decode("utf-8"), "branch": _gh_branch()}
            if _sha:
                _body["sha"] = _sha
            return _gh_api("PUT", _ONAY_REMOTE_PATH, _body)

        _sha = _ONAY_SHA.get("sha") or _gh_uzak_sha(_ONAY_REMOTE_PATH)
        _resp = _put(_sha)
        if _resp is None:
            print("UYARI: onay durumu GitHub'a yazilamadi (GITHUB_TOKEN/repo yok); "
                  "yalniz yerel dosya guncellendi - Render restart'ta uzak kayit gecerli olur.")
            return
        _ONAY_SHA["sha"] = ((_resp.get("content") or {}).get("sha") or _sha)
        print("Onay durumu GitHub deposuna kalici yazildi.")
    except Exception as e:
        try:
            _taze = _gh_uzak_sha(_ONAY_REMOTE_PATH)
            if not _taze:
                raise e
            _resp = _put(_taze)
            if _resp is None:
                raise e
            _ONAY_SHA["sha"] = ((_resp.get("content") or {}).get("sha") or _taze)
            print("Onay durumu GitHub deposuna kalici yazildi (taze SHA ile tekrar).")
        except Exception as e2:
            print(f"UYARI: onay durumu GitHub'a yazilamadi ({e2}); yalniz yerel dosya guncellendi.")


def _son_uretimden_kurtar(cfg):
    """Pending bossa son uretilen yayinlanmamis bolum videosunu bulur; pend dict veya None.

    Kaynak sirasi: yerel son_uretim.json (+kayip klasoru) -> GitHub son_uretim.json -> yerel mp4 taramasi.
    """
    adaylar = []
    _folderlar = []
    for _f in (BASE, os.path.join(PROJECT_ROOT, "outputs", "kayip-frekans")):
        if os.path.isdir(_f) and _f not in _folderlar:
            _folderlar.append(_f)
    for _base in _folderlar:
        _su = os.path.join(_base, "son_uretim.json")
        if os.path.exists(_su):
            try:
                adaylar.append((_base, json.load(open(_su, encoding="utf-8"))))
            except Exception:
                pass
    if not adaylar:
        try:
            import base64 as _b64
            _resp = _gh_api("GET", "outputs/kayip-frekans/son_uretim.json")
            if _resp and not _resp.get("__404__"):
                _data = json.loads(_b64.b64decode(_resp.get("content") or "").decode("utf-8"))
                adaylar.append((os.path.join(PROJECT_ROOT, "outputs", "kayip-frekans"), _data))
        except Exception:
            pass
    for _base, _su in adaylar:
        _mp4 = _su.get("mp4") or ""
        if not _mp4:
            continue
        try:
            _hd = json.load(open(os.path.join(_base, "hikaye_durumu.json"), encoding="utf-8"))
        except Exception:
            _hd = {}
        _dosya = os.path.basename(_mp4)
        if any(p.get("dosya") == _dosya for p in (_hd.get("published_premieres") or [])):
            continue  # zaten yayinlanmis
        _mp4_tam = _mp4 if os.path.isabs(_mp4) else os.path.join(_base, _mp4)
        if not os.path.exists(_mp4_tam):
            print(f"Kurtarma: son uretim videosu bu makinede yok ({_mp4_tam}); yayinlanamaz.")
            return None
        _kapak = _su.get("kapak") or ""
        _kapak_tam = os.path.join(_base, _kapak) if _kapak else None
        if _kapak_tam and not os.path.exists(_kapak_tam):
            _kapak_tam = None
        return {"folder": os.path.abspath(_base), "mp4": os.path.abspath(_mp4_tam),
                "kapak": os.path.abspath(_kapak_tam) if _kapak_tam else None,
                "seri_adi": _su.get("seri_adi") or _hd.get("seri") or "KAYIP FREKANS",
                "seri_no": 1, "bolum_no": int(_su.get("bolum_no") or _hd.get("bolum") or 1),
                "baslik": _su.get("baslik") or "", "created_at": datetime.now().isoformat(timespec="seconds"),
                "expires_at": (datetime.now() + timedelta(hours=2)).isoformat(timespec="seconds"),
                "kurtarma": "son_uretim"}
    # Yerel tarama: bolum*_final.mp4 en yeni
    try:
        import glob as _glob
        _aday_mp4 = []
        for _base in _folderlar:
            try:
                _hd2 = json.load(open(os.path.join(_base, "hikaye_durumu.json"), encoding="utf-8"))
            except Exception:
                _hd2 = {}
            _yayinlananlar = {p.get("dosya") for p in (_hd2.get("published_premieres") or []) if isinstance(p, dict)}
            for _p in _glob.glob(os.path.join(_base, "bolum*_final.mp4")):
                if os.path.basename(_p) in _yayinlananlar:
                    continue  # zaten yayinlanmis, tekrar kurtarma
                _aday_mp4.append((os.path.getmtime(_p), _base, _p))
        if _aday_mp4:
            _aday_mp4.sort(reverse=True)
            _mt, _base, _mp4_tam = _aday_mp4[0]
            import re as _re2
            _m = _re2.search(r"bolum(\d+)", os.path.basename(_mp4_tam))
            _kapak = os.path.join(_base, "kapak.jpg")
            return {"folder": os.path.abspath(_base), "mp4": os.path.abspath(_mp4_tam),
                    "kapak": os.path.abspath(_kapak) if os.path.exists(_kapak) else None,
                    "seri_adi": "KAYIP FREKANS", "seri_no": 1,
                    "bolum_no": int(_m.group(1)) if _m else 1, "baslik": "",
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                    "expires_at": (datetime.now() + timedelta(hours=2)).isoformat(timespec="seconds"),
                    "kurtarma": "dosya_taramasi"}
    except Exception as e:
        print(f"Kurtarma taramasi basarisiz: {e}")
    return None


def izleme_kaydet_ve_gonder(folder, mp4, kapak, seri_adi=None, seri_no=1, bolum_no=1, baslik=""):
    """Yeni videoyu Telegram'a gonderir, pending kaydeder (2 saat sonra otomatik yayin)."""
    cfg = env_cfg()
    if not cfg["token"] or not cfg["admin"]:
        print("Telegram: token/admin yok, onay akisi atlandi (.env TELEGRAM_BOT_TOKEN / TELEGRAM_ADMIN_ID).")
        return None
    expires = (datetime.now() + timedelta(hours=2)).isoformat(timespec="seconds")
    state = load_pending()
    state["durum"] = "bekliyor"
    state["pending"] = {
        "durum": "bekliyor",
        "folder": os.path.abspath(folder), "mp4": os.path.abspath(mp4) if mp4 else None,
        "kapak": os.path.abspath(kapak) if kapak else None,
        "video_yolu": os.path.abspath(mp4) if mp4 else None,
        "kapak_yolu": os.path.abspath(kapak) if kapak else None,
        "seri_adi": seri_adi, "seri_no": seri_no, "bolum_no": bolum_no, "baslik": baslik,
        "aciklama": "",
        "created_at": datetime.now().isoformat(timespec="seconds"), "expires_at": expires,
    }
    save_pending(state)
    chat = cfg["admin"]
    soru = "Onaylıyor musun, yoksa değiştireyim mi?"
    bilgi = f"{seri_adi or 'Yeni Bölüm'} • Bölüm {bolum_no}"
    if mp4 and os.path.exists(mp4):
        send_video(cfg, chat, mp4, f"{bilgi}\n{baslik}\n\n{soru}")
    if kapak and os.path.exists(kapak):
        send_photo(cfg, chat, kapak, f"Kapak: {bilgi}\n{soru}")
    send_message(cfg, chat, f"{bilgi} hazır.\n{soru} (2 saat içinde yanıt yoksa otomatik yayınlanacak.)")
    print(f"Telegram onay istegi gonderildi: {bilgi} (bitis {expires})")
    return state["pending"]


def _coklu_platform_yayinla(pend):
    """IG yayini sonrasi YouTube Shorts + TikTok yuklemesi; ozet sozlugu doner (asla hata firlatmaz)."""
    sonuc = {"youtube": {"durum": "atlandi", "neden": "modul yok"}, "tiktok": {"durum": "atlandi", "neden": "modul yok"}}
    pend = _pend_yollarini_coz(pend or {})
    folder = pend.get("folder") or BASE  # cozucu folder'i her zaman yerel klasore kurar
    baslik = pend.get("baslik") or "KAYIP FREKANS"
    aciklama = f"{baslik} #Shorts #gerilim #interaktif #twodstudyo"
    for ad, dosya in (("youtube", "youtube_yukleyici.py"), ("tiktok", "tiktok_yukleyici.py")):
        try:
            import importlib.util as _ilu
            _p = os.path.join(folder, dosya)
            if not os.path.exists(_p):
                continue
            _spec = _ilu.spec_from_file_location(f"cp_{ad}", _p)
            _m = _ilu.module_from_spec(_spec)
            _spec.loader.exec_module(_m)
            sonuc[ad] = _m.yukle(pend.get("mp4"), baslik, aciklama)
        except Exception as e:
            sonuc[ad] = {"durum": "hata", "hata": f"{type(e).__name__}: {str(e)[:220]}"}
    return sonuc


def _yayin_ozeti_satiri(ad, s):
    s = s or {}
    d = s.get("durum", "?")
    if d == "yuklendi":
        hedef = s.get("url") or s.get("publish_id") or ""
        return f"{ad}: ✓ {hedef}".strip()
    if d == "atlandi":
        return f"{ad}: atlandi ({s.get('neden') or 'anahtar yok'})"
    return f"{ad}: hata ({s.get('hata') or s.get('neden') or 'bilinmiyor'})"


def _gh_indir(uzak_yol, yerel_yol):
    """Depodaki dosyayi yerel yola indirir. Basarida True doner.

    Sira: GitHub Contents API (base64; buyuk mp4 icin download_url) ->
    basarisizsa public raw URL fallback (GITHUB_TOKEN yokken de calisir).
    Iki yol da basarisizsa ayrintili RuntimeError firlatir; hata yutulmaz:
    "HTTP 404 - data/media_tmp/son_bolum.mp4; raw fallback: HTTP 404 - ...".
    Cagiran (onay akisi) bu hatayi Telegram'a aynen bildirir.
    """
    import base64 as _b64
    _hata = None
    _resp = None
    try:
        _resp = _gh_api("GET", uzak_yol)
    except Exception as e:
        _hata = _gh_hata_metni(e, uzak_yol)
    if _resp and not _resp.get("__404__"):
        try:
            _icerik_b64 = _resp.get("content") or ""
            if _icerik_b64:
                _icerik = _b64.b64decode(_icerik_b64)
            else:
                _url = _resp.get("download_url")
                if not _url:
                    raise RuntimeError(f"download_url yok - {uzak_yol}")
                _token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
                _hdr = {"User-Agent": UA}
                if _token:
                    _hdr["Authorization"] = f"Bearer {_token}"
                _r = requests.get(_url, headers=_hdr, timeout=600)
                _r.raise_for_status()
                _icerik = _r.content
            _beklenen = _resp.get("size")
            if _beklenen and len(_icerik) != int(_beklenen):
                raise RuntimeError(f"boyut uyumsuzlugu - {uzak_yol}: {len(_icerik)} != {_beklenen}")
            os.makedirs(os.path.dirname(os.path.abspath(yerel_yol)), exist_ok=True)
            open(yerel_yol, "wb").write(_icerik)
            return True
        except Exception as e:
            _hata = _gh_hata_metni(e, uzak_yol) if hasattr(e, "response") else str(e)
    elif _resp and _resp.get("__404__"):
        _hata = f"HTTP 404 - {uzak_yol}"
    elif _hata is None:
        _hata = "GITHUB_TOKEN/repo yok (GitHub API kullanilamiyor)"
    # Public raw URL fallback (token yokken de calisir)
    try:
        _icerik = _raw_oku(uzak_yol)
    except Exception as e:
        raise RuntimeError(f"{_hata}; raw fallback: {e}") from e
    try:
        os.makedirs(os.path.dirname(os.path.abspath(yerel_yol)), exist_ok=True)
        open(yerel_yol, "wb").write(_icerik)
    except Exception as e:
        raise RuntimeError(_gh_hata_metni(e, uzak_yol)) from e
    return True


def _yerel_blob_sha(yerel_yol):
    """Yerel dosyanin git blob SHA1'ini hesaplar (GitHub 'sha' alaniyle ayni format)."""
    import hashlib as _hl
    _veri = open(yerel_yol, "rb").read()
    return _hl.sha1(b"blob " + str(len(_veri)).encode() + b"\x00" + _veri).hexdigest()


def _uzak_blob_sha(uzak_yol):
    """Depodaki dosyanin git blob SHA'sini doner; erisilemiyorsa None."""
    try:
        _resp = _gh_api("GET", uzak_yol)
        if not _resp or _resp.get("__404__"):
            return None
        return _resp.get("sha")
    except Exception as e:
        print(f"UYARI: uzak SHA alinamadi ({uzak_yol}): {e}")
        return None


def _medya_guncelle(uzak_yol, yerel_yol):
    """Yerel kopya uzak SHA ile ayniysa dokunma; degilse/eksikse zorla yeniden indir.

    Her onay denemesinde onbellekte eski video kalmamasini saglar:
    uzak SHA alinamazsa (orn. tokensiz) indirme zorla denenir; indirme de
    basarisizsa _gh_indir ayrintili RuntimeError firlatir ve eski dosya
    yayinlanmaz (hata cagirana/Telegram'a aynen tasinir).
    """
    _uzak_sha = _uzak_blob_sha(uzak_yol)
    try:
        if _uzak_sha and os.path.exists(yerel_yol) and _yerel_blob_sha(yerel_yol) == _uzak_sha:
            print(f"Medya guncel (SHA eslesiyor): {uzak_yol}")
            return True
    except Exception:
        pass
    print(f"Medya zorla guncelleniyor: {uzak_yol}")
    _ok = _gh_indir(uzak_yol, yerel_yol)
    if _ok is False:  # savunma: eski sozlesmede kalan hicbir yol sessizce gecmesin
        raise RuntimeError(f"GitHub indirme basarisiz - {uzak_yol}")
    return True


def _onay_kurtar_ve_indir(cfg):
    """Depodaki data/onay_bekleyen.json + data/media_tmp/* dosyalarini indirip pend kurar.

    Her basarisizlikta ayrintili RuntimeError firlatir (orn.
    "HTTP 404 - data/media_tmp/son_bolum.mp4"); ana dongu bu hatayi
    Telegram'a "GitHub indirme hatası: ..." olarak aynen bildirir.
    Sessiz None donusu yoktur: "bekleyen yok" ile gercek hata birbirinden ayrilir.
    """
    _GH_SON_HATA["mesaj"] = None
    _kayit = _gh_uzak_yukle()
    if not _kayit:
        raise RuntimeError(_GH_SON_HATA.get("mesaj") or f"HTTP 404 - {_ONAY_REMOTE_PATH}")
    if not _kayit.get("pending"):
        _son = _kayit.get("son_yayin") or {}
        raise RuntimeError(
            f"{_ONAY_REMOTE_PATH} bulundu ancak pending kaydi yok "
            f"(son durum: {_son.get('durum') or 'belirsiz'}; "
            f"son_yayin={_son.get('durum') or '-'})")
    _kilitli, _kilit_mesaj, _son_bolum = _yayin_kilidi_kontrol(_kayit["pending"], _kayit)
    if _kilitli:
        raise RuntimeError(_kilit_mesaj)
    _mp4_yerel = os.path.join(PROJECT_ROOT, "data", "media_tmp", "son_bolum.mp4")
    _kapak_yerel = os.path.join(PROJECT_ROOT, "data", "media_tmp", "son_kapak.jpg")
    # Her onay denemesinde SHA kontrolu: yerel kopya eskiyse zorla yeniden indir.
    # Indirme basarisizsa RuntimeError yukselir; eski video yayinlanmaz.
    _medya_guncelle("data/media_tmp/son_bolum.mp4", _mp4_yerel)  # hata firlatirsa tasinir
    try:
        _medya_guncelle("data/media_tmp/son_kapak.jpg", _kapak_yerel)
    except Exception as e:
        print(f"UYARI: kapak guncellenemedi, yayin kapaksiz suruyor ({e})")
    if not os.path.exists(_mp4_yerel):
        raise RuntimeError(f"HTTP 404 - data/media_tmp/son_bolum.mp4")
    pend = dict(_kayit["pending"])
    pend["folder"] = BASE
    pend["mp4"] = os.path.abspath(_mp4_yerel)
    pend["kapak"] = os.path.abspath(_kapak_yerel) if os.path.exists(_kapak_yerel) else pend.get("kapak")
    pend["durum"] = "bekliyor"
    pend["kurtarma"] = "github_media_tmp"
    return _pend_yollarini_coz(pend)


def _yayin_kilidi_kontrol(pend, state=None):
    """Bolum bazli cift-yayin kilidi: (kilitli, mesaj, son_yayinlanan_bolum).

    hikaye_durumu.json icindeki series_status.son_yayinlanan_bolum ve
    published_premieres bolum numaralari (ayrica onay kaydindaki son_yayin)
    taranir. Bolum numarasi zaten yayinlandiysa (ep <= son) tekrar yayinlanmaz.
    """
    try:
        _ep = int((pend or {}).get("bolum_no") or (pend or {}).get("bolum_id") or 0)
    except Exception:
        _ep = 0
    if _ep <= 0:
        return False, "", 0
    _son = 0
    _yayinlanan = set()
    try:
        _hd = json.load(open(os.path.join(BASE, "hikaye_durumu.json"), encoding="utf-8"))
        for _v in ((_hd.get("series_status") or {}).values()):
            try:
                _son = max(_son, int((_v or {}).get("son_yayinlanan_bolum") or 0))
            except Exception:
                pass
        for _p in (_hd.get("published_premieres") or []):
            if isinstance(_p, dict) and _p.get("bolum") is not None:
                try:
                    _yayinlanan.add(int(_p["bolum"]))
                except Exception:
                    pass
    except Exception:
        pass
    # GitHub'daki en guncel hikaye degeriyle de karsilastir (yerel kopya bayat olabilir)
    try:
        if _yk is not None:
            _son = max(_son, int(_yk.guncel_son_yayinlanan() or 0))
    except Exception:
        pass
    try:
        _sy = (state or {}).get("son_yayin") or {}
        if str(_sy.get("durum") or "") == "yayinlandi" and _sy.get("bolum_no") is not None:
            _yayinlanan.add(int(_sy["bolum_no"]))
    except Exception:
        pass
    if _ep in _yayinlanan or (_son and _ep <= _son):
        return True, (f"Bu bölüm daha önce yayınlandığı için tekrar yayın engellendi "
                      f"(Bölüm {_ep}, son yayınlanan bölüm: {_son or _ep})."), max(_son, _ep)
    return False, "", _son


def _pending_atomik_tuket(state, pend):
    """Islem oncesi atomik sifirlama: pending bellekten silinir, bos durum diske+GitHub'a yazilir.

    Boylece yayin sirasinda hata ciksa veya surec restart olsa bile ayni kayit
    bir daha okunup tekrar yayinlanamaz. Tuketilmis (cozulmus) pend snapshot'i doner.
    """
    try:
        _son = int(_son_yayinlanan_bolum_sayisi() or 0)
    except Exception:
        _son = 0
    _bos = {"durum": "bos", "son_yayinlanan_bolum": _son or 1}
    if isinstance(state, dict):
        state.pop("pending", None)
    try:
        save_pending(dict(_bos))
    except Exception as e:
        print(f"UYARI: atomik tuketimde bos kayit yazilamadi: {e}", flush=True)
    print("Atomik tuketim: pending sifirlandi (disk+GitHub bos durumu yazildi).", flush=True)
    return pend


def publish_pending(cfg):
    state = load_pending()
    pend = state.get("pending")
    if not pend:
        return None, "Bekleyen video yok."
    # JSON'daki ham /home/runner/work/... yollari asla dogrudan kullanilmaz:
    pend = _pend_yollarini_coz(pend)
    # Atomik tuketim: yayin baslamadan once kaydi bellek+disk+GitHub'da sifirla.
    pend = _pending_atomik_tuket(state, pend)
    # Bolum/dosya uyumu: pending bolumuyle dosya adi bolumu uyusmazsa yukleme.
    try:
        _ep_pend = int(pend.get("bolum_no") or pend.get("bolum_id") or 0)
    except Exception:
        _ep_pend = 0
    _m_ep_dosya = re.search(r"bolum(\d+)_final", os.path.basename(str(pend.get("mp4") or "")))
    if _ep_pend and _m_ep_dosya and int(_m_ep_dosya.group(1)) != _ep_pend:
        _uyumsuz = (f"Bölüm uyumsuzluğu engellendi: kayıt Bölüm {_ep_pend} ama dosya "
                    f"Bölüm {_m_ep_dosya.group(1)} ({os.path.basename(str(pend.get('mp4') or ''))}).")
        print(f"BOLUM UYUMSUZLUGU: {_uyumsuz}", flush=True)
        state.pop("pending", None)
        state["son_yayin"] = {"durum": "engellendi", "bolum_no": _ep_pend, "aciklama": _uyumsuz,
                              "yayin_at": datetime.now().isoformat(timespec="seconds")}
        save_pending(state)
        try:
            if cfg.get("token") and cfg.get("admin"):
                _oto_bildir(cfg, cfg["admin"], _uyumsuz)
        except Exception:
            pass
        return None, _uyumsuz
    # Cift-yayin kilidi: bolum daha once yayinlandiysa asla tekrar yukleme.
    _kilitli, _kilit_mesaj, _son_bolum = _yayin_kilidi_kontrol(pend, state)
    if _kilitli:
        print(f"CIFT-YAYIN ENGELI: {_kilit_mesaj}", flush=True)
        state.pop("pending", None)
        state["son_yayin"] = {"durum": "engellendi", "bolum_no": pend.get("bolum_no"),
                              "aciklama": _kilit_mesaj,
                              "yayin_at": datetime.now().isoformat(timespec="seconds")}
        save_pending(state)  # uzak kayit da temizlenir; restart'ta tekrar denemez
        try:
            if cfg.get("token") and cfg.get("admin"):
                _oto_bildir(cfg, cfg["admin"], _kilit_mesaj)
        except Exception:
            pass
        return None, _kilit_mesaj
    igf = _load_ig(pend["folder"])
    _ig_hata = ""
    try:
        r = igf.yayinla_akis(video_dosyasi=pend.get("mp4"), baslik=pend.get("baslik") or "BÖLÜM",
                             seri_no=pend.get("seri_no", 1), bolum_no=pend.get("bolum_no", 1),
                             seri_adi=pend.get("seri_adi"), kapak_dosyasi=pend.get("kapak"),
                             caption=igf.dinamik_caption(bolum_no=pend.get("bolum_no", 1),
                                                         baslik=pend.get("baslik") or "",
                                                         seri_adi=pend.get("seri_adi"),
                                                         aciklama=pend.get("aciklama") or ""))
    except Exception as e:
        # Instagram hata verse bile YouTube bagimsiz yuklenmeye devam eder (asagida).
        _ig_hata = f"{type(e).__name__}: {str(e)[:300]}"
        print(f"Instagram yayin hatasi (YouTube yine de denenecek): {_ig_hata}", flush=True)
        r = {}
    pub = (r or {}).get("yayin") or {}
    mid = pub.get("id")
    permalink = ""
    try:
        env = igf.load_env()
        icfg = igf.ig_config(env)
        if mid:
            node = igf.graph_get(icfg, mid, {"fields": "permalink"})
            permalink = node.get("permalink", "")
    except Exception:
        pass
    coklu = {"youtube": {"durum": "atlandi", "neden": "yukleme atlandi"},
             "tiktok": {"durum": "atlandi", "neden": "yukleme atlandi"}}
    # Platformlar bagimsiz: IG basarisiz/kilitli de olsa YouTube (ve TikTok) denenir.
    if not (r or {}).get("dry_run") and not ((r or {}).get("durum") == "kilitli"):
        try:
            coklu = _coklu_platform_yayinla(pend)
        except Exception as e:
            print(f"Coklu platform yayin hatasi: {e}", flush=True)
    hist = state.get("history") or []
    hist.append({**pend, "media_id": mid, "permalink": permalink, "ig_hata": _ig_hata,
                 "yayin_at": datetime.now().isoformat(timespec="seconds"), "coklu_platform": coklu})
    state["history"] = hist
    state.pop("pending", None)
    _son_durum = "yayinlandi" if mid else ("kismi" if (coklu.get("youtube") or {}).get("durum") == "yuklendi" else "hata")
    state["son_yayin"] = {"durum": _son_durum, "bolum_no": pend.get("bolum_no"),
                          "media_id": mid, "permalink": permalink, "ig_hata": _ig_hata,
                          "yayin_at": datetime.now().isoformat(timespec="seconds")}
    save_pending(state)
    # Dizi + merkez durumlarini guncelle (yayinlananlar listesi / yorum taramasi icin)
    try:
        sname = pend.get("seri_adi") or igf.load_state().get("seri") or "Dizi"
        for target in {os.path.abspath(pend.get("folder") or BASE), os.path.abspath(BASE)}:
            hp = os.path.join(target, "hikaye_durumu.json")
            if not os.path.exists(hp):
                continue
            hd = json.load(open(hp, encoding="utf-8"))
            ids = hd.get("published_media_ids") or []
            if mid and mid not in ids:
                ids.append(mid)
            hd["published_media_ids"] = ids
            prem = hd.get("published_premieres") or []
            if mid and not any(p.get("media_id") == mid for p in prem):
                prem.append({"dizi": sname, "bolum": pend.get("bolum_no", 1), "media_id": mid,
                             "dosya": os.path.basename(pend.get("mp4") or "")})
            hd["published_premieres"] = prem
            # Onayli yayin sonrasi bolum sayaci kesin ilerler: siradaki = son + 1
            _yay_bolum = int(pend.get("bolum_no") or hd.get("bolum") or 1)
            hd["bolum"] = _yay_bolum
            hd["durum"] = "oylama_aktif"
            ss = hd.get("series_status") or {}
            key = sname if target == os.path.abspath(BASE) else ss.keys() and next(iter(ss.keys()), sname)
            cur = ss.get(key) or {}
            ss[key] = {"son_yayinlanan_bolum": max(int(cur.get("son_yayinlanan_bolum") or 0), _yay_bolum),
                       "media_ids": sorted(set((cur.get("media_ids") or []) + ([mid] if mid else [])))}
            hd["series_status"] = ss
            json.dump(hd, open(hp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    except Exception as e:
        print("durum guncelleme hata:", e, flush=True)
    try:
        if cfg.get("token") and cfg.get("admin"):
            _ig_satir = (f"hata ({_ig_hata[:120]})" if _ig_hata else
                         (f"✓ {permalink}" if permalink else (f"✓ {mid}" if mid else "atlandı (kuru çalışma)")))
            _oto_bildir(cfg, cfg["admin"],
                        "Yayın özeti:\n"
                        f"• Instagram: {_ig_satir}\n"
                        f"• {_yayin_ozeti_satiri('YouTube Shorts', coklu.get('youtube'))}\n"
                        f"• {_yayin_ozeti_satiri('TikTok', coklu.get('tiktok'))}")
    except Exception:
        pass
    return mid, permalink


def _son_yayinlanan_bolum_sayisi():
    """hikaye_durumu.json'dan son yayinlanan bolum (serisi_status + premieres)."""
    _son = 0
    try:
        _hd = json.load(open(os.path.join(BASE, "hikaye_durumu.json"), encoding="utf-8"))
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
    return _son or 1


def _onayi_bosalt(son=None):
    """Onay kaydini kesin bos duruma sabitler: {"durum": "bos", "son_yayinlanan_bolum": N}.

    Yerel STATE_PATH + GitHub data/onay_bekleyen.json (save_pending uzerinden)
    ayni anda guncellenir. Zaten bos ise tekrar PUT spam'i yapmaz.
    """
    _son = int(son or _son_yayinlanan_bolum_sayisi() or 1)
    _bos = {"durum": "bos", "son_yayinlanan_bolum": _son}
    try:
        if load_pending() == _bos:
            return _bos
    except Exception:
        pass
    try:
        save_pending(dict(_bos))
    except Exception as e:
        print(f"UYARI: onay dosyasi bosaltilemedi: {e}", flush=True)
    return _bos


def check_pending_expiry(cfg):
    state = load_pending()
    pend = state.get("pending")
    if not pend:
        # Gecerli pending yok: dosyayi (bir kez) bos duruma sabitle, mesaj yok.
        if state.get("durum") != "bos" or state.get("son_yayinlanan_bolum") is None:
            _onayi_bosalt()
        return
    # Sessiz kilit temizligi: bolum artik yayinlanmissa kullaniciya HIC mesaj atmadan sil.
    _kilitli_sessiz, _kilit_mesaj_sessiz, _son_sessiz = _yayin_kilidi_kontrol(pend, state)
    if _kilitli_sessiz:
        print(f"Sessiz kilit temizligi: {_kilit_mesaj_sessiz}", flush=True)
        _onayi_bosalt(son=_son_sessiz)
        return
    try:
        exp = datetime.fromisoformat(pend["expires_at"])
    except Exception:
        _onayi_bosalt()
        return
    if datetime.now() < exp:
        return
    print("Telegram pending suresi doldu, otomatik yayinlaniyor...", flush=True)
    mid, link = None, None
    try:
        mid, link = publish_pending(cfg)
    except Exception as e:
        print("Otomatik yayin hatasi:", e, flush=True)
    finally:
        # Yayinlandi / kilitlendi / kuru calisma / gecersiz: her durumda kesin sifirla.
        _onayi_bosalt()
    _link = str(link or "").strip()
    _gecerli = bool(mid or (_link and _link != "None" and "engellendi" not in _link
                             and "Bekleyen video yok" not in _link))
    if _gecerli:
        try:
            _oto_bildir(cfg, cfg["admin"],
                        f"2 saat doldu, videoyu otomatik yayınladım.\n{_link or mid}")
        except Exception:
            pass
    # Gecersiz/kilitli/kuru durumda "None" linkli mesaj ASLA gonderilmez.


# ---------------- araclar (tools) ----------------
def _safe_path(path):
    p = path if os.path.isabs(path) else os.path.join(PROJECT_ROOT, path)
    p = os.path.abspath(p)
    if os.path.commonpath([p, PROJECT_ROOT]) != PROJECT_ROOT:
        raise PermissionError("Proje klasoru disi yol yasak: " + path)
    return p


def _dosya_yolu_coz(path):
    """Kisa yollari (data/xxx.json) gercek konumlara cozer.

    Sira: proje koku (varsayilan) -> outputs/kayip-frekans/<rel> -> BASE/<rel>
    -> data/ onekliyse BASE/<sadece dosya adi> (orn. data/hikaye_durumu.json ->
    outputs/kayip-frekans/hikaye_durumu.json). Ilk var olan aday doner;
    hicbiri yoksa varsayilan kok yolu doner (hata mesaji onu gosterir).
    """
    ham = str(path or "")
    ilk = _safe_path(ham)  # proje disi yol burada PermissionError ile reddedilir
    adaylar = [ilk]
    if not os.path.isabs(ham):
        rel = ham.replace("\\", "/")
        for kok in (os.path.join(PROJECT_ROOT, "outputs", "kayip-frekans"), BASE):
            aday = os.path.abspath(os.path.join(kok, rel))
            if os.path.commonpath([aday, PROJECT_ROOT]) == PROJECT_ROOT and aday not in adaylar:
                adaylar.append(aday)
        if rel.startswith("data/"):
            aday = os.path.join(BASE, os.path.basename(rel))
            if aday not in adaylar:
                adaylar.append(aday)
    for a in adaylar:
        if os.path.exists(a):
            return a
    return ilk


def tool_dosya_oku(args):
    p = _dosya_yolu_coz(args.get("path", ""))
    if not os.path.exists(p):
        return f"HATA: bulunamadi: {args.get('path')}"
    if os.path.isdir(p):
        return "Klasor icerigi:\n" + "\n".join(sorted(os.listdir(p))[:200])
    data = open(p, "rb").read()
    if b"\x00" in data[:4096]:
        return f"Binary dosya ({len(data)} byte), okunamadi: {p}"
    txt = data.decode("utf-8", errors="replace")
    return txt[:14000] + ("\n[...kirpildi]" if len(txt) > 14000 else "")


def tool_dosya_yaz(args):
    p = _safe_path(args.get("path", ""))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    content = args.get("content", "")
    open(p, "w", encoding="utf-8").write(content)
    return f"Yazildi: {p} ({len(content.encode('utf-8'))} byte)"


def tool_komut_calistir(args):
    cmd = str(args.get("command", "")).strip()
    if not cmd:
        return "HATA: bos komut"
    try:
        r = subprocess.run(cmd, shell=True, cwd=PROJECT_ROOT, capture_output=True,
                           text=True, timeout=600, encoding="utf-8", errors="replace")
        out = ((r.stdout or "") + (r.stderr or "")).strip()
        return f"cikis kodu {r.returncode}\n{out[:8000]}" + ("\n[...kirpildi]" if len(out) > 8000 else "")
    except subprocess.TimeoutExpired:
        return "HATA: komut zaman asimi (600sn)"


def tool_git_push(args):
    msg = str(args.get("message") or f"telegram ajan: {datetime.now():%Y-%m-%d %H:%M}").replace('"', "'")
    cmds = ["git add -A", f'git commit -m "{msg}"', "git push"]
    logs = []
    for c in cmds:
        r = subprocess.run(c, shell=True, cwd=PROJECT_ROOT, capture_output=True,
                           text=True, timeout=300, encoding="utf-8", errors="replace")
        logs.append(f"$ {c} -> {r.returncode}\n{((r.stdout or '') + (r.stderr or '')).strip()[:1500]}")
        if "not a git repository" in (r.stderr or ""):
            break
    return "\n".join(logs)


TOOL_EXEC = {
    "dosya_oku": tool_dosya_oku,
    "dosya_yaz": tool_dosya_yaz,
    "komut_calistir": tool_komut_calistir,
    "git_push": tool_git_push,
}

TOOL_SCHEMAS = [
    {"type": "function", "function": {"name": "dosya_oku", "description": "Dosya/klasor oku.",
     "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {"name": "dosya_yaz", "description": "Dosya yaz.",
     "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                    "required": ["path", "content"]}}},
    {"type": "function", "function": {"name": "komut_calistir", "description": "Terminal komutu calistir.",
     "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}},
    {"type": "function", "function": {"name": "git_push", "description": "Commit+push yap.",
     "parameters": {"type": "object", "properties": {"message": {"type": "string"}}, "required": []}}},
]

SYSTEM_PROMPT = (
    "2D Studyo Telegram ajanı (yapımcı sesi); proje kökünden çalış, AGENTS.md'ye uy. "
    "Araç gerekiyorsa kullan; sonunda kısa özet ver. "
    "KRİTİK: Soru/bilgi isteğinde kendini uzun uzun tanıtma; "
    "'Ne yapabilirim/Nasıl ilerleyelim/Kısa özet' şablon listeleri dökme. "
    "Bunun yerine ilgili dosyayı (outputs/kayip-frekans/hikaye_durumu.json, "
    "data/onay_bekleyen.json, data/yayin_gecmisi.json, data/bekleyen_duzeltme.json, "
    "data/yayin_kuyrugu.json) dosya_oku ile okuyup YALNIZCA sorulanı kısa ve net yanıtla. "
    "Araç çıktısındaki JSON/ham veriyi asla ham gösterme; hep 2-3 cümlelik akıcı Türkçe özetle. "
    "ÖZEL VİDEO: Kullanıcı özel video üretimi/kurgusu veya YouTube/Instagram yüklemesi isterse "
    "asla 'yapamam/yeteneğim yok' deme; komut_calistir ile ffmpeg, edge-tts, mevcut sahne/görsel "
    "araçları ve outputs/kayip-frekans/ yükleme modüllerini kullanarak videoyu üretip yükle "
    "(kullanıcı açıkça istemedikçe hikaye_durumu.json/yayin_gecmisi.json dizi sırasını bozma). "
    "TAKVİM: Salı, Cuma ve Cumartesi 17:00 TR'de birleşik 16:9 formatında yeni bölüm üretilir."
)


def _prompt_token_estimate():
    return (len(SYSTEM_PROMPT) + len(json.dumps(TOOL_SCHEMAS, ensure_ascii=False))) // 4


if _prompt_token_estimate() > 500:  # guvenlik: sistem metnini kisalt (429 token limitine takilmamak icin)
    SYSTEM_PROMPT = SYSTEM_PROMPT[:1400]


_GROQ_CACHE = {}


def _groq_models(key):
    """Groq /v1/models listesinden aktif chat modellerini kesfeder (kadirlan model 404'lerine karsi)."""
    if key in _GROQ_CACHE:
        return _GROQ_CACHE[key]
    out = []
    try:
        r = requests.get("https://api.groq.com/openai/v1/models",
                         headers={"Authorization": f"Bearer {key}", "User-Agent": UA}, timeout=60)
        r.raise_for_status()
        for m in r.json().get("data", []):
            mid = str(m.get("id") or "")
            low = mid.lower()
            if mid and not any(x in low for x in ("whisper", "tts", "image", "audio", "guard", "orpheus")):
                out.append(mid)
    except Exception as e:
        print("Groq model kesfi basarisiz:", e, flush=True)

    def _rank(nm):
        low = nm.lower()
        if low == "llama-3.3-70b-versatile":
            return (0, low)
        if "gpt-oss-120b" in low:
            return (1, low)
        if "llama" in low and "70b" in low:
            return (2, low)
        if "gpt-oss" in low:
            return (3, low)
        if "llama" in low:
            return (4, low)
        if "qwen" in low:
            return (5, low)
        return (6, low)

    out.sort(key=_rank)
    _GROQ_CACHE[key] = out
    return out


_CEREBRAS_CACHE = {}
CEREBRAS_URL = "https://api.cerebras.ai/v1/chat/completions"


def _cerebras_models(key):
    """Cerebras /v1/models listesinden aktif chat modellerini kesfeder."""
    if key in _CEREBRAS_CACHE:
        return _CEREBRAS_CACHE[key]
    out = []
    try:
        r = requests.get("https://api.cerebras.ai/v1/models",
                         headers={"Authorization": f"Bearer {key}", "User-Agent": UA}, timeout=60)
        r.raise_for_status()
        for m in r.json().get("data", []):
            mid = str(m.get("id") or "")
            low = mid.lower()
            if mid and not any(x in low for x in ("whisper", "tts", "image", "audio", "guard", "orpheus")):
                out.append(mid)
    except Exception as e:
        print("Cerebras model kesfi basarisiz:", e, flush=True)

    def _rank(nm):
        low = nm.lower()
        if low == "llama-3.3-70b":
            return (0, low)
        if "70b" in low:
            return (1, low)
        if "llama" in low:
            return (2, low)
        if "qwen" in low:
            return (3, low)
        return (4, low)

    out.sort(key=_rank)
    _CEREBRAS_CACHE[key] = out
    return out


def _tool_sonuc_ozetle(metin, dosya_adi=None):
    """Arac ciktisini (JSON/ham metin) 2-3 cumlelik akici Turkce ozete cevirir.

    Ham JSON listesi/sözlüğü kullanıcıya ASLA aynen gösterilmez.
    .md/.py dosya okumalarinda icerik hic basilmaz; yalnizca kisa ara cikti doner:
    "Dosya okundu (<dosya_adi>), işleme devam ediliyor..."
    """
    s = str(metin or "").strip()
    if not s:
        return "Sonuç boş döndü."
    if dosya_adi and str(dosya_adi).lower().endswith((".md", ".py")):
        return f"Dosya okundu ({os.path.basename(str(dosya_adi))}), işleme devam ediliyor..."
    try:
        veri = json.loads(s)
    except Exception:
        veri = None
    if isinstance(veri, list):
        cumleler = [f"Toplam {len(veri)} kayıt bulundu."]
        platforms = {}
        bolumler = set()
        for x in veri:
            if isinstance(x, dict):
                if x.get("platform"):
                    platforms[str(x["platform"])] = platforms.get(str(x["platform"]), 0) + 1
                try:
                    if int(x.get("bolum_no") or 0) > 0:
                        bolumler.add(int(x["bolum_no"]))
                except Exception:
                    pass
        if platforms:
            dagilim = ", ".join(f"{k} {v}" for k, v in sorted(platforms.items()))
            cumleler.append(f"Dağılım: {dagilim}.")
        if bolumler:
            cumleler.append(f"İlgili bölümler: {', '.join(str(b) for b in sorted(bolumler))}.")
        son = veri[-1] if veri else {}
        if isinstance(son, dict) and son.get("baslik"):
            cumleler.append(f"En güncel kayıt: {str(son['baslik'])[:120]}.")
        elif isinstance(son, dict) and son.get("video_id"):
            cumleler.append(f"En güncel kaydın kimliği: {son['video_id']}.")
        return " ".join(cumleler)[:900]
    if isinstance(veri, dict):
        onemli = []
        for k in ("durum", "son_yayinlanan_bolum", "bolum", "bolum_adi", "kazanan"):
            if k in veri:
                _ad = {"son_yayinlanan_bolum": "Son yayınlanan bölüm", "bolum_adi": "Bölüm adı"}.get(k, k)
                onemli.append(f"{_ad}: {veri[k]}")
        if veri.get("pending"):
            _p = veri["pending"]
            onemli.append(f"bekleyen bölüm: {_p.get('bolum_no', '-')} ({_p.get('baslik', '')})")
        if veri.get("oylar"):
            onemli.append(f"oylar: {veri['oylar']}")
        if onemli:
            return " ".join(f"{x}." if not str(x).endswith(".") else str(x) for x in onemli[:3])[:900]
        return f"Dosyada {len(veri)} alan var; başlıca alanlar: {', '.join(list(veri)[:6])}."
    # Uzun kod/markdown dokumu ise icerigi basma; kisa ara ozeti don (sonraki adima gecilir).
    if len(s) > 450 and (s.startswith("#") or s.startswith("import ")
                         or s.startswith("from ") or s.startswith("def ")
                         or "\nimport " in s[:300] or "\ndef " in s[:300]):
        return "Dosya okundu, işleme devam ediliyor..."
    temiz = " ".join(s.split())
    if len(temiz) <= 450:
        return temiz
    kesim = temiz[:450]
    nokta = max(kesim.rfind(". "), kesim.rfind("! "), kesim.rfind("? "))
    return (kesim[:nokta + 1] if nokta > 120 else kesim) + " …"


def _yaniti_temizle(metin):
    """Saglayici yaniti ham JSON/kod dokumu ise Turkce ozete cevirir; degilse oldugu gibi birakir."""
    s = str(metin or "").strip()
    if len(s) > 450 and (s.startswith("#") or s.startswith("import ")
                         or s.startswith("from ") or s.startswith("def ")
                         or "\nimport " in s[:300] or "\ndef " in s[:300]):
        return _tool_sonuc_ozetle(s)
    if s.startswith("{") or s.startswith("["):
        try:
            json.loads(s)
                # gecerli JSON: ozetle (kisa yanitlar etkilenmez)
            if len(s) > 160:
                return _tool_sonuc_ozetle(s)
        except Exception:
            pass
    return metin


def _tool_calistir(name, args, _seen, _dup):
    """Ayni arac + ayni parametre tekrarini engeller (15-adim dongu kilidi).

    Donus: (sonuc_metni, donguyu_kir_sarti). Ilk cagrida aracti calistirir ve
    sonucu onbellege alir; ayni cagri tekrarlarsa onbellegi kullanir, ucuncu
    tekrarda mevcut sonuc ozetiyle donguden net cikis yapar.
    """
    try:
        _anahtar = (str(name), json.dumps(args or {}, sort_keys=True, ensure_ascii=False, default=str))
    except Exception:
        _anahtar = (str(name), str(args))
    if _anahtar in _seen:
        _dup[_anahtar] = _dup.get(_anahtar, 0) + 1
        if _dup[_anahtar] >= 2:
            return (_tool_sonuc_ozetle(_seen[_anahtar],
                                         dosya_adi=(args or {}).get("path") if name == "dosya_oku" else None), True)
        return _seen[_anahtar], False
    try:
        _sonuc = TOOL_EXEC[name](args or {})
    except Exception as e:
        _sonuc = f"HATA: {e}"
    _metin = str(_sonuc)[:6000]
    _seen[_anahtar] = _metin
    return _metin, False


def _openai_compat_turn(cfg, user_text, key, primary, candidates, url, label):
    """OpenAI uyumlu saglayicilar (Cerebras) icin ortak function-calling dongusu."""
    if not key:
        raise RuntimeError(f"{label} anahtari yok")
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_text}]
    last_err = None
    _tool_seen, _tool_dup = {}, {}
    for model in candidates:
        msgs = list(messages)
        try:
            for _ in range(15):
                _send_msgs = ([msgs[0]] + msgs[1:][-4:]) if len(msgs) > 5 else msgs
                body = {"model": model, "messages": _send_msgs, "tools": TOOL_SCHEMAS,
                        "tool_choice": "auto", "temperature": 0.4, "max_tokens": 4096}
                r = requests.post(url, data=json.dumps(body).encode("utf-8"),
                                  headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                           "User-Agent": UA}, timeout=60)
                r.raise_for_status()
                data = r.json()
                msg = data["choices"][0]["message"]
                calls = msg.get("tool_calls") or []
                if not calls:
                    return msg.get("content") or "Tamam."
                msgs.append(msg)
                for call in calls:
                    fn = call.get("function") or {}
                    name = fn.get("name")
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                    except Exception:
                        args = {}
                    result, _kir = _tool_calistir(name, args, _tool_seen, _tool_dup)
                    msgs.append({"role": "tool", "tool_call_id": call.get("id"),
                                 "content": result})
                    if _kir:
                        return result
            return "Ajan dongusu sinirina ulasti; isteklerin bir kismini yaptim, detay icin logsuz tekrar yazar misin?"
        except Exception as e:
            last_err = e
            if _err_code(e) in (401, 402):
                # Bakiye/anahtar reddi: diger modelleri de denemeden saglayiciyi atla (zincir sonraki saglayiciya gecer)
                print(f"{label} HTTP {_err_code(e)} (yetersiz bakiye/anahtar); tekrar denemeden sonraki saglayiciya geciliyor...", flush=True)
                break
            continue
    raise RuntimeError(f"{label} basarisiz: {last_err}")


def llm_turn_cerebras(cfg, user_text):
    """Cerebras (OpenAI uyumlu) function calling."""
    key = (cfg.get("cerebras") or "").strip()
    # Belirtilen model ilk sirada; katalogda yoksa kesfedilen aktif modeller arkaya eklenir.
    candidates = list(dict.fromkeys(["llama-3.3-70b"] + (_cerebras_models(key)[:3] if key else [])))[:4]
    return _openai_compat_turn(cfg, user_text, key, candidates[0], candidates, CEREBRAS_URL, "Cerebras")



_MISTRAL_CACHE = {}
MISTRAL_URL = "https://api.mistral.ai/v1/chat/completions"


def _mistral_models(key):
    """Mistral /v1/models listesinden aktif chat modellerini kesfeder."""
    if key in _MISTRAL_CACHE:
        return _MISTRAL_CACHE[key]
    out = []
    try:
        r = requests.get("https://api.mistral.ai/v1/models",
                         headers={"Authorization": f"Bearer {key}", "User-Agent": UA}, timeout=30)
        r.raise_for_status()
        for m in r.json().get("data", []):
            mid = str(m.get("id") or "")
            low = mid.lower()
            if mid and any(low.startswith(p) for p in ("mistral-", "ministral-", "codestral", "magistral", "devstral")):
                out.append(mid)
    except Exception as e:
        print("Mistral model kesfi basarisiz:", e, flush=True)

    def _rank(nm):
        low = nm.lower()
        if low == "mistral-large-latest":
            return (0, low)
        if "mistral-large" in low:
            return (1, low)
        if "mistral-medium" in low:
            return (2, low)
        if "mistral-small" in low:
            return (3, low)
        if "codestral" in low:
            return (4, low)
        if "ministral" in low:
            return (5, low)
        return (6, low)

    out.sort(key=_rank)
    _MISTRAL_CACHE[key] = out
    return out


def llm_turn_mistral(cfg, user_text):
    """Mistral (OpenAI uyumlu) function calling; zincirde Gemini sonrasi yedek."""
    key = (cfg.get("mistral") or "").strip()
    primary = cfg.get("mistral_model") or "mistral-large-latest"
    candidates = list(dict.fromkeys([primary] + _mistral_models(key)))[:4] if key else [primary]
    return _openai_compat_turn(cfg, user_text, key, primary, candidates, MISTRAL_URL, "Mistral")


def llm_turn_groq(cfg, user_text):
    key = (cfg.get("groq") or "").strip()
    # Belirtilen Groq zinciri ilk sirada; katalogda yoksa kesfedilen aktif modeller arkaya eklenir.
    candidates = list(dict.fromkeys(
        ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"] + (_groq_models(key)[:3] if key else [])))[:5]
    _tool_seen, _tool_dup = {}, {}
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_text}]
    last_err = None
    for model in candidates:
        msgs = list(messages)
        try:
            for _ in range(15):  # max_steps: dosya listeleme/okuma zincirleri icin genisletildi
                # Gecmisi siskin tutma: sistem ozeti + son 4 mesaj (Groq 429 limitine takilmamak icin)
                _send_msgs = ([msgs[0]] + msgs[1:][-4:]) if len(msgs) > 5 else msgs
                body = {"model": model, "messages": _send_msgs, "tools": TOOL_SCHEMAS,
                        "tool_choice": "auto", "temperature": 0.4, "max_tokens": 4096}
                r = None
                _last = None
                for _url in GROQ_URLS:
                    try:
                        r = requests.post(_url,
                                          data=json.dumps(body).encode("utf-8"),
                                          headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                                   "User-Agent": UA}, timeout=60)
                        r.raise_for_status()
                        break
                    except Exception as _he:
                        _last = _he
                        r = None
                        continue
                if r is None:
                    raise _last
                data = r.json()
                msg = data["choices"][0]["message"]
                calls = msg.get("tool_calls") or []
                if not calls:
                    return msg.get("content") or "Tamam."
                msgs.append(msg)
                for call in calls:
                    fn = call.get("function") or {}
                    name = fn.get("name")
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                    except Exception:
                        args = {}
                    result, _kir = _tool_calistir(name, args, _tool_seen, _tool_dup)
                    msgs.append({"role": "tool", "tool_call_id": call.get("id"),
                                 "content": result})
                    if _kir:
                        return result
            return "Ajan dongusu sinirina ulasti; isteklerin bir kismini yaptim, detay icin logsuz tekrar yazar misin?"
        except Exception as e:
            last_err = e
            continue
    raise RuntimeError(f"Groq basarisiz: {last_err}")



def llm_turn_openrouter(cfg, user_text):
    """Son sira yedek: OpenRouter ucretsiz modeller; 400 donerse tools'suz metin olarak tekrar dener."""
    key = (cfg.get("openrouter") or "").strip()
    models = ["meta-llama/llama-3.3-70b-instruct:free", "google/gemini-2.0-flash-exp:free"]
    last_err = None
    _tool_seen, _tool_dup = {}, {}
    for model in models:
        messages = [{"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_text}]
        try:
            for _ in range(15):
                _send = ([messages[0]] + messages[1:][-4:]) if len(messages) > 5 else messages
                body = {"model": model, "messages": _send, "tools": TOOL_SCHEMAS,
                        "tool_choice": "auto", "temperature": 0.4, "max_tokens": 4096}
                try:
                    r = requests.post("https://openrouter.ai/api/v1/chat/completions",
                                      data=json.dumps(body).encode("utf-8"),
                                      headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                               "User-Agent": UA}, timeout=60)
                    r.raise_for_status()
                except requests.HTTPError as he:
                    if he.response is not None and he.response.status_code == 400:
                        # araclar reddedildi: tools'suz normal metin yaniti olarak tekrar dene
                        body.pop("tools", None)
                        body.pop("tool_choice", None)
                        r = requests.post("https://openrouter.ai/api/v1/chat/completions",
                                          data=json.dumps(body).encode("utf-8"),
                                          headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                                   "User-Agent": UA}, timeout=60)
                        r.raise_for_status()
                        return r.json()["choices"][0]["message"].get("content") or "Tamam."
                    raise
                msg = r.json()["choices"][0]["message"]
                calls = msg.get("tool_calls") or []
                if not calls:
                    return msg.get("content") or "Tamam."
                messages.append(msg)
                for call in calls:
                    fn = call.get("function") or {}
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                    except Exception:
                        args = {}
                    result, _kir = _tool_calistir(fn.get("name"), args, _tool_seen, _tool_dup)
                    messages.append({"role": "tool", "tool_call_id": call.get("id"),
                                     "content": result})
                    if _kir:
                        return result
            return "Ajan dongusu sinirina ulasti (15 adim)."
        except Exception as e:
            last_err = e
            continue
    raise last_err or RuntimeError("OpenRouter tum modeller basarisiz")


def llm_turn_gemini(cfg, user_text):
    """Resmi google-genai SDK ile function calling (ham JSON ayrıştırma yok)."""
    from google import genai
    from google.genai import types

    key = os.getenv("GEMINI_API_KEY", "").strip() or (cfg.get("gemini") or "").strip()
    try:
        client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=60_000))
    except Exception:
        client = genai.Client(api_key=key)
    # Belirtilen zincir ilk sirada; 2.x modelleri bazi anahtarlarda emekliye ayrildigi icin
    # Google'in onerdigi guncel modeller arkaya eklenir (canli dogrulandi: 3.5-flash-lite).
    _models = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-2.5-flash-lite",
               "gemini-3.5-flash-lite", "gemini-3.8-flash"]
    _decls = []
    for _t in TOOL_SCHEMAS:
        _f = _t["function"]
        _params = json.loads(json.dumps(_f["parameters"]).replace('"object"', '"OBJECT"').replace('"string"', '"STRING"'))
        _decls.append(types.FunctionDeclaration(
            name=_f["name"], description=_f["description"], parameters=_params))
    last_err = None
    _tool_seen, _tool_dup = {}, {}
    for model in _models:
        for _deneme in range(2):  # 503 (yuksek talep) durumunda ayni modele 2,5 sn sonra 1 tekrar
            try:
                contents = [types.Content(role="user", parts=[types.Part(text=user_text)])]
                for _ in range(15):  # max_steps
                    resp = client.models.generate_content(
                        model=model, contents=contents,
                        config=types.GenerateContentConfig(
                            system_instruction=SYSTEM_PROMPT,
                            tools=[types.Tool(function_declarations=_decls)],
                            temperature=0.4, max_output_tokens=4096))
                    calls = resp.function_calls or []
                    if not calls:
                        return resp.text or "Tamam."
                    contents.append(resp.candidates[0].content)
                    for call in calls:
                        try:
                            args = dict(call.args or {})
                        except Exception:
                            args = {}
                        result, _kir = _tool_calistir(call.name, args, _tool_seen, _tool_dup)
                        if _kir:
                            return result
                        contents.append(types.Content(role="user", parts=[
                            types.Part.from_function_response(
                                name=call.name, response={"result": result})]))
                return "Ajan dongusu sinirina ulasti (15 adim)."
            except Exception as e:
                last_err = e
                if _deneme == 0 and (_err_code(e) == 503 or "503" in str(e)
                                     or "high demand" in str(e).lower() or "unavailable" in str(e).lower()):
                    print(f"Gemini {model} 503 (yuksek talep); 2.5 sn sonra 1 kez tekrar deneniyor...", flush=True)
                    time.sleep(2.5)
                    continue
                break
    raise last_err or RuntimeError("Gemini tum modeller basarisiz")


_RETRYABLE_CODES = (429, 500, 502, 503)


def _err_code(e):
    """Hatadan HTTP durum kodunu cikarir (requests response / SDK code / metin)."""
    resp = getattr(e, "response", None)
    for cand in (getattr(resp, "status_code", None), getattr(e, "status_code", None), getattr(e, "code", None)):
        try:
            if cand:
                return int(cand)
        except Exception:
            continue
    m = re.search(r"\b(429|500|502|503|401|403|404)\b", str(e))
    return int(m.group(1)) if m else None


def _is_retryable(e):
    if _err_code(e) in _RETRYABLE_CODES:
        return True
    s = str(e).lower()
    return "too many requests" in s or "rate limit" in s or "rate_limit" in s


def _provider_call(name, fn, cfg, user_text, errs):
    """Bir saglayiciyi cagirir; 429/5xx'te 1,5 sn bekleyip 1 kez tekrar dener.

    Basarida metin, basarisizlikta None doner (hata ozeti errs listesine yazilir).
    """
    try:
        return fn(cfg, user_text)
    except Exception as e:
        if _is_retryable(e):
            print(f"{name} gecici hata ({_err_code(e)}); 1,5 sn sonra 1 kez tekrar deneniyor...", flush=True)
            time.sleep(1.5)
            try:
                return fn(cfg, user_text)
            except Exception as e2:
                errs.append(f"{name}: {_err_code(e2) or '?'} ({str(e2)[:140]})")
                print(f"{name} tekrar da basarisiz ({e2}); sonraki saglayiciya geciliyor...", flush=True)
                return None
        errs.append(f"{name}: {_err_code(e) or '?'} ({str(e)[:140]})")
        print(f"{name} basarisiz ({e}); sonraki saglayiciya geciliyor...", flush=True)
        return None


def llm_turn(cfg, user_text):
    """Sessiz coklu-model zinciri: Cerebras -> Groq -> Gemini -> Mistral -> OpenRouter (free).

    Her saglayici 429/500/502/503'te 1,5 sn bekleyip 1 kez tekrar denenir; yine duserse
    sonraki saglayiciya gecilir. Bos yanit asla kabul edilmez; hepsi duserse (veya
    beklenmedik hata olursa) oto_onarim bildirimi tetiklenir ve kullaniciya bilgi
    mesaji donusu HER ZAMAN garantidir (sessizlik yok).
    """
    errs = []
    _order = [("Cerebras", cfg.get("cerebras"), llm_turn_cerebras),
              ("Groq", cfg.get("groq"), llm_turn_groq),
              ("Gemini", cfg.get("gemini"), llm_turn_gemini),
              ("Mistral", cfg.get("mistral"), llm_turn_mistral),
              ("OpenRouter", cfg.get("openrouter"), llm_turn_openrouter)]
    try:
        for _name, _key, _fn in _order:
            if not _key:
                continue
            out = _provider_call(_name, _fn, cfg, user_text, errs)
            if out is not None and str(out).strip():
                return _yaniti_temizle(out)
            if out is not None:
                errs.append(f"{_name}: bos yanit")
    except Exception as e:
        errs.append(f"llm_turn beklenmedik: {type(e).__name__}: {str(e)[:200]}")
        try:
            _oto_hata("llm_turn", e)
        except Exception:
            pass
    _detay = " | ".join(e[:220] for e in errs) if errs else "hicbir saglayici anahtari tanimli degil"
    print(f"Tum saglayicilar basarisiz: {_detay}", flush=True)
    try:
        _oto_hata("llm_turn_tum_saglayicilar", _detay)
    except Exception:
        pass
    try:
        if cfg.get("token") and cfg.get("admin"):
            _oto_bildir(cfg, cfg["admin"],
                        "[AI UYARI] Tum AI saglayicilari basarisiz oldu:\n"
                        + "\n".join(f"- {e}" for e in errs))
    except Exception:
        pass
    return ("Tum saglayicilar hata verdi:\n" + _detay +
            "\nBir dakika sonra tekrar yazar misin?")


# ---------------- yorum hatti ----------------
def comment_loop():
    while True:
        try:
            cw = os.path.join(BASE, "comment_worker.py")
            if os.path.exists(cw):
                subprocess.run([sys.executable, cw, "--canli", "--yanitla"],
                               cwd=BASE, capture_output=True, timeout=600,
                               encoding="utf-8", errors="replace")
        except Exception as e:
            print("comment loop hata:", e, flush=True)
        time.sleep(120)


# ---------------- ana dongu ----------------
APPROVE_WORDS = ("onayla", "onaylıyorum", "onayliyorum", "yayınla", "yayinla",
                 "paylaş", "paylas", "tamam", "oldu", "gpu", "ok", "approve", "evet")


def _tr_norm(s):
    """Turkce-karakter duyarsiz normalizasyon: I/İ/ı -> i, ş/ğ/ü/ö/ç -> s/g/u/o/c.

    Boylece "ONAYLIYORUM", "onaylıyorum" ve "onayliyorum" ayni bicime gelir.
    """
    t = str(s or "").replace("İ", "i").replace("I", "i").replace("ı", "i")
    t = t.lower().replace("i̇", "i")
    t = t.translate(str.maketrans({"ş": "s", "ğ": "g", "ü": "u", "ö": "o", "ç": "c",
                                    "â": "a", "î": "i", "û": "u"}))
    return re.sub(r"[^a-z0-9 ]+", " ", t).strip()


# SIKI onay filtresi: video yayin onayi YALNIZCA mesajin tamamina (strip+lower)
# bu ifadelerden biri esitse tetiklenir. Cumle ici "ok/evet/tamam/olsun" vb. asla onay sayilmaz.
KESIN_ONAY_KELIMELERI = ("onayla", "yayınla", "yayinla", "/onayla", "/yayinla")
# Geriye donuk sabitler (artik onay tetikleyicisi olarak KULLANILMAZ):
_ONAY_ANAHTARLARI = ("onay", "onayliyorum", "yayinla", "evet", "tamam")
_ESKI_ONAY_KELIMELERI = ("paylas", "oldu", "gpu", "ok", "approve")


def _kesin_onay(text):
    """Mesaj TAMAMI (strip().lower()) onay kelimelerinden biriyse True."""
    return str(text or "").strip().lower() in KESIN_ONAY_KELIMELERI


def _slash_komut(text):
    """'/durum' veya '/kota' ise (bot kullanicisi eki @bot dahil) komutu dondurur."""
    t = str(text or "").strip().lower()
    if not t:
        return None
    ilk = t.split()[0].split("@")[0]
    return ilk if ilk in ("/durum", "/kota", "/kapak_yenile") else None


def _kapak_yenile_komutu(text):
    """'/kapak_yenile' kesin komutu mu? (tek token; @botname eki dusurulur).

    render_web.py _kapak_yenile_komutu ile birebir ayni kural; cumle icinde
    gecen kelimeler veya slashsiz metin komut sayilmaz.
    """
    t = str(text or "").replace("İ", "i").lower().strip()
    if not t.startswith("/"):
        return False
    parcalar = t.split()
    return len(parcalar) == 1 and parcalar[0].split("@")[0] == "/kapak_yenile"


def _durum_ozeti():
    """LLM'siz hizli durum: saglik kontrolu ozeti + son commit."""
    satirlar = []
    try:
        _saglik = os.path.join(BASE, "saglik_kontrol.py")
        r = subprocess.run([sys.executable, _saglik], cwd=PROJECT_ROOT,
                           capture_output=True, text=True, timeout=300)
        _cikti = (r.stdout or "") + (r.stderr or "")
        _ozet = [ln for ln in _cikti.splitlines()
                 if ln.startswith("==") or ln.startswith("  ") or ln.startswith("SONUC")]
        satirlar.append("\n".join(_ozet[:30]) if _ozet else _cikti[-1200:])
    except Exception as e:
        satirlar.append(f"Saglik kontrolu calistirilamadi: {e}")
    try:
        import shutil as _sh
        _git = _sh.which("git") or r"C:\Program Files\Git\bin\git.exe"
        r = subprocess.run([_git, "log", "-1", "--oneline"], cwd=PROJECT_ROOT,
                           capture_output=True, text=True, timeout=30)
        satirlar.append(f"Son commit: {(r.stdout or '').strip() or 'bilgi yok'}")
    except Exception:
        satirlar.append("Son commit: bilgi yok")
    return ("Durum raporu:\n" + "\n".join(satirlar))[:3500]


def _kota_ozeti(cfg=None):
    """LLM'siz hizli kota: ElevenLabs kalan karakter kotasi."""
    try:
        _env = ig.load_env() if _ig_env_hatasiz() else {}
    except Exception:
        _env = {}
    key = str((_env or {}).get("ELEVENLABS_API_KEY") or "").strip()
    if not key:
        return "ElevenLabs kotasi sorgulanamadi: ELEVENLABS_API_KEY tanimli degil."
    try:
        r = requests.get("https://api.elevenlabs.io/v1/user/subscription",
                         headers={"xi-api-key": key, "User-Agent": UA}, timeout=60)
        r.raise_for_status()
        j = r.json()
        limit = int(j.get("character_limit") or 0)
        kullanilan = int(j.get("character_usage") or j.get("character_count") or 0)
        kalan = max(0, limit - kullanilan)
        return (f"ElevenLabs kota: kalan {kalan} / toplam {limit} karakter "
                f"(kullanilan {kullanilan})")
    except Exception as e:
        _kod = getattr(getattr(e, "response", None), "status_code", None)
        return f"ElevenLabs kotasi alinamadi: HTTP {_kod or '?'} ({str(e)[:180]})"


def _ig_env_hatasiz():
    try:
        _ = ig.load_env()
        return True
    except Exception:
        return False


URETIM_TETIKLEYICILERI = {
    "/belgesel": "birlesik", "belgesel üret": "birlesik",
    "/cizgifilm": "birlesik", "çizgi film üret": "birlesik",
    "/bolum": "birlesik", "bölüm üret": "birlesik",
}


def _uretim_tetikleyici(text):
    """Uretim tetikleyicisi YALNIZCA '/' ile baslayan kesin komutta kabul edilir.

    Mesajda rastgele "belgesel/cizgi film/bolum" gecmesi (veya 'belgesel üret'
    gibi slash'siz cumleler) uretim BASLATMAZ; onlar llm_turn'a gider.
    Slash komutlarinda @botname eki dusurulur; tam eslesme (tek token) ister.
    /bolum, /cizgifilm ve /belgesel komutlarinin TAMAMI birlesik 16:9 formatina
    yonlenir (tek uretim hatti).
    """
    t = str(text or "").replace("İ", "i").replace("I", "ı").lower()
    t = re.sub(r"\s+", " ", t).strip()
    if not t.startswith("/"):
        return None
    parcalar = t.split()
    ilk = parcalar[0].split("@")[0]
    if len(parcalar) == 1 and ilk in ("/belgesel", "/cizgifilm", "/bolum"):
        return "birlesik"
    return None


def _belgesel_komutu(text):
    """Geriye uyumluluk: kesin uretim tetikleyicisi artik birlesik 16:9'a yonlenir."""
    return _uretim_tetikleyici(text) == "birlesik"


BIRLESIK_WORKFLOW = "birlesik-16x9.yml"
_GITHUB_REPO_VARSAYILAN = "twodstudyo-byte/telegramtakip"


def _github_env():
    """GitHub dispatch icin env: os.environ oncelikli, yoksa .env (ig.load_env)."""
    try:
        _env = ig.load_env() if _ig_env_hatasiz() else {}
    except Exception:
        _env = {}
    return _env or {}


def _github_dispatch(workflow=None, inputs=None):
    """GitHub Actions workflow_dispatch tetikler; (basarili, aciklama) doner.

    Basari YALNIZCA HTTP 204'tur. Aksi durumda aciklama status kodu + yanit
    govdesini icerir (ya da ag hatasi/token eksikligi); hicbir durumda
    basariymis gibi sessiz gecilmez.
    """
    workflow = workflow or BIRLESIK_WORKFLOW
    env = _github_env()
    token = (str(os.environ.get("GITHUB_TOKEN") or env.get("GITHUB_TOKEN") or "")).strip()
    if not token:
        return False, "GITHUB_TOKEN tanimli degil (Render/.env ortaminda eksik); workflow tetiklenemedi."
    repo = (str(os.environ.get("GITHUB_REPOSITORY") or env.get("GITHUB_REPOSITORY") or "")
            or _GITHUB_REPO_VARSAYILAN).strip()
    url = f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/dispatches"
    headers = {"Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28",
               "User-Agent": UA,
               "Authorization": f"Bearer {token}"}
    govde = {"ref": "main"}
    if inputs:
        govde["inputs"] = dict(inputs)
    try:
        r = requests.post(url, json=govde, headers=headers, timeout=60)
    except Exception as e:
        return False, f"GitHub API istegi basarisiz ({type(e).__name__}: {str(e)[:250]})"
    if r.status_code == 204:
        return True, "HTTP 204"
    govde_metin = ""
    try:
        govde_metin = (r.text or "")[:300]
    except Exception:
        pass
    return False, f"HTTP {r.status_code} dondu: {govde_metin}"


def _birlesik_tetikle(cfg, chat_id):
    """Birlesik 16:9 uretimini GitHub Actions uzerinden tetikler.

    /bolum, /cizgifilm ve /belgesel komutlarinin ortak calisma govdesi artik
    YEREL uretim degil, GitHub workflow_dispatch'tir (.github/workflows/
    birlesik-16x9.yml). HTTP 204 donerse basari mesaji gonderilir; donmezse
    hata Telegram'a ACIKÇA yazilir (sessizce "baslatildi" denmez).
    """
    basarili, aciklama = _github_dispatch(BIRLESIK_WORKFLOW,
                                          inputs={"mod": "yukle", "konu": ""})
    if basarili:
        mesaj = (f"Birleşik 16:9 bölüm üretimi GitHub Actions üzerinden başlatıldı "
                 f"({BIRLESIK_WORKFLOW}).\nÜretim + YouTube yüklemesi bitince bildirim gelecek.")
        print(f"Birlesik dispatch basarili ({aciklama}): {BIRLESIK_WORKFLOW}", flush=True)
    else:
        mesaj = (f"HATA: GitHub Actions workflow'u tetiklenemedi ({BIRLESIK_WORKFLOW}): {aciklama}\n"
                 "Bölüm başlatılmadı; token/yetki sorununu kontrol edip tekrar deneyin.")
        print(f"Birlesik dispatch BASARISIZ ({aciklama})", flush=True)
        _oto_hata("birlesik_dispatch", aciklama)
    try:
        send_message(cfg, chat_id, mesaj)
    except Exception as e:
        print(f"Birlesik dispatch bildirimi gonderilemedi: {e}", flush=True)
    return basarili


def _cizgi_tetikle(cfg, chat_id):
    """Cizgi film uretir ve onizlemeyi Telegram'a gonderir (yukleme onay akisindan ayri)."""
    try:
        import importlib.util as _ilu
        _p = os.path.join(BASE, "cizgi_film_uretici.py")
        _spec = _ilu.spec_from_file_location("cizgi_film_uretici", _p)
        _mod = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_mod)
        sonuc = _mod.cizgi_film_uret(yukle=False)
        if not sonuc or not sonuc.get("mp4"):
            raise RuntimeError("Cizgi film uretimi sonucsuz kaldi")
        send_video(cfg, chat_id, sonuc["mp4"],
                   f"Çizgi film hazır: {sonuc.get('baslik')}\nNasıl buldunuz?")
        if sonuc.get("kapak") and os.path.exists(sonuc["kapak"]):
            send_photo(cfg, chat_id, sonuc["kapak"], "Kapak onizlemesi")
        print(f"Cizgi film onizlemesi gonderildi: {sonuc.get('baslik')}", flush=True)
    except Exception as e:
        print(f"Cizgi film tetikleme hatasi: {e}", flush=True)
        _oto_hata("cizgi_film_uretimi", e)
        try:
            send_message(cfg, chat_id, f"Çizgi film üretilemedi: {e}")
        except Exception:
            pass


def _bolum_tetikle(cfg, chat_id):
    """Seri bolum uretimini auto_producer ile baslatir (onizleme producer tarafindan gonderilir)."""
    try:
        _cmd = [sys.executable, os.path.join(BASE, "auto_producer.py"), "--telegram-onay"]
        print("Bolum uretimi baslatiliyor:", " ".join(_cmd), flush=True)
        r = subprocess.run(_cmd, cwd=BASE, capture_output=True, text=True, timeout=3600)
        if r.returncode == 0:
            send_message(cfg, chat_id, "Bölüm üretimi tamamlandı; önizleme yukarıda, onay için 'Onayla' yazabilirsiniz.")
        else:
            _son = (r.stdout or "")[-400:] + (r.stderr or "")[-200:]
            _oto_hata("gunluk_bolum_uretimi", f"kod {r.returncode}: {_son}")
            send_message(cfg, chat_id, f"Bölüm üretimi başarısız (kod {r.returncode}):\n{_son}")
    except Exception as e:
        print(f"Bolum tetikleme hatasi: {e}", flush=True)
        _oto_hata("gunluk_bolum_uretimi", e)
        try:
            send_message(cfg, chat_id, f"Bölüm üretimi başlatılamadı: {e}")
        except Exception:
            pass


def _belgesel_modulu():
    import importlib.util as _ilu
    _p = os.path.join(BASE, "belgesel_uretici.py")
    _spec = _ilu.spec_from_file_location("belgesel_uretici", _p)
    _m = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_m)
    return _m


def _oto_hata(kaynak, hata):
    """Kritik hata yakalandiginda oto-onarim onerisi uretir (best-effort, akisi kesmez)."""
    if _oto is None:
        return
    try:
        _oto.hata_bildir_ve_oner(kaynak, f"{type(hata).__name__}: {hata}")
    except Exception as e:
        print(f"UYARI: oto_onarim bildirimi basarisiz: {e}", flush=True)


def _oto_dongu():
    """Sessiz tarama dongusu (daemon thread): ilk tarama 10 sn icinde, sonra 3 dakikada bir."""
    time.sleep(10)
    while True:
        try:
            if _oto is not None:
                _oto.sessiz_tarama_yap(manuel=False)
        except Exception as e:
            print(f"UYARI: oto_onarim sessiz tarama hatasi: {e}", flush=True)
        time.sleep(180)


def _belgesel_tetikle(cfg, chat_id):
    """Belgesel uretir, Telegram'a onizleme gonderir ve onay kaydini isler."""
    try:
        _mod = _belgesel_modulu()
        sonuc = _mod.belgesel_uret(yukle=False)
        if not sonuc or not sonuc.get("mp4"):
            raise RuntimeError("Belgesel uretimi sonucsuz kaldi")
        _st = load_pending()
        _st["belgesel_pending"] = {
            "mp4": os.path.abspath(sonuc["mp4"]), "kapak": os.path.abspath(sonuc.get("kapak") or ""),
            "baslik": sonuc.get("baslik") or "", "aciklama": sonuc.get("aciklama") or "",
            "konu": sonuc.get("konu") or "", "sure_sn": sonuc.get("sure_sn"),
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "expires_at": (datetime.now() + timedelta(hours=2)).isoformat(timespec="seconds")}
        save_pending(_st)
        send_video(cfg, chat_id, sonuc["mp4"],
                   f"Belgesel hazır: {sonuc.get('baslik')}\nOnaylıyor musun? (Onaylarsan YouTube'a uzun video olarak yuklenir)")
        if sonuc.get("kapak") and os.path.exists(sonuc["kapak"]):
            send_photo(cfg, chat_id, sonuc["kapak"], "Kapak onizlemesi")
        print(f"Belgesel onizlemesi gonderildi: {sonuc.get('baslik')}", flush=True)
    except Exception as e:
        print(f"Belgesel tetikleme hatasi: {e}", flush=True)
        _oto_hata("belgesel_uretimi", e)
        try:
            send_message(cfg, chat_id, f"Belgesel üretilemedi: {e}")
        except Exception:
            pass


def _kapak_yenile_tetikle(cfg, chat_id):
    """YouTube kanalindaki tum videolarin kapagini saf gorsel olarak yeniler.

    /kapak_yenile komutunun calisma govdesi; hata olan videoda digerlerine
    gecilir ve sonunda toplu ozet Telegram'a gonderilir.
    """
    try:
        import importlib.util as _ilu
        _p = os.path.join(BASE, "youtube_yukleyici.py")
        _spec = _ilu.spec_from_file_location("yt_kapak_yenile", _p)
        _yt = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_yt)
        ozet = _yt.tum_kapaklari_yenile()
        satirlar = [f"Kapak yenileme tamamlandi: {ozet.get('guncellendi')}/{ozet.get('toplam')} video guncellendi."]
        for _h in (ozet.get("hatalar") or [])[:10]:
            satirlar.append(f"HATA {_h.get('video_id')}: {_h.get('hata')}")
        send_message(cfg, chat_id, "\n".join(satirlar)[:3500])
        print("Toplu kapak yenileme bitti:", ozet.get("guncellendi"), "/", ozet.get("toplam"), flush=True)
    except Exception as e:
        print(f"Kapak yenileme hatasi: {e}", flush=True)
        _oto_hata("kapak_yenileme", e)
        try:
            send_message(cfg, chat_id, f"Kapak yenileme basarisiz: {str(e)[:800]}")
        except Exception:
            pass


def _belgesel_onayla(cfg, chat_id, doc):
    """Onayli belgeseli YouTube uzun video olarak yukler (thumbnail + chapters)."""
    try:
        import importlib.util as _ilu
        _p = os.path.join(BASE, "youtube_yukleyici.py")
        _spec = _ilu.spec_from_file_location("yt_uzun", _p)
        _yt = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_yt)
        sonuc = _yt.yukle_uzun(doc.get("mp4"), doc.get("baslik") or "Belgesel",
                               doc.get("aciklama") or "", thumbnail_path=doc.get("kapak") or None)
    except Exception as e:
        sonuc = {"durum": "hata", "hata": str(e)}
    if (sonuc or {}).get("durum") == "yuklendi":
        _st = load_pending()
        _st.pop("belgesel_pending", None)
        _st["son_yayin"] = {"durum": "yayinlandi", "tur": "belgesel",
                            "baslik": doc.get("baslik"), "url": sonuc.get("url"),
                            "video_id": sonuc.get("video_id"),
                            "yayin_at": datetime.now().isoformat(timespec="seconds")}
        save_pending(_st)
        _oto_bildir(cfg, chat_id, f"Belgesel yayınlandı.\n{sonuc.get('url') or sonuc.get('video_id')}")
    else:
        _oto_bildir(cfg, chat_id,
                    f"Belgesel yayınlanamadı ({(sonuc or {}).get('durum')}: "
                    f"{(sonuc or {}).get('neden') or (sonuc or {}).get('hata') or 'bilinmiyor'})")


# NOT: Eski kelime-tabanli on filtreler (_hizli_komut vb.) tamamen kaldirildi.
# Yonlendirme: yalnizca '/' kesin komutlar (bkz. main dongusu) veya tek kelimelik
# kesin onay (_kesin_onay) dogrudan islenir; gerisi istisnasiz llm_turn'a gider.


def main():
    cfg = env_cfg()
    if not cfg["token"] or not cfg["admin"]:
        print("HATA: TELEGRAM_BOT_TOKEN / TELEGRAM_ADMIN_ID .env'de yok.")
        print("1) BotFather'da /newbot ile bot olustur, tokeni al.")
        print("2) Bota bir mesaj gonder, kullanici id'ni ogren (getUpdates).")
        print("3) .env'e TELEGRAM_BOT_TOKEN=... ve TELEGRAM_ADMIN_ID=... ekle.")
        return 2
    try:
        tg_call(cfg, "deleteWebhook", {"drop_pending_updates": "true"})
        print("Telegram webhook temizlendi (drop_pending_updates=True).", flush=True)
    except Exception as e:
        print(f"deleteWebhook atlandi: {e}", flush=True)
    me = tg_call(cfg, "getMe").get("result") or {}
    print(f"Telegram ajan hazir: @{me.get('username')} (admin {cfg['admin']})", flush=True)
    threading.Thread(target=comment_loop, daemon=True, name="comment-loop").start()
    if _oto is not None and not os.environ.get("_OTO_DONGU_RENDER"):
        threading.Thread(target=_oto_dongu, daemon=True, name="oto-onarim").start()
        print("Oto-onarim gozetmen dongusu baslatildi (ilk tarama 10 sn, sonra 3 dk).", flush=True)
    # Ilk acilista eski bekleyen update'leri islemeden temizle (offset=-1: son update'i al ve isaretle)
    try:
        _eski = get_updates(cfg, -1, timeout=0)
        offset = (int(_eski[-1].get("update_id", -1)) + 1) if _eski else 0
        print(f"Baslangicta eski Telegram update'leri temizlendi (offset={offset}).", flush=True)
    except Exception as e:
        print(f"Baslangic update temizligi atlandi: {e}", flush=True)
        offset = 0
    while True:
        try:
            try:
                check_pending_expiry(cfg)
            except Exception as e:
                print(f"UYARI: pending expiry kontrolu atlandi (mesajlar bekletiliyor): {e}", flush=True)
                _oto_hata("check_pending_expiry", e)
            updates = get_updates(cfg, offset, timeout=25)
        except Exception as e:
            if "409" in str(e) or "Conflict" in str(e):
                print("Telegram 409 Conflict (baska bot ornegi olabilir); 5 sn bekleniyor...", flush=True)
            else:
                print("poll hata:", e, flush=True)
            time.sleep(5)
            continue
        for u in updates:
            offset = u.get("update_id", offset) + 1
            msg = u.get("message") or {}
            sender = str((msg.get("from") or {}).get("id", ""))
            text = (msg.get("text") or "").strip()
            if not text or sender != cfg["admin"]:
                continue  # sadece admin; digerleri yoksayilir
            chat_id = str(msg.get("chat", {}).get("id") or sender)
            low = text.lower()
            pend = None
            try:
                try:
                    pend = load_pending().get("pending")
                except Exception as e:
                    print(f"UYARI: pending yuklenemedi (mesaj islenmeye devam ediliyor): {e}", flush=True)
                    _oto_hata("load_pending", e)
                    pend = None
                # LLM'siz hizli komutlar: /durum ve /kota dogrudan Python'dan yanitlanir.
                _slash = _slash_komut(text)
                if _slash == "/durum":
                    send_message(cfg, chat_id, _durum_ozeti())
                    continue
                if _slash == "/kota":
                    send_message(cfg, chat_id, _kota_ozeti(cfg))
                    continue
                _tam_sayfa = text.strip().lower().split("@")[0] if text.strip().startswith("/") else ""
                if _tam_sayfa == "/tara" and len(text.strip().split()) == 1:
                    _sonuc_tara = _oto.sessiz_tarama_yap(manuel=True) if _oto else None
                    send_message(cfg, chat_id, _sonuc_tara or "Tüm sistemler güncel ve sağlıklı (SONUC: TEMIZ)")
                    continue
                if _tam_sayfa == "/duzelt_onayla" and len(text.strip().split()) == 1:
                    send_message(cfg, chat_id, _oto.duzeltmeyi_uygula() if _oto else "Oto-onarım modülü yüklenemedi.")
                    continue
                if _tam_sayfa == "/duzelt_iptal" and len(text.strip().split()) == 1:
                    if _oto:
                        _oto.bekleyen_duzeltmeyi_iptal_et()
                    send_message(cfg, chat_id, "Bekleyen güncelleme iptal edildi")
                    continue
                if _kapak_yenile_komutu(text):
                    send_message(cfg, chat_id,
                                 "Toplu kapak yenileme baslatildi; kanaldaki tum videolarin kapaklari "
                                 "saf gorsel olarak yenilenecek. Bitince ozeti buraya gonderecegim.")
                    threading.Thread(target=_kapak_yenile_tetikle, args=(cfg, chat_id),
                                     daemon=True, name="kapak-yenile").start()
                    continue
                # Kesin komut yonlendirmesi: yalnizca /komutlar veya tek kelimelik kesin onay;
                # gerisi (kelime gecen tum cumleler dahil) dogrudan llm_turn'a gider.
                if _kesin_onay(text):
                    send_message(cfg, chat_id,
                                 "Onay alındı, video GitHub'dan çekiliyor ve Instagram + YouTube'a yükleniyor...")
                    # Belgesel onayi: normal bekleyen yoksa uzun-format belgeseli yukle.
                    _doc = load_pending().get("belgesel_pending")
                    if _doc and not pend:
                        _belgesel_onayla(cfg, chat_id, _doc)
                        continue
                    _gh_hata = None
                    _pend_yerel = _pend_yollarini_coz(pend) if pend else None
                    if not _pend_yerel or not os.path.exists(str(_pend_yerel.get("mp4") or "")):
                        try:
                            _kurt = _onay_kurtar_ve_indir(cfg)
                        except Exception as e:
                            # Hata yutulmaz: tam sebep dogrudan Telegram'a bildirilir.
                            _gh_hata = str(e)
                            print(f"GitHub kurtarma hatasi: {_gh_hata}", flush=True)
                            if "engellendi" in _gh_hata:
                                send_message(cfg, chat_id, _gh_hata)
                            else:
                                send_message(cfg, chat_id, f"GitHub indirme hatası: {_gh_hata}")
                            _kurt = None
                        # Cift-yayin kilidi kesin bulgusunda yedek kurtarma da denenmez.
                        if not _kurt and not (_gh_hata and "engellendi" in _gh_hata):
                            _kurt = _son_uretimden_kurtar(cfg)
                        if _kurt:
                            _st = load_pending()
                            _st["pending"] = _kurt
                            save_pending(_st)
                            pend = _kurt
                            send_message(cfg, chat_id,
                                         "Bekleyen kayıt bulunamadı; son üretilen bölüm kurtarılıp yayınlanıyor...")
                    if not pend:
                        if not _gh_hata:
                            send_message(cfg, chat_id,
                                         "Onaylanacak bekleyen video yok. Yeni bölüm üretilince buradan göndereceğim.")
                    else:
                        mid, link = publish_pending(cfg)
                        # Kilit mesajini publish_pending zaten gonderdi; "Yayınlandı" yazma.
                        if not (link and "engellendi" in str(link)):
                            send_message(cfg, chat_id,
                                         f"Yayınlandı.\n{link or ('Medya ID: ' + str(mid))}")
                    continue
                _tetik = _uretim_tetikleyici(text)
                if _tetik == "birlesik":
                    # /bolum, /cizgifilm ve /belgesel TEK birlesik 16:9 hattina yonlenir ve
                    # GitHub Actions workflow_dispatch ile tetiklenir. Dispatch sonucu
                    # (HTTP 204 mu?) bilinmeden "baslatildi" mesaji GONDERILMEZ;
                    # _birlesik_tetikle basariyi da hatayi da acikca bildirir.
                    _birlesik_tetikle(cfg, chat_id)
                    continue
                answer = llm_turn(cfg, text)
                if not answer or not str(answer).strip():
                    answer = "Şu an yanıt üretemedim; bir dakika sonra tekrar yazar mısın?"
                send_message(cfg, chat_id, answer)
                if pend:  # duzeltme sonrasi guncel videoyu tekrar gonder
                    st = load_pending()
                    p2 = st.get("pending") or {}
                    if p2.get("mp4") and os.path.exists(p2["mp4"]):
                        send_video(cfg, chat_id, p2["mp4"], "Güncel hali: Onaylıyor musun, yoksa değiştireyim mi?")
                    if p2.get("kapak") and os.path.exists(p2["kapak"]):
                        send_photo(cfg, chat_id, p2["kapak"], "Kapak")
            except Exception as e:
                _oto_hata("telegram_ajan_mesaj", e)
                try:
                    send_message(cfg, chat_id, f"Hata oluştu: {str(e)[:1500]}")
                except Exception:
                    pass
                print("mesaj hata:", e, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
