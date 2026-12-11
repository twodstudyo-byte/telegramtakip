import os
import sys

sys.path.insert(0, r"C:\Users\Ayas\Documents\Varsayılan Proje\outputs\bolum-1")
import telegram_ajan as tg  # noqa: E402

folder = r"C:\Users\Ayas\Documents\Varsayılan Proje\outputs\emanet-dolabi"
r = tg.izleme_kaydet_ve_gonder(
    folder,
    os.path.join(folder, "emanet-dolabi-bolum1.mp4"),
    os.path.join(folder, "kapak.jpg"),
    seri_adi="EMANET DOLABI", seri_no=4, bolum_no=1, baslik="13 NUMARALI DOLAP!",
)
print("PREVIEW:", r)
