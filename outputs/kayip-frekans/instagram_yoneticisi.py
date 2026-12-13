# -*- coding: utf-8 -*-
"""
Instagram A/B topluluk yoneticisi - Seri 1 Bolum 1 ("03:14 Isimsiz Kutu")

Yorumlari (txt/csv/json satirlari) okur, A/B oylarini sayar,
kullanici basina tek oy (fikir degistirirse guncellenir) tutar,
hikaye_durumu.json'u gunceller ve her yorumcuya Mert agzindan
yanit taslaklari uretir.

Kullanim:
  python instagram_yoneticisi.py --yorumlar yorumlar.txt
  python instagram_yoneticisi.py --yorumlar yorumlar.txt --kapat
  python instagram_yoneticisi.py --durum
  python instagram_yoneticisi.py --canli-test   # .env -> Graph API baglanti testi (salt okunur)
  python instagram_yoneticisi.py --canli-isle [--kapat]  # en yeni gonderinin yorumlarini cek + oyla

Desteklenen satir bicimleri:
  @kullanici: A            |  @kullanici A actim
  kullanici,A              |  {"user":"ali","text":"B pencereden at"}
  A                        |  🅰️ kutuyu hemen aç!
Oy kurali: tek basina A/B tokeni, 🅰/🅱 emojisi, "A sikki/B sikki",
"A mi/B mi" veya acik anahtar cumleler (kutuyu ac -> A, pencereden at / polisi ara -> B).
Belirsiz satirlar oy sayilmaz, "gecersiz" olarak islenir.
"""
import argparse
import csv
import io
import json
import os
import random
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(BASE, "hikaye_durumu.json")
YANIT_PATH = os.path.join(BASE, "yanitlar.txt")
DUYURU_PATH = os.path.join(BASE, "bolum2_duyuru.txt")

A_KEYWORDS = ["kutuyu aç", "hemen aç", "aç ve bak", "aç gitsin", "a şıkkı", "a sikki",
              "a olsun", "a diyelim", "a'ya", "a ya"]
B_KEYWORDS = ["pencereden at", "polisi ara", "polis ara", "at gitsin", "b şıkkı", "b sikki",
              "b olsun", "b diyelim", "b'ye", "b ye"]

MERT_YANIT_A = [
    "🔥 Cesaret! Ama kutudaki tıkırtı hâlâ kulaklarımda... Kararın not edildi. Bölüm 2'de sonuç senin elinde!",
    "A dedin... Biliyorum, ben de dayanamıyorum. Ama içinden ne çıkarsa bedeli varmış!",
    "İşte benim kitlem! 🅰️ Ama unutma, 'sakın ışığı açmadan açma' demişlerdi...",
]
MERT_YANIT_B = [
    "🅱️ Sağduyu kazandı belki de. Polis gelene kadar kutunun başına nöbet tutuyorum!",
    "B dedin, haklısın galiba... Nereden geldiğini kimse bilmiyor. Polis cevap versin istiyorum.",
    "Pencereden atmak mı? Tıkırtıyı bir duysan... Belki de en doğrusu bu. Not aldım!",
]
MERT_YANIT_GECERSIZ = [
    "Yorumunu gördüm ama A mı B mi net anlayamadım 👀 Sadece A veya B yazarsan oyun işler!",
    "Kararsız mı kaldın? Ben de öyleyim... Bir harf yaz yeter: A ya da B.",
]


def load_state():
    with open(STATE_PATH, encoding="utf-8") as f:
        return json.load(f)


def save_state(state, action):
    state["son_islem"] = action
    state["son_guncelleme"] = datetime.now().isoformat(timespec="seconds")
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def parse_line(raw):
    """Satirdan (kullanici, metin) cikar. Bicimi tutmazsa (konukN, satir) doner."""
    line = raw.strip()
    if not line:
        return None
    # JSON: {"user": "...", "text": "..."} / {"username":..., "comment":...}
    if line.startswith("{"):
        try:
            obj = json.loads(line)
            user = obj.get("user") or obj.get("username") or obj.get("kullanici") or "konuk"
            text = obj.get("text") or obj.get("comment") or obj.get("yorum") or ""
            return str(user).lstrip("@"), str(text)
        except Exception:
            pass
    # CSV: kullanici,metin  (virgullu metin korunur)
    if "," in line and not line.startswith("@"):
        user, _, text = line.partition(",")
        if text.strip() and " " not in user.strip():
            return user.strip().lstrip("@"), text.strip()
    # @kullanici: metin  |  @kullanici metin
    m = re.match(r"@?([\w.\-]+)\s*[:\-]?\s+(.*)$", line)
    if m and m.group(1).lower() not in ("a", "b"):
        return m.group(1), m.group(2)
    if line.startswith("@"):
        m2 = re.match(r"@([\w.\-]+)\s*[:\-]?\s*(.*)$", line)
        if m2:
            return m2.group(1), m2.group(2)
    return "konuk", line


def detect_vote(text):
    """Metinden A/B oyu cikar; belirsizse None."""
    t = text.lower()
    if "🅰" in text or "🇦" in text:
        return "A"
    if "🅱" in text or "🇧" in text:
        return "B"
    a_hit = any(k in t for k in A_KEYWORDS)
    b_hit = any(k in t for k in B_KEYWORDS)
    if a_hit and not b_hit:
        return "A"
    if b_hit and not a_hit:
        return "B"
    if a_hit and b_hit:
        return None  # celiskili
    # tek basina A/B tokeni (noktalama sinirlanabilir)
    tokens = re.findall(r"[A-Za-zÇÖÜĞŞİı]+", text.upper())
    votes = [tok for tok in tokens if tok in ("A", "B")]
    if len(votes) == 1:
        return votes[0]
    if "A MI" in text.upper() and "B MI" not in text.upper():
        return "A"
    if "B MI" in text.upper() and "A MI" not in text.upper():
        return "B"
    return None


