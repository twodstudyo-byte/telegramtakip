# -*- coding: utf-8 -*-
"""Karakter testi: 3 karakteri yan yana gorsel QC icin ciz."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from PIL import Image, ImageDraw
from son_sefer_rig import draw_character

W, H = 1080, 1920
canvas = Image.new("RGB", (W, H), (16, 18, 24))
d = ImageDraw.Draw(canvas)

specs = [
    ("arda",  dict(head_w=340, mouth="AH", eyes="wide", brow="surprised",
                   gaze=(0.0, -0.7), tilt=-3, breath=0.4, armL=42, armR=48,
                   elbowL=20, elbowR=24)),
    ("selim", dict(head_w=340, mouth="EH", eyes="normal", brow="angry",
                   gaze=(0.3, 0.1), tilt=2, breath=-0.2, armL=20, armR=64,
                   elbowL=16, elbowR=54, prop="ticket")),
    ("defne", dict(head_w=330, mouth="EH", eyes="worried", brow="worried",
                   gaze=(-0.3, 0.2), tilt=-4, breath=0.2, armL=24, armR=30,
                   elbowL=18, elbowR=26)),
]
xs = [180, 540, 900]
for i, (ch, kw) in enumerate(specs):
    layer, piv = draw_character(ch, **kw)
    canvas.paste(layer, (int(xs[i] - piv[0]), int(560 - piv[1])), layer)

d.text((540, 1880), "SON SEFER - KARAKTER QC", fill=(255, 220, 140), anchor="mm")
canvas.save(os.path.join(HERE, "..", "qc", "son_sefer", "karakter_test.jpg"), quality=92)
print("saved karakter_test.jpg")
