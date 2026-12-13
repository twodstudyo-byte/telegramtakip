# -*- coding: utf-8 -*-
"""
Render.com Web Service baslatici (ucretsiz plan kapanmamak icin).

- Arka plan thread'inde telegram_ajan.py botunu calistirir (Telegram + 7/24 yorum hatti).
- Ana thread'de PORT (varsayilan 10000) uzerinden / adresinde "TwodStudyo VM Aktif"
  yaniti veren hafif Flask sunucusu acar (Flask yoksa stdlib http.server yedegi).
"""
import os
import sys
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_AKTIF_DIZI = os.path.join(_HERE, "outputs", "kayip-frekans")
sys.path.insert(0, _AKTIF_DIZI)


KESIN_ONAY_KELIMELERI = ("onayla", "yayınla", "yayinla", "/onayla", "/yayinla")


URETIM_TETIKLEYICILERI = {
    "/belgesel": "birlesik", "belgesel üret": "birlesik",
    "/cizgifilm": "birlesik", "çizgi film üret": "birlesik",
    "/bolum": "birlesik", "bölüm üret": "birlesik",
}


def _uretim_tetikleyici(metin):
    """Uretim tetikleyicisi yalnizca '/' ile baslayan kesin komutta kabul edilir.

    Mesajda rastgele 'belgesel/cizgi film/bolum' gecmesi (veya slashsiz tam
    cumleler) uretim baslatmaz; telegram_ajan.py ile birebir ayni kural.
    """
    import re as _re_tetik
    t = str(metin or "").replace("İ", "i").replace("I", "ı").lower()
    t = _re_tetik.sub(r"\s+", " ", t).strip()
    if not t.startswith("/"):
        return None
    parcalar = t.split()
    ilk = parcalar[0].split("@")[0]
    if len(parcalar) == 1 and ilk in ("/belgesel", "/cizgifilm", "/bolum"):
        # Uc komutun tamami tek birlesik 16:9 hattina yonlenir (telegram_ajan ile ayni).
        return "birlesik"
    return None


def _kesin_onay(metin):
    """Video onay filtresi: mesajin TAMAMI (strip().lower()) kesin onay kelimesiyse True.

    telegram_ajan.py ile birebir ayni kural; uzun cumlelerdeki 'ok/evet/tamam'
    gecmeleri kesinlikle onay sayilmaz.
    """
    return str(metin or "").strip().lower() in KESIN_ONAY_KELIMELERI


GOZETMEN_ILK_BEKLEME_SN = 10   # acilista ilk tarama en gec 10 sn icinde
GOZETMEN_ARALIK_SN = 180       # sonraki taramalar 3 dakikada bir


def _kapak_yenile_komutu(metin):
    """'/kapak_yenile' kesin komutu mu? (tek token; @botname eki dusurulur).

    telegram_ajan.py ile birebir ayni kural: cumle icinde gecen kelimeler
    veya slashsiz metin komut sayilmaz.
    """
    t = str(metin or "").replace("İ", "i").lower().strip()
    if not t.startswith("/"):
        return False
    parcalar = t.split()
    return len(parcalar) == 1 and parcalar[0].split("@")[0] == "/kapak_yenile"


BIRLESIK_WORKFLOW = "birlesik-16x9.yml"
_GITHUB_REPO_VARSAYILAN = "twodstudyo-byte/telegramtakip"


