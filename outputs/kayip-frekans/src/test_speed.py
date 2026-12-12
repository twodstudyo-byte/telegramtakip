# -*- coding: utf-8 -*-
"""speed yonu testi: uzun metin, 0.7 vs 1.2 - sure karsilastirmasi"""
import json, os, urllib.request, subprocess, tempfile
key=None
for line in open(r'C:\Users\Ayas\Documents\Varsayılan Proje\.env',encoding='utf-8'):
    if line.startswith('ELEVENLABS_API_KEY='): key=line.strip().split('=',1)[1].strip()
text = ("Gece yarısı olmuştu ve şehrin bütün ışıkları sönmüştü. Tren hiç durmadan "
        "ilerliyordu, vagon sallanıyordu ve yolcular sessizce oturuyordu. Anons sesi "
        "hoparlörden geldiğinde herkes aynı anda başını kaldırdı ve kapıya baktı.")
vid = "7VqWGAWwo2HMrylfKrcm"
for spd in (0.7, 1.2):
    body = {"text": text, "model_id": "eleven_v3",
            "voice_settings": {"stability": 0.3, "similarity_boost": 0.8,
                               "style": 0.6, "use_speaker_boost": True, "speed": spd}}
    req = urllib.request.Request(f"https://api.elevenlabs.io/v1/text-to-speech/{vid}",
                                 data=json.dumps(body).encode(), method="POST")
    req.add_header("xi-api-key", key); req.add_header("Content-Type", "application/json")
    mp3 = urllib.request.urlopen(req, timeout=120).read()
    p = os.path.join(tempfile.gettempdir(), f"spdlong_{spd}.mp3")
    open(p,"wb").write(mp3)
    d = subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",p],
                       capture_output=True, text=True).stdout.strip()
    print(f"speed={spd} -> dur={d}")
