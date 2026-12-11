# -*- coding: utf-8 -*-
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
EP = os.path.dirname(HERE)
sys.path.insert(0, EP)
import instagram_yoneticisi as ig  # noqa: E402

kapak = os.path.join(EP, "kapak.jpg")
print("kapak:", kapak, os.path.getsize(kapak), "B")
try:
    url = ig.gecici_https_yukle(kapak)
    print("COVER_URL:", url)
except Exception as e:
    print("YUKLEME BASARISIZ:", e)
