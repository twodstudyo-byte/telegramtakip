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

STYLE_TAGS = ("2D anime illustration style, cinematic lighting, rich digital art, "
              "clean background space for character, no text, 9:16 vertical")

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


def pollinations_key():
    d = HERE
    for _ in range(6):
        p = os.path.join(d, ".env")
        if os.path.exists(p):
            for line in open(p, encoding="utf-8"):
                if line.startswith("POLLINATIONS_API_KEY="):
                    return line.strip().split("=", 1)[1].strip()
        d = os.path.dirname(d)
    return None


def gen_pollinations(prompt, width=1080, height=1920, retries=3):
    """Ana alan (pollinations.ai/{prompt}) artik 404 donuyor; gen.pollinations.ai
    API anahtari istiyor. Anahtar varsa gen alani, yoksa istenen ana alan denenir."""
    enc = urllib.parse.quote(prompt, safe="")
    pkey = pollinations_key()
    if pkey:
        url = f"https://gen.pollinations.ai/image/{enc}?width={width}&height={height}&model=flux"
        hdrs = {"Authorization": f"Bearer {pkey}"}
    else:
        url = f"https://pollinations.ai/{enc}?width={width}&height={height}&model=flux&nologo=true"
        hdrs = {}
    last = None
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


def generate(name, prompt, provider="auto", model="gemini-3-pro-image", aspect="9:16"):
    prompt = with_tags(prompt)
    if provider in ("auto", "gemini"):
        key = find_key()
        if key:
            try:
                data, src = gen_gemini(key, prompt, model, aspect)
                print(name, "OK", src)
                return save_bytes(data, name)
            except Exception as e:
                if provider == "gemini":
                    raise
                print(f"{name}: Gemini basarisiz ({e}); Pollinations yedege dusuluyor...")
                if not is_quota_error(e):
                    print(f"{name}: (kota disi hata olsa da yedek deneniyor)")
        elif provider == "gemini":
            raise RuntimeError("GEMINI_API_KEY yok")
        else:
            print(f"{name}: GEMINI_API_KEY yok, dogrudan Pollinations")
    data, src = gen_pollinations(prompt)
    print(name, "OK", src)
    return save_bytes(data, name)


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
