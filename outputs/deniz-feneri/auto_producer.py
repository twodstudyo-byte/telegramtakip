# -*- coding: utf-8 -*-
"""
Otomatik Reels Uretim Hatty (Bolum 1):
  1) Ses      : ElevenLabs v3 seslendirme + SFX (src/make_audio.py)
  2) Render   : 1080x1920 60fps MP4 (src/render_episode.py)
  3) Kapak    : En dramatik kareden 1080x1920 kapak.jpg
                (instagram_yoneticisi.kapak_olustur: rozet + vurucu baslik)
  4) Yayin    : (opsiyonel) Kapak + video gecici HTTPS host'a yuklenir,
                Graph API /media istegi "cover_url" ile gonderilir
                (instagram_yoneticisi.yayinla_akis)

Kullanim:
  python auto_producer.py                                  # ses + render + kapak
  python auto_producer.py --sadece-kapak                   # yalniz kapak
  python auto_producer.py --yayinla --video-url https://... # + canli yayin
  python auto_producer.py --baslik "KUTUDAN NE ÇIKTI?" --seri-no 1 --bolum-no 1
"""
import argparse
import json
import os
import subprocess

def _ffmpeg_exe():
    import shutil as _sh
    _p = _sh.which("ffmpeg")
    if _p:
        return _p
    try:
        import imageio_ffmpeg as _iof
        return _iof.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


FFMPEG_EXE = _ffmpeg_exe()

import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(BASE, "src")
sys.path.insert(0, BASE)
import instagram_yoneticisi as ig  # noqa: E402


def step(cmd, label):
    print(f"\n=== {label} ===")
    print(">", " ".join(str(c) for c in cmd))
    r = subprocess.run([str(c) for c in cmd])
    if r.returncode != 0:
        raise SystemExit(f"Adim basarisiz ({label}), cikis kodu {r.returncode}")
    return r.returncode


def dramatic_frame(mp4, out_jpg):
    """En dramatik kare: shot3 (panik, eller acik) baslangici +0.8sn; yoksa shot4/13.5sn."""
    t = 13.5
    tl_path = os.path.join(BASE, "timeline.json")
    if os.path.exists(tl_path):
        tl = json.load(open(tl_path, encoding="utf-8"))
        for want in (3, 4, 1):
            hit = [it for it in tl.get("items", []) if it.get("shot") == want]
            if hit:
                t = hit[0]["start"] + 0.8
                break
    os.makedirs(os.path.dirname(out_jpg), exist_ok=True)
    # Temiz kaynak: altyazisiz kareyi render motorundan dogrudan uret (kapakta hap gorunmesin)
    try:
        sys.path.insert(0, SRC)
        import render_episode as _re  # noqa: PLC0415
        _orig = _re.draw_subtitle
        _re.draw_subtitle = lambda *a, **k: None
        try:
            fr = _re.draw_frame(float(t))
        finally:
            _re.draw_subtitle = _orig
        fr.convert("RGB").save(out_jpg, quality=92)
        print(f"Temiz kapak kaynagi @{t:.1f}s (altyazisiz) -> {out_jpg}")
        return out_jpg
    except Exception as e:
        print(f"Temiz kare uretilemedi ({e}); ffmpeg karesine dusuluyor.")
    r = subprocess.run([FFMPEG_EXE, "-y", "-v", "error", "-ss", str(t), "-i", mp4,
                        "-frames:v", "1", out_jpg])
    if r.returncode != 0 or not os.path.exists(out_jpg):
        return None
    print(f"Dramatik kare @{t:.1f}s -> {out_jpg}")
    return out_jpg


def find_mp4(preferred):
    for cand in [preferred, os.path.join(BASE, "bolum1_viral.mp4"), os.path.join(BASE, "bolum1_final.mp4"),
                 os.path.join(BASE, "bolum-1-03-14-isimsiz-kutu.mp4")]:
        if cand and os.path.exists(cand):
            return cand
    return None


def _builtin_lines():
    sys.path.insert(0, SRC)
    import make_audio as ma  # noqa: PLC0415 - LINES builtin kaynagi
    return [{"speaker": sp, "shot": shot, "text": display, "tts": tts, "stab": stab, "speed": speed}
            for sp, shot, display, tts, stab, speed in ma.LINES]


