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


try:
    from flask import Flask

    app = Flask(__name__)

    @app.route("/")
    def index():
        return "TwodStudyo VM Aktif"

    @app.route("/health")
    def health():
        return "ok"

    def serve():
        port = int(os.environ.get("PORT", "10000"))
        app.run(host="0.0.0.0", port=port)

except ImportError:  # Flask yoksa stdlib yedegi
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            ok = self.path in ("/", "/health")
            body = b"TwodStudyo VM Aktif" if self.path == "/" else (b"ok" if ok else b"not found")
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
