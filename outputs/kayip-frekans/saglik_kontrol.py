# -*- coding: utf-8 -*-
"""
Depo saglik kontrolu: tek komutla temiz rapor.

- API anahtarlari (.env/ortam): Gemini, Cerebras, Groq, SambaNova, Mistral,
  ElevenLabs, YouTube, Instagram, Telegram (degerler ASLA basilmez, yalnizca VAR/YOK)
- JSON tutarliligi: hikaye_durumu.json, data/onay_bekleyen.json, data/yayin_gecmisi.json
- py_compile: outputs/kayip-frekans altindaki tum .py dosyalari (builtin compile)

Kullanim:
  python saglik_kontrol.py [--json]
Cikis kodu: kritik hata (JSON parse / py_compile) varsa 1, degilse 0.
Eksik anahtarlar uyari olarak raporlanir (uretimde bazi yollar opsiyonel).
"""
import argparse
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(HERE))

ANAHTAR_GRUBU = [
    ("Gemini", ["GEMINI_API_KEY"]),
    ("Cerebras", ["CEREBRAS_API_KEY"]),
    ("Groq", ["GROQ_API_KEY"]),
    ("SambaNova", ["SAMBANOVA_API_KEY"]),
    ("Mistral", ["MISTRAL_API_KEY"]),
    ("ElevenLabs", ["ELEVENLABS_API_KEY"]),
    ("YouTube", ["YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"]),
    ("Instagram", ["INSTAGRAM_ACCESS_TOKEN", "IG_ACCESS_TOKEN"],
     ["INSTAGRAM_ACCOUNT_ID", "INSTAGRAM_USER_ID", "IG_USER_ID"]),
    ("Telegram", ["TELEGRAM_BOT_TOKEN", "TELEGRAM_ADMIN_ID"]),
]


def _anahtarlar():
    env = {}
    try:
        import instagram_yoneticisi as _ig
        env = _ig.load_env() or {}
    except Exception:
        env = dict(os.environ)
    for k, v in os.environ.items():
        env.setdefault(k, v)
    return env


def _anahtar_raporu(env):
    satirlar, eksik = [], []
    for grup in ANAHTAR_GRUBU:
        ad = grup[0]
        anahtarlar = [k for alt in grup[1:] for k in (alt if isinstance(alt, list) else [alt])]
        var_olan = [k for k in anahtarlar if str(env.get(k) or "").strip()]
        if grup[0] == "Instagram":
            token_var = any(str(env.get(k) or "").strip() for k in grup[1])
            id_var = any(str(env.get(k) or "").strip() for k in grup[2])
            durum = "VAR" if (token_var and id_var) else "EKSIK"
            satirlar.append((ad, durum, f"token={'VAR' if token_var else 'YOK'} id={'VAR' if id_var else 'YOK'}"))
            if durum == "EKSIK":
                eksik.append(ad)
            continue
        durum = "VAR" if len(var_olan) == len(anahtarlar) else "EKSIK"
        satirlar.append((ad, durum, ",".join(var_olan) if var_olan else "-"))
        if durum == "EKSIK":
            eksik.append(ad)
    return satirlar, eksik


def _json_oku(yol):
    with open(yol, encoding="utf-8") as f:
        return json.load(f)


