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


def _agent_loop():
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
