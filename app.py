import os, json, re, secrets, hashlib, hmac, time, sqlite3, logging, io, csv, threading, asyncio
from pathlib import Path
from urllib.parse import urlsplit
from contextlib import contextmanager, asynccontextmanager
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse, FileResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from research import parse_pdf, sections, retrieve, compare, ask, summarize, ProviderError
from pydantic import BaseModel, Field

ROOT=Path(__file__).parent
DB=os.getenv('DATABASE_PATH',str(ROOT/'data'/'scholarlens.sqlite3'))
SECURE=os.getenv('COOKIE_SECURE','0')=='1'
PUBLIC_ORIGIN=os.getenv('PUBLIC_ORIGIN',os.getenv('RENDER_EXTERNAL_URL','')).rstrip('/')
if PUBLIC_ORIGIN:
    parsed=urlsplit(PUBLIC_ORIGIN)
    if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment or not SECURE:
        raise RuntimeError('PUBLIC_ORIGIN must be an HTTPS origin and COOKIE_SECURE must be 1.')
if os.getenv('RENDER')=='true' and (not SECURE or not PUBLIC_ORIGIN):
    raise RuntimeError('Render requires HTTPS public origin and secure cookies.')
MAX_BODY=20*1024*1024
TTL=7*86400
log=logging.getLogger('scholarlens')
@contextmanager
def db():
    Path(DB).parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(DB,timeout=15); c.row_factory=sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON'); c.execute('PRAGMA busy_timeout=15000')
    try:
        yield c; c.commit()
    except Exception:
        c.rollback(); raise
    finally: c.close()
def init():
    with db() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript('''CREATE TABLE IF NOT EXISTS accounts(id INTEGER PRIMARY KEY,email TEXT UNIQUE NOT NULL,password TEXT NOT NULL,created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,uid INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,csrf TEXT NOT NULL,expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS papers(id TEXT PRIMARY KEY,uid INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,name TEXT NOT NULL,pages TEXT NOT NULL,pdf BLOB NOT NULL,created INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS papers_owner ON papers(uid,created);
CREATE TABLE IF NOT EXISTS notes(id TEXT PRIMARY KEY,uid INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,kind TEXT NOT NULL,result TEXT NOT NULL,created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS limits(key TEXT PRIMARY KEY, count INTEGER NOT NULL, expires INTEGER NOT NULL);''')
        c.execute('DELETE FROM sessions WHERE expires<?',(int(time.time()),))
@asynccontextmanager
async def lifespan(app):
    init()
    async def cleanup():
        while True:
            await asyncio.sleep(3600)
            try:
                with db() as c:
                    c.execute("DELETE FROM sessions WHERE expires<?",(int(time.time()),))
            except Exception: log.warning("Scheduled data cleanup failed")
    task=asyncio.create_task(cleanup())
    try: yield
    finally:
        task.cancel()
        try: await task
        except asyncio.CancelledError: pass