def _gemini_models_list(key, urllib_request):
    """Google /v1beta/models listesinden generateContent destekleyen aktif modeller (flash/gemma oncelikli)."""
    out = []
    try:
        req = urllib_request.Request(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": key,
                     "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0 Safari/537.36"})
        with urllib_request.urlopen(req, timeout=60) as r:
            data = json.loads(r.read())
        for m in data.get("models", []):
            if "generateContent" not in (m.get("supportedGenerationMethods") or []):
                continue
            nm = (m.get("name") or "").replace("models/", "")
            if nm:
                out.append(nm)
    except Exception:
        pass

    def _rk(nm):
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

    out.sort(key=_rk)
    return out


def groq_senaryo_uret(bolum_no, guest_name=None):
    """Birincil senaryo yazici: Groq (llama-3.3-70b-versatile).

    Kilitli viral metinleri BIREBIR korur; yalnizca tts duygu etiketlerini/vurguyu
    iyilestirir. Dogrulama gecemezse None doner (builtin'e dusulur) - uretim asla bozulmaz.
    """
    import urllib.request as _ur
    env = ig.load_env()
    key = env.get("GROQ_API_KEY")
    if not key:
        print("Groq: GROQ_API_KEY yok (.env), builtin senaryoya dusuluyor.")
        return None
    # Istenen model birincil; Groq'da yoksa/kaldirildiysa guncel modellere dus
    _primary = env.get("GROQ_MODEL") or "llama-3.3-70b-versatile"
    _candidates = [_primary]  # 1. sira: yalniz Groq llama; hata -> Gemini kesif -> OpenRouter free
    model = _primary
    expected = _builtin_lines()
    locked = [{"speaker": d["speaker"], "shot": d["shot"], "text": d["text"]} for d in expected]
    guest_note = (f"Konuk takipci @{guest_name} adini metinlerden BIRINE dogal bicimde BIR KEZ ekle."
                  if guest_name else "Konuk takipci ekleme; metinleri aynen birak.")
    prompt = (
        "Sen viral dikey Reels senaryo yazarisin. Asagidaki kilitli 6 sahnelik metinleri BIREBIR koru; "
        "yalnizca her satirin 'tts' alanina [whispers]/[gasps] etiketleri, ... duraklamalari ve BUYUK HARF "
        "vurgular ekleyerek duygu yonunu zenginlestir. Turkce dil bilgisi eksiksiz olsun. "
        f"{guest_note}\n"
        "Cikti SADECE su JSON biciminde olsun: {\"lines\":[{\"speaker\":...,\"shot\":...,\"text\":...,\"tts\":...,\"stab\":0.22,\"speed\":1.15}]}\n"
        f"Kilitli metinler: {json.dumps(locked, ensure_ascii=False)}"
        "URETIM TARZI (teknik - konular tamamen ozgun): Baska sayfalarin hikaye/konu/dizilerini KOPYALAMA; kendi ozgun hikayeni yaz. "
        "Anlatim: ikinci tekil sahis dis ses + karakterler arasi kisa keskin suphe diyaloglari. "
        "Bolum 2+ acilisi onceki secimin sonucunu hatirlatan bir cumleyle baslar. "
        "Final cagrisini A/B harfleriyle degil, dogrudan soru cumlesiyle yaz."
    )
    _UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
           "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
    lines, last_err = [], None
    for _model in _candidates:
        for _fmt in (True, False):  # once json_object, olmazsa serbest cikti
            body_d = {
                "model": _model,
                "messages": [
                    {"role": "system", "content": "Sadece gecerli JSON dondur, baska metin yazma."},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.7,
                "max_tokens": 2048,
            }
            if _fmt:
                body_d["response_format"] = {"type": "json_object"}
            req = _ur.Request("https://api.groq.com/openai/v1/chat/completions",
                              data=json.dumps(body_d).encode("utf-8"), method="POST",
                              headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                       "User-Agent": _UA, "Accept": "application/json"})
            try:
                with _ur.urlopen(req, timeout=180) as r:
                    data = json.loads(r.read())
                content = data["choices"][0]["message"]["content"]
                s = content.find("{")
                e = content.rfind("}")
                parsed = json.loads(content[s:e + 1]) if s >= 0 else json.loads(content)
                lines = parsed.get("lines") or parsed.get("senaryo") or []
                if lines:
                    model = _model
                    break
                last_err = RuntimeError("bos lines")
            except Exception as e:
                last_err = e
                continue
        if lines:
            break
    if not lines:
        # Gemini fallback: gemini-3-flash-preview -> gemma-4-31b-it (404/429 dahil her hatada siradakine gec)
        _gk = env.get("GEMINI_API_KEY")
        if _gk:
            import urllib.request as _ur2
            _gmodels = list(dict.fromkeys([(env.get("GEMINI_MODEL") or "gemini-flash-latest"), "gemini-flash-latest"]
                                           + _gemini_models_list(_gk, _ur2) + ["gemma-4-31b-it"]))[:8]
            for _gm in _gmodels:
                try:
                    _body = {"contents": [{"parts": [{"text": prompt}]}],
                             "generationConfig": {"responseMimeType": "application/json",
                                                  "temperature": 0.7, "maxOutputTokens": 4096}}
                    _req = _ur2.Request(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{_gm}:generateContent",
                        data=json.dumps(_body).encode("utf-8"),
                        headers={"x-goog-api-key": _gk, "Content-Type": "application/json",
                                 "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0 Safari/537.36"},
                        method="POST")
                    with _ur2.urlopen(_req, timeout=180) as _r:
                        _resp = json.loads(_r.read())
                    _parts = _resp.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                    _txt = "".join(p.get("text", "") for p in _parts)
                    _s, _e = _txt.find("{"), _txt.rfind("}")
                    _parsed = json.loads(_txt[_s:_e + 1]) if _s >= 0 else {}
                    lines = _parsed.get("lines") or _parsed.get("senaryo") or []
                    if lines:
                        model = _gm
                        break
                except Exception as _ge:
                    last_err = _ge
                    continue
        if not lines and env.get("OPENROUTER_API_KEY"):
            try:
                import urllib.request as _ur3
                _obody = {"model": "openrouter/free",
                          "messages": [{"role": "system", "content": "Sadece gecerli JSON dondur."},
                                       {"role": "user", "content": prompt}],
                          "temperature": 0.7, "max_tokens": 4096}
                _oreq = _ur3.Request(
                    "https://openrouter.ai/api/v1/chat/completions",
                    data=json.dumps(_obody).encode("utf-8"),
                    headers={"Authorization": f"Bearer {env.get('OPENROUTER_API_KEY')}",
                             "Content-Type": "application/json",
                             "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0 Safari/537.36"},
                    method="POST")
                with _ur3.urlopen(_oreq, timeout=180) as _or:
                    _oresp = json.loads(_or.read())
                _txt = _oresp["choices"][0]["message"]["content"]
                _s, _e = _txt.find("{"), _txt.rfind("}")
                _parsed = json.loads(_txt[_s:_e + 1]) if _s >= 0 else {}
                lines = _parsed.get("lines") or _parsed.get("senaryo") or []
                if lines:
                    model = "openrouter/free"
            except Exception as _oe:
                last_err = _oe
        if not lines:
            print(f"Groq+Gemini+OpenRouter basarisiz ({last_err}); builtin senaryoya dusuluyor.")
            return None
    # --- dogrulama: speaker/shot/text kilitli metinle birebir (konuk eki haric) ---
    if len(lines) != len(expected):
        print(f"Groq: satir sayisi uyumsuz ({len(lines)} != {len(expected)}), builtin kullaniliyor.")
        return None
    def _norm(s):
        return " ".join(str(s).replace("@", " @").split()).replace(" @ ", "@").strip().lower()
    for got, exp in zip(lines, expected):
        if got.get("speaker") != exp["speaker"] or got.get("shot") != exp["shot"]:
            print("Groq: speaker/shot uyumsuz, builtin kullaniliyor.")
            return None
        gt = _norm(got.get("text", ""))
        et = _norm(exp["text"])
        if guest_name:
            gt = gt.replace(f"@{guest_name.lower()}", "").replace(" ,", ",").strip()
            gt = " ".join(gt.split())
        if gt != et:
            print(f"Groq: metin dogrulamasi gecemedi (shot {exp['shot']}), builtin kullaniliyor.")
            return None
    out = []
    for got, exp in zip(lines, expected):
        # Toplam sure 25-30sn: tum satirlar hizli (bilinmeyen 1.15, digerleri 1.20)
        spd = 1.15 if got["speaker"] == "bilinmeyen" else 1.20
        out.append({"speaker": got["speaker"], "shot": got["shot"],
                    "text": got.get("text", exp["text"]), "tts": got.get("tts") or exp["tts"],
                    "stab": 0.22, "speed": spd})
    print(f"Groq senaryo dogrulandi ({model}): {len(out)} satir.")
    return out


