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
        "cerebras_model": env.get("CEREBRAS_MODEL") or "llama-3.3-70b",
        "sambanova": env.get("SAMBANOVA_API_KEY", "").strip(),
        "sambanova_model": env.get("SAMBANOVA_MODEL") or "Meta-Llama-3.3-70B-Instruct",
        "mistral": env.get("MISTRAL_API_KEY", "").strip(),
        "mistral_model": env.get("MISTRAL_MODEL") or "mistral-large-latest",
        "groq": env.get("GROQ_API_KEY", "").strip(),
        "groq_model": env.get("GROQ_MODEL") or "llama-3.3-70b-versatile",
        "gemini": env.get("GEMINI_API_KEY", "").strip(),
        "gemini_model": env.get("GEMINI_MODEL") or "gemini-2.5-flash-lite",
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


def save_pending(state):
    json.dump(state, open(STATE_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    # Kalici kopya: GitHub deposundaki data/onay_bekleyen.json (Render restart'a dayanikli)
    try:
        import base64 as _b64
        _icerik = json.dumps(state, ensure_ascii=False, indent=2).encode("utf-8")
        _body = {"message": "otomat: onay bekleyen video durumu guncelleme",
                 "content": _b64.b64encode(_icerik).decode("utf-8"), "branch": _gh_branch()}
        if _ONAY_SHA.get("sha"):
            _body["sha"] = _ONAY_SHA["sha"]
        _resp = _gh_api("PUT", _ONAY_REMOTE_PATH, _body)
        if _resp:
            _ONAY_SHA["sha"] = ((_resp.get("content") or {}).get("sha") or _ONAY_SHA.get("sha"))
            print("Onay durumu GitHub deposuna kalici yazildi.")
    except Exception as e:
        print(f"UYARI: onay durumu GitHub'a yazilamadi ({e}); yalniz yerel dosya guncellendi.")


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
    state["pending"] = {
        "folder": os.path.abspath(folder), "mp4": os.path.abspath(mp4) if mp4 else None,
        "kapak": os.path.abspath(kapak) if kapak else None,
        "seri_adi": seri_adi, "seri_no": seri_no, "bolum_no": bolum_no, "baslik": baslik,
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


def publish_pending(cfg):
    state = load_pending()
    pend = state.get("pending")
    if not pend:
        return None, "Bekleyen video yok."
    # JSON'daki ham /home/runner/work/... yollari asla dogrudan kullanilmaz:
    pend = _pend_yollarini_coz(pend)
    igf = _load_ig(pend["folder"])
    r = igf.yayinla_akis(video_dosyasi=pend.get("mp4"), baslik=pend.get("baslik") or "BÖLÜM",
                         seri_no=pend.get("seri_no", 1), bolum_no=pend.get("bolum_no", 1),
                         seri_adi=pend.get("seri_adi"), kapak_dosyasi=pend.get("kapak"))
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
    coklu = {"youtube": {"durum": "atlandi", "neden": "IG yayini gerceklesmedi"},
             "tiktok": {"durum": "atlandi", "neden": "IG yayini gerceklesmedi"}}
    if mid and not (r or {}).get("dry_run"):
        coklu = _coklu_platform_yayinla(pend)
    hist = state.get("history") or []
    hist.append({**pend, "media_id": mid, "permalink": permalink,
                 "yayin_at": datetime.now().isoformat(timespec="seconds"), "coklu_platform": coklu})
    state["history"] = hist
    state.pop("pending", None)
    state["son_yayin"] = {"durum": "yayinlandi", "media_id": mid, "permalink": permalink,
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
            ss = hd.get("series_status") or {}
            key = sname if target == os.path.abspath(BASE) else ss.keys() and next(iter(ss.keys()), sname)
            cur = ss.get(key) or {}
            ss[key] = {"son_yayinlanan_bolum": pend.get("bolum_no", cur.get("son_yayinlanan_bolum", 1)),
                       "media_ids": sorted(set((cur.get("media_ids") or []) + ([mid] if mid else [])))}
            hd["series_status"] = ss
            json.dump(hd, open(hp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    except Exception as e:
        print("durum guncelleme hata:", e, flush=True)
    try:
        if cfg.get("token") and cfg.get("admin"):
            _ig_satir = f"✓ {permalink}" if permalink else (f"✓ {mid}" if mid else "atlandı (kuru çalışma)")
            send_message(cfg, cfg["admin"],
                         "Yayın özeti:\n"
                         f"• Instagram: {_ig_satir}\n"
                         f"• {_yayin_ozeti_satiri('YouTube Shorts', coklu.get('youtube'))}\n"
                         f"• {_yayin_ozeti_satiri('TikTok', coklu.get('tiktok'))}")
    except Exception:
        pass
    return mid, permalink


def check_pending_expiry(cfg):
    state = load_pending()
    pend = state.get("pending")
    if not pend:
        return
    try:
        exp = datetime.fromisoformat(pend["expires_at"])
    except Exception:
        return
    if datetime.now() >= exp:
        print("Telegram pending suresi doldu, otomatik yayinlaniyor...")
        try:
            mid, link = publish_pending(cfg)
            send_message(cfg, cfg["admin"],
                         f"2 saat doldu, videoyu otomatik yayınladım.\n{link or mid}")
        except Exception as e:
            print("Otomatik yayin hatasi:", e)


# ---------------- araclar (tools) ----------------
def _safe_path(path):
    p = path if os.path.isabs(path) else os.path.join(PROJECT_ROOT, path)
    p = os.path.abspath(p)
    if os.path.commonpath([p, PROJECT_ROOT]) != PROJECT_ROOT:
        raise PermissionError("Proje klasoru disi yol yasak: " + path)
    return p


def tool_dosya_oku(args):
    p = _safe_path(args.get("path", ""))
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
    "Sen 2D Studyo Telegram ajani (yapimci sesi). Proje kokunden calis; AGENTS.md gecerli "
    "(45-55sn bolum, %12 miks, anti-takilma, harfsiz final sorusu, ozgun hikaye). "
    "Yorumlar yapimci sesiyle. Gereken araci kullan, sonunda kisa ozet ver."
)


def _prompt_token_estimate():
    return (len(SYSTEM_PROMPT) + len(json.dumps(TOOL_SCHEMAS, ensure_ascii=False))) // 4


if _prompt_token_estimate() > 800:  # guvenlik: sistem metnini kisalt
    SYSTEM_PROMPT = SYSTEM_PROMPT[:2400]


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
        if "qwen" in low or "gemma" in low:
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


def _openai_compat_turn(cfg, user_text, key, primary, candidates, url, label):
    """OpenAI uyumlu saglayicilar (Cerebras/SambaNova/Mistral) icin ortak function-calling dongusu."""
    if not key:
        raise RuntimeError(f"{label} anahtari yok")
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_text}]
    last_err = None
    for model in candidates:
        msgs = list(messages)
        try:
            for _ in range(15):
                _send_msgs = ([msgs[0]] + msgs[1:][-4:]) if len(msgs) > 5 else msgs
                body = {"model": model, "messages": _send_msgs, "tools": TOOL_SCHEMAS,
                        "tool_choice": "auto", "temperature": 0.4, "max_tokens": 4096}
                r = requests.post(url, data=json.dumps(body).encode("utf-8"),
                                  headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                           "User-Agent": UA}, timeout=180)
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
                    try:
                        result = TOOL_EXEC[name](args)
                    except Exception as e:
                        result = f"HATA: {e}"
                    msgs.append({"role": "tool", "tool_call_id": call.get("id"),
                                 "content": str(result)[:12000]})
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
    primary = cfg.get("cerebras_model") or "llama-3.3-70b"
    candidates = list(dict.fromkeys([primary] + _cerebras_models(key)))[:4] if key else [primary]
    return _openai_compat_turn(cfg, user_text, key, primary, candidates, CEREBRAS_URL, "Cerebras")


_SAMBA_CACHE = {}
SAMBANOVA_URL = "https://api.sambanova.ai/v1/chat/completions"


def _sambanova_models(key):
    """SambaNova /v1/models listesinden aktif chat modellerini kesfeder."""
    if key in _SAMBA_CACHE:
        return _SAMBA_CACHE[key]
    out = []
    try:
        r = requests.get("https://api.sambanova.ai/v1/models",
                         headers={"Authorization": f"Bearer {key}", "User-Agent": UA}, timeout=60)
        r.raise_for_status()
        for m in r.json().get("data", []):
            mid = str(m.get("id") or "")
            low = mid.lower()
            if mid and not any(x in low for x in ("whisper", "tts", "image", "audio", "guard", "orpheus", "embedding")):
                out.append(mid)
    except Exception as e:
        print("SambaNova model kesfi basarisiz:", e, flush=True)

    def _rank(nm):
        low = nm.lower()
        if low == "meta-llama-3.3-70b-instruct":
            return (0, low)
        if "llama-3.3" in low and "70b" in low:
            return (1, low)
        if "llama" in low and "70b" in low:
            return (2, low)
        if "llama" in low:
            return (3, low)
        if "deepseek" in low:
            return (4, low)
        if "qwen" in low:
            return (5, low)
        return (6, low)

    out.sort(key=_rank)
    _SAMBA_CACHE[key] = out
    return out


def llm_turn_sambanova(cfg, user_text):
    """SambaNova (OpenAI uyumlu) function calling."""
    key = (cfg.get("sambanova") or "").strip()
    primary = cfg.get("sambanova_model") or "Meta-Llama-3.3-70B-Instruct"
    candidates = list(dict.fromkeys([primary] + _sambanova_models(key)))[:4] if key else [primary]
    return _openai_compat_turn(cfg, user_text, key, primary, candidates, SAMBANOVA_URL, "SambaNova")


_MISTRAL_CACHE = {}
MISTRAL_URL = "https://api.mistral.ai/v1/chat/completions"


def _mistral_models(key):
    """Mistral /v1/models listesinden aktif chat modellerini kesfeder."""
    if key in _MISTRAL_CACHE:
        return _MISTRAL_CACHE[key]
    out = []
    try:
        r = requests.get("https://api.mistral.ai/v1/models",
                         headers={"Authorization": f"Bearer {key}", "User-Agent": UA}, timeout=60)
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
    """Mistral (OpenAI uyumlu) function calling."""
    key = (cfg.get("mistral") or "").strip()
    primary = cfg.get("mistral_model") or "mistral-large-latest"
    candidates = list(dict.fromkeys([primary] + _mistral_models(key)))[:4] if key else [primary]
    return _openai_compat_turn(cfg, user_text, key, primary, candidates, MISTRAL_URL, "Mistral")


def llm_turn_groq(cfg, user_text):
    key = (cfg.get("groq") or "").strip()
    primary = cfg["groq_model"]
    # Birincil model kaldirildiysa (404) kesfedilen aktif chat modellerine dus
    candidates = list(dict.fromkeys([primary] + _groq_models(key)))[:4] if key else [primary]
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
                                                   "User-Agent": UA}, timeout=180)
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
                    try:
                        result = TOOL_EXEC[name](args)
                    except Exception as e:
                        result = f"HATA: {e}"
                    msgs.append({"role": "tool", "tool_call_id": call.get("id"),
                                 "content": str(result)[:12000]})
            return "Ajan dongusu sinirina ulasti; isteklerin bir kismini yaptim, detay icin logsuz tekrar yazar misin?"
        except Exception as e:
            last_err = e
            continue
    raise RuntimeError(f"Groq basarisiz: {last_err}")


