# -*- coding: utf-8 -*-
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
EP = os.path.dirname(HERE)
sys.path.insert(0, EP)
import instagram_yoneticisi as ig  # noqa: E402

env = ig.load_env()
cfg = ig.ig_config(env)
print("token:", ig.mask(cfg.get("access_token")), "| ig_user_id:", cfg.get("ig_user_id"))
me, latest, comments = ig.live_fetch(cfg)
print("kullanici:", me)
print("en yeni medya:", latest)
print("yorum sayisi:", len(comments))
for u, t in comments:
    print(f"@{u}: {t[:160]}")

# id'li ham cekim (yanit gondermek icin gerekli)
if latest:
    page = ig.graph_get(cfg, f"{latest['id']}/comments",
                        {"fields": "id,text,username,timestamp", "limit": 100})
    print("\n--- id'li yorumlar ---")
    for c in page.get("data") or []:
        print(c.get("id"), "| @", c.get("username"), "|", (c.get("text") or "")[:140])
