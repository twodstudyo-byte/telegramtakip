# -*- coding: utf-8 -*-
"""
Yorum iscisi: spam korumasi + "Gunun Takipcisi" secimi.

Akis:
  1) Yorumlar cekilir (canli Graph API veya dosya)
  2) SPAM filtresi: link / reklam / kufur icerenler atlanir (yanitlanmaz, oylanmaz)
  3) Kalan yorumlardan en yaratici secilir -> hikaye_durumu.json "gunun_takipcisi"
  4) Temiz yorumlar instagram_yoneticisi.process() ile oy + Mert yaniti uretir

Kullanim:
  python comment_worker.py --canli [--kapat]
  python comment_worker.py --yorumlar yorumlar.txt [--kapat]
  python comment_worker.py --durum
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import instagram_yoneticisi as ig  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

STATE_PATH = os.path.join(HERE, "hikaye_durumu.json")
SPAM_LOG = os.path.join(HERE, "spam_gunlugu.txt")
# Kalici idempotency deposu: repo kokunde takip edilir; worker her tur sonunda
# yeni ID'leri buraya yazar ve (git varsa) commit+push ile kalicilastirir.
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
STORE_PATH = os.path.join(REPO_ROOT, "data", "replied_comments.json")


def _store_yukle():
    try:
        return json.load(open(STORE_PATH, encoding="utf-8")) or {}
    except Exception:
        return {}


def _store_kaydet(store):
    os.makedirs(os.path.dirname(STORE_PATH), exist_ok=True)
    store["updated_at"] = datetime.now().isoformat(timespec="seconds")
    with open(STORE_PATH, "w", encoding="utf-8") as f:
        json.dump(store, f, ensure_ascii=False, indent=1)


def _islenen_isaretle(islenen_ids, yanitlanan_ids=()):
    """ID'leri kalici depoya + hikaye_durumu.islenen_comment_ids'e isler. Donus: yeni kayit sayisi."""
    store = _store_yukle()
    isl = set(str(x) for x in (store.get("islenen_comment_ids") or []))
    yan = set(str(x) for x in (store.get("yanitlanan_comment_ids") or []))
    st = ig.load_state()
    isl |= set(str(x) for x in (st.get("islenen_comment_ids") or []))
    before = (len(isl), len(yan))
    isl |= set(str(c) for c in (islenen_ids or []) if c)
    yan |= set(str(c) for c in (yanitlanan_ids or []) if c)
    store["islenen_comment_ids"] = sorted(isl)
    store["yanitlanan_comment_ids"] = sorted(yan)
    _store_kaydet(store)
    st["islenen_comment_ids"] = sorted(isl)
    ig.save_state(st, "comment_ids_isaretlendi")
    return (len(isl) - before[0]) + (len(yan) - before[1])


def _git_idari():
    g = shutil.which("git")
    if g:
        return g
    for cand in (r"C:\Program Files\Git\bin\git.exe", r"C:\Program Files\Git\cmd\git.exe"):
        if os.path.exists(cand):
            return cand
    return None


def _git_calistir(git, *args, timeout=180):
    return subprocess.run([git, *args], cwd=REPO_ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def _kalicilastir_git():
    """Depo + bu fonksiyonun hikaye dosyasini commit'leyip push'lar. Basarida True."""
    git = _git_idari()
    if not git or not os.path.isdir(os.path.join(REPO_ROOT, ".git")):
        return False
    try:
        # GH runner'larda git kimligi tanimli olmayabilir; yoksa bot kimligini ata (commit dusmesin)
        for _k, _v in (("user.email", "bot@twodstudyo.local"), ("user.name", "2D Studyo Bot")):
            if _git_calistir(git, "config", "--get", _k).returncode != 0:
                _git_calistir(git, "config", _k, _v)
        paths = [os.path.relpath(STORE_PATH, REPO_ROOT).replace("\\", "/"),
                 os.path.relpath(STATE_PATH, REPO_ROOT).replace("\\", "/")]
        _git_calistir(git, "add", "--", *paths)
        d = _git_calistir(git, "diff", "--cached", "--quiet")
        if d.returncode == 0:
            print("Kalici kayit: repoda zaten guncel.")
            return True
        c = _git_calistir(git, "commit", "-m", "otomat: replied_comments kalici kayit (comment idempotency)")
        if c.returncode != 0:
            print(f"UYARI: git commit basarisiz: {(c.stderr or c.stdout)[-300:]}")
            return False
        p = _git_calistir(git, "push", "origin", "HEAD", timeout=300)
        if p.returncode == 0:
            print("Kalici kayit git push ile repoya yazildi.")
            return True
        print(f"UYARI: git push basarisiz (remote tasinmis olabilir): {(p.stderr or p.stdout)[-300:]}")
        return False
    except Exception as e:
        print(f"UYARI: git kalici kayit basarisiz: {e}")
        return False


def _kalicilastir_github_api():
    """Git yoksa/push reddedilirse GitHub Contents API ile kalici depo guncellenir (Render uyumlu)."""
    token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    repo = (os.environ.get("GITHUB_REPOSITORY") or "").strip()
    if not token or not repo or "/" not in repo:
        return False
    import base64
    import urllib.error
    import urllib.request
    branch = (os.environ.get("GITHUB_REF_NAME") or "main").strip()
    path = "data/replied_comments.json"
    api = f"https://api.github.com/repos/{repo}/contents/{path}"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
               "User-Agent": "2DStudyoCommentWorker"}
    try:
        sha = None
        try:
            req = urllib.request.Request(f"{api}?ref={branch}", headers=headers, method="GET")
            with urllib.request.urlopen(req, timeout=60) as r:
                sha = json.loads(r.read()).get("sha")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
        body = {"message": "otomat: replied_comments kalici kayit (comment idempotency)",
                "content": base64.b64encode(open(STORE_PATH, "rb").read()).decode("utf-8"),
                "branch": branch}
        if sha:
            body["sha"] = sha
        req = urllib.request.Request(api, data=json.dumps(body).encode("utf-8"), headers=headers, method="PUT")
        with urllib.request.urlopen(req, timeout=120) as r:
            if r.status in (200, 201):
                print("Kalici kayit GitHub API ile repoya yazildi.")
                return True
    except Exception as e:
        print(f"UYARI: GitHub API kalici kayit basarisiz: {e}")
    return False


def _kalicilastir(yeni_sayi):
    """Yeni ID varsa kalici depoyu repoya yaz (git -> GitHub API). Asla worker'i dusurmez."""
    if not yeni_sayi:
        return
    if _kalicilastir_git():
        return
    if _kalicilastir_github_api():
        return
    print("UYARI: kalici kayit yapilamadi (git yok/push reddedildi ve GITHUB_TOKEN yok); "
          "ID'ler yalniz yerel dosyada. Render'da GITHUB_TOKEN tanimlayin veya GH workflow commit adimini bekleyin.")