def _konuk_enjekte(lines, name):
    """Takipci adini senaryoya BIR KEZ dogal bicimde ekler; eklenirse True doner."""
    if not name:
        return False
    joined = " ".join(d["text"] for d in lines)
    if f"@{name}" in joined:
        return False
    for d in lines:
        if d["speaker"] != "mert":
            continue
        if "bu benim el yazım!" in d["text"]:
            d["text"] = d["text"].replace("bu benim el yazım!", f"bu benim el yazım, @{name}!")
            d["tts"] = d["tts"].replace("EL YAZIM!", f"EL YAZIM, @{name}!")
            return True
        if "Kimsin sen?" in d["text"]:
            d["text"] = d["text"].replace("Kimsin sen?", f"Kimsin sen, @{name}?")
            d["tts"] = d["tts"].replace("Kimsin SEN?!", f"Kimsin sen, @{name}?!")
            return True
    return False


def senaryo_hazirla(bolum_no, groq=True):
    """Birincil: Groq senaryo motoru. Yedek: builtin LINES. Konuk takipci bir kez dahil edilir.

    Groq dogrularsa / konuk eklenirse senaryo.json yazilir (make_audio bunu okur);
    ikisi de yoksa senaryo.json kaldirilir (builtin). Donus: dahil edilen guest|None.
    """
    state = ig.load_state()
    guest = state.get("gunun_takipcisi") or {}
    name = str(guest.get("kullanici", "")).lstrip("@")
    senaryo_path = os.path.join(BASE, "senaryo.json")
    if name and guest.get("kullanildi_bolum") == bolum_no:
        if os.path.exists(senaryo_path):
            os.remove(senaryo_path)
        print(f"Senaryo: @{name} bu bolumde zaten kullanildi; konuk eklenmeyecek.")
        name = ""
        guest = {}
    lines = groq_senaryo_uret(bolum_no, guest_name=name or None) if groq else None
    kaynak = "groq" if lines else "builtin"
    if not lines:
        lines = _builtin_lines()
    injected = _konuk_enjekte(lines, name) if name else False
    if kaynak == "builtin" and not injected:
        if os.path.exists(senaryo_path):
            os.remove(senaryo_path)
        print("Senaryo: builtin kullaniliyor (senaryo.json yok).")
        return None
    json.dump(lines, open(senaryo_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if kaynak == "groq":
        arsiv = os.path.join(BASE, f"groq_senaryo_bolum{bolum_no}.json")
        json.dump(lines, open(arsiv, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if injected:
        print(f"Senaryo ({kaynak}): @{name} bir replikte dogal bicimde yer aldi -> senaryo.json")
        return guest
    print(f"Senaryo ({kaynak}) -> senaryo.json")
    return None


def konuk_isaretle(guest, bolum_no):
    if not guest:
        return
    state = ig.load_state()
    g = state.get("gunun_takipcisi") or {}
    if g.get("kullanici") == guest.get("kullanici"):
        g["kullanildi_bolum"] = bolum_no
        state["gunun_takipcisi"] = g
        state["son_konuk_kullanimi"] = {"kullanici": g.get("kullanici"), "bolum": bolum_no}
        ig.save_state(state, "konuk_takipci_senaryoda_kullanildi")
        print(f"Konuk {g.get('kullanici')} bolum {bolum_no} icin isaretlendi (tek kullanim).")


FON_PROMPT_DEFAULT = ("dark cinematic ambient background music, slow minor piano notes, "
                      "subtle tension strings, rain-soaked night atmosphere, lo-fi tape hiss, "
                      "no vocals, loopable, very quiet and melancholic")


def muzik_uret(bolum_no, prompt=None, atla=False):
    """ElevenLabs sound-generation ile 30sn atmosfer muzigi; olmazsa sentetik pad fallback."""
    if atla:
        print("Muzik adimi atlandi (--muzik-atla).")
        return None
    import urllib.error as _ue
    import urllib.request as _ur
    prompt = prompt or FON_PROMPT_DEFAULT
    music_dir = os.path.join(BASE, "assets", "music")
    os.makedirs(music_dir, exist_ok=True)
    env = ig.load_env()
    key = env.get("ELEVENLABS_API_KEY")
    if key:
        try:
            body = json.dumps({"text": prompt, "duration_seconds": 30,
                               "prompt_influence": 0.35}).encode("utf-8")
            req = _ur.Request("https://api.elevenlabs.io/v1/sound-generation", data=body, method="POST",
                              headers={"xi-api-key": key, "Content-Type": "application/json",
                                       "Accept": "audio/mpeg"})
            with _ur.urlopen(req, timeout=300) as r:
                data = r.read()
            if len(data) > 10000:
                for fn in ("fon.mp3", "fon.wav"):
                    p = os.path.join(music_dir, fn)
                    if os.path.exists(p):
                        os.remove(p)
                out = os.path.join(music_dir, "fon.mp3")
                open(out, "wb").write(data)
                arch = os.path.join(music_dir, f"bolum{bolum_no}_fon.mp3")
                open(arch, "wb").write(data)
                print(f"Muzik (ElevenLabs sound-generation): {out} ({len(data)} B)")
                return out
            print("Muzik: kisa bos yanit, fallback senteze geciliyor.")
        except Exception as e:
            print(f"Muzik: ElevenLabs basarisiz ({e}); sentetik pad fallback kullaniliyor.")
    # --- sentetik pad fallback (Am - F - C - G, yumusak kup...) ---
    import wave as _wav
    import numpy as _np
    SR = 44100
    dur = 30
    t = _np.linspace(0, dur, SR * dur, endpoint=False)
    chords = [[110.0, 130.81, 164.81, 246.94], [87.31, 110.0, 130.81, 220.0],
              [130.81, 164.81, 196.0, 293.66], [98.0, 123.47, 146.83, 246.94]]
    sig = _np.zeros_like(t)
    seg = dur / len(chords)
    for ci, freqs in enumerate(chords):
        m = (t >= ci * seg) & (t < (ci + 1) * seg)
        env = _np.sin(_np.pi * (t[m] - ci * seg) / seg) ** 1.5
        for fi, f in enumerate(freqs):
            sig[m] += (0.22 / (fi + 1)) * _np.sin(2 * _np.pi * f * t[m]) * env
            sig[m] += (0.05 / (fi + 1)) * _np.sin(4 * _np.pi * f * t[m]) * env
    rng = _np.random.default_rng(7)
    noise = _np.cumsum(rng.normal(0, 1, len(sig))) * 0.002
    sig = sig + noise * _np.linspace(0, 1, len(sig))
    sig *= 1.0 / max(float(_np.max(_np.abs(sig))), 1e-6) * 0.5
    out = os.path.join(music_dir, "fon.wav")
    with _wav.open(out, "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(SR)
        wf.writeframes((sig * 32767).astype("int16").tobytes())
    arch = os.path.join(music_dir, f"bolum{bolum_no}_fon.wav")
    import shutil as _sh
    _sh.copyfile(out, arch)
    print(f"Muzik (sentetik fallback): {out}")
    return out


def main():
    ap = argparse.ArgumentParser(description="Otomatik Reels uretim hatty (ses+render+kapak+yayin)")
    ap.add_argument("--baslik", default="KUTUDAN NE ÇIKTI?", help="Kapak basligi")
    ap.add_argument("--seri-no", type=int, default=1)
    ap.add_argument("--seri-adi", default=None, help="Dizi adi (kapak rozeti dizi adini kullanir)")
    ap.add_argument("--bolum-no", type=int, default=1)
    ap.add_argument("--cikti", default="bolum1_final.mp4", help="Render cikis MP4 adi (bolum klasorunde)")
    ap.add_argument("--yayinla", action="store_true", help="Kapak+video yukle ve Graph API ile yayinla (cover_url)")
    ap.add_argument("--video-url", default=None, help="Yayinlanacak videonun herkese acik HTTPS URL'i")
    ap.add_argument("--atla-ses", action="store_true")
    ap.add_argument("--atla-render", action="store_true")
    ap.add_argument("--sadece-kapak", action="store_true", help="Ses/render atla, yalniz kapak uret")
    ap.add_argument("--muzik-atla", action="store_true", help="Fon muzigi uretimini atla")
    ap.add_argument("--muzik-prompt", default=None, help="ElevenLabs fon muzigi promptu (varsayilan karanlik ambient)")
    ap.add_argument("--groq-atla", action="store_true", help="Groq senaryo motorunu atla (dogrudan builtin senaryo)")
    ap.add_argument("--telegram-onay", action="store_true", help="Videoyu Telegram onayina gonder; onay gelene (veya 2 saate) kadar yayinlama")
    args = ap.parse_args()

    guest = None
    if not args.sadece_kapak:
        guest = senaryo_hazirla(args.bolum_no, groq=not args.groq_atla)
        muzik_uret(args.bolum_no, prompt=args.muzik_prompt, atla=args.muzik_atla)
    if not args.sadece_kapak and not args.atla_ses:
        step([sys.executable, os.path.join(SRC, "make_audio.py")], "1/4 Ses (Groq senaryo + ElevenLabs + SFX + fon/yagmur %12)")
        konuk_isaretle(guest, args.bolum_no)
    mp4_path = os.path.join(BASE, args.cikti)
    if not args.sadece_kapak and not args.atla_render:
        step([sys.executable, os.path.join(SRC, "render_episode.py"), "render", args.cikti], "2/4 Render (1080x1920 @60fps)")

    print("\n=== 3/4 Kapak (thumbnail) ===")
    src_frame = None
    mp4 = find_mp4(mp4_path)
    if mp4:
        src_frame = dramatic_frame(mp4, os.path.join(BASE, "qc", "kapak_kaynak.jpg"))
    kapak = ig.kapak_olustur(seri_no=args.seri_no, bolum_no=args.bolum_no,
                             baslik=args.baslik, kaynak=src_frame, seri_adi=args.seri_adi)
    print("Kapak hazir:", kapak, f"({args.seri_adi or ('SERİ ' + str(args.seri_no))} • BÖLÜM {args.bolum_no} / {args.baslik})")

    if args.telegram_onay:
        print("\n=== 4/4 Telegram Onay Bekleme ===")
        try:
            import telegram_ajan as _tg
            _tg.izleme_kaydet_ve_gonder(BASE, mp4, kapak, seri_adi=args.seri_adi,
                                        seri_no=args.seri_no, bolum_no=args.bolum_no, baslik=args.baslik)
            print("Video Telegram onayinda bekliyor; 'Onayla' yazarsan yayinlanir (2 saatte yanit yoksa otomatik).")
        except Exception as e:
            print(f"Telegram onay adimi atlandi: {e}")
    elif args.yayinla:
        print("\n=== 4/4 Canli Yayin (cover_url ile) ===")
        video_dosyasi = None if args.video_url else mp4
        r = ig.yayinla_akis(video_dosyasi=args.video_dosyasi, video_url=args.video_url,
                            baslik=args.baslik, seri_no=args.seri_no, bolum_no=args.bolum_no,
                            kaynak=src_frame, seri_adi=args.seri_adi)
        if r.get("dry_run"):
            print("Not: Token yok/kuru calisma - payload yukarida basilip birakildi. Yayin icin .env'e IG anahtarlari gerekli.")
    else:
        print("\nYayin adimi atlandi (--yayinla vermediniz).")
    print("\nTAMAM: auto_producer bitti.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
