# -*- coding: utf-8 -*-
"""
7/24 Aktif Guncelleme ve Insan Onayli Onarim Modulu.

- hata_bildir_ve_oner(kaynak, hata_metni): LLM zinciri (telegram_ajan.llm_turn,
  lazy import ile dongusel bagimlilik yok) hatayi analiz eder; kok neden + dosya +
  kesin cozum plani data/bekleyen_duzeltme.json'a yazilir (kod henuz degismez).
  Ayni hata ozeti/dosya icin bekleyen kayit varsa Telegram'a TEKRAR mesaj atilmaz
  (anti-spam / tekil bildirim kilidi).
- duzeltmeyi_uygula(): yamayi uygular, py_compile + saglik_kontrol calistirir.
  SONUC: TEMIZ degilse git checkout -- . ile aninda geri alir ve kaydi siler;
  TEMIZ ise kaydi temizleyip git add/commit/push ile canliya alir.
- sessiz_tarama_yap(manuel=False): saglik + requirements + JSON + anahtar kontrolu;
  sorun varsa oneri uretir, yoksa manuel=True'da saglik mesaji doner, arka planda sessiz.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
BEKLEYEN_YOL = os.path.join(ROOT, "data", "bekleyen_duzeltme.json")
KRITIK_ESIK = "SONUC: TEMIZ"


def _simdi_iso():
    return datetime.now(timezone.utc).isoformat()


def _kayitlari_oku():
    try:
        v = json.load(open(BEKLENEN_YOL, encoding="utf-8")) or {}
        k = v.get("kayitlar") if isinstance(v, dict) else v
        return k if isinstance(k, list) else []
    except Exception:
        return []


def _kayitlari_yaz(kayitlar):
    os.makedirs(os.path.dirname(BEKLENEN_YOL), exist_ok=True)
    json.dump({"kayitlar": kayitlar, "updated_at": _simdi_iso()},
              open(BEKLENEN_YOL, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


def _anahtar(kaynak, ozet, dosya):
    ham = f"{kaynak}|{ozet}|{dosya or ''}"
    return hashlib.sha256(" ".join(ham.split()).lower().encode("utf-8")).hexdigest()[:20]


import threading as _threading_oto
_ANALIZ_DURUMU = _threading_oto.local()


def _llm_analiz(kaynak, hata_metni, llm_fn=None):
    """Hata metnini LLM zinciriyle analiz eder; donus dict veya None."""
    prompt = (
        "2D Studyo telegram ajaninda yakalanan kritik hatayi analiz et. "
        "Sadece JSON dondur: {\"ozet\":\"<kisa sorun ozeti>\",\"dosya\":\"<etkilenecek dosya yolu>\","
        "\"degisiklik_ozeti\":\"<net cozum ozeti>\",\"eski\":\"<degisecek eski metnin TAMAMI>\","
        "\"yeni\":\"<yerine gelecek yeni metnin TAMAMI>\"}. "
        "Eski/yeni metinleri dosya iceriginden birebir kopyalanabilir sekilde ver; "
        "egim/legal tradeoffs yok, kesin minimal yama oner.\n"
        f"KAYNAK: {kaynak}\nHATA:\n{str(hata_metni)[:4000]}")
    # Sonsuz dongu korumasi: llm_turn icinden tetiklenen analizde tekrar llm_turn cagrilmaz.
    if getattr(_ANALIZ_DURUMU, "aktif", False):
        return {}
    if llm_fn is not None:
        try:
            cikti = llm_fn(prompt)
            if isinstance(cikti, dict):
                return cikti
            s, e = str(cikti).find("{"), str(cikti).rfind("}")
            return json.loads(str(cikti)[s:e + 1]) if s >= 0 and e > s else {}
        except Exception:
            return {}
    _ANALIZ_DURUMU.aktif = True
    try:
        import telegram_ajan as _tg
        cfg = _tg.env_cfg()
        yanit = _tg.llm_turn(cfg, prompt)
        s, e = str(yanit).find("{"), str(yanit).rfind("}")
        return json.loads(str(yanit)[s:e + 1]) if s >= 0 and e > s else {}
    except Exception as e:
        print(f"UYARI: oto_onarim LLM analizi basarisiz: {e}", flush=True)
        return {}
    finally:
        _ANALIZ_DURUMU.aktif = False


def _telegram_bildir(metin, bildir_fn=None):
    if bildir_fn is not None:
        try:
            return bool(bildir_fn(metin))
        except Exception:
            return False
    try:
        import telegram_ajan as _tg
        cfg = _tg.env_cfg()
        if cfg.get("token") and cfg.get("admin"):
            _tg.send_message(cfg, cfg["admin"], metin)
            return True
    except Exception as e:
        print(f"UYARI: oto_onarim Telegram bildirimi basarisiz: {e}", flush=True)
    return False


def hata_bildir_ve_oner(kaynak: str, hata_metni: str, llm_fn=None, bildir_fn=None):
    """Hatayi analiz eder, oneri kaydini yazar, admine bildirir. Anti-spam kilitli."""
    analiz = _llm_analiz(kaynak, hata_metni, llm_fn) or {}
    ozet = str(analiz.get("ozet") or "").strip() or (str(hata_metni).strip().splitlines() or ["hata"])[0][:160]
    dosya = str(analiz.get("dosya") or "").strip()
    degisiklik = str(analiz.get("degisiklik_ozeti") or "").strip() or "Manuel inceleme gerekli"
    anahtar = _anahtar(kaynak, ozet, dosya)
    kayitlar = _kayitlari_oku()
    for k in kayitlar:
        if k.get("anahtar") == anahtar or (dosya and k.get("dosya") == dosya and k.get("durum") == "bekliyor"):
            print(f"Oto-onarim anti-spam: mevcut kayit kullanildi ({k.get('id')}), tekrar bildirim yok.", flush=True)
            return k
    kayit = {
        "id": anahtar, "anahtar": anahtar, "kaynak": kaynak,
        "hata_metni": str(hata_metni)[:4000], "ozet": ozet, "dosya": dosya,
        "degisiklik_ozeti": degisiklik,
        "yama": {"dosya": dosya, "eski": str(analiz.get("eski") or ""), "yeni": str(analiz.get("yeni") or "")},
        "durum": "bekliyor", "tespit_at": _simdi_iso()}
    kayitlar.append(kayit)
    _kayitlari_yaz(kayitlar)
    mesaj = ("🛠️ [7/24 Onarım Gözetmeni]\n"
             f"Kaynak: {kaynak}\n"
             f"Tespit Edilen Sorun: {ozet}\n"
             f"Önerilen Güncelleme: {dosya} — {degisiklik}\n"
             "Onaylamak için: /duzelt_onayla | İptal için: /duzelt_iptal")
    kayit["bildirim_gonderildi"] = _telegram_bildir(mesaj, bildir_fn)
    # bildirilen durumu kayda isle (salt-okunur degil, tekrar yaz)
    _kayitlari_yaz(kayitlar)
    return kayit


def bekleyen_duzeltmeyi_iptal_et():
    """Bekleyen kayitlari siler; silinen sayisini doner."""
    kayitlar = _kayitlari_oku()
    bekleyen = [k for k in kayitlar if k.get("durum") == "bekliyor"]
    if not bekleyen:
        return 0
    kalan = [k for k in kayitlar if k.get("durum") != "bekliyor"]
    try:
        if kalan:
            _kayitlari_yaz(kalan)
        elif os.path.exists(BEKLENEN_YOL):
            os.remove(BEKLENEN_YOL)
    except Exception:
        pass
    return len(bekleyen)


def _calistir(cmd, cwd=None, timeout=600):
    r = subprocess.run([str(c) for c in cmd], cwd=cwd or ROOT,
                       capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _bekleyen_kaydi_sil(kayit_id):
    kayitlar = [k for k in _kayitlari_oku() if k.get("id") != kayit_id]
    if kayitlar:
        _kayitlari_yaz(kayitlar)
    elif os.path.exists(BEKLENEN_YOL):
        try:
            os.remove(BEKLENEN_YOL)
        except Exception:
            pass


def duzeltmeyi_uygula():
    """Bekleyen ilk duzeltmeyi uygular; test gecmezse git checkout ile geri alir."""
    kayitlar = [k for k in _kayitlari_oku() if k.get("durum") == "bekliyor"]
    if not kayitlar:
        return "Uygulanacak bekleyen düzeltme yok."
    kayit = kayitlar[0]
    yama = kayit.get("yama") or {}
    dosya_rel = str(yama.get("dosya") or kayit.get("dosya") or "").strip()
    eski = str(yama.get("eski") or "")
    yeni = str(yama.get("yeni") or "")
    if not dosya_rel or not eski or yeni == eski:
        return (f"Düzeltme uygulanamadı: geçerli yama yok (dosya/eski/yeni eksik) — {kayit.get('ozet')}")
    tam = dosya_rel if os.path.isabs(dosya_rel) else os.path.join(ROOT, dosya_rel)
    try:
        icerik = open(tam, encoding="utf-8").read()
    except Exception as e:
        return f"Düzeltme uygulanamadı: dosya okunamadı ({dosya_rel}: {e})"
    if icerik.count(eski) != 1:
        return (f"Düzeltme uygulanamadı: eski metin dosyada tam 1 kez bulunamadı "
                f"({dosya_rel}, bulunan: {icerik.count(eski)}). Kayıt beklemeye devam ediyor.")
    open(tam, "w", encoding="utf-8").write(icerik.replace(eski, yeni, 1))
    # Dogrulama: py_compile + saglik kontrolu
    _rc1, _o1 = _calistir([sys.executable, "-m", "py_compile", tam])
    _rc2, _o2 = _calistir([sys.executable, os.path.join(HERE, "saglik_kontrol.py")], timeout=900)
    if _rc1 != 0 or KRITIK_ESIK not in _o2:
        try:
            _calistir(["git", "checkout", "--", "."], timeout=300)
        except Exception:
            pass
        _bekleyen_kaydi_sil(kayit["id"])
        return "Güvenlik kilidi: Test geçemediği için değişiklik geri alındı"
    _bekleyen_kaydi_sil(kayit["id"])
    kisa = str(kayit.get("ozet") or "düzeltme")[:60]
    try:
        _calistir(["git", "add", "--", dosya_rel], timeout=120)
        _rc, _out = _calistir(["git", "commit", "-m", f"oto-onarim: {kisa}"], timeout=300)
        if _rc != 0 and "nothing to commit" not in _out:
            return f"Düzeltme uygulandı ve testler geçti ancak commit başarısız: {_out[-300:]}"
        _rc, _out = _calistir(["git", "push", "origin", "main"], timeout=600)
        if _rc != 0:
            return f"Düzeltme uygulandı ve testler geçti ancak push başarısız: {_out[-300:]}"
    except Exception as e:
        return f"Düzeltme uygulandı ve testler geçti ancak git işlemi başarısız: {e}"
    return f"Düzeltme başarıyla canlıya alındı: {kisa} ({dosya_rel}) — py_compile ve saglik kontrolu TEMIZ."


def _requirements_eksik():
    """Iki requirements dosyasinda kritik paketlerin varligini kontrol eder."""
    kritik = ["edge-tts", "requests", "pillow", "numpy", "google-api-python-client",
              "google-auth-oauthlib", "flask"]
    eksik = []
    for yol in (os.path.join(ROOT, "requirements.txt"), os.path.join(HERE, "requirements.txt")):
        try:
            icerik = open(yol, encoding="utf-8").read().lower()
        except Exception:
            eksik.append(f"requirements okunamadi: {os.path.basename(os.path.dirname(yol)) or yol}")
            continue
        for paket in kritik:
            if paket not in icerik:
                eksik.append(f"{paket} yok ({os.path.relpath(yol, ROOT)})")
    return eksik


CRON_SIGORTA_YOL = os.path.join(ROOT, "data", "cron_sigorta.json")
_GH_REPO_VARSAYILAN = "twodstudyo-byte/telegramtakip"


try:
    from zoneinfo import ZoneInfo
    TR_ZONE = ZoneInfo("Europe/Istanbul")
except Exception:  # zoneinfo/tzdata yoksa sabit UTC+3 (Turkiye'de yaz saati yok)
    from datetime import timedelta as _td_tr
    TR_ZONE = timezone(_td_tr(hours=3), "Europe/Istanbul")


GOZETMEN_ILK_BEKLEME_SN = 10   # acilista ilk taramaya kadar bekleme (sn)
GOZETMEN_ARALIK_SN = 180       # taramalar arasi sure (3 dakika)


def _tr_simdi():
    """Su anki Turkiye saati (Europe/Istanbul, UTC+3) - timezone-aware."""
    return datetime.now(TR_ZONE)


def _tr_tarihi(dt):
    """Aware datetime'i Istanbul tarihine (YYYY-MM-DD) cevirir; naive'i oldugu gibi alir."""
    if dt.tzinfo is None:
        return dt.strftime("%Y-%m-%d")
    return dt.astimezone(TR_ZONE).strftime("%Y-%m-%d")


def _cron_kayitlari_oku():
    try:
        v = json.load(open(CRON_SIGORTA_YOL, encoding="utf-8")) or {}
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}


def _cron_tetiklendi_isaretle(workflow, tarih):
    os.makedirs(os.path.dirname(CRON_SIGORTA_YOL), exist_ok=True)
    v = _cron_kayitlari_oku()
    tetik = dict(v.get("tetiklemeler") or {})
    tetik[workflow] = tarih
    v["tetiklemeler"] = tetik
    v["updated_at"] = _simdi_iso()
    json.dump(v, open(CRON_SIGORTA_YOL, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


def _gh_headers(env):
    token = str((env or {}).get("GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()
    return {"Accept": "application/vnd.github+json", "User-Agent": "oto-onarim/1.0",
            "Authorization": f"Bearer {token}"} if token else None


def _gh_repo(env=None):
    env = env or {}
    return (str(env.get("GITHUB_REPOSITORY") or os.environ.get("GITHUB_REPOSITORY") or "")
            or _GH_REPO_VARSAYILAN).strip()


def _gh_bugun_calisma(workflow, tarih, env=None):
    """GitHub API: workflow bugun (TR) herhangi bir kosu baslatmis mi?"""
    try:
        import requests as _rq
        r = _rq.get(f"https://api.github.com/repos/{_gh_repo(env)}/actions/workflows/{workflow}/runs",
                    params={"per_page": 100, "branch": "main"}, headers=_gh_headers(env), timeout=60)
        r.raise_for_status()
        for run in (r.json().get("workflow_runs") or []):
            ham = str(run.get("created_at") or "")
            try:
                dt = datetime.fromisoformat(ham.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                # created_at (UTC) Istanbul gunune cevrilir: yalnizca BUGUN sayilir,
                # dun aksamki (TR'de dunden) kosular bugune yazilmaz.
                if _tr_tarihi(dt) == tarih:
                    return True
            except Exception:
                continue
    except Exception:
        pass
    return False


def _yerel_bugun_kaniti(workflow, tarih):
    """API'ye ulasilamazsa yerel kayitlara gore bugun calisma kaniti arar."""
    def _tarih_eslesir(ham):
        try:
            dt = datetime.fromisoformat(str(ham or "").replace("Z", "+00:00"))
            return _tr_tarihi(dt) == tarih
        except Exception:
            return str(ham or "")[:10] == tarih

    try:
        if workflow == "gunluk-bolum.yml":
            onay = json.load(open(os.path.join(ROOT, "data", "onay_bekleyen.json"), encoding="utf-8")) or {}
            if _tarih_eslesir((onay.get("pending") or {}).get("created_at")):
                return True
        if workflow in ("gunluk-bolum.yml", "haftalik-belgesel.yml"):
            g = json.load(open(os.path.join(ROOT, "data", "yayin_gecmisi.json"), encoding="utf-8")) or []
            for e in g if isinstance(g, list) else []:
                if not _tarih_eslesir(e.get("yukleme_at")):
                    continue
                if workflow == "haftalik-belgesel.yml" and int(e.get("bolum_no") or 0) == 0:
                    return True
                if workflow == "gunluk-bolum.yml" and int(e.get("bolum_no") or 0) >= 1:
                    return True
        if workflow == "haftalik-belgesel.yml":
            bg = json.load(open(os.path.join(ROOT, "data", "belgesel_gecmisi.json"), encoding="utf-8")) or {}
            for k in (bg.get("kayitlar") or []):
                if _tarih_eslesir(k.get("secim_at") or k.get("tarih")):
                    return True
        if workflow == "cizgi-film.yml":
            cg = json.load(open(os.path.join(ROOT, "data", "cizgi_film_gecmisi.json"), encoding="utf-8")) or {}
            for k in (cg.get("kayitlar") or []):
                if _tarih_eslesir(k.get("tarih") or k.get("secim_at")):
                    return True
    except Exception:
        pass
    return False


