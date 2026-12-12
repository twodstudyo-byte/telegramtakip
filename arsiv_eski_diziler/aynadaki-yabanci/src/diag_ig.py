# -*- coding: utf-8 -*-
import json
import urllib.error
import urllib.request

env = {}
for line in open(r"C:\Users\Ayas\Documents\Varsayılan Proje\.env", encoding="utf-8"):
    line = line.strip()
    if "=" in line and not line.startswith("#"):
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
tok = env["INSTAGRAM_ACCESS_TOKEN"]
igid = env["INSTAGRAM_ACCOUNT_ID"]


def get(url):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {tok}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"raw": raw[:250]}


for label, url in [
    ("me id,name", "https://graph.facebook.com/v21.0/me?fields=id,name"),
    ("node id,name", f"https://graph.facebook.com/v21.0/{igid}?fields=id,name"),
    ("me accounts", "https://graph.facebook.com/v21.0/me/accounts?fields=id,name,instagram_business_account{id,username}"),
    ("node ig fields", f"https://graph.facebook.com/v21.0/{igid}?fields=id,username,biography,followers_count"),
    ("page->ig baglanti", f"https://graph.facebook.com/v21.0/{igid}?fields=instagram_business_account{{id,username}}"),
]:
    st, d = get(url)
    print(label, "HTTP", st, json.dumps(d, ensure_ascii=False)[:600])
