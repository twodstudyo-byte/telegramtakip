import sys

sys.path.insert(0, r"C:\Users\Ayas\Documents\Varsayılan Proje\outputs\bolum-1")
import telegram_ajan as tg  # noqa: E402

cfg = tg.env_cfg()
mid, link = tg.publish_pending(cfg)
print("MEDIA_ID:", mid)
print("PERMALINK:", link)
