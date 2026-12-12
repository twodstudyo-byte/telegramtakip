# -*- coding: utf-8 -*-
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mert_rig import draw_mert  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

VARIANTS = [
    ("normal-sakin", dict(mouth="closed", eyes="normal", brow="normal", armL=14, armR=22)),
    ("sok-AH", dict(mouth="AH", eyes="wide", brow="surprised", gaze=(0, 0.3), armL=30, armR=48, elbowR=30)),
    ("endise-EH", dict(mouth="EH", eyes="worried", brow="worried", gaze=(0, 0.5), tilt=4, armL=20, armR=55, elbowR=45)),
    ("telefono-OO", dict(mouth="OO", eyes="wide", brow="surprised", prop="phone", armR=95, elbowR=70, armL=14)),
    ("el-agizda", dict(mouth="closed", eyes="wide", brow="surprised", hand_over_mouth=True, armL=18)),
    ("kizgin", dict(mouth="EH", eyes="normal", brow="angry", tilt=-3, armL=40, armR=70, elbowR=25)),
]

cell_w, cell_h = 620, 470
sheet = Image.new("RGB", (cell_w * 3, cell_h * 2), (24, 30, 40))
d = ImageDraw.Draw(sheet)
for i, (name, kw) in enumerate(VARIANTS):
    layer, _piv = draw_mert(head_w=190, **kw)
    x = (i % 3) * cell_w + cell_w // 2 - layer.width // 2
    y = (i // 3) * cell_h + 26
    sheet.paste(layer, (x, y), layer)
    d.text(((i % 3) * cell_w + 12, (i // 3) * cell_h + cell_h - 32), name, fill=(255, 230, 160))
out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "qc", "mert_test.png")
sheet.save(out)
print("saved", out, sheet.size)
