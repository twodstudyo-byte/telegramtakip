# -*- coding: utf-8 -*-
"""
Arka plan uretimi: Google Gemini (Nano Banana) ONCE denenir; kota 0 /
429 donerse otomatik YEDEK olarak Pollinations.ai (flux) kullanilir.

  python gemini_bg.py --name bg1_room --prompt "..."
  python gemini_bg.py --episode          # Bolum 1'in 4 arka planini sirasiyla uretir
  python gemini_bg.py --name bg1_room --prompt "..." --provider pollinations

Anahtar: proje kokundeki .env -> GEMINI_API_KEY (yoksa dogrudan Pollinations)
Cikti: assets/bg/<name>.png|jpg  (renderer bu dosyalari otomatik kullanir)
Her promptun sonuna zorunlu stil etiketleri eklenir.
"""
import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
EP = os.path.dirname(HERE)
BG_DIR = os.path.join(EP, "assets", "bg")

STYLE_TAGS = ("consistent 2D graphic novel thriller illustration style, 2D anime illustration style, "
              "graphic novel ink outlines, cel shading, cinematic lighting, rich digital art, "
              "clean background space for character, "
              "CONSISTENCY LOCK: identical character design in every frame — same face, same hairstyle and hair color, "
              "same outfit and clothing colors, same accessories; same workshop/apartment location layout in every frame; "
              "single dominant light source, deep blue-teal palette with warm amber accents in every frame, "
              "no redesign, no costume changes, no new characters, "
              "no text, no letters, no words, no gibberish signs, blank signs, 9:16 vertical")

EPISODE_PROMPTS = {
    "bg1_room": ("Modern software developer room in Istanbul at 3 AM, rainy night: large window on the left "
                 "with rain droplets and a dim blue street lamp glow seeping in, dual monitors with soft code "
                 "glow on a desk in the lower right, warm desk lamp pool of light, bookshelf, volumetric light "
                 "rays through rain haze, deep blue and teal palette with warm amber accents, cinematic depth of field"),
    "bg2_desk": ("Close-up of a dark wooden developer desk at night: two glowing monitors softly blurred in the "
                 "background showing abstract code, a smartphone lying face-up on the right side of the desk, coffee "
                 "cup, keyboard edge, warm monitor light mixing with cool blue window light, shallow depth of field, "
                 "large empty dark desk surface in the lower-center foreground"),
    "bg3_window": ("View from inside through a rain-soaked apartment window onto a wet Istanbul street at night: "
                   "single blue street lamp with halo in fog, rain streaks and droplets on glass in sharp foreground, "
                   "blurred apartment lights, wet street reflection below, melancholic cinematic mood, deep blue palette"),
    "bg4_door": ("Inside a dim apartment entrance hall at night: a closed wooden door in the upper center with a thin "
                 "line of warm light under it, wet floor with rain sheen near the door, a coat rack and shoes at the "
                 "side, cool blue shadows, mysterious cinematic lighting, empty floor space in the lower center"),
}


def find_key():
    d = HERE
    for _ in range(6):
        p = os.path.join(d, ".env")
        if os.path.exists(p):
            for line in open(p, encoding="utf-8"):
                if line.startswith("GEMINI_API_KEY="):
                    return line.strip().split("=", 1)[1].strip()
        d = os.path.dirname(d)
    return None


def with_tags(prompt):
    p = prompt.strip()
    return p if STYLE_TAGS in p else f"{p}, {STYLE_TAGS}"


def save_bytes(data, name):
    if data[:3] == b"\xff\xd8\xff":
        ext = ".jpg"
    elif data[:4] == b"\x89PNG":
        ext = ".png"
    elif data[:4] == b"RIFF":
        ext = ".webp"
    else:
        ext = ".jpg"
    os.makedirs(BG_DIR, exist_ok=True)
    out = os.path.join(BG_DIR, name + ext)
    open(out, "wb").write(data)
    print("SAVED", out, len(data), "B")
    return out


def gen_gemini(key, prompt, model, aspect):
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseModalities": ["IMAGE"],
            "imageConfig": {"aspectRatio": aspect},
        },
    }
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=json.dumps(body).encode("utf-8"),
        headers={"x-goog-api-key": key, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=300) as r:
        resp = json.loads(r.read())
    parts = resp.get("candidates", [{}])[0].get("content", {}).get("parts", [])
    for part in parts:
        inline = part.get("inlineData") or part.get("inline_data")
        if inline and inline.get("data"):
            return base64.b64decode(inline["data"]), "gemini:" + model
    raise RuntimeError("Gemini yanitinda gorsel yok: " + json.dumps(resp)[:300])


