# -*- coding: utf-8 -*-
"""
Turkiye Trend Arastirmaci: Google Trends TR + acik Turkce haber RSS'lerinden
gundem basliklarini ceker, siyaset/polemik disinda bilim/teknoloji/tarih/gizem/
psikoloji/uzay kategorilerinde derin merak uyandiran konuyu LLM zinciriyle secer
(gemini-3.5-flash-lite -> Groq -> Cerebras).

Tekrar kontrolu: data/belgesel_gecmisi.json (islenen konular). Secilen konu
gecmiste varsa sonraki aday denenir. Konu kaydedilmesi belgesel_uretici
tarafindan, senaryo uretilince yapilir (gecmise_kaydet).

Kullanim:
  python trend_arastirmaci.py              # secim yap + gecmise kaydet + yazdir
  python trend_arastirmaci.py --adaylar    # aday listesini yazdir (kaydetmez)
"""
import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
GECMIS_YOL = os.path.join(ROOT, "data", "belgesel_gecmisi.json")

# Eski uc 404 veriyor; aktif Google News TR RSS akislari kullanilir (canli dogrulandi).
TREND_RSS = [
    ("Google News TR Gundem", "https://news.google.com/rss?hl=tr&gl=TR&ceid=TR:tr"),
    ("Google News TR Arama", "https://news.google.com/rss/search?q=turkiye&hl=tr&gl=TR&ceid=TR:tr"),
]
RSS_KAYNAKLARI = [
    ("NTV Bilim", "https://www.ntv.com.tr/rss/bilim"),
    ("NTV Teknoloji", "https://www.ntv.com.tr/rss/teknoloji"),
    ("Haberturk", "https://www.haberturk.com/rss"),
    ("Hurriyet", "https://www.hurriyet.com.tr/rss.xml"),
    ("AA Bilim-Teknoloji", "https://www.aa.com.tr/tr/rss/default?cat=bilim-teknoloji"),
]

# Siyaset / polemik dislama anahtarlari
DISLA = (
    "seçim", "secim", "cumhurbaşkanı", "cumhurbaskani", "milletvekili", "parti ", "tbmm",
    "meclis", "bakan ", "muhalefet", "iktidar", "protesto", "polemik", "kavga etti",
    "darbe", "savaş", "saldiri", "terör", "teror", "operasyon", "grev", "miting",
    "adaylığı", "adayligi", "oyunları", "anket", "referandum",
)
KATEGORILER = {
    "bilim": ("bilim insan", "keşif", "kesif", "araştırma", "arastirma", "laboratuvar", "deney"),
    "teknoloji": ("yapay zeka", "yapay zekâ", "robot", "yazılım", "uzay aracı", "uydu", "çip"),
    "tarih": ("tarih", "osmanlı", "osmanli", "antik", "arkeolog", "kazı", "kral", "imparatorluk"),
    "gizem": ("gizem", "sır", "sir ", "kaybol", "esrarengiz", "çözülemeyen", "cozulemeyen", "efsane"),
    "psikoloji": ("psikoloji", "psikolog", "zihin", "uyku", "rüya", "ruya", "bilişsel"),
    "uzay": ("uzay", "mars", "ay ", "gökada", "galaksi", "teleskop", "astronot", "gezegen", "nasa", "yıldız"),
}
MERAK = ("nasıl", "nasil", "neden", "niçin", "kimdir", "ne zaman", "ilk kez", "gizli", "sırları", "kesfedildi")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 trend-arastirmaci/1.0"


def _norm(s):
    return re.sub(r"\s+", " ", str(s or "").strip().lower())


def _http_get_xml(url):
    import requests
    r = requests.get(url, headers={"User-Agent": UA}, timeout=60)
    r.raise_for_status()
    return r.content


def _rss_oku(url, kaynak):
    data = _http_get_xml(url)
    kok = ET.fromstring(data)
    out = []
    for item in kok.iter("item"):
        t = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        acik = re.sub(r"<[^>]+>", " ", item.findtext("description") or "").strip()
        acik = re.sub(r"\s+", " ", acik).strip()
        if t:
            out.append({"baslik": t, "link": link, "ozet": acik[:300], "kaynak": kaynak})
    return out