# ---------------- spam korumasi ----------------
LINK_RE = re.compile(
    r"(https?://|www\.|t\.me/|telegram\.me/|instagram\.com/|discord\.gg/|bit\.ly/|tinyurl|wa\.me/"
    r"|\b[\w-]+\.(com|net|org|io|me|co|tv|gg|xyz|online|site|shop|info|biz)\b)", re.I)

AD_PHRASES = [
    "satıyorum", "satilik", "satılık", "indirim", "ucuz", "para kazan", "kazanç fırsatı",
    "takipci sat", "takipçi sat", "beğeni sat", "begeni sat", "bot at", "dm yaz", "dmden yaz",
    "whatsapp", "telegrama gel", "kanalımıza katıl", "kanalima katil", "sponsorlu", "işbirliği",
    "isbirligi", "promosyon", "kampanya", "hemen al", "sipariş ver", "siparis ver",
    "make money", "earn money", "free followers", "ucuz takipci", "ucuz takipçi",
    "reklam için", "reklam icin", "iş için yaz", "is icin yaz",
]

PROFANITY = {
    "amk", "aq", "amına", "amina", "sik", "siktir", "sikerim", "sikiyim", "orospu", "orospuçocuğu",
    "puşt", "pust", "yavşak", "yavsak", "göt", "got", "götün", "kahpe", "pezevenk", "salak",
    "gerizekalı", "gerzek", "mal", "aptal", "beyinsiz", "fuck", "fucking", "shit", "bitch", "asshole",
}