def _gh_dispatch(workflow, env=None):
    """GitHub REST API ile workflow_dispatch tetikler (204 basari)."""
    import requests as _rq
    r = _rq.post(f"https://api.github.com/repos/{_gh_repo(env)}/actions/workflows/{workflow}/dispatches",
                 json={"ref": "main"}, headers=_gh_headers(env), timeout=120)
    return r.status_code == 204


def cron_sigortasi_kontrol(simdi_tr=None, env=None, bildir_fn=None, tetik_fn=None, calisma_fn=None):
    """Zamaninda calismayan workflow'u telafi eder; ayni gun ayni workflow'u tekrar tetiklemez.

    Donus: tetiklenen workflow adlari listesi.
    - Carsamba(2)/Pazar(6) >=18:05 TR -> haftalik-belgesel.yml
    - Her gun >=20:05 TR -> gunluk-bolum.yml
    - Cuma(4) >=16:05 TR -> cizgi-film.yml
    Bugun calisti kaniti: GitHub API kosulari (created_at Europe/Istanbul gunune gore;
    yalnizca bugunku kosular sayilir) + yerel kayitlar (yayin/onay/gecmis).
    Ayni gun ikinci tetikleme data/cron_sigorta.json ile engellenir.
    """
    simdi = simdi_tr or _tr_simdi()
    tarih = _tr_tarihi(simdi)
    tetik_fn = tetik_fn or _gh_dispatch
    kayit = _cron_kayitlari_oku()
    yapilanlar = dict(kayit.get("tetiklemeler") or {})
    tetiklendi = []
    adaylar = []
    if simdi.weekday() in (2, 6) and (simdi.hour, simdi.minute) >= (18, 5):
        adaylar.append("haftalik-belgesel.yml")
    if (simdi.hour, simdi.minute) >= (20, 5):
        adaylar.append("gunluk-bolum.yml")
    if simdi.weekday() == 4 and (simdi.hour, simdi.minute) >= (16, 5):
        adaylar.append("cizgi-film.yml")
    for workflow in adaylar:
        if yapilanlar.get(workflow) == tarih:
            continue  # bugun zaten tetiklendi (mukerrer engeli)
        bugun_calisti = False
        if calisma_fn is not None:
            bugun_calisti = bool(calisma_fn(workflow, tarih))
        else:
            bugun_calisti = _gh_bugun_calisma(workflow, tarih, env) or _yerel_bugun_kaniti(workflow, tarih)
        if bugun_calisti:
            continue
        try:
            ok = bool(tetik_fn(workflow, env))
        except Exception as e:
            print(f"UYARI: cron sigortasi tetikleme basarisiz ({workflow}): {e}", flush=True)
            ok = False
        if not ok:
            continue
        _cron_tetiklendi_isaretle(workflow, tarih)
        yapilanlar[workflow] = tarih
        tetiklendi.append(workflow)
        mesaj = (f"⏰ [Cron Sigortası] GitHub zamanlayıcısı geciktiği için {workflow} "
                 "otomatik olarak tetiklendi.")
        if bildir_fn is not None:
            try:
                bildir_fn(mesaj)
            except Exception:
                pass
        else:
            _telegram_bildir(mesaj)
    return tetiklendi