def read_comments(path):
    with open(path, encoding="utf-8-sig") as f:
        content = f.read()
    rows = []
    # .csv uzantiliysa csv okuyucu kullan (baslik satiri olabilir)
    if path.lower().endswith(".csv"):
        rdr = csv.reader(io.StringIO(content))
        for r in rdr:
            if not r:
                continue
            if len(r) >= 2 and r[0].strip().lower() in ("kullanici", "user", "username"):
                continue
            rows.append(",".join(r))
        return rows
    return [ln for ln in content.splitlines() if ln.strip()]


LAST_REPLIES = []


def process(path, kapat=False):
    global LAST_REPLIES
    state = load_state()
    if state.get("durum") == "oylama_kapandi":
        print("UYARI: Oylama zaten kapandi. Yeni oy islenmiyor (once durumu sifirlayin).")
        LAST_REPLIES = []
        return state
    lines = read_comments(path)
    replies = []
    rng = random.Random(42)
    for raw in lines:
        parsed = parse_line(raw)
        if not parsed:
            continue
        user, text = parsed
        vote = detect_vote(text)
        state["toplam_yorum"] += 1
        if vote is None:
            state["gecersiz_sayisi"] += 1
            replies.append(f"@{user} -> {rng.choice(MERT_YANIT_GECERSIZ)}")
            continue
        prev = state["kullanici_oylari"].get(user)
        if prev == vote:
            replies.append(f"@{user} -> Oyun zaten {vote} yönünde sayıldı, tekrarına gerek yok 👍")
            continue
        if prev:
            state["oylar"][prev] -= 1
            note = f"(önceki oy: {prev} -> yeni oy: {vote})"
        else:
            note = ""
        state["oylar"][vote] += 1
        state["kullanici_oylari"][user] = vote
        pool = MERT_YANIT_A if vote == "A" else MERT_YANIT_B
        replies.append(f"@{user} -> {rng.choice(pool)} {note}".strip())

    with open(YANIT_PATH, "a", encoding="utf-8") as f:
        f.write(f"\n### {datetime.now():%Y-%m-%d %H:%M:%S} - {os.path.basename(path)}\n")
        f.write("\n".join(replies) + "\n")

    if kapat:
        close_vote(state)
    save_state(state, "kapat" if kapat else "oy_isle")
    print_report(state)
    LAST_REPLIES = list(replies)
    return state


def close_vote(state):
    a, b = state["oylar"]["A"], state["oylar"]["B"]
    if a == b:
        state["kazanan"] = None
        kazanan_metni = "BERABERE - Teknik direktör (yani Mert) kararı uzatmaya bıraktı!"
    elif a > b:
        state["kazanan"] = "A"
        kazanan_metni = "A kazandı: Kutuyu hemen aç!"
    else:
        state["kazanan"] = "B"
        kazanan_metni = "B kazandı: Kutuyu pencereden at ve polisi ara!"
    state["durum"] = "oylama_kapandi"
    branch = state["bolum2_dallari"].get(state["kazanan"] or "", "")
    duyuru = (
        f"BÖLÜM 1 OYLAMA SONUCU\n{kazanan_metni}\n"
        f"Oylar -> A: {a} | B: {b}\n\n"
        f"BÖLÜM 2 BAŞLIYOR:\n{branch}\n\n"
        "Yorumlara yaz, hikâyeyi sen yönlendir! 🌙📦"
    )
    with open(DUYURU_PATH, "w", encoding="utf-8") as f:
        f.write(duyuru + "\n")
    print("Duyuru yazildi:", DUYURU_PATH)


def print_report(state):
    a, b = state["oylar"]["A"], state["oylar"]["B"]
    top = a + b
    pa = (100 * a / top) if top else 0.0
    pb = (100 * b / top) if top else 0.0
    print("=" * 52)
    print(f"Bölüm {state['bolum']}: {state['bolum_adi']} | Durum: {state['durum']}")
    print(f"  A - {state['secenekler']['A']}")
    print(f"  B - {state['secenekler']['B']}")
    print("-" * 52)
    print(f"  🅰 A oyu: {a} (%{pa:.1f})")
    print(f"  🅱 B oyu: {b} (%{pb:.1f})")
    print(f"  Toplam yorum: {state['toplam_yorum']} | Geçersiz: {state['gecersiz_sayisi']}")
    if state.get("kazanan"):
        print(f"  Kazanan: {state['kazanan']}")
    elif a > b:
        print("  Lider: A")
    elif b > a:
        print("  Lider: B")
    else:
        print("  Lider: henüz yok (berabere/oy yok)")
    print("=" * 52)


# ---------------- canli Graph API (.env -> gercek anahtar isimleri) ----------------
# Kullanici .env icine kendi isimleriyle yazabilir; rol, aday isim listesi +
# alt-string siniflandirmasiyla bulunur (or. IG_ACCESS_TOKEN, INSTAGRAM_TOKEN,
# META_TOKEN, FB_IG_USER_ID ...). Ortam degiskeni dosyadakini ezer.
ROLE_CANDIDATES = {
    "access_token": ["IG_ACCESS_TOKEN", "INSTAGRAM_ACCESS_TOKEN", "INSTAGRAM_TOKEN", "IG_TOKEN",
                     "META_ACCESS_TOKEN", "META_TOKEN", "FB_ACCESS_TOKEN", "FACEBOOK_ACCESS_TOKEN",
                     "IG_API_TOKEN", "INSTAGRAM_API_TOKEN", "ACCESS_TOKEN"],
    "ig_user_id": ["IG_USER_ID", "INSTAGRAM_USER_ID", "IG_ID", "INSTAGRAM_ID", "INSTAGRAM_ACCOUNT_ID",
                   "IG_ACCOUNT_ID", "INSTAGRAM_BUSINESS_ID", "META_IG_USER_ID"],
    "page_id": ["FB_PAGE_ID", "PAGE_ID", "FACEBOOK_PAGE_ID", "META_PAGE_ID", "IG_PAGE_ID"],
    "app_id": ["META_APP_ID", "IG_APP_ID", "FB_APP_ID", "FACEBOOK_APP_ID", "APP_ID"],
    "app_secret": ["META_APP_SECRET", "IG_APP_SECRET", "FB_APP_SECRET", "FACEBOOK_APP_SECRET", "APP_SECRET"],
    "api_version": ["IG_API_VERSION", "INSTAGRAM_API_VERSION", "GRAPH_API_VERSION", "META_API_VERSION", "FB_API_VERSION"],
}