def _tr_lower(s):
    return s.replace("I", "ı").replace("İ", "i").lower()


_OWN_CACHE = {}


def _own_identity(cfg):
    """(kendi_kullanici_adim, kendi_ig_id) — cfg'den yoksa Graph ile bir kez cozup onbellekler."""
    if "v" in _OWN_CACHE:
        return _OWN_CACHE["v"]
    username = str(cfg.get("username") or cfg.get("ig_username") or "").lstrip("@").strip()
    uid = str(cfg.get("ig_user_id") or cfg.get("page_id") or "").strip()
    if not username and uid:
        try:
            node = ig.graph_get(cfg, uid, {"fields": "id,username"})
            username = str(node.get("username") or "").lstrip("@").strip()
            uid = str(node.get("id") or uid)
        except Exception:
            pass
    _OWN_CACHE["v"] = (username, uid)
    return _OWN_CACHE["v"]


_CID_MEDIA = {}
_MEDIA_OWN_CACHE = {}
_FETCH_ALREADY = set()


def _kendi_yaniti_var_mi(cfg, cid):
    """Yorumun alt yanitlarinda kendi hesabimizdan yanit var mi? (medya taramasiyla)

    Not: IG Graph'ta /{comment-id}/replies edge'i yok (HTTP 400); dogru yol medyanin
    yorumlari replies{id,username,text} genisletmesiyle cekmektir (fetch sirasinda da ayni
    genisletme kullanilir ve onbelleklenir).
    True: var (tekrar ATMA) / False: yok / None: kontrol edilemedi (bu tur atla, isaretleme)
    """
    own_user, _own_id = _own_identity(cfg)
    if not own_user:
        return None
    media_id = _CID_MEDIA.get(str(cid))
    if not media_id:
        return None
    if media_id not in _MEDIA_OWN_CACHE:
        try:
            dicts = ig.fetch_media_comments(cfg, media_id)
        except Exception as e:
            print(f"UYARI: replies kontrolu (medya tarama) basarisiz (media={media_id}): {e}; bu tur yanit atlanacak.")
            return None
        _MEDIA_OWN_CACHE[media_id] = {
            str(d.get("id")): any(str(r.get("user") or r.get("username") or "").lstrip("@") == own_user
                                  for r in (d.get("replies") or []))
            for d in dicts if d.get("id")}
    return _MEDIA_OWN_CACHE[media_id].get(str(cid), False)


def _tokens(text):
    toks = []
    for raw in re.findall(r"[A-Za-zÇÖÜĞŞİı0-9*._]+", text):
        t = _tr_lower(raw).strip(".,!?;:'\"()")
        toks.append(t)
        squashed = re.sub(r"[*._]+", "", t)  # s*ktir -> sktir tipi gizlemeler
        if squashed != t:
            toks.append(squashed)
    return toks


def spam_reason(text):
    """(is_spam, neden) - link / reklam / kufur."""
    if LINK_RE.search(text):
        return True, "link"
    low = _tr_lower(text)
    for ph in AD_PHRASES:
        if ph in low:
            return True, "reklam"
    for tok in _tokens(text):
        if tok in PROFANITY:
            return True, "kufur"
    return False, ""