def _github_dispatch(workflow=None, inputs=None):
    """GitHub Actions workflow_dispatch tetikler; (basarili, aciklama) doner.

    telegram_ajan.py _github_dispatch ile birebir ayni davranis: basari
    YALNIZCA HTTP 204'tur; aksi durumda status kodu + yanit govdesi aciklamada
    yer alir, sessizce basari varsayilmaz.
    """
    import requests as _rq
    workflow = workflow or BIRLESIK_WORKFLOW
    token = (str(os.environ.get("GITHUB_TOKEN") or "")).strip()
    if not token:
        # .env (varsa) uzerinden de bak: anahtar basligi deger uretmeden komut calistirmaz.
        try:
            _env_yol = os.path.join(_HERE, ".env")
            if os.path.exists(_env_yol):
                for _satir in open(_env_yol, encoding="utf-8"):
                    if _satir.startswith("GITHUB_TOKEN="):
                        token = _satir.strip().split("=", 1)[1].strip().strip('"').strip("'")
                        break
        except Exception:
            pass
    if not token:
        return False, "GITHUB_TOKEN tanimli degil; workflow tetiklenemedi."
    repo = (str(os.environ.get("GITHUB_REPOSITORY") or "") or _GITHUB_REPO_VARSAYILAN).strip()
    url = f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/dispatches"
    headers = {"Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28",
               "User-Agent": "render-web/1.0",
               "Authorization": f"Bearer {token}"}
    govde = {"ref": "main"}
    if inputs:
        govde["inputs"] = dict(inputs)
    try:
        r = _rq.post(url, json=govde, headers=headers, timeout=60)
    except Exception as e:
        return False, f"GitHub API istegi basarisiz ({type(e).__name__}: {str(e)[:250]})"
    if r.status_code == 204:
        return True, "HTTP 204"
    return False, f"HTTP {r.status_code} dondu: {(r.text or '')[:300]}"


def _birlesik_tetikle():
    """Birlesik 16:9 hattini GitHub Actions uzerinden tetikler.

    Calisma noktasi telegram_ajan.main'dir (render_web agent loop onu barindirir);
    bu yardimci ayni dispatch akisinin render_web tarafindaki aynasidir.
    Eski workflow adlari (gunluk-bolum/cizgi-film/haftalik-belgesel) KULLANILMAZ.
    """
    return _github_dispatch(BIRLESIK_WORKFLOW, inputs={"mod": "yukle", "konu": ""})


def _oto_dongu():
    """Render arka plan gozetmeni: ilk tarama 10 sn icinde, sonra 3 dakikada bir.

    Sifir-kacak tam otonom zamanlayici: servis acildigi gibi ilk sessiz tarama
    (cron sigortasi dahil) calisir; ardindan her 180 saniyede bir tekrarlanir.
    """
    time.sleep(GOZETMEN_ILK_BEKLEME_SN)
    while True:
        try:
            import oto_onarim as _oto
            _oto.sessiz_tarama_yap(manuel=False)
        except Exception as e:
            print("oto_onarim gozetmen hatasi:", e, flush=True)
        time.sleep(GOZETMEN_ARALIK_SN)


_OTO_BASLADI = {"v": False}


def _agent_loop():
    if not _OTO_BASLADI["v"]:
        _OTO_BASLADI["v"] = True
        os.environ["_OTO_DONGU_RENDER"] = "1"  # telegram_ajan.main ayni donguyu ikinci kez baslatmasin
        threading.Thread(target=_oto_dongu, daemon=True, name="oto-onarim-gozetmen").start()
    while True:
        try:
            import telegram_ajan as tg
            rc = tg.main()
            print(f"telegram_ajan cikti (kod {rc}), 5 sn sonra yeniden...", flush=True)
        except Exception as e:
            print("telegram_ajan hata:", e, flush=True)
        time.sleep(5)


TIKTOK_TXT_DOSYALARI = (
    "tiktokTbhVqjvKcqr1G3PitFTkQS5eLHRRGwPT.txt",
    "tiktokTbhVqjvKcqr1G3PitFTKQSSeLHRRGwPT.txt",
)

_TERMS_HTML = """<!DOCTYPE html><html lang="tr"><head><meta charset="utf-8"><title>KAYIP FREKANS - Kullanim Kosullari</title>
<meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body style="font-family:sans-serif;max-width:760px;margin:40px auto;padding:0 16px;line-height:1.6;color:#222">
<h1>Kullanim Kosullari / Terms of Service</h1>
<p>Bu site, 2D Studyo'nun yapay zeka destekli interaktif gerilim dizisi <strong>KAYIP FREKANS</strong>
ve diger dijital iceriklerinin yayini icin kullanilir.</p>
<h2>1. Hizmetin kapsami</h2>
<p>Sitedeki icerikler eglence amacli kurgusal hikayelerdir. TikTok ile giris yalnizca icerik yayini
ve hesap dogrulamasi icin kullanilir; hicbir kisisel veri ucuncu taraflara satilmaz.</p>
<h2>2. Kullanici sorumluluklari</h2>
<p>Kullanicilar siteyi hukuka ve platform kurallarina uygun kullanir. Iceriklerin yeniden dagitimi
yazarin iznine tabidir.</p>
<h2>3. Degisiklikler</h2>
<p>Bu kosullar zaman zaman guncellenebilir; guncel surum bu sayfada yayinlanir.</p>
<hr><p lang="en">By accessing this site you agree to these terms. Content is fictional entertainment
produced by 2D Studyo. TikTok login is used only for publishing and account verification.</p>
</body></html>"""