def load_env():
    """Script klasorunden yukari + calisma dizininde .env ara; KEY=VAL sozlugu dondur."""
    env = {}
    starts = [BASE, os.getcwd()]
    seen = set()
    for start in starts:
        d = os.path.abspath(start)
        for _ in range(6):
            p = os.path.join(d, ".env")
            if p not in seen and os.path.exists(p):
                seen.add(p)
                for line in open(p, encoding="utf-8"):
                    m = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$", line)
                    if m:
                        v = m.group(2).strip().strip('"').strip("'")
                        env[m.group(1)] = v
                break
            d = os.path.dirname(d)
    for k, v in os.environ.items():  # gercek ortam degiskeni dosyayi ezer
        if k not in env:
            env[k] = v
    return env


def ig_config(env):
    cfg, found = {}, {}
    upper = {k.upper(): k for k in env}
    for role, cands in ROLE_CANDIDATES.items():
        var = next((c for c in cands if c in upper), None)
        if var is None:  # alt-string siniflandirma: IG_/INSTAGRAM/META/FACEBOOK icerenler
            for uk, orig in upper.items():
                is_ig = ("INSTAGRAM" in uk or uk.startswith("IG_") or "META_" in uk or "FACEBOOK" in uk)
                if not is_ig:
                    continue
                if role == "access_token" and "TOKEN" in uk:
                    var = orig
                    break
                if role == "ig_user_id" and ("USER" in uk or uk.endswith("_ID")) and "APP" not in uk and "PAGE" not in uk:
                    var = orig
                    break
                if role == "page_id" and "PAGE" in uk:
                    var = orig
                    break
                if role == "app_id" and "APP" in uk and "SECRET" not in uk:
                    var = orig
                    break
                if role == "app_secret" and "APP" in uk and "SECRET" in uk:
                    var = orig
                    break
                if role == "api_version" and "VERSION" in uk:
                    var = orig
                    break
        if var:
            found[role] = var
            cfg[role] = env[var]
    cfg["api_version"] = cfg.get("api_version") or "v21.0"
    cfg["_found"] = found
    return cfg


def mask(v):
    if not v:
        return "-"
    return v[:4] + "…(len=" + str(len(v)) + ")"


def graph_get(cfg, path, params=None):
    ver = cfg.get("api_version") or "v21.0"
    url = f"https://graph.facebook.com/{ver}/{path.lstrip('/')}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {cfg['access_token']}",
        "Accept": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            msg = json.loads(body).get("error", {}).get("message", body[:300])
        except Exception:
            msg = body[:300]
        raise RuntimeError(f"HTTP {e.code}: {msg}") from None


def live_fetch(cfg):
    """(kullanici_bilgisi, en_yeni_medya, [(user,text),...]) dondurur. Salt okunur."""
    user_id = cfg.get("ig_user_id") or cfg.get("page_id")
    if user_id:
        # ID bir Facebook Page ise bagli IG isletme hesabini coz (yoksa oldugu gibi birak)
        try:
            node = graph_get(cfg, user_id, {"fields": "instagram_business_account{id,username}"})
            igacc = (node.get("instagram_business_account") or {}).get("id")
            if igacc and igacc != user_id:
                print(f"  Page {user_id} -> bagli IG hesabi {igacc} kullaniliyor")
                user_id = igacc
        except Exception:
            pass
    if not user_id:
        raise RuntimeError("ig_user_id bulunamadi (.env'de IG_USER_ID benzeri bir degisken gerekli)")
    me = graph_get(cfg, user_id, {"fields": "id,username,media_count,name"})
    media = graph_get(cfg, f"{user_id}/media", {"fields": "id,caption,comments_count,timestamp,permalink", "limit": 5})
    items = media.get("data") or []
    if not items:
        return me, None, []
    latest = items[0]
    comments, url_path, params = [], f"{latest['id']}/comments", {"fields": "id,text,username,timestamp,replies{id,username,text}", "limit": 100}
    for _ in range(3):
        page = graph_get(cfg, url_path, params)
        for c in page.get("data") or []:
            comments.append((c.get("username") or "konuk", (c.get("text") or "").replace("\n", " ")))
        nxt = (page.get("paging") or {}).get("next")
        if not nxt:
            break
        url_path, params = nxt.split("graph.facebook.com/", 1)[1].split("?", 1)[0], {}
        # paging.next tam URL; dogrudan cek
        req = urllib.request.Request(nxt, headers={"Authorization": f"Bearer {cfg['access_token']}"})
        with urllib.request.urlopen(req, timeout=60) as r:
            page = json.loads(r.read())
        for c in page.get("data") or []:
            comments.append((c.get("username") or "konuk", (c.get("text") or "").replace("\n", " ")))
        break
    return me, latest, comments


def fetch_media_comments(cfg, media_id):
    """Belirli bir medyanin yorumlarini id'leriyle dondurur."""
    out, path, params = [], f"{media_id}/comments", {"fields": "id,text,username,timestamp,replies{id,username,text}", "limit": 100}
    for _ in range(5):
        if path.startswith("http"):
            req = urllib.request.Request(path, headers={"Authorization": f"Bearer {cfg['access_token']}"})
            with urllib.request.urlopen(req, timeout=60) as r:
                page = json.loads(r.read())
        else:
            page = graph_get(cfg, path, params)
        for c in page.get("data") or []:
            out.append({"id": c.get("id"), "user": (c.get("username") or "konuk").lstrip("@"),
                        "text": (c.get("text") or "").replace("\n", " "), "media_id": media_id,
                        "replies": [{"id": str(r.get("id") or ""), "user": (r.get("username") or "konuk").lstrip("@"),
                                     "text": r.get("text") or ""} for r in ((c.get("replies") or {}).get("data") or [])]})
        nxt = (page.get("paging") or {}).get("next")
        if not nxt:
            break
        path, params = nxt, {}
    return out