def pollinations_keys():
    """POLLINATIONS_API_KEY virgulle ayrilmis anahtar havuzu olabilir (sk1,sk2,sk3).

    Tek anahtar tek elemanli liste olarak doner. Once ortam degiskeni (GitHub secret),
    sonra yukari .env dosyasi aranir.
    """
    raw = (os.environ.get("POLLINATIONS_API_KEY") or "").strip()
    if not raw:
        d = HERE
        for _ in range(6):
            p = os.path.join(d, ".env")
            if os.path.exists(p):
                for line in open(p, encoding="utf-8"):
                    if line.startswith("POLLINATIONS_API_KEY="):
                        raw = line.strip().split("=", 1)[1].strip().strip('"').strip("'")
                        break
            if raw:
                break
            d = os.path.dirname(d)
    return [k.strip().strip('"').strip("'") for k in (raw or "").split(",") if k.strip()]


def pollinations_key():
    """Havuzun ilk anahtari (geriye uyumluluk)."""
    ks = pollinations_keys()
    return ks[0] if ks else None


def gen_pollinations(prompt, width=1080, height=1920, retries=3, seed=None):
    """Yalniz gen.pollinations.ai (anahtarli) kullanilir; anahtar havuzu sirayla denenir.

    Ana alan (pollinations.ai/{prompt}) kaldirildi (404 donuyor); POLLINATIONS_API_KEY
    yoksa olu alan 3 kez denenmez, fail-fast ile hemen hata firlatilir.
    HTTP 401/402/429 alinan anahtar beklemeden havuzdaki sonraki anahtara devredilir;
    tum anahtarlar tukenirse son hata firlatilir (generate() painterly yedege duser).
    """
    keys = pollinations_keys()
    if not keys:
        raise RuntimeError("POLLINATIONS_API_KEY yok; olu pollinations.ai alani fail-fast atlandi")
    enc = urllib.parse.quote(prompt, safe="")
    url = f"https://gen.pollinations.ai/image/{enc}?width={width}&height={height}&model=flux"
    if seed is not None:
        url += f"&seed={int(seed)}"
    last = None
    for kidx, pkey in enumerate(keys):
        hdrs = {"Authorization": f"Bearer {pkey}"}
        for attempt in range(1, retries + 1):
            try:
                req = urllib.request.Request(url, headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) bolum1-studio/1.0",
                    "Accept": "image/*",
                    **hdrs,
                })
                with urllib.request.urlopen(req, timeout=300) as r:
                    data = r.read()
                if len(data) < 8000 or data[:3] not in (b"\xff\xd8\xff", b"\x89PN", b"RIFF"):
                    raise RuntimeError(f"Gelen veri gorsel degil ({len(data)} B, {data[:40]!r})")
                return data, "pollinations:flux"
            except urllib.error.HTTPError as e:
                last = e
                if e.code in (401, 402, 429):
                    print(f"  Pollinations anahtar#{kidx + 1}/{len(keys)} HTTP {e.code}; "
                          "havuzdaki sonraki anahtara geciliyor (beklemeden)...")
                    break
                print(f"  Pollinations deneme {attempt} basarisiz: {e}")
                if attempt < retries:
                    time.sleep(8 * attempt)
            except Exception as e:
                last = e
                print(f"  Pollinations deneme {attempt} basarisiz: {e}")
                if attempt < retries:
                    time.sleep(8 * attempt)
    raise last


def is_quota_error(e):
    msg = str(e).lower()
    code = getattr(e, "code", None)
    return code in (402, 403, 429) or "quota" in msg or "limit: 0" in msg or "insufficient" in msg


def _painterly_fallback(name, errors=None):
    """Son cati: bg_painterly ile kodla cizilmis sahne uretir (sistem asla cokmez)."""
    import io as _io
    import bg_painterly as bgp
    low = name.lower()
    if "desk" in low:
        bkey = "bg2_desk"
    elif "window" in low:
        bkey = "bg3_window"
    elif "door" in low or "metro" in low:
        bkey = "bg4_door"
    else:
        bkey = "bg1_room"
    img = bgp.BUILDERS[bkey]()
    buf = _io.BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    out = save_bytes(buf.getvalue(), name)
    print(f"{name}: YEDEK bg_painterly:{bkey} -> {out} (AI hatalari: {errors})")
    return out


