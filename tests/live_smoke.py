"""Real HTTP(S) smoke test, including optional real Gemini call with synthetic data."""
import argparse,uuid,sys,requests
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--base-url',default='https://localhost:8001');p.add_argument('--ca-bundle');p.add_argument('--ai',action='store_true');args=p.parse_args();s=requests.Session();s.trust_env=False;s.verify=args.ca_bundle or True;base=args.base_url.rstrip('/');pw='test-password-'+uuid.uuid4().hex;headers={'x-scholarlens':'1'}
def api(method,path,**kw):
 r=s.request(method,base+path,headers=headers,timeout=120,**kw);r.raise_for_status();return r.json()
assert api('GET','/health')['ok'];auth=api('POST','/api/auth',json={'mode':'register','email':'smoke-'+uuid.uuid4().hex[:12]+'@example.test','password':pw});headers['x-csrf-token']=auth['csrf']
try:
 root=Path(__file__).resolve().parents[1]/'static';files=[('files',(f'sample-{x}.pdf',(root/f'sample-{x}.pdf').read_bytes(),'application/pdf')) for x in 'ab'];ids=[d['id'] for d in api('POST','/api/papers',files=files)['uploaded']];assert len(ids)==2
 assert api('POST','/api/summary',json={'ids':[ids[0]]})['sections']['results'][0]['page']==2
 assert api('POST','/api/compare',json={'ids':ids})['items']
 r=api('POST','/api/ask',json={'ids':ids,'mode':'ai' if args.ai else 'extractive','consent':args.ai,'question':'What packet delivery percentages were reported for adaptive routing?'})
 assert r['items'],r
 for item in r['items']:
  for ref in item['citations']:
   page=api('GET',f"/api/papers/{ref['paper_id']}/page/{ref['page']}");assert ' '.join(ref['quote'].split()) in ' '.join(page['text'].split())
 assert len(api('GET','/api/history'))==3
 print('Live workflow passed; mode:',r['mode'])
finally:api('POST','/api/account/delete',json={'password':pw})