def trends_turkiye():
    """Aktif Google News Turkiye akislarindan (RSS) gundem basliklarini ceker.

    Eski ucu 404 verdigi icin yerine canli
    dogrulanmis Google News TR RSS akislari kullanilir.
    """
    out = []
    for ad, url in TREND_RSS:
        try:
            out.extend(_rss_oku(url, ad))
        except Exception as e:
            print(f"UYARI: trend kaynagi {ad} cekilemedi ({e})", flush=True)
    return out


def rss_haberler():
    out = []
    for ad, url in RSS_KAYNAKLARI:
        try:
            out.extend(_rss_oku(url, ad))
        except Exception as e:
            print(f"UYARI: RSS {ad} cekilemedi ({e})", flush=True)
    return out


def adaylari_filtrele(adaylar):
    """Siyaset/polemik disla; kategori + merak skoruyla puanla, sirala."""
    puanli = []
    for a in adaylar or []:
        metin = f"{a.get('baslik', '')} {a.get('ozet', '')}"
        low = metin.lower()
        if any(k in low for k in DISLA):
            continue
        kat, puan = None, 0
        for k_ad, anahtarlar in KATEGORILER.items():
            skor = sum(1 for k in anahtarlar if k in low)
            if skor > puan:
                kat, puan = k_ad, skor
        if kat is None:
            continue
        merak = sum(1 for k in MERAK if k in low)
        puanli.append({**a, "kategori": kat, "puan": puan * 2 + merak})
    puanli.sort(key=lambda x: -int(x.get("puan") or 0))
    # basliga gore tekillestir
    gorulen, tek = set(), []
    for a in puanli:
        n = _norm(a.get("baslik"))
        if n not in gorulen:
            gorulen.add(n)
            tek.append(a)
    return tek


def gecmis_okunan_konular():
    try:
        v = json.load(open(GECMIS_YOL, encoding="utf-8")) or {}
        return {_norm(x) for x in (v.get("islenen_konular") or []) if x}
    except Exception:
        return set()


