import os
import sys

sys.path.insert(0, r"C:\Users\Ayas\Documents\Varsayılan Proje\outputs\bolum-1")
import telegram_ajan as tg  # noqa: E402

folder = r"C:\Users\Ayas\Documents\Varsayılan Proje\outputs\deniz-feneri"
r = tg.izleme_kaydet_ve_gonder(
    folder,
    os.path.join(folder, "deniz-feneri-bolum1.mp4"),
    os.path.join(folder, "kapak.jpg"),
    seri_adi="DENIZ FENERI BEKÇISI", seri_no=5, bolum_no=1, baslik="DENIZ SUSTU!",
)
print("PREVIEW:", r)