def fetch_latest_comments(cfg):
    """En yeni medyanin yorumlarini id'leriyle dondurur: (medya_dict, [{id,user,text}])"""
    user_id = cfg.get("ig_user_id") or cfg.get("page_id")
    if user_id:
        try:
            node = graph_get(cfg, user_id, {"fields": "instagram_business_account{id,username}"})
            igacc = (node.get("instagram_business_account") or {}).get("id")
            if igacc and igacc != user_id:
                user_id = igacc
        except Exception:
            pass
    if not user_id:
        raise RuntimeError("ig_user_id bulunamadi (.env IG_USER_ID gerekli)")
    media = graph_get(cfg, f"{user_id}/media",
                      {"fields": "id,caption,comments_count,timestamp,permalink", "limit": 5})
    items = media.get("data") or []
    if not items:
        return None, []
    latest = items[0]
    out, path, params = [], f"{latest['id']}/comments", {"fields": "id,text,username,timestamp,replies{id,username,text}", "limit": 100}
    for _ in range(5):
        if path.startswith("http"):
            req = urllib.request.Request(path, headers={"Authorization": f"Bearer {cfg['access_token']}"})
            with urllib.request.urlopen(req, timeout=60) as r:
                page = json.loads(r.read())
        else:
            page = graph_get(cfg, path, params)
        for c in page.get("data") or []:
            out.append({"id": c.get("id"), "user": (c.get("username") or "konuk").lstrip("@"),
                        "text": (c.get("text") or "").replace("\n", " "), "media_id": latest["id"],
                        "replies": [{"id": str(r.get("id") or ""), "user": (r.get("username") or "konuk").lstrip("@"),
                                     "text": r.get("text") or ""} for r in ((c.get("replies") or {}).get("data") or [])]})
        nxt = (page.get("paging") or {}).get("next")
        if not nxt:
            break
        path, params = nxt, {}
    return latest, out


def comment_reply(cfg, comment_id, message):
    """Graph API ile yoruma yanit gonderir (POST /{comment-id}/replies)."""
    return graph_post(cfg, f"{comment_id}/replies", {"message": message})


def cmd_canli_test():
    env = load_env()
    cfg = ig_config(env)
    ig_vars = sorted(k for k in env if ("INSTAGRAM" in k.upper() or k.upper().startswith("IG_")
                                        or k.upper().startswith("META_") or "FACEBOOK" in k.upper()))
    print("=" * 60)
    print("CANLI TEST: .env -> Instagram Graph API")
    print(f"  .env degisken sayisi: {len(env)} | IG iliskili gorunen: {ig_vars if ig_vars else 'YOK'}")
    for role in ("access_token", "ig_user_id", "page_id", "app_id", "app_secret", "api_version"):
        var = cfg["_found"].get(role, "-")
        print(f"  {role:12s} <- {var} = {mask(cfg.get(role)) if role!='api_version' else cfg.get(role)}")
    if not cfg.get("access_token"):
        print("\nSONUC: BASARISIZ - access_token bulunamadi.")
        print("Koke ornek (kendi isimlerinle de yazabilirsin, roller otomatik bulunur):")
        print("  IG_ACCESS_TOKEN=...  IG_USER_ID=...  IG_API_VERSION=v21.0")
        return 1
    try:
        me, latest, comments = live_fetch(cfg)
    except Exception as e:
        print(f"\nSONUC: BASARISIZ - {str(e)[:400]}")
        return 1
    print(f"\n  Kullanici: @{me.get('username')} (id={me.get('id')}, tip={me.get('account_type')}, medya={me.get('media_count')})")
    if latest:
        print(f"  En yeni medya: id={latest.get('id')} yorum_toplam={latest.get('comments_count')} permalink={latest.get('permalink')}")
    print(f"  Cekilen yorum: {len(comments)}")
    tally = Counter()
    for user, text in comments:
        v = detect_vote(text)
        tally[v or "gecersiz"] += 1
    print(f"  Oy dagilimi (dry-run): A={tally.get('A',0)} B={tally.get('B',0)} gecersiz={tally.get('gecersiz',0)}")
    print("\nSONUC: BAGLANTI BASARILI ✓ (salt okunur test; durum degistirilmedi)")
    print("Gercek oy isleme: python instagram_yoneticisi.py --canli-isle")
    return 0


def cmd_canli_isle(kapat=False):
    env = load_env()
    cfg = ig_config(env)
    if not cfg.get("access_token"):
        print("HATA: access_token yok (.env'de IG_ACCESS_TOKEN benzeri bir degisken gerekli).")
        return 1
    me, latest, comments = live_fetch(cfg)
    if not latest:
        print("HATA: Medya bulunamadi.")
        return 1
    tmp = os.path.join(BASE, "canli_yorumlar.txt")
    with open(tmp, "w", encoding="utf-8") as f:
        for user, text in comments:
            f.write(f"@{user}: {text}\n")
    print(f"Canli yorumlar yazildi: {tmp} ({len(comments)} yorum, medya {latest.get('id')})")
    process(tmp, kapat=kapat)
    return 0


# ---------------- kapak (thumbnail) uretimi + yukleme + canli yayin ----------------
def _kapak_font(sz, bold=True):
    from PIL import ImageFont
    cands = [
        os.path.join(BASE, "assets", "fonts", "Montserrat-ExtraBold.ttf" if bold else "Montserrat-Bold.ttf"),
        os.path.join(BASE, "assets", "fonts", "Montserrat-Bold.ttf"),
        r"C:\Windows\Fonts\arialbd.ttf",
    ]
    for c in cands:
        if os.path.exists(c):
            return ImageFont.truetype(c, sz)
    return ImageFont.load_default()


def _fit_font(draw, text, max_w, start, bold=True):
    sz = start
    f = _kapak_font(sz, bold)
    while sz > 40 and draw.textlength(text, font=f) > max_w:
        sz -= 4
        f = _kapak_font(sz, bold)
    return f, sz


def _default_kapak_kaynak():
    for cand in [os.path.join(BASE, "qc", "t015.4.png"), os.path.join(BASE, "qc", "kapak_kaynak.jpg"),
                 os.path.join(BASE, "kapak_kaynak.jpg")]:
        if os.path.exists(cand):
            return cand
    import glob as _g
    hits = sorted(_g.glob(os.path.join(BASE, "qc", "t*.png")))
    return hits[-1] if hits else None


