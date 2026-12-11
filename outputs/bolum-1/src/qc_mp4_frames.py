# -*- coding: utf-8 -*-
"""MP4 kare piksel QC: her kritik anda beklenen renk ozellikleri."""
import numpy as np
from PIL import Image

BASE = r"outputs\bolum-1\qc\son_sefer"


def load(n):
    return np.asarray(Image.open(f"{BASE}\\{n}.png").convert("RGB"), int)


def frac(a, cond):
    return float(cond(a).mean())


def near(a, rgb, tol=40):
    return (np.abs(a[:, :, 0] - rgb[0]) < tol) & (np.abs(a[:, :, 1] - rgb[1]) < tol) & \
           (np.abs(a[:, :, 2] - rgb[2]) < tol)


def band(a, y0, y1, x0=0, x1=1080):
    return a[y0:y1, x0:x1]


results = []

# v_0005: genis acilis - ust baslik + altyazi + mor DIS SES etiketi
a = load("v_0005")
r = {}
r["baslik beyaz (y280-320)"] = frac(band(a, 280, 320), lambda z: near(z, (255, 255, 255), 30).all(axis=-1)) > 0.02
r["altyazi pill (y1310-1410)"] = frac(band(a, 1310, 1410), lambda z: (z.sum(-1) < 130)) > 0.25
r["DIS SES mor etiket"] = frac(band(a, 1250, 1296), lambda z: near(z, (150, 110, 230), 45).all(axis=-1)) > 0.005
results.append(("t=0.5 wide", r))

# v_0160: Selim - SELIM etiketi (altin) + altyazi
a = load("v_0160")
r = {}
r["SELIM etiketi altin (y1250-1296)"] = frac(band(a, 1250, 1296), lambda z: near(z, (206, 168, 74), 45).all(axis=-1)) > 0.005
r["ten rengi merkezde"] = frac(band(a, 750, 1050, 380, 700), lambda z: near(z, (230, 190, 154), 45).all(axis=-1)) > 0.10
r["altyazi beyaz (y1330-1395)"] = frac(band(a, 1330, 1395), lambda z: near(z, (255, 255, 255), 30).all(axis=-1)) > 0.02
results.append(("t=16.0 selim", r))

# v_0225: anahtar close-up - altin + kan + DEFNE etiketi
a = load("v_0225")
r = {}
r["altin anahtar (y540-1260)"] = frac(band(a, 540, 1260, 420, 660), lambda z: near(z, (208, 178, 98), 50).all(axis=-1)) > 0.01
r["koyu kan (y540-1260)"] = frac(band(a, 540, 1260, 420, 660), lambda z: near(z, (126, 16, 22), 45).all(axis=-1)) > 0.004
r["DEFNE etiketi (y1250-1296)"] = frac(band(a, 1250, 1296), lambda z: near(z, (86, 190, 140), 45).all(axis=-1)) > 0.005
results.append(("t=22.5 key", r))

# v_0276: final - A/B kartlari + sari CTA + altyazi GIZLI
a = load("v_0276")
r = {}
r["A kirmizi serit (x95-125,y1170-1310)"] = frac(band(a, 1170, 1310, 95, 125), lambda z: near(z, (255, 84, 64), 55).all(axis=-1)) > 0.05
r["B mavi serit (x95-125,y1340-1480)"] = frac(band(a, 1340, 1480, 95, 125), lambda z: near(z, (72, 160, 255), 55).all(axis=-1)) > 0.05
r["sari CTA (y1495-1555)"] = frac(band(a, 1495, 1555), lambda z: near(z, (255, 214, 10), 55).all(axis=-1)) > 0.004
r["altyazi etiketi YOK (y1248-1298)"] = frac(band(a, 1248, 1298), lambda z: near(z, (150, 110, 230), 45).all(axis=-1)) < 0.001
r["ust baslik beyaz (y280-320)"] = frac(band(a, 280, 320), lambda z: near(z, (255, 255, 255), 30).all(axis=-1)) > 0.02
results.append(("t=27.6 final", r))

ok = True
for name, r in results:
    print(f"[{name}]")
    for k, v in r.items():
        print("   ", "OK " if v else "HATA", k)
        ok = ok and v
print("SONUC:", "HEPSI GECTI" if ok else "HATA VAR")