def sessiz_tarama_yap(manuel: bool = False):
    """Hafif saglik taramasi; sorun varsa oneri uretir, yoksa manuelde saglik doner.

    Once GitHub Actions cron sigortasi kontrol edilir (geciken workflow telafi edilir).
    """
    try:
        cron_sigortasi_kontrol()
    except Exception as e:
        print(f"UYARI: cron sigortasi kontrolu basarisiz: {e}", flush=True)
    sorunlar = []
    try:
        _rc, _out = _calistir([sys.executable, os.path.join(HERE, "saglik_kontrol.py")], timeout=900)
        if KRITIK_ESIK not in _out:
            sorunlar.append("saglik_kontrol SONUC: TEMIZ donmedi")
    except Exception as e:
        sorunlar.append(f"saglik_kontrol calistirilamadi: {e}")
    try:
        sys.path.insert(0, HERE)
        import saglik_kontrol as _sk
        _jh, _ju, _jb = _sk._json_kontrol()
        sorunlar += [f"JSON: {h}" for h in _jh]
    except Exception as e:
        sorunlar.append(f"JSON kontrolu basarisiz: {e}")
    sorunlar += _requirements_eksik()
    try:
        sys.path.insert(0, HERE)
        import instagram_yoneticisi as _ig2
        _env = _ig2.load_env()
        for ad, gereken in (("ElevenLabs", ["ELEVENLABS_API_KEY"]),
                            ("Gemini", ["GEMINI_API_KEY"]), ("Groq", ["GROQ_API_KEY"]),
                            ("Cerebras", ["CEREBRAS_API_KEY"]), ("Telegram", ["TELEGRAM_BOT_TOKEN"])):
            if not all(str(_env.get(k) or "").strip() for k in gereken):
                sorunlar.append(f"anahtar eksik: {ad}")
    except Exception as e:
        sorunlar.append(f"anahtar kontrolu basarisiz: {e}")
    if sorunlar:
        kayit = hata_bildir_ve_oner("sessiz_tarama", "; ".join(sorunlar)[:2000])
        if manuel:
            return (f"Sorun tespit edildi ve onarım önerisi kaydedildi: "
                    f"{(kayit or {}).get('ozet') or sorunlar[0]}")
        return None
    if manuel:
        return "Tüm sistemler güncel ve sağlıklı (SONUC: TEMIZ)"
    return None


if __name__ == "__main__":
    print(sessiz_tarama_yap(manuel=True))