def kapak_olustur(seri_no=1, bolum_no=1, baslik="GELECEKTEN ANONS MU?", kaynak=None, cikis=None, seri_adi=None):
    """1080x1920 kapak.jpg: dramatik sahne + ust rozet (SERİ x • BÖLÜM y) + ortada vurucu baslik."""
    from PIL import Image, ImageDraw, ImageFilter
    kaynak = kaynak or _default_kapak_kaynak()
    if not kaynak or not os.path.exists(kaynak):
        raise FileNotFoundError("Kapak kaynagi bulunamadi (qc/t015.4.png veya --kaynak gerekli): " + str(kaynak))
    im = Image.open(kaynak).convert("RGB")
    # 1080x1920 cover-crop (ortali)
    scale = max(1080 / im.width, 1920 / im.height)
    nw, nh = int(im.width * scale + .5), int(im.height * scale + .5)
    im = im.resize((nw, nh), Image.LANCZOS)
    x0, y0 = (nw - 1080) // 2, (nh - 1920) // 2
    im = im.crop((x0, y0, x0 + 1080, y0 + 1920)).convert("RGBA")
    # kontrast bantlari: ust (rozet) + alt yumusak karartma, merkezde hafif vinyet
    ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    for i in range(400):
        a = int(218 * (1 - i / 400))
        od.line([(0, 240 + i), (1080, 240 + i)], fill=(4, 6, 12, a))
    # kaynak karenin kendi basligini orten yumusak kusak (rozet alani)
    od.rounded_rectangle([60, 252, 1020, 382], radius=40, fill=(4, 6, 12, 165))
    for i in range(420):
        a = int(170 * (i / 420))
        od.line([(0, 1920 - 420 + i), (1080, 1920 - 420 + i)], fill=(4, 6, 12, a))
    im.alpha_composite(ov)
    # kaynak karenin kendi basligini tamamen orten bulanik opak kusak
    band = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(band).rounded_rectangle([16, 242, 1064, 412], radius=38, fill=(4, 6, 12, 255))
    im.alpha_composite(band.filter(ImageFilter.GaussianBlur(6)))
    d = ImageDraw.Draw(im, "RGBA")
    # --- ust guvenli bolge rozeti: SERİ {x} • BÖLÜM {y} (y=272..338, >250px) ---
    badge = f"{seri_adi} • BÖLÜM {bolum_no}" if seri_adi else f"SERİ {seri_no} • BÖLÜM {bolum_no}"
    bf = _kapak_font(42, bold=False)
    bw_ = d.textlength(badge, font=bf) + 64
    bx0, by0, bx1, by1 = (1080 - bw_) // 2, 272, (1080 + bw_) // 2, 340
    d.rounded_rectangle([bx0 + 5, by0 + 7, bx1 + 5, by1 + 7], radius=34, fill=(0, 0, 0, 140))
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=34, fill=(10, 12, 18, 205), outline=(255, 214, 10, 255), width=4)
    d.text((540, by0 + 36), badge, fill=(255, 255, 255, 255), font=bf, anchor="mm")
    # --- merkez vurucu baslik (2 satir, siyah golge + stroke) ---
    words = baslik.split()
    best = None
    for cut in range(1, len(words)):
        for cand in ([" ".join(words[:cut]), " ".join(words[cut:])],):
            fnt, sz = _fit_font(d, max(cand, key=len), 920, 168, bold=True)
            wmax = max(d.textlength(x, font=fnt) for x in cand)
            score = (wmax, -sz)
            if best is None or score < best[0]:
                best = (score, cand, fnt, sz)
    if best is None:
        fnt, sz = _fit_font(d, baslik, 920, 168, bold=True)
        lines = [baslik]
    else:
        _s, lines, fnt, sz = best
    lh = int(sz * 1.12)
    block_h = lh * len(lines)
    cy = 1015 - block_h // 2 + lh // 2  # merkezden hafif asagi: gozler/mimik acikta kalir
    # golge katmani (blur'lu, kalin siyah)
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    for i, ln in enumerate(lines):
        sd.text((540 + 10, cy + i * lh + 14), ln, fill=(0, 0, 0, 215), font=fnt, anchor="mm",
                stroke_width=max(8, sz // 8), stroke_fill=(0, 0, 0, 215))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(7)))
    d = ImageDraw.Draw(im, "RGBA")
    for i, ln in enumerate(lines):
        d.text((540, cy + i * lh), ln, fill=(255, 255, 255, 255), font=fnt, anchor="mm",
               stroke_width=max(6, sz // 10), stroke_fill=(8, 10, 16, 255))
    cikis = cikis or os.path.join(BASE, "kapak.jpg")
    im.convert("RGB").save(cikis, quality=92)
    print("KAPAK:", cikis, im.size)
    return cikis


def _multipart_post(url, fields, file_path, file_field="file"):
    import mimetypes, uuid
    boundary = "----bolum1" + uuid.uuid4().hex
    body = b""
    for k, v in fields.items():
        body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
    mime = mimetypes.guess_type(file_path)[0] or "application/octet-stream"
    data = open(file_path, "rb").read()
    body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; "
             f"filename=\"{os.path.basename(file_path)}\"\r\nContent-Type: {mime}\r\n\r\n").encode() + data + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "User-Agent": "Mozilla/5.0 bolum1-studio/1.0",
    }, method="POST")
    with urllib.request.urlopen(req, timeout=600) as r:
        return r.read().decode("utf-8", "replace").strip()


def _render_base_url():
    """Render public adresi: env varsa o, yoksa servis adindan onrender.com adresi."""
    _u = (os.environ.get("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
    if _u:
        return _u
    _ad = (os.environ.get("RENDER_SERVICE_NAME") or "").strip()
    if _ad:
        return f"https://{_ad}.onrender.com"
    return "https://twodstudyo-vm.onrender.com"


def _gh_repo_ve_token():
    token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    repo = (os.environ.get("GITHUB_REPOSITORY") or "").strip()
    if repo.count("/") == 1 and token:
        return repo, token
    if not token:
        return None
    try:
        import shutil as _sh
        import subprocess as _sp
        _git = _sh.which("git")
        if _git:
            _r = _sp.run([_git, "remote", "get-url", "origin"], cwd=BASE,
                         capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            import re as _re2
            _m = _re2.search(r"github\.com[:/]([^/\s]+/[^/\s.]+)", _r.stdout or "")
            if _m:
                return _m.group(1), token
    except Exception:
        pass
    return None


def _githuba_yukle(dosya_yolu, repo, token):
    """Dosyayi depodaki data/media_tmp/ altina yazar; ham (raw) URL dondurur."""
    import base64 as _b64
    ad = os.path.basename(dosya_yolu)
    path = f"data/media_tmp/{ad}"
    branch = (os.environ.get("GITHUB_REF_NAME") or "main").strip() or "main"
    api = f"https://api.github.com/repos/{repo}/contents/{path}"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
               "User-Agent": "Mozilla/5.0 bolum1-studio/1.0"}
    sha = None
    try:
        req = urllib.request.Request(f"{api}?ref={branch}", headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=60) as r:
            sha = json.loads(r.read()).get("sha")
    except Exception:
        pass
    body = {"message": f"otomat: gecici medya {ad}",
            "content": _b64.b64encode(open(dosya_yolu, "rb").read()).decode("utf-8"),
            "branch": branch}
    if sha:
        body["sha"] = sha
    req = urllib.request.Request(api, data=json.dumps(body).encode("utf-8"), headers=headers, method="PUT")
    with urllib.request.urlopen(req, timeout=300) as r:
        json.loads(r.read())
    return f"https://raw.githubusercontent.com/{repo}/{branch}/{path}"


def gecici_https_yukle(dosya_yolu, dene=("selfhost", "0x0.st", "catbox")):
    """Medyayi herkese acik URL'e cevirir: once kendi altyapi (Render/GitHub medya klasoru), sonra gecici hostlar."""
    errs = []
    for host in dene:
        try:
            if host == "selfhost":
                _base = _render_base_url()
                _ad = os.path.basename(dosya_yolu)
                if _base and os.path.exists(dosya_yolu):
                    _url = f"{_base}/media/{_ad}"
                    if os.environ.get("RENDER") or os.environ.get("RENDER_EXTERNAL_URL"):
                        print(f"YUKLENDI (selfhost-Render): {_url}")
                        return _url
                    # Yerelden: Render ucu gercekten erisilebilir mi dogrula (degilse GitHub fallback)
                    try:
                        _req = urllib.request.Request(_url, headers={"Range": "bytes=0-0"})
                        with urllib.request.urlopen(_req, timeout=15) as _r:
                            if _r.status in (200, 206):
                                print(f"YUKLENDI (selfhost-Render): {_url}")
                                return _url
                    except Exception:
                        pass
                _rt = _gh_repo_ve_token()
                if _rt:
                    _url = _githuba_yukle(dosya_yolu, _rt[0], _rt[1])
                    if _url:
                        print(f"YUKLENDI (github-media): {_url}")
                        return _url
                errs.append("selfhost: RENDER/GITHUB_TOKEN erisimi yok veya GitHub yukleme basarisiz")
                continue
            if host == "0x0.st":
                txt = _multipart_post("https://0x0.st", {}, dosya_yolu, "file")
            else:
                txt = _multipart_post("https://catbox.moe/user/api.php",
                                      {"reqtype": "fileupload"}, dosya_yolu, "fileToUpload")
            url = txt.splitlines()[0].strip() if txt else ""
            if url.startswith("https://"):
                print(f"YUKLENDI ({host}): {url}")
                return url
            errs.append(f"{host}: gecersiz yanit {txt[:120]!r}")
        except Exception as e:
            errs.append(f"{host}: {e}")
    raise RuntimeError("Gecici yukleme basarisiz:\n  " + "\n  ".join(errs))

def graph_post(cfg, path, params):
    ver = cfg.get("api_version") or "v21.0"
    url = f"https://graph.facebook.com/{ver}/{path.lstrip('/')}"
    body = urllib.parse.urlencode({**params, "access_token": cfg["access_token"]}).encode()
    req = urllib.request.Request(url, data=body, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        b = e.read().decode("utf-8", "replace")
        try:
            msg = json.loads(b).get("error", {}).get("message", b[:300])
        except Exception:
            msg = b[:300]
        raise RuntimeError(f"HTTP {e.code}: {msg}") from None


def reels_yayinla(cfg, video_url, kapak_url, caption):
    """Graph API: REELS container (cover_url ile) -> durum bekle -> publish. Sonuc dict dondurur."""
    ig = cfg.get("ig_user_id")
    if not ig:
        raise RuntimeError("ig_user_id yok (.env IG_USER_ID)")
    creation = graph_post(cfg, f"{ig}/media", {
        "media_type": "REELS", "video_url": video_url, "caption": caption, "cover_url": kapak_url,
    })
    cid = creation.get("id")
    if not cid:
        raise RuntimeError(f"Container olusmadi: {creation}")
    import time as _time
    # Meta buyuk Reels'leri yavas isler: 60 deneme x 10 sn = 10 dk tavan, gecici graph hatalari toleransli.
    for _deneme in range(60):
        try:
            st = graph_get(cfg, cid, {"fields": "status_code"})
        except Exception as _e:
            print(f"  container {cid} durum sorgu hatasi ({_e}); tekrar deneniyor...")
            _time.sleep(10)
            continue
        code = st.get("status_code")
        print(f"  container {cid} durum: {code}")
        if code == "FINISHED":
            break
        if code == "ERROR":
            raise RuntimeError(f"Container hata: {st}")
        _time.sleep(10)
    else:
        raise RuntimeError("Container zaman asimi (FINISHED olmadi)")
    pub = graph_post(cfg, f"{ig}/media_publish", {"creation_id": cid})
    print("YAYINLANDI:", pub)
    return pub


# ---------------- merkezi cift-yayin kilidi (ascilamaz, en basta) ----------------
def _kilit_hikaye_yolu():
    return os.path.join(BASE, "hikaye_durumu.json")


def _kilit_gecmis_yolu():
    _kok = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(_kok, "data", "yayin_gecmisi.json")


def _kilit_son_bolum():
    import json as _j
    _son = 0
    try:
        _hd = _j.load(open(_kilit_hikaye_yolu(), encoding="utf-8"))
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


def _kilit_gecmis_oku():
    import json as _j
    try:
        _v = _j.load(open(_kilit_gecmis_yolu(), encoding="utf-8"))
        return _v if isinstance(_v, list) else []
    except Exception:
        return []


def _kilit_kontrol(video_dosyasi=None, baslik="", bolum_no=None):
    """Bolum hikayede yayinlanmis veya son 24 saatte ayni platformda yuklenmisse kilit sozlugu doner."""
    import re as _re
    from datetime import datetime as _dt, timezone as _tz
    _ep = 0
    try:
        _ep = int(bolum_no or 0)
    except Exception:
        _ep = 0
    if not _ep:
        for _m in (os.path.basename(str(video_dosyasi or "")), str(baslik or "")):
            _mm = _re.search(r"(?i)bolum[-_ ]?(\d+)", _m) or _re.search(r"(?i)bölüm\s*(\d+)", _m)
            if _mm:
                _ep = int(_mm.group(1))
                break
    _son = _kilit_son_bolum()
    if _ep and _son and _ep <= _son:
        return {"durum": "kilitli", "dry_run": False,
                "neden": f"Zaten yayinlandi - kilitli (bolum {_ep} <= son_yayinlanan_bolum {_son})",
                "bolum_no": _ep}
    _now = _dt.now(_tz.utc)
    _bn = " ".join(str(baslik or "").lower().split())
    for _e in _kilit_gecmis_oku():
        if not isinstance(_e, dict) or str(_e.get("platform") or "") != "instagram":
            continue
        try:
            _t = _dt.fromisoformat(str(_e.get("yukleme_at") or "").replace("Z", "+00:00"))
            if _t.tzinfo is None:
                _t = _t.replace(tzinfo=_tz.utc)
        except Exception:
            continue
        if (_now - _t).total_seconds() > 24 * 3600:
            continue
        if (_ep and _e.get("bolum_no") is not None and int(_e["bolum_no"]) == _ep) or \
                (_bn and " ".join(str(_e.get("baslik") or "").lower().split()) == _bn):
            return {"durum": "kilitli", "dry_run": False,
                    "neden": f"Zaten yayinlandi - kilitli (son 24 saatte yuklendi: {_e.get('baslik') or _ep})",
                    "bolum_no": _ep}
    return None


def _kilit_gecmise_yaz(baslik, bolum_no, media_id):
    import json as _j
    from datetime import datetime as _dt, timezone as _tz
    try:
        _yol = _kilit_gecmis_yolu()
        os.makedirs(os.path.dirname(_yol), exist_ok=True)
        _liste = _kilit_gecmis_oku()
        _liste.append({"platform": "instagram", "bolum_no": int(bolum_no or 0), "baslik": str(baslik or ""),
                       "media_id": media_id, "yukleme_at": _dt.now(_tz.utc).isoformat()})
        _j.dump(_liste, open(_yol, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    except Exception:
        pass


def dinamik_caption(bolum_no=1, baslik="", seri_adi=None, aciklama=None, secenekler=None, state=None):
    """O an yayinlanan bolumden dinamik Instagram caption uretir (sabit eski bolum metni yok).

    Icerik: seri + bolum rozeti, o bolumun basligi, ozeti/aciklamasi, o bolume ozel
    A/B oy sorusu (varsa) ve dinamik etiketler. Aciklama parametrede A/B satirlari
    zaten varsa ikinci kez eklenmez.
    """
    import re as _recap
    try:
        bolum_no = int(bolum_no or 1)
    except Exception:
        bolum_no = 1
    if state is None:
        try:
            state = load_state()
        except Exception:
            state = {}
    sec = dict(secenekler or {})
    if not sec and isinstance(state, dict) and int(state.get("bolum") or 0) == bolum_no:
        sec = state.get("secenekler") or {}
    ozet_raw = str(aciklama or "").strip()
    ozet = ozet_raw.split("\n\n")[0].strip()[:300] if ozet_raw else ""
    if not ozet and isinstance(state, dict) and int(state.get("bolum") or 0) == bolum_no:
        ozet = str(state.get("seed_kanca") or state.get("bolum_adi") or "").strip()[:300]
    baslik_temiz = str(baslik or "").strip()
    seri = (seri_adi or (state or {}).get("seri") or "KAYIP FREKANS").strip()
    satirlar = [f"{seri} • BÖLÜM {bolum_no}"]
    if baslik_temiz:
        satirlar.append(baslik_temiz)
    if ozet:
        satirlar.append(ozet)
    if sec.get("A") and sec.get("B") and str(sec["A"]) not in ozet_raw:
        satirlar += ["", f"A) {sec['A']}", f"B) {sec['B']}"]
    elif sec.get("A") and sec.get("B"):
        satirlar += ["", f"A) {sec['A']}", f"B) {sec['B']}"]
    satirlar += ["", "Sen olsan ne yapardın? Yorumlara A veya B yaz!"]
    # Dinamik etiketler: baslik/ozet kelimelerinden + bolum etiketi
    etiketler, gorulen = [], set()
    for kelime in _recap.findall(r"[A-Za-zÇÖÜĞŞİıçöüğş]{4,}", f"{baslik_temiz} {ozet}"):
        k = kelime.lower()
        if k in gorulen or k in ("bolum", "bölüm", "kayıp", "kayip"):
            continue
        gorulen.add(k)
        etiketler.append("#" + _recap.sub(r"[^a-z0-9]", "", k.replace("ı", "i").replace("ş", "s")
                                          .replace("ğ", "g").replace("ü", "u").replace("ö", "o").replace("ç", "c")))
        if len(etiketler) >= 6:
            break
    for t in ("kayipfrekans", f"bolum{bolum_no}", "interaktifhikaye", "twodstudyo", "kesif", "gizem"):
        if ("#" + t) not in gorulen:
            gorulen.add("#" + t)
            etiketler.append("#" + t)
    satirlar += ["", " ".join(etiketler[:12])]
    return "\n".join(satirlar)[:2200]


def yayinla_akis(video_dosyasi=None, video_url=None, baslik="GELECEKTEN ANONS MU?",
                seri_no=1, bolum_no=1, kaynak=None, caption=None, kuru_calistir=False, seri_adi=None,
                kapak_dosyasi=None):
    """Kapak uret -> (gerekirse) gecici host'a yukle -> cover_url ile Reels yayinla.

    Token yoksa kuru calisma: kapak URL uretilir, payload (tokensiz) basilip donulur.
    kapak_dosyasi verilirse o ozel kapak kullanilir (kapak_olustur atlanir).
    """
    _kilit = _kilit_kontrol(video_dosyasi, baslik, bolum_no)
    if _kilit:
        print(f"Zaten yayinlandi - kilitli: {_kilit['neden']}", flush=True)
        return _kilit
    env = load_env()
    cfg = ig_config(env)
    state = load_state()
    if kapak_dosyasi and os.path.exists(kapak_dosyasi):
        kapak = kapak_dosyasi
    else:
        kapak = kapak_olustur(seri_no=seri_no, bolum_no=bolum_no, baslik=baslik, kaynak=kaynak, seri_adi=seri_adi)
    try:
        kapak_url = gecici_https_yukle(kapak)
    except Exception as e:
        print("KAPAK YUKLEME BASARISIZ:", e)
        kapak_url = None
    if caption is None:
        # Sabit eski bolum caption dosyasi KULLANILMAZ: o an yayinlanan bolumden dinamik uretilir.
        caption = dinamik_caption(bolum_no=bolum_no, baslik=baslik, seri_adi=seri_adi, state=state)
    if video_dosyasi and not video_url:
        try:
            video_url = gecici_https_yukle(video_dosyasi)
        except Exception as e:
            print("VIDEO YUKLEME BASARISIZ:", e)
    payload = {"media_type": "REELS", "video_url": video_url, "cover_url": kapak_url, "caption": caption}
    print("PAYLOAD (tokensiz):", json.dumps(payload, ensure_ascii=False)[:600])
    if kuru_calistir or not cfg.get("access_token"):
        print("KURU CALISMA: gercek yayin yapilmadi (token yok veya --kuru-calistir).")
        return {"dry_run": True, "payload": payload, "kapak": kapak}
    pub = reels_yayinla(cfg, video_url, kapak_url, caption)
    _kilit_gecmise_yaz(baslik, bolum_no, (pub or {}).get("id"))
    return {"dry_run": False, "payload": payload, "kapak": kapak, "yayin": pub}


def main():
    ap = argparse.ArgumentParser(description="Instagram A/B topluluk yöneticisi")
    ap.add_argument("--yorumlar", help="Yorumların olduğu .txt/.csv dosyası")
    ap.add_argument("--kapat", action="store_true", help="Oylamayı kapat ve Bölüm 2 dalını seç")
    ap.add_argument("--sifirla", action="store_true", help="Oyları sıfırla, oylamayı yeniden aç")
    ap.add_argument("--durum", action="store_true", help="Sadece güncel durumu yazdır")
    ap.add_argument("--canli-test", action="store_true", help=".env'den Graph API bağlantısını canlı test et (salt okunur)")
    ap.add_argument("--canli-isle", action="store_true", help="En yeni gönderinin yorumlarını çekip oyları işle")
    ap.add_argument("--kapak-olustur", action="store_true", help="1080x1920 kapak.jpg üret (rozet + vurucu başlık)")
    ap.add_argument("--canli-yayinla", action="store_true", help="Kapak üret + yükle + cover_url ile Reels yayınla")
    ap.add_argument("--baslik", default="GELECEKTEN ANONS MU?", help="Kapak başlığı")
    ap.add_argument("--kaynak", default=None, help="Kapak için dramatik sahne görseli yolu")
    ap.add_argument("--seri-no", type=int, default=1)
    ap.add_argument("--seri-adi", default=None, help="Dizi adi (rozet: DIZI ADI • BÖLÜM N)")
    ap.add_argument("--bolum-no", type=int, default=1)
    ap.add_argument("--video-url", default=None, help="Yayınlanacak videonun herkese açık HTTPS URL'i")
    ap.add_argument("--video-dosyasi", default=None, help="Yerel video dosyası (geçici host'a yüklenir)")
    args = ap.parse_args()

    if args.kapak_olustur:
        kapak = kapak_olustur(seri_no=args.seri_no, bolum_no=args.bolum_no, baslik=args.baslik, kaynak=args.kaynak, seri_adi=args.seri_adi)
        print("Kapak hazir:", kapak)
        return 0
    if args.canli_yayinla:
        r = yayinla_akis(video_dosyasi=args.video_dosyasi, video_url=args.video_url,
                         baslik=args.baslik, seri_no=args.seri_no, bolum_no=args.bolum_no, kaynak=args.kaynak, seri_adi=args.seri_adi)
        return 0 if (r.get("dry_run") or r.get("yayin")) else 1
    if args.canli_test:
        return cmd_canli_test()
    if args.canli_isle:
        return cmd_canli_isle(kapat=args.kapat)
    if args.sifirla:
        state = load_state()
        state["oylar"] = {"A": 0, "B": 0}
        state["toplam_yorum"] = 0
        state["gecersiz_sayisi"] = 0
        state["kazanan"] = None
        state["kullanici_oylari"] = {}
        state["durum"] = "oylama_aktif"
        save_state(state, "sifirla")
        print("Oylama sifirlandi ve yeniden acildi.")
        return 0
    if args.durum or not args.yorumlar:
        print_report(load_state())
        return 0
    if not os.path.exists(args.yorumlar):
        print(f"HATA: Dosya bulunamadi: {args.yorumlar}")
        return 2
    process(args.yorumlar, kapat=args.kapat)
    return 0


if __name__ == "__main__":
    sys.exit(main())
