import os,sys,tempfile,io
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ['DATABASE_PATH']=str(Path(tempfile.mkdtemp())/'test.db')
os.environ['COOKIE_SECURE']='1';os.environ.pop('PUBLIC_ORIGIN',None);os.environ.pop('RENDER_EXTERNAL_URL',None)
from fastapi.testclient import TestClient
from app import app,DB
import research
from pypdf import PdfWriter
import pytest
ROOT=Path(__file__).resolve().parents[1]
H={'x-scholarlens':'1'}
def register(c,email):
    r=c.post('/api/auth',headers=H,json={'mode':'register','email':email,'password':'longpassword123'});assert r.status_code==200,r.text;assert 'Secure' in r.headers['set-cookie'];return dict(H,**{'x-csrf-token':r.json()['csrf']})
@pytest.fixture
def c():
    with TestClient(app,base_url='https://testserver') as client:yield client

def upload(c,h):
    r=c.post('/api/papers',headers=h,files=[('files',(f'sample-{n}.pdf',(ROOT/'static'/f'sample-{n}.pdf').read_bytes(),'application/pdf')) for n in 'ab']);assert r.status_code==201,r.text;return [p['id'] for p in r.json()['uploaded']]

def test_full_workflow(c):
    h=register(c,'main@example.test');ids=upload(c,h)
    assert len(c.get('/api/papers').json())==2
    summary=c.post('/api/summary',headers=h,json={'ids':[ids[0]]}).json(); assert 'simulated sensors' in summary['sections']['methodology'][0]['quote'];assert summary['sections']['results'][0]['page']==2
    r=c.post('/api/compare',headers=h,json={'ids':ids});assert r.status_code==200,r.text;assert len(r.json()['papers'])==2;assert any(x['kind']=='gap' for x in r.json()['items'])
    r=c.post('/api/ask',headers=h,json={'ids':ids,'question':'packet delivery'});assert r.status_code==200;assert len({x['citations'][0]['paper_id'] for x in r.json()['items']})==2
    for item in r.json()['items']:
        for ref in item['citations']:
            source=c.get(f"/api/papers/{ref['paper_id']}/page/{ref['page']}").json();assert ref['quote'] in research.clean(source['text'])
    assert c.get(f'/api/papers/{ids[0]}/pdf').content.startswith(b'%PDF-');assert len(c.get('/api/history').json())==3
    assert c.delete('/api/papers/'+ids[0],headers=h).status_code==200;assert c.get('/api/history').json()==[]
    assert c.post('/api/account/delete',headers=h,json={'password':'longpassword123'}).status_code==200;assert c.get('/api/papers').status_code==401

def test_isolation_and_csrf(c):
    h=register(c,'owner@example.test');ids=upload(c,h)
    assert c.delete('/api/papers/'+ids[0],headers=H).status_code==403
    assert c.post('/api/ask',headers=dict(h,Origin='https://evil.test'),json={'ids':ids,'question':'test'}).status_code==403
    c2=TestClient(app,base_url='https://testserver');h2=register(c2,'other@example.test')
    assert c2.get('/api/papers').json()==[]
    for path in ['/page/1','/pdf']:assert c2.get('/api/papers/'+ids[0]+path).status_code==404
    assert c2.post('/api/ask',headers=h2,json={'ids':ids,'question':'test'}).status_code==404

def test_invalid_and_empty_pdf(c):
    h=register(c,'invalid@example.test');assert c.post('/api/papers',headers=h,files={'files':('bad.pdf',b'not pdf','application/pdf')}).status_code==400
    b=io.BytesIO();w=PdfWriter();w.add_blank_page(width=200,height=200);w.write(b)
    assert c.post('/api/papers',headers=h,files={'files':('blank.pdf',b.getvalue(),'application/pdf')}).status_code==400
    assert c.get('/api/papers').json()==[]

def test_no_evidence_and_page_bounds(c):
    h=register(c,'bounds@example.test');ids=upload(c,h)
    assert c.get('/api/papers/'+ids[0]+'/page/999').status_code==404
    assert c.post('/api/ask',headers=h,json={'ids':ids,'question':'zzxxyyqq'}).json()['items']==[]
    assert c.post('/api/compare',headers=h,json={'ids':[ids[0]]}).status_code==400

def test_ai_quote_validation_and_consent(c,monkeypatch):
    h=register(c,'ai@example.test');ids=upload(c,h);monkeypatch.setenv('GEMINI_API_KEY','fake-key')
    q='Adaptive routing achieved 92% packet delivery, compared with 81% for fixed routing.'
    def mock(*a,**kw):return {'items':[{'claim':'Study A reports 92% packet delivery.','kind':'finding','citations':[{'paper_id':ids[0],'page':2,'quote':q}]},{'claim':'invented','kind':'finding','citations':[{'paper_id':ids[0],'page':1,'quote':'This quote does not occur in the source.'}]}]}
    monkeypatch.setattr(research,'ai_call',mock)
    data={'ids':ids,'question':'packet delivery','mode':'ai'}
    assert c.post('/api/ask',headers=h,json=data).status_code==400
    r=c.post('/api/ask',headers=h,json=dict(data,consent=True));assert r.status_code==200,r.text;assert len(r.json()['items'])==1
    assert r.json()['items'][0]['citations'][0]['page']==2
    def compare_mock(*a,**kw):return {'items':[{'kind':'difference','claim':'Different environments show different delivery rates.','citations':[{'paper_id':ids[0],'page':2,'quote':q},{'paper_id':ids[1],'page':2,'quote':'Adaptive routing achieved 75% packet delivery, compared with 80% for fixed routing.'}]},{'kind':'contradiction','claim':'Only one paper cited','citations':[{'paper_id':ids[0],'page':2,'quote':q}]}]}
    monkeypatch.setattr(research,'ai_call',compare_mock)
    r=c.post('/api/compare',headers=h,json=dict(data,consent=True));assert r.status_code==200,r.text;assert len(r.json()['items'])==1

def test_provider_failure(c,monkeypatch):
    h=register(c,'failure@example.test');ids=upload(c,h);monkeypatch.setenv('GEMINI_API_KEY','fake-key')
    def fail(*a,**kw):raise research.ProviderError('Provider quota exceeded.')
    monkeypatch.setattr(research,'ai_call',fail)
    r=c.post('/api/ask',headers=h,json={'ids':ids,'question':'packet delivery','mode':'ai','consent':True});assert r.status_code==502
    assert c.get('/api/history').json()==[]

def test_frontend_and_headers(c):
    r=c.get('/');assert r.status_code==200;assert 'ScholarLens' in r.text;assert "script-src 'self'" in r.headers['content-security-policy'];assert c.get('/static/app.js').status_code==200;assert c.get('/health').json()=={'ok':True}
