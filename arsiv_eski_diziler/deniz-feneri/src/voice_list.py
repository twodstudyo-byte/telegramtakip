# -*- coding: utf-8 -*-
import json, urllib.request
key=None
for line in open(r'C:\Users\Ayas\Documents\Varsayılan Proje\.env',encoding='utf-8'):
    if line.startswith('ELEVENLABS_API_KEY='): key=line.strip().split('=',1)[1].strip()
req=urllib.request.Request('https://api.elevenlabs.io/v2/voices?show_legacy=false',headers={'xi-api-key':key})
data=json.loads(urllib.request.urlopen(req,timeout=60).read())
vs=data['voices']
print('total',len(vs))
tr=[v for v in vs if (v.get('labels') or {}).get('language')=='tr']
print('TR count',len(tr))
for v in tr:
    l=v.get('labels') or {}
    print(f"{l.get('gender','')} {l.get('age','')} {l.get('accent','')} | {v['name']} | {v['voice_id']} | {v.get('description','')[:110]}")
# also non-tr labelled but maybe turkish names? print female search terms
print('\n--- female all (first 40) ---')
fem=[v for v in vs if (v.get('labels') or {}).get('gender')=='female'][:40]
for v in fem:
    l=v.get('labels') or {}
    print(f"{l.get('language','')} {l.get('age','')} | {v['name']} | {v['voice_id']}")