# ---------------- yaratici yorum skorlama ----------------
STORY_WORDS = ["kutu", "tıkırtı", "tikirti", "mert", "kapı", "kapi", "gece", "mesaj", "gizem",
               "numara", "polis", "aç", "at", "ışık", "isik", "ses", "korku", "bölüm", "devam",
               "sonunda", "sır", "sir", "kim", "neden", "nasıl", "bence"]
IDEA_WORDS = ["bence", "acaba", "keşke", "belki", "devamında", "ihtimal", "olasılık", "öneri",
              "öneriyorum", "fikir", "gibi", "çünkü", "sonunda", "kesin", "muhtemelen"]


def creative_score(text, vote, dup_count=1):
    score, reasons = 0, []
    words = text.split()
    lw = _tr_lower(text)
    if 4 <= len(words) <= 25:
        score += 3
        reasons.append("ideal uzunluk")
    elif len(words) > 25:
        score += 1
    if vote:
        score += 3 if len(words) >= 5 else 2
        reasons.append("net oy + gerekce")
    hits = [w for w in STORY_WORDS if w in lw]
    if hits:
        pts = min(10, len(set(hits)) * 2)
        score += pts
        reasons.append(f"hikaye baglantisi ({', '.join(sorted(set(hits))[:3])})")
    ihits = [w for w in IDEA_WORDS if w in lw]
    if ihits:
        score += min(8, len(set(ihits)) * 2)
        reasons.append("ozgun fikir dili")
    if "?" in text:
        score += 2
        reasons.append("soru kancası")
    if "!" in text:
        score += 1
    emojis = len(re.findall(r"[\U0001F300-\U0001FAFF☀-➿]", text))
    if 1 <= emojis <= 3:
        score += 2
        reasons.append("olculu emoji")
    if re.search(r"\d", text):
        score += 2
        reasons.append("somut detay (sayi)")
    if dup_count > 1:
        score -= 5
        reasons.append("kopya yorum cezasi")
    return score, reasons


def sec_gunun_takipcisi(pairs, bolum):
    """pairs: [(user,text)] -> (kazanan_dict|None, sirala_top3)"""
    texts = [t.strip().lower() for _u, t in pairs]
    scored = []
    for user, text in pairs:
        vote = ig.detect_vote(text)
        dup = texts.count(text.strip().lower())
        sc, reasons = creative_score(text, vote, dup)
        scored.append((sc, user, text, vote, reasons))
    scored.sort(key=lambda x: -x[0])
    top3 = [{"kullanici": "@" + u.lstrip("@"), "yorum": t[:140], "skor": s}
            for s, u, t, _v, _r in scored[:3]]
    if not scored or scored[0][0] < 6:
        return None, top3
    s, user, text, vote, reasons = scored[0]
    winner = {
        "kullanici": "@" + user.lstrip("@"),
        "yorum": text,
        "skor": int(s),
        "neden": reasons,
        "oyu": vote,
        "tum_kategori": [],
        "bolum": bolum,
        "tarih": datetime.now().isoformat(timespec="seconds"),
        "kullanildi_bolum": None,
    }
    return winner, top3


