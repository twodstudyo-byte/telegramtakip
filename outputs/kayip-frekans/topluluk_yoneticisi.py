# -*- coding: utf-8 -*-
"""
Samimi, insan gibi coklu-platform yorum & topluluk yoneticisi.

Instagram: son Reels yorumlari (Graph API) -> oy + samimi yanit (POST /{id}/replies)
YouTube:   son videolarin yorumlari (commentThreads) -> yanit (comments.insert)
           NOT: youtube.upload-only refresh token yorumlarda 403 insufficientPermissions
           donerse hata acikca raporlanir (youtube.force-ssl scope gerekir).

Yanıtlar: LLM zinciri gemini-3.5-flash-lite -> Groq -> Cerebras; hikaye baglami
hikaye_durumu.json'dan; robotik kalıplar yasak, spam/kufur atlanir.
Tekrar kilidi: data/cevaplanan_yorumlar.json (+ eski replied_comments.json ile birlikte okunur).
A/B oylari + en begenilen teori hikaye_durumu.json'a islenir (sonraki bolum senaryosu icin).

Kullanim:
  python topluluk_yoneticisi.py --canli [--dry-run] [--sinir 20]
  python topluluk_yoneticisi.py --durum
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import instagram_yoneticisi as ig  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(HERE))
CEVAP_STORE = os.path.join(ROOT, "data", "cevaplanan_yorumlar.json")
ESKI_STORE = os.path.join(ROOT, "data", "replied_comments.json")
STATE_PATH = os.path.join(HERE, "hikaye_durumu.json")

# --- spam / kufur filtresi ---
_KUFUR = (
    "siktir", "amk", "aq ", "orospu", "pick", "yarrak", "sikik", "ibne", "kahpe",
    "fuck", "shit", "bitch", "damn you", "suck", "küfür", "kufur",
)
_SPAM_DESEN = re.compile(
    r"(https?://|www\.|t\.me/|wa\.me/|telegram\.me/|whatsapp|kazan|bahis|casino|"
    r"bedava para|hediye cek|dm attim|dm'den yaz|whatsapp'tan|link profilde|bio'da link)",
    re.IGNORECASE,
)
_TEORI_ANAHTAR = ("bence", "aslında", "aslinda", "demek ki", "tahmin", "teori", "teorim",
                 "belki de", "devamında", "devaminda", "finalde", "sonunda", "olabilir ki",
                 "çıkacak", "cikacak", "görürüz", "goruruz")

_YASAK_KALIPLAR = ("teşekkürler", "tesekkurler", "harika yorum", "güzel yorum", "guzel yorum",
                   "çok güzel bir yorum", "cok guzel", "beğenileriniz için", "begeni")

Yedek_yanitlar = [
    "Bunu duymak iyi geldi, hikâyeyi senin gözünden okumak ayrı keyif.",
    "Haha tam kafamdaki sahneyi yakalamışsın, dur bakalım devamı ne getirecek.",
    "İşte bu bakış açısı hoşuma gitti, bir sonraki bölümde cevabı göreceğiz.",
]


def _spam_mi(metin):
    t = str(metin or "")
    if not t.strip():
        return True, "bos"
    if _SPAM_DESEN.search(t):
        return True, "link/reklam"
    low = " " + t.lower() + " "
    if any(k in low for k in _KUFUR):
        return True, " kufur"
    harfler = re.sub(r"\s+", "", t)
    if len(harfler) > 12 and len(set(harfler.lower())) <= 3:
        return True, "tekrar karakter"
    return False, ""


def _magaza_yukle(yol, anahtarlar):
    try:
        v = json.load(open(yol, encoding="utf-8")) or {}
    except Exception:
        v = {}
    out = set()
    for k in anahtarlar:
        out |= {str(x) for x in (v.get(k) or []) if x}
    return out, v


def magaza_yukle():
    """Cevaplanan/islenen ID kumeleni: yeni dosya + eski replied_comments.json birlesik okunur."""
    a, va = _magaza_yukle(CEVAP_STORE, ("cevaplanan_comment_ids", "islenen_comment_ids"))
    b, vb = _magaza_yukle(ESKI_STORE, ("yanitlanan_comment_ids", "islenen_comment_ids"))
    return (a | b), va, vb


def magaza_kaydet(cevaplanan, islenen):
    os.makedirs(os.path.dirname(CEVAP_STORE), exist_ok=True)
    veri = {"cevaplanan_comment_ids": sorted(cevaplanan), "islenen_comment_ids": sorted(islenen),
            "updated_at": datetime.now().isoformat(timespec="seconds")}
    json.dump(veri, open(CEVAP_STORE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    # Eski depoyla da senkron tut (comment_worker ile ortak kilit)
    try:
        eski = json.load(open(ESKI_STORE, encoding="utf-8")) or {}
    except Exception:
        eski = {}
    yan = {str(x) for x in (eski.get("yanitlanan_comment_ids") or [])} | set(cevaplanan)
    isl = {str(x) for x in (eski.get("islenen_comment_ids") or [])} | set(islenen)
    eski["yanitlanan_comment_ids"] = sorted(yan)
    eski["islenen_comment_ids"] = sorted(isl)
    eski["updated_at"] = datetime.now().isoformat(timespec="seconds")
    json.dump(eski, open(ESKI_STORE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return veri


def _hikaye_baglami(state):
    """LLM promptu icin kisa hikaye ozeti."""
    if not state:
        return "Dizi: KAYIP FREKANS (interaktif gerilim)."
    dallar = {}
    for k, v in state.items():
        if str(k).endswith("_dallari") and isinstance(v, dict):
            dallar = v
    ozet = {
        "dizi": state.get("seri"), "bolum": state.get("bolum"), "bolum_adi": state.get("bolum_adi"),
        "durum": state.get("durum"), "secenekler": state.get("secenekler"),
        "oylar": state.get("oylar"), "kazanan": state.get("kazanan"),
        "devam_dallari": dallar,
        "ana_karakter": ((state.get("karakter_profili") or {}).get("ana_karakter") or {}).get("isim"),
        "ikinci_karakter": ((state.get("karakter_profili") or {}).get("ikinci_karakter") or {}).get("isim"),
    }
    return json.dumps(ozet, ensure_ascii=False)[:1200]


def _yasak_temizle(metin, yorum_id):
    """Robotik kalip icerirse metni dogal yedekle degistir."""
    t = str(metin or "").strip().strip('"')
    low = t.lower()
    if not t or any(k in low for k in _YASAK_KALIPLAR):
        idx = abs(hash(str(yorum_id))) % len(Yedek_yanitlar)
        return Yedek_yanitlar[idx]
    return t


def llm_yanit_uret(cfg_env, state, kullanici, yorum, platform):
    """gemini-3.5-flash-lite -> Groq -> Cerebras zinciriyle samimi yanit uretir."""
    baglam = _hikaye_baglami(state)
    prompt = (
        "Sen dizinin yönetmenisin ve bir arkadaş gibi yazıyorsun. İzleyici yorumuna 1-2 cümlelik, "
        "sıcak, esprili ve merak uyandıran Türkçe bir cevap yaz. Robotik kalıplar KESİNLİKLE yasak: "
        "'teşekkürler', 'harika yorum', 'güzel yorum' gibi cümleler kurma. "
        "Cevaba kullanıcının adını ekleme, tek paragraf yaz, emoji en fazla 1. "
        f"HİKÂYE BAĞLAMI: {baglam}\nPLATFORM: {platform}\nİZLEYİCİ ({kullanici}): {yorum}\nCEVABIN:"
    )
    # 1) Gemini (3.5-flash-lite) - REST, generateContent
    key = (cfg_env.get("GEMINI_API_KEY") or "").strip()
    if key:
        try:
            import requests as _rq
            r = _rq.post(
                "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent",
                headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                json={"contents": [{"parts": [{"text": prompt}]}],
                      "generationConfig": {"maxOutputTokens": 160, "temperature": 0.85}},
                timeout=90)
            r.raise_for_status()
            return r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
        except Exception as e:
            print(f"  [llm] Gemini atlandi: {e}", flush=True)
    # 2) Groq
    key = (cfg_env.get("GROQ_API_KEY") or "").strip()
    if key:
        for model in (cfg_env.get("GROQ_MODEL") or "llama-3.3-70b-versatile", "llama-3.1-8b-instant"):
            try:
                import requests as _rq
                r = _rq.post("https://api.groq.com/openai/v1/chat/completions",
                             headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                             json={"model": model,
                                   "messages": [{"role": "user", "content": prompt}],
                                   "temperature": 0.85, "max_tokens": 160}, timeout=90)
                r.raise_for_status()
                return r.json()["choices"][0]["message"]["content"].strip()
            except Exception as e:
                print(f"  [llm] Groq/{model} atlandi: {e}", flush=True)
    # 3) Cerebras
    key = (cfg_env.get("CEREBRAS_API_KEY") or "").strip()
    if key:
        try:
            import requests as _rq
            r = _rq.post("https://api.cerebras.ai/v1/chat/completions",
                         headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                         json={"model": "llama-3.3-70b",
                               "messages": [{"role": "user", "content": prompt}],
                               "temperature": 0.85, "max_tokens": 160}, timeout=90)
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"].strip()
        except Exception as e:
            print(f"  [llm] Cerebras atlandi: {e}", flush=True)
    return ""


def _teori_puani(metin):
    t = str(metin or "")
    puan = sum(2 for k in _TEORI_ANAHTAR if k in t.lower())
    if len(t) > 60:
        puan += 1
    if "?" in t:
        puan += 1
    return puan


def isle_yorumlar(yorumlar, state, islenen_ids, yanit_fn, llm_fn, dry_run=False, sinir=20):
    """Yorumlari isler: oy/teori state'e, yanitlar yanit_fn ile, ID'ler kumeye.

    yorumlar: [{platform,id,user,text,video_id?,replies?}]
    yanit_fn(platform, yorum, metin) -> (ok: bool, hata: str)
    llm_fn(kullanici, yorum, platform) -> metin
    Donus: (ozet dict, yeni_islenen set, yeni_cevaplanan set)
    """
    ozet = {"toplam": 0, "yeni": 0, "spam": 0, "cevaplandi": 0, "cevap_hatasi": 0,
            "oy": {"A": 0, "B": 0}, "dry_run": bool(dry_run)}
    yeni_islenen = set(islenen_ids)
    yeni_cevaplanan = set()
    adaylar = list(state.get("izleyici_teorileri") or [])
    cevap_sayaci = 0
    for y in yorumlar or []:
        ozet["toplam"] += 1
        cid = str(y.get("id") or "")
        if not cid or cid in yeni_islenen:
            continue
        metin = str(y.get("text") or "")
        platform = str(y.get("platform") or "")
        user = str(y.get("user") or "konuk").lstrip("@")
        spam, _neden = _spam_mi(metin)
        # Islenen olarak isaretle (spam da bir daha gorulmesin) ama oy/yanit verme
        yeni_islenen.add(cid)
        ozet["yeni"] += 1
        if spam:
            ozet["spam"] += 1
            continue
        # --- A/B oyu (kullanici basina tek oy; platform:kullanici anahtari) ---
        oy = ig.detect_vote(metin)
        state.setdefault("oylar", {"A": 0, "B": 0})
        state.setdefault("kullanici_oylari", {})
        state["toplam_yorum"] = int(state.get("toplam_yorum") or 0) + 1
        if oy:
            anahtar = f"{platform}:{user}" if platform else user
            onceki = state["kullanici_oylari"].get(anahtar)
            if onceki in ("A", "B") and onceki != oy:
                state["oylar"][onceki] = max(0, int(state["oylar"][onceki]) - 1)
                ozet["oy"][onceki] -= 1
            if onceki != oy:
                state["oylar"][oy] = int(state["oylar"][oy]) + 1
                ozet["oy"][oy] += 1
            state["kullanici_oylari"][anahtar] = oy
        else:
            state["gecersiz_sayisi"] = int(state.get("gecersiz_sayisi") or 0) + 1
        # --- teori adayi ---
        puan = _teori_puani(metin)
        if puan >= 2:
            adaylar.append({"kullanici": user, "platform": platform, "metin": metin[:500],
                            "yorum_id": cid, "puan": puan,
                            "secilme_at": datetime.now().isoformat(timespec="seconds")})
            adaylar.sort(key=lambda a: -int(a.get("puan") or 0))
            adaylar = adaylar[:5]
        # --- yanit (mevcut yanit varsa tekrar verme) ---
        if y.get("replies"):
            continue
        if cevap_sayaci >= sinir:
            continue
        if dry_run:
            print(f"  [dry-run] @{user} ({platform}): {metin[:80]!r}", flush=True)
            yeni_cevaplanan.add(cid)
            cevap_sayaci += 1
            continue
        try:
            ham = llm_fn(user, metin, platform)
        except Exception:
            ham = ""
        yanit = _yasak_temizle(ham, cid)
        final = yanit if yanit.startswith("@") else f"@{user} {yanit}"
        try:
            ok, hata = yanit_fn(platform, y, final)
        except Exception as e:
            ok, hata = False, str(e)
        if ok:
            yeni_cevaplanan.add(cid)
            ozet["cevaplandi"] += 1
            cevap_sayaci += 1
        else:
            ozet["cevap_hatasi"] += 1
            print(f"  CEVAP HATASI ({platform}/{cid}): {hata}", flush=True)
            if hata and "youtube.force-ssl" in str(hata):
                ozet["youtube_scope_hatasi"] = hata
    if adaylar:
        state["izleyici_teorileri"] = adaylar
        state["en_begenilen_teori"] = adaylar[0]
    return ozet, yeni_islenen, yeni_cevaplanan


# ---------------- Instagram ----------------
def ig_yorumlari_topla(env):
    cfg = ig.ig_config(env)
    if not cfg.get("access_token"):
        cfg["access_token"] = (env.get("IG_ACCESS_TOKEN") or env.get("INSTAGRAM_ACCESS_TOKEN") or "").strip()
    if not cfg.get("ig_user_id"):
        cfg["ig_user_id"] = (env.get("INSTAGRAM_USER_ID") or env.get("IG_USER_ID")
                             or env.get("INSTAGRAM_ACCOUNT_ID") or "").strip()
    if not cfg.get("access_token") or not cfg.get("ig_user_id"):
        print("IG: token/user_id yok, Instagram adimi atlaniyor.", flush=True)
        return cfg, []
    yorumlar = []
    try:
        _son_medya, son_yorumlar = ig.fetch_latest_comments(cfg)
        for c in son_yorumlar:
            c2 = dict(c)
            c2["platform"] = "instagram"
            yorumlar.append(c2)
    except Exception as e:
        print(f"IG en yeni yorumlar cekilemedi: {e}", flush=True)
    try:
        state = ig.load_state()
        for mid in (state.get("published_media_ids") or [])[-3:]:
            try:
                for c in ig.fetch_media_comments(cfg, str(mid)):
                    c2 = dict(c)
                    c2["platform"] = "instagram"
                    yorumlar.append(c2)
            except Exception as e:
                print(f"IG medya {mid} yorumlari atlandi: {e}", flush=True)
    except Exception as e:
        print(f"IG yayinlanmis medya yorumlari cekilemedi: {e}", flush=True)
    # ID'ye gore tekille
    gorulen, tek = set(), []
    for c in yorumlar:
        if str(c.get("id")) not in gorulen:
            gorulen.add(str(c.get("id")))
            tek.append(c)
    return cfg, tek


def ig_cevap_gonder(cfg, yorum, metin):
    try:
        ig.comment_reply(cfg, str(yorum.get("id")), metin)
        return True, ""
    except Exception as e:
        return False, str(e)[:300]


# ---------------- YouTube ----------------
def _yt_servis(env):
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    cid = (env.get("YOUTUBE_CLIENT_ID") or "").strip()
    csec = (env.get("YOUTUBE_CLIENT_SECRET") or "").strip()
    rtok = (env.get("YOUTUBE_REFRESH_TOKEN") or "").strip()
    if not (cid and csec and rtok):
        return None
    creds = Credentials(token=None, refresh_token=rtok, client_id=cid,
                        client_secret=csec, token_uri="https://oauth2.googleapis.com/token")
    return build("youtube", "v3", credentials=creds)


def yt_yorumlari_topla(env):
    """Son videolarin yorumlarini toplar; 403 yetki hatasini acikca raporlar."""
    try:
        svc = _yt_servis(env)
    except Exception as e:
        print(f"YT: servis kurulamadi: {e}", flush=True)
        return None, [], ""
    if svc is None:
        print("YT: YOUTUBE anahtarlari yok, YouTube adimi atlaniyor.", flush=True)
        return None, [], ""
    hata = ""
    yorumlar = []
    try:
        ch = svc.channels().list(part="contentDetails", mine=True).execute()
        uploads = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
        pl = svc.playlistItems().list(part="snippet", playlistId=uploads, maxResults=10).execute()
        vids = [it["snippet"]["resourceId"]["videoId"] for it in (pl.get("items") or [])]
    except Exception as e:
        hata = _yt_hata_raporla(e)
        print(hata, flush=True)
        return svc, [], hata
    for vid in vids:
        try:
            r = svc.commentThreads().list(part="snippet,replies", videoId=vid,
                                          maxResults=100, order="time",
                                          textFormat="plainText").execute()
        except Exception as e:
            hata = _yt_hata_raporla(e)
            print(hata, flush=True)
            break
        for it in (r.get("items") or []):
            sn = ((it.get("snippet") or {}).get("topLevelComment") or {}).get("snippet") or {}
            yorumlar.append({"platform": "youtube", "id": sn.get("id") or it.get("id"),
                             "user": sn.get("authorDisplayName") or "konuk",
                             "text": (sn.get("textDisplay") or "").replace("\n", " "),
                             "video_id": vid,
                             "replies": ((it.get("replies") or {}).get("comments") or [])})
    return svc, yorumlar, hata


def _yt_hata_raporla(e):
    _resp = getattr(e, "resp", None)
    _kod = getattr(_resp, "status", None)
    _icerik = str(e)
    if _kod == 403 and ("insufficientPermissions" in _icerik or "insufficient" in _icerik.lower()):
        return ("YT HATASI: HTTP 403 insufficientPermissions - mevcut refresh token yalnizca "
                "youtube.upload yetkisine sahip; yorum okuma/yanit icin token'in "
                "https://www.googleapis.com/auth/youtube.force-ssl scope'uyla yeniden "
                f"uretilmesi gerekir. ({_icerik[:180]})")
    return f"YT HATASI: HTTP {_kod} - {_icerik[:220]}"


def yt_cevap_gonder(svc, yorum, metin):
    try:
        svc.comments().insert(part="snippet", body={"snippet": {
            "parentId": str(yorum.get("id")), "textOriginal": metin, "textDisplay": metin}}).execute()
        return True, ""
    except Exception as e:
        return False, _yt_hata_raporla(e)


def _tg_metin_gonder(env, metin, kapak=""):
    token = (env.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat = (env.get("TELEGRAM_CHAT_ID") or env.get("TELEGRAM_ADMIN_ID") or "").strip()
    if not token or not chat:
        return False
    try:
        import requests as _rq
        if kapak and os.path.exists(kapak):
            with open(kapak, "rb") as f:
                r = _rq.post(f"https://api.telegram.org/bot{token}/sendPhoto",
                             data={"chat_id": chat, "caption": metin[:1000]},
                             files={"photo": (os.path.basename(kapak), f, "image/jpeg")}, timeout=180)
        else:
            r = _rq.post(f"https://api.telegram.org/bot{token}/sendMessage",
                         json={"chat_id": chat, "text": metin[:4000]}, timeout=120)
        r.raise_for_status()
        return True
    except Exception as e:
        print(f"UYARI: Telegram gonderilemedi: {e}", flush=True)
        return False


def _kuyrugu_isle(env):
    """6 saati gecmis bekleyen yayin kuyrugunu dener; basarida Telegram bildirir."""
    try:
        import yayin_kuyrugu as _yk2
        sonuc = _yk2.isle_kuyruk(env, bildir_fn=lambda kapak, baslik, url: _tg_metin_gonder(
            env, f"{baslik}\n{url}", kapak=kapak))
        if sonuc.get("denenen"):
            print(f"Yayin kuyrugu sonucu: {sonuc}", flush=True)
        return sonuc
    except Exception as e:
        print(f"UYARI: yayin kuyrugu islenemedi: {e}", flush=True)
        return None


def _gunluk_ozet(env, state):
    """21:30-21:59 TR arasinda gunde 1 kez performans ozeti gonderir (idempotent)."""
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    simdi_tr = _dt.now(_tz.utc) + _td(hours=3)
    if not (simdi_tr.hour == 21 and simdi_tr.minute >= 30):
        return False
    durum_yol = os.path.join(ROOT, "data", "gunluk_ozet_durumu.json")
    try:
        onceki = json.load(open(durum_yol, encoding="utf-8")) or {}
    except Exception:
        onceki = {}
    bugun = simdi_tr.strftime("%Y-%m-%d")
    if onceki.get("tarih") == bugun:
        return False
    # Once isaretle (ayni gun ikinci calismada tekrar gonderilmez)
    try:
        os.makedirs(os.path.dirname(durum_yol), exist_ok=True)
        json.dump({"tarih": bugun, "denendi_at": simdi_tr.isoformat()},
                  open(durum_yol, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    except Exception:
        pass
    satirlar = [f"Günlük Stüdyo Özeti ({bugun} 21:30 TR)"]
    # Instagram son medya
    try:
        cfg = ig.ig_config(env)
        if not cfg.get("access_token"):
            cfg["access_token"] = (env.get("IG_ACCESS_TOKEN") or env.get("INSTAGRAM_ACCESS_TOKEN") or "").strip()
        if not cfg.get("ig_user_id"):
            cfg["ig_user_id"] = (env.get("INSTAGRAM_USER_ID") or env.get("IG_USER_ID")
                                 or env.get("INSTAGRAM_ACCOUNT_ID") or "").strip()
        med = ig.graph_get(cfg, f"{cfg.get('ig_user_id')}/media",
                           {"fields": "id,caption,comments_count,like_count,permalink", "limit": 1})
        ilk = ((med.get("data") or [{}])[0])
        satirlar.append(f"Instagram son Reels: ♥ {ilk.get('like_count', 0)} · yorum {ilk.get('comments_count', 0)}")
        if ilk.get("permalink"):
            satirlar.append(f"  {ilk['permalink']}")
    except Exception as e:
        satirlar.append(f"Instagram verisi alinamadi: {str(e)[:120]}")
    # YouTube son video
    try:
        svc = _yt_servis(env)
        if svc is None:
            raise RuntimeError("YT servisi yok (anahtarlar eksik)")
        ch = svc.channels().list(part="contentDetails", mine=True).execute()
        uploads = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
        pl = svc.playlistItems().list(part="snippet", playlistId=uploads, maxResults=1).execute()
        vid = ((pl.get("items") or [{}])[0].get("snippet") or {}).get("resourceId", {}).get("videoId")
        if vid:
            det = svc.videos().list(part="statistics,snippet", id=vid).execute()
            st = (((det.get("items") or [{}])[0]).get("statistics") or {})
            satirlar.append(f"YouTube son video: izlenme {st.get('viewCount', '?')} · yorum {st.get('commentCount', '?')}")
            satirlar.append(f"  https://www.youtube.com/watch?v={vid}")
    except Exception as e:
        satirlar.append(f"YouTube verisi alinamadi: {_yt_hata_raporla(e)[:160]}")
    oylar = state.get("oylar") or {}
    satirlar.append(f"A/B oyları: A={oylar.get('A', 0)} · B={oylar.get('B', 0)}"
                    + (f" · kazanan: {state.get('kazanan')}" if state.get("kazanan") else ""))
    teori = (state.get("en_begenilen_teori") or {}).get("metin")
    if teori:
        satirlar.append(f"Günün teorisi: {str(teori)[:160]}")
    return _tg_metin_gonder(env, "\n".join(satirlar))


# ---------------- ana kosu ----------------
def main(argv=None):
    ap = argparse.ArgumentParser(description="Coklu-platform topluluk yoneticisi")
    ap.add_argument("--canli", action="store_true", help="Canli cek + yanit gonder")
    ap.add_argument("--dry-run", action="store_true", help="Yanitsiz test (yazma yok)")
    ap.add_argument("--sinir", type=int, default=20, help="Bu turda cevaplanacak yorum ust siniri")
    ap.add_argument("--durum", action="store_true", help="Sadece kayit durumunu yazdir")
    args = ap.parse_args(argv)

    env = ig.load_env()
    islenenler, cevaplanan_eski, _vb = magaza_yukle()
    state = ig.load_state()
    if args.durum or not (args.canli or args.dry_run):
        print(f"Cevaplanan/islenen kayitli ID: {len(islenenler)}")
        print(f"Oylar: {state.get('oylar')} | toplam_yorum: {state.get('toplam_yorum')}")
        print(f"En iyi teori: {(state.get('en_begenilen_teori') or {}).get('metin', '-')}")
        return 0

    if args.canli and not args.dry_run:
        _kuyrugu_isle(env)
    ig_cfg, ig_yorumlar = ig_yorumlari_topla(env)
    svc, yt_yorumlar, yt_hata = yt_yorumlari_topla(env)
    tum = ig_yorumlar + yt_yorumlar
    print(f"Bulunan yorum (tekilleme oncesi): IG={len(ig_yorumlar)} YT={len(yt_yorumlar)}", flush=True)

    def yanit_fn(platform, yorum, metin):
        if platform == "youtube":
            if svc is None:
                return False, yt_hata or "YT servisi yok"
            return yt_cevap_gonder(svc, yorum, metin)
        return ig_cevap_gonder(ig_cfg, yorum, metin)

    def llm_fn(kullanici, metin, platform):
        if args.dry_run:
            return "[dry-run yaniti]"
        return llm_yanit_uret(env, state, kullanici, metin, platform)

    ozet, yeni_islenen, yeni_cevaplanan = isle_yorumlar(
        tum, state, islenenler, yanit_fn, llm_fn, dry_run=args.dry_run, sinir=args.sinir)
    print("OZET:", json.dumps(ozet, ensure_ascii=False), flush=True)
    if yt_hata:
        print(yt_hata, flush=True)
    if not args.dry_run:
        onceki_cevap = set()
        try:
            _mevcut = json.load(open(CEVAP_STORE, encoding="utf-8")) or {}
            onceki_cevap = {str(x) for x in (_mevcut.get("cevaplanan_comment_ids") or [])}
        except Exception:
            pass
        magaza_kaydet(onceki_cevap | yeni_cevaplanan, yeni_islenen)
        state["islenen_comment_ids"] = sorted(yeni_islenen)
        ig.save_state(state, "topluluk_yenilendi")
        print(f"Kaydedildi: {len(yeni_cevaplanan)} yeni yanit, oylar={state.get('oylar')}", flush=True)
        try:
            _gunluk_ozet(env, state)
        except Exception as e:
            print(f"UYARI: gunluk ozet basarisiz: {e}", flush=True)
    else:
        print("[dry-run] hicbir kayit yazilmadi, hicbir yanit gonderilmedi.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
