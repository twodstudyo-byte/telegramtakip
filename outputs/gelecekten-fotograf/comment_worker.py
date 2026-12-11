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
        return [(d["user"], d["text"], d["id"]) for d in dicts]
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

    # Idempotency: daha once islenen/yantlanan yorumlar tekrar islenmez (mukerrer yanit yok)
    islenen = set((ig.load_state().get("islenen_comment_ids") or []))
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
                try:
                    r = ig.comment_reply(cfg, cid, msg)
                    sent += 1
                    lf.write(f"OK @{user} (cid={cid}) -> {r.get('id')} | {msg[:120]}\n")
                    print(f"YANIT GONDERILDI @{user}: {str(r)[:120]}")
                except Exception as e:
                    failed += 1
                    lf.write(f"HATA @{user} (cid={cid}): {e} | {msg[:120]}\n")
                    print(f"YANIT BASARISIZ @{user}: {e}")
        print(f"Canli yanitlar: {sent} gonderildi, {failed} basarisiz -> {log_path}")
        # bu turdaki tum yorumlari islenmis isaretle (spam dahil tekrar islenmez)
        st_now = ig.load_state()
        marks = set(st_now.get("islenen_comment_ids") or [])
        for _u, _t, cid in pairs:
            if cid:
                marks.add(cid)
        st_now["islenen_comment_ids"] = sorted(marks)
        ig.save_state(st_now, "comment_ids_isaretlendi")
    elif args.yanitla and not args.canli:
        print("UYARI: --yanitla yalnizca --canli ile kullanilir (canli yanit gonderilmedi).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