def fetch_pairs(args):
    """[(user, text, comment_id|None)] dondurur."""
    if args.canli:
        env = ig.load_env()
        cfg = ig.ig_config(env)
        if not cfg.get("access_token"):
            raise SystemExit("HATA: access_token yok (.env'de INSTAGRAM_ACCESS_TOKEN gerekli).")
        # Tum yayinlanan videolarin yorumlari taranir (AGENTS 4.10); yoksa en yeni medya
        st = ig.load_state()
        pub_ids = st.get("published_media_ids") or []
        dicts = []
        if "published_media_ids" in st:  # dizi henuz yayinlanmadiysa baska dizinin yorumunu cekme
            for mid in pub_ids:
                dicts.extend(ig.fetch_media_comments(cfg, mid))
            print(f"Canli: {len(dicts)} yorum cekildi ({len(pub_ids)} yayin tarandi)")
        else:
            latest, dicts = ig.fetch_latest_comments(cfg)
            if not latest:
                raise SystemExit("HATA: Medya bulunamadi (hesapta gonderi yok).")
            print(f"Canli: {len(dicts)} yorum cekildi (medya {latest.get('id')})")
        # Kendi yorumlarimiz + alt yorumlar (parent_id) asla islenmez; ID'ler string normalize edilir.
        # Alt yanitlarinda zaten kendi yanitimizi tasiyan yorumlar da isleme alinmaz ve
        # '_FETCH_ALREADY' uzerinden kalici depoya "zaten yanitlandi" olarak isaretlenir.
        own_user, _own_id = _own_identity(cfg)
        _CID_MEDIA.clear()
        _FETCH_ALREADY.clear()
        kept = []
        for d in dicts:
            _cid = str(d["id"]) if d.get("id") else None
            if _cid and d.get("media_id"):
                _CID_MEDIA[_cid] = d["media_id"]
            if d.get("parent_id"):
                continue
            if own_user and str(d.get("user") or "").lstrip("@") == own_user:
                if _cid:
                    _FETCH_ALREADY.add(_cid)
                continue
            if own_user and any(str(r.get("user") or r.get("username") or "").lstrip("@") == own_user
                                for r in (d.get("replies") or [])):
                if _cid:
                    _FETCH_ALREADY.add(_cid)
                continue
            kept.append(d)
        if _FETCH_ALREADY:
            print(f"Zaten yanitlanmis (IG tarafinda kendi yanitimiz var): {len(_FETCH_ALREADY)} yorum isleme alinmadi.")
        return [(d["user"], d["text"], str(d["id"]) if d.get("id") else None) for d in kept]
    parsed = [ig.parse_line(r) for r in ig.read_comments(args.yorumlar) if ig.parse_line(r)]
    return [(u, t, None) for (u, t) in parsed]


def feedback_reply(text):
    """Hata bildirimi iceren yorumlara ozel Mert yaniti (genel gecersiz mesajinin yerine)."""
    low = _tr_lower(text)
    if any(k in low for k in ("ses", "takıl", "takil", "cızırt", "cizirt", "uyuşmaz", "uyusmaz", "bozuk", "kesiliyor", "donuyor")):
        return ("Haklısın, seslerdeki takılmayı/uyuşmazlığı fark ettin. "
                "Yeni bölümlerde sesi baştan takılmasız kaydettik. Gözün üstümüzde olsun!")
    if any(k in low for k in ("kapak", "yazım", "yazim", "harf", "yazı hatası", "yazi hatasi", "yazım hatası")):
        return ("Çok iyi yakalamışsın! Kapaktaki yazım hatasını düzelttik, "
                "sonraki kapaklarda tekrarlanmayacak. Teşekkürler!")
    return None