_LAST_POLL_TS = None


def generate(name, prompt, provider="auto", model="gemini-3-pro-image", aspect="9:16"):
    """Gemini -> Pollinations (anahtarli gen alani) -> bg_painterly yedegi.

    Hicbir AI hatasi generate()'i dusurmez: istisnalar loglanir ve zincir
    temiz bicimde painterly kodla cizilmis sahneyle sonuclanir.
    Sahne uretimleri arasinda hiz limitine takilmamak icin en az 2,5 sn birakilir.
    """
    global _LAST_POLL_TS
    prompt = with_tags(prompt)
    errors = []
    if provider in ("auto", "gemini"):
        key = find_key()
        if key:
            try:
                data, src = gen_gemini(key, prompt, model, aspect)
                print(name, "OK", src)
                return save_bytes(data, name)
            except Exception as e:
                errors.append(f"Gemini({model}): {type(e).__name__}: {e}")
                print(f"{name}: Gemini basarisiz ({e}); sonraki yedege geciliyor...")
                if is_quota_error(e):
                    print(f"{name}: (gorsel kotasi dolu/limit 0; pollinations deneniyor)")
        elif provider == "gemini":
            errors.append("Gemini: GEMINI_API_KEY yok")
            print(f"{name}: GEMINI_API_KEY yok; sonraki yedege geciliyor...")
        else:
            print(f"{name}: GEMINI_API_KEY yok, dogrudan Pollinations")
    if provider in ("auto", "pollinations"):
        if not pollinations_keys():
            errors.append("Pollinations: POLLINATIONS_API_KEY yok (fail-fast, olu ana alan denenmedi)")
            print(f"{name}: POLLINATIONS_API_KEY yok; olu pollinations.ai alani denenmeden painterly yedege dusuluyor...")
        else:
            try:
                _simdi = time.time()
                if _LAST_POLL_TS is not None and _simdi - _LAST_POLL_TS < 2.5:
                    _bekle = 2.5 - (_simdi - _LAST_POLL_TS)
                    print(f"{name}: hiz siniri araligi icin {_bekle:.1f} sn bekleniyor...")
                    time.sleep(_bekle)
                _LAST_POLL_TS = time.time()
                data, src = gen_pollinations(prompt)
                print(name, "OK", src)
                return save_bytes(data, name)
            except Exception as e:
                errors.append(f"Pollinations: {type(e).__name__}: {e}")
                print(f"{name}: Pollinations basarisiz ({e}); painterly yedege dusuluyor...")
    print(f"{name}: tum AI yedekleri dus tu; bg_painterly cizimine dusuluyor...")
    return _painterly_fallback(name, errors)


def main():
    ap = argparse.ArgumentParser(description="Arka plan uretici (Gemini -> Pollinations fallback)")
    ap.add_argument("--name", default=None)
    ap.add_argument("--prompt", default=None)
    ap.add_argument("--model", default="gemini-3-pro-image")
    ap.add_argument("--provider", choices=["auto", "gemini", "pollinations"], default="auto")
    ap.add_argument("--episode", action="store_true", help="Bolum 1'in 4 arka planini uret")
    args = ap.parse_args()

    if args.episode:
        ok, fail = [], []
        for name, prompt in EPISODE_PROMPTS.items():
            dest = None
            for ext in (".png", ".jpg", ".jpeg", ".webp"):
                cand = os.path.join(BG_DIR, name + ext)
                if os.path.exists(cand) and os.path.getsize(cand) > 8000:
                    dest = cand
                    break
            if dest:
                print(f"{name}: zaten var ({dest}), atlaniyor")
                ok.append(name)
                continue
            try:
                generate(name, prompt, provider=args.provider, model=args.model)
                ok.append(name)
            except Exception as e:
                print(f"{name}: BASARISIZ {e}")
                fail.append(name)
            time.sleep(3)
        print(f"Episode BG bitti. OK: {ok} FAIL: {fail}")
        return 0 if not fail else 1

    if not args.name or not args.prompt:
        ap.error("--name ve --prompt gerekli (veya --episode kullanin)")
    out = generate(args.name, args.prompt, provider=args.provider, model=args.model)
    print("done:", out)
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