def _json_kontrol():
    hatalar, uyarilar, bilgiler = [], [], []
    # hikaye_durumu
    hp = os.path.join(HERE, "hikaye_durumu.json")
    son = None
    try:
        hd = _json_oku(hp)
        ss = hd.get("series_status") or {}
        son = max([int((v or {}).get("son_yayinlanan_bolum") or 0) for v in ss.values()] or [0])
        bilgiler.append(f"hikaye_durumu: bolum={hd.get('bolum')} son_yayinlanan={son} "
                        f"premieres={len(hd.get('published_premieres') or [])}")
    except Exception as e:
        hatalar.append(f"hikaye_durumu.json parse hatasi: {e}")
    # onay
    op = os.path.join(ROOT, "data", "onay_bekleyen.json")
    try:
        onay = _json_oku(op)
        pend = onay.get("pending") or {}
        if onay.get("durum") == "bekliyor" and not pend:
            uyarilar.append("onay durumu 'bekliyor' ama pending yok")
        if pend and not pend.get("expires_at"):
            uyarilar.append("pending expires_at eksik")
        if pend and pend.get("bolum_no") is not None and son is not None and int(pend["bolum_no"]) <= int(son):
            uyarilar.append(f"pending bolum {pend.get('bolum_no')} <= son yayinlanan {son} (kilitleme devreye girer)")
        bilgiler.append(f"onay_bekleyen: durum={onay.get('durum')} son={onay.get('son_yayinlanan_bolum')} "
                        f"pending_bolum={pend.get('bolum_no') if pend else '-'}")
    except Exception as e:
        hatalar.append(f"data/onay_bekleyen.json parse hatasi: {e}")
    # yayin gecmisi
    gp = os.path.join(ROOT, "data", "yayin_gecmisi.json")
    try:
        g = _json_oku(gp)
        if isinstance(g, list):
            maxb = max([int(x.get("bolum_no") or 0) for x in g if isinstance(x, dict)] or [0])
            bilgiler.append(f"yayin_gecmisi: {len(g)} kayit, max_bolum={maxb}")
            if son is not None and maxb > int(son):
                uyarilar.append(f"yayin_gecmisi max bolum ({maxb}) > hikaye son ({son})")
        else:
            hatalar.append("yayin_gecmisi.json liste formatinda olmali")
    except Exception as e:
        hatalar.append(f"data/yayin_gecmisi.json parse hatasi: {e}")
    return hatalar, uyarilar, bilgiler


def _py_compile_kontrol():
    hatalar = []
    dosyalar = sorted(glob.glob(os.path.join(HERE, "**", "*.py"), recursive=True))
    ok = 0
    for f in dosyalar:
        try:
            kaynak = open(f, "rb").read()
            compile(kaynak, f, "exec")
            ok += 1
        except SyntaxError as e:
            hatalar.append(f"{os.path.relpath(f, ROOT)}: satir {e.lineno} {e.msg}")
        except Exception as e:
            hatalar.append(f"{os.path.relpath(f, ROOT)}: {e}")
    return dosyalar, ok, hatalar


def main(argv=None):
    ap = argparse.ArgumentParser(description="Depo saglik kontrolu")
    ap.add_argument("--json", action="store_true", help="Raporu JSON olarak da yazdir")
    args = ap.parse_args(argv)
    env = _anahtarlar()
    anahtar_satirlar, eksik = _anahtar_raporu(env)
    jhata, juyari, jbilgi = _json_kontrol()
    dosyalar, ok_sayisi, phata = _py_compile_kontrol()
    kritik = list(jhata) + list(phata)
    print("== API ANAHTARLARI ==")
    for ad, durum, detay in anahtar_satirlar:
        print(f"  {ad:12s} {durum:6s} {detay}")
    print("== JSON TUTARLILIGI ==")
    for b in jbilgi:
        print(f"  [ok] {b}")
    for u in juyari:
        print(f"  [uyari] {u}")
    for h in jhata:
        print(f"  [HATA] {h}")
    print("== PY_COMPILE ==")
    print(f"  {ok_sayisi}/{len(dosyalar)} dosya saglam")
    for h in phata:
        print(f"  [HATA] {h}")
    if eksik:
        print(f"UYARILAR: eksik anahtar gruplari: {', '.join(eksik)}")
    sonuc = {"kritik_hata": kritik, "uyarilar": juyari, "eksik_anahtarlar": eksik,
             "py_compile_ok": ok_sayisi, "py_compile_toplam": len(dosyalar)}
    if args.json:
        print(json.dumps(sonuc, ensure_ascii=False, indent=2))
    print("SONUC:", "HATA VAR" if kritik else "TEMIZ (kritik hata yok)")
    return 1 if kritik else 0


if __name__ == "__main__":
    sys.exit(main())