def main():
    ap = argparse.ArgumentParser(description="Comment Worker: spam korumasi + gunun takipcisi")
    ap.add_argument("--canli", action="store_true", help="Graph API'den canli yorum cek")
    ap.add_argument("--yorumlar", default=None, help="Yorum dosyasi (.txt/.csv)")
    ap.add_argument("--kapat", action="store_true", help="Oy islemede oylamayi da kapat")
    ap.add_argument("--durum", action="store_true", help="Mevcut gunun_takipcisi durumunu goster")
    ap.add_argument("--yanitla", action="store_true", help="Temiz yorumlara Instagram uzerinden CANLI yanit gonder (--canli ile)")
    ap.add_argument("--surekli", action="store_true", help="7/24 dongu: aralikla --canli --yanitla calistir (Render servisi)")
    ap.add_argument("--surekli-aralik", type=int, default=120, help="Surekli modda tur araligi (sn)")
    args = ap.parse_args()

    if args.surekli:  # 7/24 servis modu (telegram_ajan.py veya bagimsiz)
        print(f"Surekli yorum hatti basladi (aralik {args.surekli_aralik}sn).", flush=True)
        while True:
            try:
                subprocess.run([sys.executable, os.path.abspath(__file__), "--canli", "--yanitla"],
                               cwd=HERE, timeout=900)
            except Exception as e:
                print("surekli tur hata:", e, flush=True)
            time.sleep(max(30, args.surekli_aralik))

    state = ig.load_state()
    if args.durum or (not args.canli and not args.yorumlar):
        g = state.get("gunun_takipcisi")
        if g:
            print(f"Gunun Takipcisi (Bolum {g.get('bolum')}): {g['kullanici']} skor={g['skor']}")
            print(f"  Yorum: {g['yorum']}")
            print(f"  Neden: {', '.join(g.get('neden', []))}")
            print(f"  Kullanildi bolum: {g.get('kullanildi_bolum')}")
        else:
            print("Gunun takipcisi henuz secilmedi.")
        return 0

    pairs = fetch_pairs(args)
    pairs = [(u, t, cid) for (u, t, cid) in pairs if t and t.strip()]
    print(f"Toplam yorum: {len(pairs)}")

    # Idempotency: daha once islenen/yanitlanan yorumlar tekrar islenmez (mukerrer yanit yok)
    # Kume: kalici depo (data/replied_comments.json) + hikaye_durumu kayitlarinin birlesimi
    _store0 = _store_yukle()
    islenen = (set(str(x) for x in (ig.load_state().get("islenen_comment_ids") or []))
               | set(str(x) for x in (_store0.get("islenen_comment_ids") or []))
               | set(str(x) for x in (_store0.get("yanitlanan_comment_ids") or [])))
    if args.canli and islenen:
        yeni = [(u, t, cid) for (u, t, cid) in pairs if not cid or cid not in islenen]
        print(f"Yeni yorum: {len(yeni)} (atlanan (once islenmis): {len(pairs) - len(yeni)})")
        pairs = yeni
    if not pairs:
        print("Yeni yorum yok; islem yapilmadi.")
        return 0

    # 1) SPAM filtresi (yanitlanmaz, oylanmaz, gunun secilemez)
    clean, clean_ids, spam = [], [], []
    for user, text, cid in pairs:
        is_spam, why = spam_reason(text)
        if is_spam:
            spam.append((user, text, why))
        else:
            clean.append((user, text))
            clean_ids.append(cid)
    if spam:
        with open(SPAM_LOG, "a", encoding="utf-8") as f:
            f.write(f"\n### {datetime.now():%Y-%m-%d %H:%M:%S}\n")
            for user, text, why in spam:
                f.write(f"[{why}] @{user}: {text[:160]}\n")
        from collections import Counter
        print(f"SPAM atlandi: {len(spam)} ({dict(Counter(w for _u,_t,w in spam))}) -> {SPAM_LOG}")
    print(f"Temiz yorum: {len(clean)}")

    # 2) Gunun takipcisi (temiz yorumlardan)
    winner, top3 = sec_gunun_takipcisi(clean, state.get("bolum", 1))
    state = ig.load_state()
    if winner:
        state["gunun_takipcisi"] = winner
        state["gunun_takipcisi_adaylari"] = top3
        ig.save_state(state, "gunun_takipcisi_secildi")
        print(f"\nGUNUN TAKIPCISI: {winner['kullanici']} (skor {winner['skor']})")
        print(f"  Yorum: {winner['yorum']}")
        print(f"  Neden: {', '.join(winner['neden'])}")
    else:
        print(f"\nGunun takipcisi secilemedi (esik skor <6). Top3: {top3}")

    # 3) Oy + Mert yanitlari (yalniz temiz yorumlar)
    if clean:
        tmp = os.path.join(HERE, ".temiz_yorumlar.txt")
        with open(tmp, "w", encoding="utf-8") as f:
            for user, text in clean:
                f.write(f"@{user}: {text}\n")
        ig.process(tmp, kapat=args.kapat)
        os.remove(tmp)
    else:
        print("Islenecek temiz yorum yok.")

    # 4) CANLI yanitlar (Graph API /{comment-id}/replies)
    yanitlanan_ids, failed_ids = [], []
    if args.yanitla and args.canli and clean:
        cfg = ig.ig_config(ig.load_env())
        replies = list(getattr(ig, "LAST_REPLIES", []) or [])
        log_path = os.path.join(HERE, "live_yanitlar.txt")
        sent = failed = 0
        with open(log_path, "a", encoding="utf-8") as lf:
            lf.write(f"\n### {datetime.now():%Y-%m-%d %H:%M:%S} canli yanitlar\n")
            for idx, ((user, text), cid) in enumerate(zip(clean, clean_ids)):
                if not cid:
                    continue
                fb = feedback_reply(text) if ig.detect_vote(text) is None else None
                if fb:
                    msg = fb
                elif idx < len(replies) and " -> " in replies[idx]:
                    msg = replies[idx].split(" -> ", 1)[1].strip()
                else:
                    continue
                # Cift yanit korumasi: gondermeden hemen once IG tarafinda replies kontrolu.
                # Kendi yanitimiz zaten varsa tekrar atma; kontrol edilemezse bu tur atla (isaretleme).
                _var = _kendi_yaniti_var_mi(cfg, str(cid))
                if _var is True:
                    yanitlanan_ids.append(str(cid))
                    lf.write(f"ATLANDI (zaten yanit var) @{user} (cid={cid})\n")
                    print(f"ATLANDI (zaten yanitlandi) @{user}")
                    continue
                if _var is None:
                    failed_ids.append(str(cid))
                    lf.write(f"ATLANDI (replies kontrol edilemedi) @{user} (cid={cid})\n")
                    print(f"ATLANDI (replies kontrolu belirsiz) @{user}; sonraki turda tekrar denenecek")
                    continue
                try:
                    r = ig.comment_reply(cfg, cid, msg)
                    sent += 1
                    yanitlanan_ids.append(cid)
                    lf.write(f"OK @{user} (cid={cid}) -> {r.get('id')} | {msg[:120]}\n")
                    print(f"YANIT GONDERILDI @{user}: {str(r)[:120]}")
                except Exception as e:
                    failed += 1
                    failed_ids.append(cid)
                    lf.write(f"HATA @{user} (cid={cid}): {e} | {msg[:120]}\n")
                    print(f"YANIT BASARISIZ @{user}: {e}")
        print(f"Canli yanitlar: {sent} gonderildi, {failed} basarisiz -> {log_path}")
    elif args.yanitla and not args.canli:
        print("UYARI: --yanitla yalnizca --canli ile kullanilir (canli yanit gonderilmedi).")
    # 5) Kalici isaretleme: canli turda ISLENEN tum ID'ler (spam dahil) kalici depoya yazilir;
    # basarisiz yanitlar haric tutulur ki sonraki turda tekrar denenebilsinler.
    # Yeni kayit varsa depo git/GitHub API ile repoya kalici olarak yazilir (Render restart'a dayanikli).
    if args.yanitla and args.canli:
        _failed = set(failed_ids)
        _islenecek = [cid for (_u, _t, cid) in pairs if cid and cid not in _failed]
        _islenecek += [c for c in _FETCH_ALREADY if c not in _failed]
        yeni_sayi = _islenen_isaretle(_islenecek, yanitlanan_ids + list(_FETCH_ALREADY))
        print(f"Kalici kayit: {len(_islenecek)} ID islendi, {len(yanitlanan_ids)} yanitlandi "
              f"(yeni kayit: {yeni_sayi}) -> {STORE_PATH}")
        _kalicilastir(yeni_sayi)
    return 0


if __name__ == "__main__":
    sys.exit(main())
