import os
import subprocess
import sys
from datetime import datetime, timedelta

sys.path.insert(0, r"C:\Users\Ayas\Documents\Varsayılan Proje\outputs\bolum-1")
import telegram_ajan as tg  # noqa: E402

folder = r"C:\Users\Ayas\Documents\Varsayılan Proje\outputs\deniz-feneri"
full_mp4 = os.path.join(folder, "deniz-feneri-bolum1.mp4")
kapak = os.path.join(folder, "kapak.jpg")
cfg = tg.env_cfg()

# pending kaydini (tam cozunurluklu yol ile) garantile
state = tg.load_pending()
pend = state.get("pending") or {}
if pend.get("mp4") != full_mp4:
    state["pending"] = {
        "folder": folder, "mp4": full_mp4, "kapak": kapak,
        "seri_adi": "DENIZ FENERI BEKÇISI", "seri_no": 5, "bolum_no": 1,
        "baslik": "DENIZ SUSTU!",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "expires_at": (datetime.now() + timedelta(hours=2)).isoformat(timespec="seconds"),
    }
    tg.save_pending(state)
    print("pending kaydedildi")
else:
    print("pending zaten var, bitis:", pend.get("expires_at"))

# kucuk onizleme kopyasi (720p, hizli yukleme)
prev = os.path.join(folder, "qc", "telegram_preview.mp4")
subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", full_mp4,
                "-vf", "scale=720:1280", "-r", "30", "-c:v", "libx264",
                "-preset", "fast", "-crf", "27", "-c:a", "aac", "-b:a", "96k", prev], check=True)
print("preview:", prev, os.path.getsize(prev), "B")

chat = cfg["admin"]
soru = "Onaylıyor musun, yoksa değiştireyim mi?"
tg.send_video(cfg, chat, prev, f"DENIZ FENERI BEKÇISI • Bölüm 1\nDENIZ SUSTU!\n\n{soru}")
print("video gonderildi")
tg.send_photo(cfg, chat, kapak, f"Kapak: DENIZ FENERI BEKÇISI • Bölüm 1\n{soru}")
print("kapak gonderildi")
tg.send_message(cfg, chat, "Deniz Feneri Bekçisi hazır.\n" + soru + " (2 saat içinde yanıt yoksa otomatik yayınlanacak.)")
print("mesaj gonderildi")