_GEMINI_CACHE = {}


def _gemini_models(key):
    """Google /v1beta/models listesinden generateContent destekleyen aktif modelleri kesfeder."""
    if key in _GEMINI_CACHE:
        return _GEMINI_CACHE[key]
    out = []
    try:
        r = requests.get("https://generativelanguage.googleapis.com/v1beta/models",
                         headers={"x-goog-api-key": key, "User-Agent": UA}, timeout=60)
        r.raise_for_status()
        for m in r.json().get("models", []):
            if "generateContent" not in (m.get("supportedGenerationMethods") or []):
                continue
            name = (m.get("name") or "").replace("models/", "")
            if name:
                out.append(name)
    except Exception as e:
        print("Gemini model kesfi basarisiz:", e, flush=True)

    def _rank(nm):
        low = nm.lower()
        if nm == "gemini-flash-latest":
            return (0, low)
        if "flash" in low and "image" not in low and "preview" not in low:
            return (1, low)
        if "flash" in low:
            return (2, low)
        if "gemma" in low:
            return (3, low)
        return (4, low)

    out.sort(key=_rank)
    _GEMINI_CACHE[key] = out
    return out


def llm_turn_openrouter(cfg, user_text):
    """Son sira yedek: OpenRouter ucretsiz modeller; 400 donerse tools'suz metin olarak tekrar dener."""
    key = (cfg.get("openrouter") or "").strip()
    models = ["meta-llama/llama-3.3-70b-instruct:free", "openrouter/auto",
              "nvidia/nemotron-3-super-120b-a12b:free", "qwen/qwen3-coder:free", "openrouter/free"]
    last_err = None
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
                                               "User-Agent": UA}, timeout=180)
                    r.raise_for_status()
                except requests.HTTPError as he:
                    if he.response is not None and he.response.status_code == 400:
                        # araclar reddedildi: tools'suz normal metin yaniti olarak tekrar dene
                        body.pop("tools", None)
                        body.pop("tool_choice", None)
                        r = requests.post("https://openrouter.ai/api/v1/chat/completions",
                                          data=json.dumps(body).encode("utf-8"),
                                          headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                                   "User-Agent": UA}, timeout=180)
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
                    try:
                        result = TOOL_EXEC[fn.get("name")](args)
                    except Exception as e:
                        result = f"HATA: {e}"
                    messages.append({"role": "tool", "tool_call_id": call.get("id"),
                                     "content": str(result)[:12000]})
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
    client = genai.Client(api_key=key)
    _preferred = cfg.get("gemini_model") or "gemini-2.5-flash-lite"
    _models = list(dict.fromkeys([_preferred, "gemini-2.5-flash-lite", "gemini-2.5-flash", "gemini-2.0-flash"]
                                   + _gemini_models(key)[:3] + ["gemma-4-31b-it"]))[:7]
    _decls = []
    for _t in TOOL_SCHEMAS:
        _f = _t["function"]
        _params = json.loads(json.dumps(_f["parameters"]).replace('"object"', '"OBJECT"').replace('"string"', '"STRING"'))
        _decls.append(types.FunctionDeclaration(
            name=_f["name"], description=_f["description"], parameters=_params))
    last_err = None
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
                        try:
                            result = TOOL_EXEC[call.name](args)
                        except Exception as ex:
                            result = f"HATA: {ex}"
                        contents.append(types.Content(role="user", parts=[
                            types.Part.from_function_response(
                                name=call.name, response={"result": str(result)[:12000]})]))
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
    """Sessiz coklu-model zinciri: Gemini -> Cerebras -> Groq -> SambaNova -> Mistral -> OpenRouter (free).

    Her saglayici 429/500/502/503'te 1,5 sn bekleyip 1 kez tekrar denenir; yine duserse
    sonraki saglayiciya gecilir. Hepsi duserse admin'e hata ozeti uyarisi gonderilir.
    """
    errs = []
    _order = [("Gemini", cfg.get("gemini"), llm_turn_gemini),
              ("Cerebras", cfg.get("cerebras"), llm_turn_cerebras),
              ("Groq", cfg.get("groq"), llm_turn_groq),
              ("SambaNova", cfg.get("sambanova"), llm_turn_sambanova),
              ("Mistral", cfg.get("mistral"), llm_turn_mistral),
              ("OpenRouter", cfg.get("openrouter"), llm_turn_openrouter)]
    for _name, _key, _fn in _order:
        if not _key:
            continue
        out = _provider_call(_name, _fn, cfg, user_text, errs)
        if out is not None:
            return out
    _detay = " | ".join(e[:220] for e in errs) if errs else "hicbir saglayici anahtari tanimli degil"
    print(f"Tum saglayicilar basarisiz: {_detay}", flush=True)
    try:
        if cfg.get("token") and cfg.get("admin"):
            send_message(cfg, cfg["admin"],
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


# Normalize edilmis metinde alt-dizge (substring) olarak aranacak onay anahtarlari.
_ONAY_ANAHTARLARI = ("onay", "onayliyorum", "yayinla", "evet", "tamam")
# Eski tam-kelime onaylari (bunlar alt-dizge olarak her metinde aranmaz; or. "ok").
_ESKI_ONAY_KELIMELERI = ("paylas", "oldu", "gpu", "ok", "approve")


def _hizli_komut(text):
    """Net onay/red komutuysa ('onay'|'iptal'|'degistir') don; LLM'e hic gonderilmez.

    Mesaj normalize (Turkce ı/i duyarsiz) bicimde onay anahtarlarindan birini
    ICERIYORSA kelime sayisina bakilmaksizin dogrudan hizli onay tetiklenir:
    "onay", "onayliyorum", "yayinla", "evet", "tamam".
    Red/onay-olumsuzlama her zaman onaydan once degerlendirilir.
    """
    joined = _tr_norm(text)
    if not joined:
        return None
    words = joined.split()
    if any(k in joined for k in ("iptal", "reddet", "vazgec", "hayir")):
        return "iptal"
    if "degistir" in joined:
        return "degistir"
    # Olumsuzlama ("onaylama", "yayinlama"...) yanlislikla onay sayilmasin.
    if any(k in joined for k in ("onaylama", "onaylamiyorum", "yayinlama")):
        return None
    if any(k in joined for k in _ONAY_ANAHTARLARI):
        return "onay"
    if any(w in words for w in _ESKI_ONAY_KELIMELERI):
        return "onay"
    return None


def main():
    cfg = env_cfg()
    if not cfg["token"] or not cfg["admin"]:
        print("HATA: TELEGRAM_BOT_TOKEN / TELEGRAM_ADMIN_ID .env'de yok.")
        print("1) BotFather'da /newbot ile bot olustur, tokeni al.")
        print("2) Bota bir mesaj gonder, kullanici id'ni ogren (getUpdates).")
        print("3) .env'e TELEGRAM_BOT_TOKEN=... ve TELEGRAM_ADMIN_ID=... ekle.")
        return 2
    try:
        tg_call(cfg, "deleteWebhook", {"drop_pending_updates": "false"})
        print("Telegram webhook temizlendi (drop_pending_updates=False).", flush=True)
    except Exception as e:
        print(f"deleteWebhook atlandi: {e}", flush=True)
    me = tg_call(cfg, "getMe").get("result") or {}
    print(f"Telegram ajan hazir: @{me.get('username')} (admin {cfg['admin']})", flush=True)
    threading.Thread(target=comment_loop, daemon=True, name="comment-loop").start()
    offset = 0
    while True:
        try:
            check_pending_expiry(cfg)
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
            pend = load_pending().get("pending")
            try:
                # Hizli komut bypass: AI cagrisi yapmadan kural tabanli onay/iptal (kotadan bagimsiz)
                _komut = _hizli_komut(text)
                if _komut == "onay":
                    send_message(cfg, chat_id,
                                 "Onay alındı, video GitHub'dan çekiliyor ve Instagram + YouTube'a yükleniyor...")
                    _gh_hata = None
                    _pend_yerel = _pend_yollarini_coz(pend) if pend else None
                    if not _pend_yerel or not os.path.exists(str(_pend_yerel.get("mp4") or "")):
                        try:
                            _kurt = _onay_kurtar_ve_indir(cfg)
                        except Exception as e:
                            # Hata yutulmaz: tam sebep dogrudan Telegram'a bildirilir.
                            _gh_hata = str(e)
                            print(f"GitHub kurtarma hatasi: {_gh_hata}", flush=True)
                            send_message(cfg, chat_id, f"GitHub indirme hatası: {_gh_hata}")
                            _kurt = None
                        if not _kurt:
                            _kurt = _son_uretimden_kurtar(cfg)
                        if _kurt:
                            _st = load_pending()
                            _st["pending"] = _kurt
                            save_pending(_st)
                            pend = _kurt
                            send_message(cfg, chat_id,
                                         "Bekleyen kayıt bulunamadı; son üretilen bölüm kurtarılıp yayınlanıyor...")
                    if not pend and not _gh_hata:
                        send_message(cfg, chat_id,
                                     "Onaylanacak bekleyen video yok. Yeni bölüm üretilince buradan göndereceğim.")
                    else:
                        mid, link = publish_pending(cfg)
                        send_message(cfg, chat_id,
                                     f"Yayınlandı.\n{link or ('Medya ID: ' + str(mid))}")
                    continue
                if _komut == "iptal":
                    if pend:
                        _st = load_pending()
                        _st.pop("pending", None)
                        save_pending(_st)
                        send_message(cfg, chat_id, "Tamam, bekleyen video iptal edildi. Yeni bölümde görüşmek üzere!")
                    else:
                        send_message(cfg, chat_id, "İptal edilecek bekleyen video yok.")
                    continue
                if _komut == "degistir":
                    send_message(cfg, chat_id,
                                 "Tabii, neyi değiştireyim? Düzeltme notunu yaz, bekleyen video dursun, hemen düzenleyeyim.")
                    continue
                answer = llm_turn(cfg, text)
                send_message(cfg, chat_id, answer)
                if pend:  # duzeltme sonrasi guncel videoyu tekrar gonder
                    st = load_pending()
                    p2 = st.get("pending") or {}
                    if p2.get("mp4") and os.path.exists(p2["mp4"]):
                        send_video(cfg, chat_id, p2["mp4"], "Güncel hali: Onaylıyor musun, yoksa değiştireyim mi?")
                    if p2.get("kapak") and os.path.exists(p2["kapak"]):
                        send_photo(cfg, chat_id, p2["kapak"], "Kapak")
            except Exception as e:
                try:
                    send_message(cfg, chat_id, f"Hata oluştu: {str(e)[:1500]}")
                except Exception:
                    pass
                print("mesaj hata:", e, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