_PRIVACY_HTML = """<!DOCTYPE html><html lang="tr"><head><meta charset="utf-8"><title>KAYIP FREKANS - Gizlilik Politikasi</title>
<meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body style="font-family:sans-serif;max-width:760px;margin:40px auto;padding:0 16px;line-height:1.6;color:#222">
<h1>Gizlilik Politikasi / Privacy Policy</h1>
<h2>1. Toplanan bilgiler</h2>
<p>TikTok girisi sirasinda yalnızca yetkilendirilen hesap kimligine bagli erisim anahtarlari
(access token / refresh token) sunucu tarafinda guvenli sekilde saklanir. Izleyici yorumlari
yalnizca hikaye katilimi (oylama) amacli islenir.</p>
<h2>2. Kullanim amaci</h2>
<p>Veriler yalnizca icerik yayini, hesap dogrulamasi ve izleyici katiliminin yonetimi icin kullanilir;
ucuncu taraflara satilmaz veya kiralanmaz.</p>
<h2>3. Saklama ve silme</h2>
<p>Erisim anahtarlari islem suresince saklanir; istediginizde site yoneticisine ulasarak
hesap baglantinizin kaldirilmasini ve verilerinizin silinmesini talep edebilirsiniz.</p>
<hr><p lang="en">TikTok OAuth tokens are stored securely on the server and used only for publishing
and account verification. Contact the site owner to request removal of your data.</p>
</body></html>"""


def _callback_html(params):
    import html as _html
    def _g(k):
        v = params.get(k) or ""
        return _html.escape(str(v))
    return f"""<!DOCTYPE html><html lang="tr"><head><meta charset="utf-8"><title>OAuth Callback</title></head>
<body style="font-family:sans-serif;max-width:760px;margin:40px auto;padding:0 16px;line-height:1.6;color:#222">
<h1>TikTok OAuth Callback</h1>
<p>Asagidaki parametreler TikTok'tan donmustur. <strong>code</strong> tek kullanimliktir ve
bir dakikalar icinde suresi dolabilir; token degisimi sunucuda yapilmalidir.</p>
<table border="1" cellspacing="0" cellpadding="8" style="border-collapse:collapse;word-break:break-all">
<tr><td><strong>code</strong></td><td>{_g("code")}</td></tr>
<tr><td><strong>state</strong></td><td>{_g("state")}</td></tr>
<tr><td><strong>error</strong></td><td>{_g("error")}</td></tr>
<tr><td><strong>error_description</strong></td><td>{_g("error_description")}</td></tr>
</table></body></html>"""


_MEDIA_UZANTILAR = (".mp4", ".jpg", ".jpeg", ".png", ".mov", ".webp")


def _media_kokleri():
    _ks = [os.path.join(_HERE, "data", "media_tmp"), os.path.join(_HERE, "outputs", "kayip-frekans")]
    _out = os.path.join(_HERE, "outputs")
    try:
        for _n in sorted(os.listdir(_out)):
            _p = os.path.join(_out, _n)
            if os.path.isdir(_p) and _p not in _ks:
                _ks.append(_p)
    except Exception:
        pass
    return _ks


def _media_bul(ad):
    if "/" in ad or ".." in ad:
        return None
    if os.path.splitext(ad)[1].lower() not in _MEDIA_UZANTILAR:
        return None
    for _kok in _media_kokleri():
        if os.path.exists(os.path.join(_kok, ad)):
            return (_kok, ad)
    return None