app=FastAPI(title='ScholarLens AI',docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')
class BodyLimit:
    def __init__(self,app): self.app=app
    async def __call__(self,scope,receive,send):
        if scope['type']!='http': return await self.app(scope,receive,send)
        headers=dict(scope['headers']); n=headers.get(b'content-length',b'0')
        try: size=int(n)
        except ValueError: size=MAX_BODY+1
        if size>MAX_BODY: return await JSONResponse({'error':'Request too large.'},413)(scope,receive,send)
        if scope['method'] in {'POST','PUT','PATCH','DELETE'}:
            body=bytearray(); more=True
            while more:
                m=await receive()
                if m['type']=='http.disconnect': return
                body.extend(m.get('body',b'')); more=m.get('more_body',False)
                if len(body)>MAX_BODY: return await JSONResponse({'error':'Request too large.'},413)(scope,receive,send)
            sent=False
            async def replay():
                nonlocal sent
                if not sent: sent=True; return {'type':'http.request','body':bytes(body),'more_body':False}
                return await receive()
            return await self.app(scope,replay,send)
        return await self.app(scope,receive,send)
app.add_middleware(BodyLimit)
@app.middleware('http')
async def headers(req,call_next):
    if req.method in {'POST','PUT','PATCH','DELETE'}:
        if req.headers.get('sec-fetch-site')=='cross-site': return JSONResponse({'error':'Cross-site request blocked.'},403)
        origin=req.headers.get('origin')
        expected=PUBLIC_ORIGIN or f'{"https" if SECURE else req.url.scheme}://{req.headers.get("host")}'
        if origin and origin!=expected: return JSONResponse({'error':'Origin rejected.'},403)
        if req.headers.get('x-scholarlens')!='1': return JSONResponse({'error':'Request header required.'},403)
    r=await call_next(req)
    r.headers['X-Content-Type-Options']='nosniff'; r.headers['X-Frame-Options']='DENY'; r.headers['Referrer-Policy']='no-referrer'; r.headers['Permissions-Policy']='camera=(), microphone=(), geolocation=()'; r.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    if req.url.path.startswith('/api'): r.headers['Cache-Control']='no-store'
    if SECURE and PUBLIC_ORIGIN: r.headers['Strict-Transport-Security']='max-age=31536000'
    if req.url.path=='/': r.headers['Cache-Control']='no-store'
    return r
@app.exception_handler(HTTPException)
async def error(req,exc): return JSONResponse({'error':exc.detail},exc.status_code)
def hashpw(pw,salt=None):
    salt=salt or secrets.token_hex(16); return salt+':'+hashlib.scrypt(pw.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex()
def verify(pw,stored): return hmac.compare_digest(hashpw(pw,stored.split(':')[0]),stored)
def tokenhash(t): return hashlib.sha256(t.encode()).hexdigest()
def rate(key,maxn,window):
    now=int(time.time())
    with db() as c:
        c.execute('BEGIN IMMEDIATE'); c.execute('DELETE FROM limits WHERE expires<=?',(now,)); r=c.execute('SELECT count FROM limits WHERE key=?',(key,)).fetchone()
        if r and r['count']>=maxn: raise HTTPException(429,'Too many requests. Try again later.')
        c.execute('INSERT INTO limits VALUES (?,1,?) ON CONFLICT(key) DO UPDATE SET count=count+1',(key,now+window))
def session(req,required=True):
    t=req.cookies.get('sl_session','')
    with db() as c: row=c.execute('SELECT s.*,a.email FROM sessions s JOIN accounts a ON a.id=s.uid WHERE token=? AND expires>?',(tokenhash(t),int(time.time()))).fetchone()
    if not row and required: raise HTTPException(401,'Sign in to continue.')
    return row
def mutation(req):
    s=session(req)
    if not hmac.compare_digest(req.headers.get('x-csrf-token',''),s['csrf']): raise HTTPException(403,'Session check failed. Refresh the page.')
    return s
@app.get('/')
def home(): return FileResponse(ROOT/'static'/'index.html')
@app.get('/health')
def health():
    with db() as c: c.execute('SELECT 1')
    return {'ok':True}
@app.get('/api/config')
def config(): return {'ai':bool(os.getenv('GEMINI_API_KEY')),'model':os.getenv('GEMINI_MODEL','gemini-3.5-flash-lite') if os.getenv('GEMINI_API_KEY') else None,'max_papers':8}
class Auth(BaseModel):
    email:str=Field(max_length=254); password:str=Field(min_length=8,max_length=128); mode:str
@app.post('/api/auth')
def auth(d:Auth,req:Request):
    email=d.email.strip().lower(); rate('auth:'+hashlib.sha256((req.client.host if req.client else 'unknown').encode()).hexdigest(),20,600)
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email) or d.mode not in {'login','register'}: raise HTTPException(400,'Invalid account details.')
    rate('email:'+tokenhash(email),10,600)
    with db() as c:
        if d.mode=='register':
            try: c.execute('INSERT INTO accounts(email,password,created) VALUES(?,?,?)',(email,hashpw(d.password),int(time.time())))
            except sqlite3.IntegrityError: raise HTTPException(409,'Account exists. Sign in instead.')
        u=c.execute('SELECT * FROM accounts WHERE email=?',(email,)).fetchone()
        if not u or not verify(d.password,u['password']): raise HTTPException(401,'Invalid credentials.')
        t=secrets.token_urlsafe(32); csrf=secrets.token_urlsafe(32); c.execute('DELETE FROM sessions WHERE token=? OR expires<?',(tokenhash(req.cookies.get('sl_session','')),int(time.time())))
        c.execute('INSERT INTO sessions VALUES(?,?,?,?)',(tokenhash(t),u['id'],csrf,int(time.time())+TTL))
    r=JSONResponse({'email':email,'csrf':csrf}); r.set_cookie('sl_session',t,max_age=TTL,httponly=True,secure=SECURE,samesite='lax'); return r
@app.get('/api/me')
def me(req:Request):
    s=session(req,False); return {'email':s['email'],'csrf':s['csrf']} if s else {'email':None,'csrf':None}
@app.post('/api/logout')
def logout(req:Request):
    s=mutation(req)
    with db() as c: c.execute('DELETE FROM sessions WHERE token=?',(s['token'],))
    r=JSONResponse({'ok':True}); r.delete_cookie('sl_session',secure=SECURE,httponly=True,samesite='lax'); return r
class Password(BaseModel):
    password:str=Field(min_length=8,max_length=128); new_password:str|None=Field(default=None,min_length=8,max_length=128)
@app.post('/api/password')
def password(d:Password,req:Request):
    s=mutation(req); rate('password:'+str(s['uid']),5,600)
    with db() as c:
        u=c.execute('SELECT password FROM accounts WHERE id=?',(s['uid'],)).fetchone()
        if not verify(d.password,u['password']) or not d.new_password: raise HTTPException(400,'Invalid current or new password.')
        c.execute('UPDATE accounts SET password=? WHERE id=?',(hashpw(d.new_password),s['uid'])); c.execute('DELETE FROM sessions WHERE uid=? AND token<>?',(s['uid'],s['token']))
    return {'ok':True}
@app.post('/api/account/delete')
def delete_account(d:Password,req:Request):
    s=mutation(req)
    with db() as c:
        u=c.execute('SELECT password FROM accounts WHERE id=?',(s['uid'],)).fetchone()
        if not verify(d.password,u['password']): raise HTTPException(400,'Invalid password.')
        c.execute('DELETE FROM accounts WHERE id=?',(s['uid'],))
    r=JSONResponse({'ok':True}); r.delete_cookie('sl_session',secure=SECURE,httponly=True,samesite='lax'); return r


# Research workspace: every query is scoped to the signed-in account.
ANALYSIS_LIMIT=threading.BoundedSemaphore(3)

def paper_rows(uid,ids=None):
    with db() as c:
        rows=c.execute('SELECT id,name,pages,created FROM papers WHERE uid=? ORDER BY created,id',(uid,)).fetchall()
    out=[{'id':r['id'],'name':r['name'],'pages':json.loads(r['pages']),'created':r['created']} for r in rows]
    if ids is not None:
        lookup={p['id']:p for p in out}
        if any(i not in lookup for i in ids):raise HTTPException(404,'Paper not found.')
        out=[lookup[i] for i in ids]
    return out

def get_paper(uid,id):return paper_rows(uid,[id])[0]

@app.get('/api/papers')
def list_papers(req:Request):
    return [{'id':p['id'],'name':p['name'],'page_count':len(p['pages']),'readable_pages':sum(bool(x.strip()) for x in p['pages']),'created':p['created']} for p in paper_rows(session(req)['uid'])]

@app.post('/api/papers',status_code=201)
async def upload(req:Request):
    s=mutation(req); uid=s['uid'];rate('upload:'+str(uid),20,3600)
    data=[]
    if not ANALYSIS_LIMIT.acquire(False):raise HTTPException(503,'Processing capacity reached. Try again.')
    try:
        async with req.form(max_files=8,max_fields=4) as form:
            uploads=form.getlist('files')
            if not 1<=len(uploads)<=8:raise ValueError('Choose 1–8 PDF files.')
            for u in uploads:
                if not getattr(u,'filename',None) or not u.filename.lower().endswith('.pdf'):raise ValueError('Only PDF files are supported.')
                blob=await u.read(8*1024*1024+1); pages=await run_in_threadpool(parse_pdf,blob)
                name=re.sub(r'[\x00-\x1f\x7f]','',u.filename.replace('\\','/').split('/')[-1])[:160] or 'Paper.pdf'
                data.append((secrets.token_urlsafe(16),uid,name,json.dumps(pages),blob,int(time.time())))
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute('SELECT COUNT(*) FROM papers WHERE uid=?',(uid,)).fetchone()[0]+len(data)>8:raise ValueError('Workspace limit is 8 papers. Delete old papers first.')
            c.executemany('INSERT INTO papers VALUES (?,?,?,?,?,?)',data)
        return {'uploaded':[{'id':x[0],'name':x[2],'page_count':len(json.loads(x[3]))} for x in data]}
    except ValueError as e:raise HTTPException(400,str(e)[:240])
    except HTTPException:raise
    except Exception:raise HTTPException(400,'Invalid or unreadable upload.')
    finally:ANALYSIS_LIMIT.release()

@app.get('/api/papers/{id}/page/{number}')
def page(id:str,number:int,req:Request):
    p=get_paper(session(req)['uid'],id)
    if not 1<=number<=len(p['pages']):raise HTTPException(404,'Page not found.')
    return {'name':p['name'],'page':number,'text':p['pages'][number-1],'total':len(p['pages'])}

@app.get('/api/papers/{id}/pdf')
def pdf(id:str,req:Request):
    with db() as c:r=c.execute('SELECT pdf FROM papers WHERE id=? AND uid=?',(id,session(req)['uid'])).fetchone()
    if not r:raise HTTPException(404,'Paper not found.')
    return Response(r['pdf'],media_type='application/pdf',headers={'Content-Disposition':'attachment; filename="source-paper.pdf"','Cache-Control':'no-store'})

@app.delete('/api/papers/{id}')
def delete_paper(id:str,req:Request):
    uid=mutation(req)['uid']
    with db() as c:
        if not c.execute('DELETE FROM papers WHERE id=? AND uid=?',(id,uid)).rowcount:raise HTTPException(404,'Paper not found.')
        # Remove historical derived content when a source is removed.
        c.execute('DELETE FROM notes WHERE uid=?',(uid,))
    return {'ok':True}

class Analysis(BaseModel):
    ids:list[str]=Field(min_length=1,max_length=8)
    mode:str='extractive'
    consent:bool=False
    question:str=Field(default='',max_length=2000)
    save:bool=True

def execute(req,d,kind):
    uid=mutation(req)['uid'];rate('analysis:'+str(uid),30,3600)
    if len(set(d.ids))!=len(d.ids):raise HTTPException(400,'Select distinct papers.')
    if d.mode not in {'extractive','ai'}:raise HTTPException(400,'Invalid mode.')
    ai=d.mode=='ai'
    if ai and (not d.consent or not os.getenv('GEMINI_API_KEY')):raise HTTPException(400,'Gemini configuration and consent are required.')
    if kind=='compare' and len(d.ids)<2:raise HTTPException(400,'Select at least two papers.')
    if kind=='summary' and len(d.ids)!=1:raise HTTPException(400,'Select one paper to summarize.')
    if kind=='question' and not d.question.strip():raise HTTPException(400,'Enter a question.')
    if not ANALYSIS_LIMIT.acquire(False):raise HTTPException(503,'Processing capacity reached. Try again.')
    try:
        papers=paper_rows(uid,d.ids)
        result=compare(papers,ai) if kind=='compare' else summarize(papers[0],ai) if kind=='summary' else ask(papers,d.question,ai)
        result.update({'kind':kind,'question':d.question if kind=='question' else '', 'sources':[{'id':p['id'],'name':p['name']} for p in papers]})
        if d.save:
            with db() as c:
                c.execute('BEGIN IMMEDIATE')
                current={r[0] for r in c.execute('SELECT id FROM papers WHERE uid=?',(uid,))}
                if not set(d.ids)<=current:raise HTTPException(409,'Sources changed during analysis. Retry.')
                c.execute('INSERT INTO notes VALUES (?,?,?,?,?)',(secrets.token_urlsafe(16),uid,kind,json.dumps(result),int(time.time())))
                c.execute('DELETE FROM notes WHERE uid=? AND id NOT IN (SELECT id FROM notes WHERE uid=? ORDER BY created DESC,id DESC LIMIT 30)',(uid,uid))
        return result
    except ProviderError as e:raise HTTPException(502,str(e))
    finally:ANALYSIS_LIMIT.release()

@app.post('/api/summary')
def summary(d:Analysis,req:Request):return execute(req,d,'summary')
@app.post('/api/compare')
def comparison(d:Analysis,req:Request):return execute(req,d,'compare')
@app.post('/api/ask')
def question(d:Analysis,req:Request):return execute(req,d,'question')
@app.get('/api/history')
def history(req:Request):
    with db() as c:rows=c.execute('SELECT id,kind,result,created FROM notes WHERE uid=? ORDER BY created DESC,id DESC',(session(req)['uid'],)).fetchall()
    return [{'id':r['id'],'kind':r['kind'],'created':r['created'],'result':json.loads(r['result'])} for r in rows]
@app.delete('/api/history/{id}')
def delete_note(id:str,req:Request):
    with db() as c:
        if not c.execute('DELETE FROM notes WHERE id=? AND uid=?',(id,mutation(req)['uid'])).rowcount:raise HTTPException(404,'Report not found.')
    return {'ok':True}

if __name__=='__main__':
    import uvicorn
    cert=os.getenv('TLS_CERT'); key=os.getenv('TLS_KEY'); host=os.getenv('HOST','127.0.0.1')
    if bool(cert)!=bool(key) or (cert and not SECURE):raise RuntimeError('TLS requires a certificate, key and COOKIE_SECURE=1.')
    if host not in ('127.0.0.1','localhost','::1') and not SECURE and os.getenv('ALLOW_INSECURE_NETWORK')!='1':raise RuntimeError('Use HTTPS for network access.')
    uvicorn.run(app,host=host,port=int(os.getenv('PORT','8001')),ssl_certfile=cert,ssl_keyfile=key,proxy_headers=False)