def gecmise_kaydet(konu, baslik="", kategori=""):
    os.makedirs(os.path.dirname(GECMIS_YOL), exist_ok=True)
    try:
        v = json.load(open(GECMIS_YOL, encoding="utf-8")) or {}
    except Exception:
        v = {}
    liste = list(v.get("islenen_konular") or [])
    if _norm(konu) not in {_norm(x) for x in liste}:
        liste.append(konu)
    kayitlar = list(v.get("kayitlar") or [])
    kayitlar.append({"konu": konu, "baslik": baslik, "kategori": kategori,
                     "secim_at": datetime.now().isoformat(timespec="seconds")})
    v["islenen_konular"] = liste
    v["kayitlar"] = kayitlar
    v["updated_at"] = datetime.now().isoformat(timespec="seconds")
    json.dump(v, open(GECMIS_YOL, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


def _env_oku():
    env = {}
    try:
        sys.path.insert(0, HERE)
        import instagram_yoneticisi as _ig
        env = _ig.load_env()
    except Exception:
        pass
    for k, v in os.environ.items():
        env.setdefault(k, v)
    return env


def llm_konu_sec(adaylar, env):
    """gemini-3.5-flash-lite -> Groq -> Cerebras ile tek konu + aci sec. Basarisizsa None."""
    liste_metin = "\n".join(
        f"{i + 1}. [{a.get('kategori')}] {a.get('baslik')} | {a.get('ozet', '')[:120]}"
        for i, a in enumerate(adaylar[:15]))
    prompt = (
        "Türkiye gündeminden 8+ dakikalık yatay belgesel için TEK konu seç. "
        "Kriter: bilim/teknoloji/tarih/gizem/psikoloji/uzay; derin merak uyandıran, "
        "6 bölümlük anlatıma uygun, siyasetsiz. Sadece JSON döndür: "
        '{"aday_no": <numara>, "konu": "<kısa konu başlığı>", "aci": "<anlatım açısı 1 cümle>"}'
        f"\nADAYLAR:\n{liste_metin}")
    import requests as _rq

    def _json_ayipla(metin):
        s, e = str(metin).find("{"), str(metin).rfind("}")
        return json.loads(str(metin)[s:e + 1]) if s >= 0 and e > s else {}

    key = (env.get("GEMINI_API_KEY") or "").strip()
    if key:
        try:
            r = _rq.post("https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent",
                         headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                         json={"contents": [{"parts": [{"text": prompt}]}],
                               "generationConfig": {"maxOutputTokens": 300, "temperature": 0.7}}, timeout=120)
            r.raise_for_status()
            return _json_ayipla(r.json()["candidates"][0]["content"]["parts"][0]["text"])
        except Exception as e:
            print(f"  [trend-llm] Gemini atlandi: {e}", flush=True)
    key = (env.get("GROQ_API_KEY") or "").strip()
    if key:
        for model in (env.get("GROQ_MODEL") or "llama-3.3-70b-versatile", "llama-3.1-8b-instant"):
            try:
                r = _rq.post("https://api.groq.com/openai/v1/chat/completions",
                             headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                             json={"model": model, "messages": [{"role": "user", "content": prompt}],
                                   "temperature": 0.7, "max_tokens": 300}, timeout=120)
                r.raise_for_status()
                return _json_ayipla(r.json()["choices"][0]["message"]["content"])
            except Exception as e:
                print(f"  [trend-llm] Groq/{model} atlandi: {e}", flush=True)
    key = (env.get("CEREBRAS_API_KEY") or "").strip()
    if key:
        try:
            r = _rq.post("https://api.cerebras.ai/v1/chat/completions",
                         headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                         json={"model": "llama-3.3-70b",
                               "messages": [{"role": "user", "content": prompt}],
                               "temperature": 0.7, "max_tokens": 300}, timeout=120)
            r.raise_for_status()
            return _json_ayipla(r.json()["choices"][0]["message"]["content"])
        except Exception as e:
            print(f"  [trend-llm] Cerebras atlandi: {e}", flush=True)
    return None


def konu_sec(env=None, kaydet=False):
    """Trend+haber adaylarindan gecmiste olmayan en uygun konuyu secer.

    Donus: {konu, kategori, aci, kaynaklar:[{baslik,link,kaynak}], secim}
    """
    env = env or _env_oku()
    adaylar = adaylari_filtrele(trends_turkiye() + rss_haberler())
    gecmis = gecmis_okunan_konular()
    adaylar = [a for a in adaylar if _norm(a.get("baslik")) not in gecmis]
    if not adaylar:
        raise RuntimeError("Uygun trend adayi bulunamadi (tum kaynaklar/gecmis elendi).")
    secim = llm_konu_sec(adaylar, env) or {}
    secilen = None
    try:
        no = int(secim.get("aday_no") or 0)
        if 1 <= no <= len(adaylar):
            secilen = adaylar[no - 1]
    except Exception:
        secilen = None
    if secilen is None:
        secilen = adaylar[0]
    konu = str(secim.get("konu") or secilen.get("baslik") or "").strip()
    sonuc = {
        "konu": konu,
        "baslik": secilen.get("baslik") or konu,
        "kategori": secilen.get("kategori") or "",
        "aci": str(secim.get("aci") or "").strip(),
        "kaynaklar": [{"baslik": a.get("baslik"), "link": a.get("link"), "kaynak": a.get("kaynak")}
                      for a in adaylar[:5]],
        "secim": "llm" if secim else "puanlama",
    }
    if kaydet:
        gecmise_kaydet(konu, sonuc["baslik"], sonuc["kategori"])
    return sonuc


def main(argv=None):
    ap = argparse.ArgumentParser(description="Turkiye trend belgesel konu secimi")
    ap.add_argument("--adaylar", action="store_true", help="Sadece aday listesini yazdir")
    args = ap.parse_args(argv)
    if args.adaylar:
        adaylar = adaylari_filtrele(trends_turkiye() + rss_haberler())
        for i, a in enumerate(adaylar[:20], 1):
            print(f"{i}. [{a.get('kategori')} puan={a.get('puan')}] {a.get('baslik')} ({a.get('kaynak')})")
        return 0
    sonuc = konu_sec(kaydet=True)
    print(json.dumps(sonuc, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
