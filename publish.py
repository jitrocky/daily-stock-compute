"""Deliver scan results to the private site using GitHub OIDC. Results are never committed here."""
import json, os, sys, time
from pathlib import Path
import requests

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
HDRS = {'User-Agent': UA, 'Accept': 'application/json', 'Accept-Language': 'en-CA,en;q=0.9'}

root = Path(__file__).resolve().parent
latest = json.loads((root / 'data/latest.json').read_text(encoding='utf-8'))
date = latest['scanDate']
req_url = os.environ['ACTIONS_ID_TOKEN_REQUEST_URL']
req_token = os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']
sep = '&' if '?' in req_url else '?'
oidc = requests.get(req_url + sep + 'audience=dailystock-scan-ingest',
                    headers={'Authorization': 'Bearer ' + req_token}, timeout=20)
oidc.raise_for_status()
token = oidc.json()['value']
r = requests.post('https://dailystock-ingest.personal-5bd.workers.dev/api/scan-ingest',
                  headers={**HDRS, 'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'},
                  data=json.dumps(latest, ensure_ascii=False).encode(), timeout=30)
print('ingest HTTP', r.status_code)
if r.status_code not in (200, 201):
    print(r.text[:300]); sys.exit(1)
for attempt in range(15):
    s = requests.get('https://dailystock-ingest.personal-5bd.workers.dev/api/scan-status', headers=HDRS, timeout=20)
    if s.status_code == 200 and s.json().get('latest') == date:
        print('private site verified:', date); break
    time.sleep(10)
else:
    sys.exit('ingest accepted but private site status did not advance')