try:
    from flask import Flask

    app = Flask(__name__)

    @app.route("/")
    def index():
        return "TwodStudyo VM Aktif"

    @app.route("/health")
    def health():
        return "ok"

    @app.route("/" + TIKTOK_TXT_DOSYALARI[0])
    @app.route("/" + TIKTOK_TXT_DOSYALARI[1])
    def tiktok_dogrulama():
        from flask import Response as _Resp
        for _ad in TIKTOK_TXT_DOSYALARI:
            _p = os.path.join(_HERE, _ad)
            if os.path.exists(_p):
                return _Resp(open(_p, encoding="utf-8").read(), mimetype="text/plain; charset=utf-8")
        return "not found", 404

    @app.route("/terms")
    def terms():
        from flask import Response as _Resp
        return _Resp(_TERMS_HTML, mimetype="text/html; charset=utf-8")

    @app.route("/privacy")
    def privacy():
        from flask import Response as _Resp
        return _Resp(_PRIVACY_HTML, mimetype="text/html; charset=utf-8")

    @app.route("/callback")
    def callback():
        from flask import Response as _Resp
        from flask import request as _req
        return _Resp(_callback_html(dict(_req.args)), mimetype="text/html; charset=utf-8")

    @app.route("/media/<path:dosya>")
    def media_servis(dosya):
        from flask import abort, send_from_directory
        _bul = _media_bul(dosya)
        if not _bul:
            abort(404)
        return send_from_directory(_bul[0], _bul[1], conditional=True)

    def serve():
        port = int(os.environ.get("PORT", "10000"))
        app.run(host="0.0.0.0", port=port)

except ImportError:  # Flask yoksa stdlib yedegi
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            import urllib.parse as _up
            _parsed = _up.urlparse(self.path)
            _yol = _parsed.path
            _txt_ad = None
            for _ad in TIKTOK_TXT_DOSYALARI:
                if _yol == "/" + _ad:
                    _txt_ad = _ad
                    break
            if _txt_ad:
                _p = os.path.join(_HERE, _txt_ad)
                if os.path.exists(_p):
                    body = open(_p, "rb").read()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(404)
                self.end_headers()
                return
            if _yol.startswith("/media/"):
                _ad = _yol[len("/media/"):]
                _bul = _media_bul(_ad)
                if not _bul:
                    self.send_response(404)
                    self.end_headers()
                    return
                _kok, _ad2 = _bul
                _tam = os.path.join(_kok, _ad2)
                _boyut = os.path.getsize(_tam)
                _bas, _son, _kodu = 0, _boyut - 1, 200
                _rang = (self.headers.get("Range") or "").strip()
                if _rang.startswith("bytes="):
                    try:
                        _parca = _rang[6:].split(",")[0]
                        _a, _b = _parca.split("-")
                        _bas = int(_a) if _a else 0
                        _son = int(_b) if _b else _boyut - 1
                        _kodu = 206
                    except Exception:
                        _bas, _son, _kodu = 0, _boyut - 1, 200
                _son = min(_son, _boyut - 1)
                with open(_tam, "rb") as _f:
                    _f.seek(_bas)
                    body = _f.read(_son - _bas + 1)
                _ct = "video/mp4" if _ad2.lower().endswith(".mp4") else "application/octet-stream"
                self.send_response(_kodu)
                self.send_header("Content-Type", _ct)
                self.send_header("Accept-Ranges", "bytes")
                if _kodu == 206:
                    self.send_header("Content-Range", f"bytes {_bas}-{_son}/{_boyut}")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if _yol in ("/terms", "/privacy", "/callback"):
                if _yol == "/terms":
                    body = _TERMS_HTML.encode("utf-8")
                elif _yol == "/privacy":
                    body = _PRIVACY_HTML.encode("utf-8")
                else:
                    _qs = {k: v[0] for k, v in _up.parse_qs(_parsed.query).items()}
                    body = _callback_html(_qs).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            ok = _yol in ("/", "/health")
            body = b"TwodStudyo VM Aktif" if _yol == "/" else (b"ok" if ok else b"not found")
            self.send_response(200 if ok else 404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    def serve():
        port = int(os.environ.get("PORT", "10000"))
        ThreadingHTTPServer(("0.0.0.0", port), _Handler).serve_forever()


if __name__ == "__main__":
    if os.environ.get("RENDER_WEB_NO_AGENT") != "1":
        threading.Thread(target=_agent_loop, daemon=True, name="telegram-ajan").start()
    serve()
