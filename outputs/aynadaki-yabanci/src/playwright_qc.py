# -*- coding: utf-8 -*-
"""Playwright QC: kare temas sayfasinin ekran goruntusu (AGENTS.md kural 3)."""
import os
import pathlib
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from playwright.sync_api import sync_playwright  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
EP = os.path.dirname(HERE)
qc_dir = os.path.join(EP, "qc")
import glob as _glob  # noqa: E402
imgs = sorted(_glob.glob(os.path.join(qc_dir, "t*.png")))
tags = "".join(f'<img src="{os.path.basename(p)}" style="width:260px">' for p in imgs)
html_path = os.path.join(qc_dir, "qc_sayfasi.html")
open(html_path, "w", encoding="utf-8").write(
    '<html><body style="margin:0;background:#111;display:flex;gap:8px;flex-wrap:wrap;padding:8px">'
    + tags + "</body></html>")
print("qc html:", len(imgs), "kare")
page = pathlib.Path(html_path).resolve()
out = os.path.join(EP, "qc", "playwright_qc.png")
with sync_playwright() as pw:
    b = pw.chromium.launch()
    pg = b.new_page(viewport={"width": 1400, "height": 1000})
    pg.goto(page.as_uri())
    pg.wait_for_timeout(1500)
    pg.screenshot(path=out, full_page=True)
    b.close()
print("playwright qc ok:", out)
