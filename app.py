from platforms import groups,rules
from shopcsv import rows,verify
from quality import completeness,merge_missing
from collector import single
import tempfile
import operations
from dynamic import available
import csv, html, io, json, os, re, sqlite3, threading, time, zipfile
from contextlib import contextmanager, asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from collector import check
from fastapi.responses import StreamingResponse
from engine import db,init,Queue,control,issues,store,summary

Path('data').mkdir(exist_ok=True)
@asynccontextmanager
async def lifespan(app):
    init()
    queue=Queue()
    queue.start()
    threading.Thread(target=operations.maintenance,args=(queue.stop,),daemon=True).start()
    try:yield
    finally:queue.stop.set()

app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
domain,credentials=operations.config()
operations.routes(app)
app.add_middleware(TrustedHostMiddleware,allowed_hosts=['localhost','127.0.0.1']+([domain] if domain else []))

@app.middleware('http')
async def guard(req:Request,call_next):
    if req.url.path!='/healthz' and not operations.authorized(req.headers.get('authorization',''),credentials):
        return Response(status_code=401,headers={'WWW-Authenticate':'Basic realm="StorePick", charset="UTF-8"'})
    if req.method!='GET'  and req.headers.get('x-storepick')!='local':
        return Response(status_code=403)
    res=await call_next(req)
    res.headers['Cache-Control']='no-store'
    res.headers['X-Content-Type-Options']='nosniff'
    res.headers['X-Frame-Options']='DENY'
    res.headers['Referrer-Policy']='no-referrer'
    return res

@app.get('/')
def home(): return FileResponse('index.html')

@app.get('/platforms')
def platforms():return groups

@app.get('/jobs')
def jobs():
    with db() as c:
        return [dict(j) for j in c.execute('select id,url,mode,hint,cap,created,started,state,title,platform,progress,seconds,total,error,failed,review,expected,method,incremental,skipped from jobs order by id desc')]

@app.post('/jobs')
def add(body:dict):
    mode=body.get('mode')
    hint=body.get('platform','auto')
    method=body.get('method','static')
    incremental=int(mode!='single' and body.get('incremental') is True)
    if method not in ('static','dynamic','auto') or (method!='static' and not available()):raise HTTPException(400,'请先安装或启用动态引擎')
    cap=body.get('limit',30)
    if not isinstance(hint,str) or (hint!='auto' and hint not in rules) or type(cap)!=int or not 1<=cap<=10000:raise HTTPException(400,'请检查平台或目录数量（1–10000）')
    urls=list(dict.fromkeys(x.strip().split('#')[0] for x in body.get('urls',[]) if isinstance(x,str) and x.strip()))
    if mode not in ('single','catalog','store') or not 1<=len(urls)<= (500 if mode=='single' else 5): raise HTTPException(400,'每批限 1–500 个单品或 1–5 个目录')
    try:
        for url in urls: check(url)
    except ValueError as e: raise HTTPException(400,str(e))
    count=0
    with db() as c:
        c.execute('begin immediate')
        for url in urls:
            if not c.execute("select 1 from jobs where url=? and mode=? and state in ('wait','run','paused')",(url,mode)).fetchone():
                c.execute("insert into jobs(url,mode,created,state,hint,cap,method,incremental) values(?,?,?,'wait',?,?,?,?)",(url,mode,time.time(),hint,cap,method,incremental))
                count+=1
    return count

@app.post('/control/{jid}/{action}')
def change(jid:int,action:str):
    if not control(jid,action):raise HTTPException(409,'任务状态已改变，刷新后重试')
    return True

@app.post('/retry/{id}')
def retry(id:int):return change(id,'retry')

@app.post('/sheet')
async def sheet(req:Request):
    raw=bytearray()
    async for chunk in req.stream():
        raw.extend(chunk)
        if len(raw)>3000000:raise HTTPException(400,'表格限制 3 MB')
    if len(raw)>3000000: raise HTTPException(400,'表格限制 3 MB')
    try:
        import openpyxl
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if sum(x.file_size for x in z.infolist())>20000000: raise ValueError()
        book=openpyxl.load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
        return '\n'.join(str(v) for row in book.active.iter_rows(max_row=3000,max_col=50,values_only=True) for v in row if v and 'http' in str(v))
    except Exception: raise HTTPException(400,'请上传有效的 .xlsx 表格')

def decode(row):
    g=json.loads(row['payload'])
    return dict(g,score=completeness(issues(g)),key=row['id'],job=row['jid'],star=bool(row['star']),missing=row['missing'])

@app.get('/products/{id}')
def products(id:int,offset:int=0,size:int=10000):
    with db() as c:
        return [decode(r) for r in c.execute("select * from items where jid=? and status='ok' order by id limit ? offset ?",(id,max(1,min(10000,size)),max(0,offset)))]

@app.get('/library')
def library(q:str='',kind:str='all',page:int=1):
    where="status='ok' and instr(lower(search),lower(?))>0"
    if kind=='star':where+=' and star=1'
    if kind=='review':where+=" and missing<>''"
    if kind=='ready':where+=" and missing=''"
    with db() as c:
        total=c.execute('select count(*) from items where '+where,(q.strip(),)).fetchone()[0]
        page=max(1,min(page,(total+11)//12))
        data=[decode(r) for r in c.execute('select * from items where '+where+' order by id desc limit 12 offset ?',(q.strip(),(page-1)*12))]
    return dict(total=total,page=page,items=data)

@app.post('/supplement/{key}')
def supplement(key:int):
    with db() as c:
        saved=c.execute("select payload from items where id=? and status='ok'",(key,)).fetchone()
    if not saved:raise HTTPException(404,'商品不存在')
    original=json.loads(saved['payload'])
    try:
        latest=single(original['url'],original['platform'])
    except Exception as exc:
        raise HTTPException(422,'补采失败：'+str(exc)[:180])
    with db() as c:
        c.execute('begin immediate')
        row=c.execute("select * from items where id=? and status='ok'",(key,)).fetchone()
        if not row or saved['payload']!=row['payload']:raise HTTPException(409,'商品已修改，请刷新后重试')
        try:changes=merge_missing(original,latest)
        except ValueError as exc:raise HTTPException(409,str(exc))
        if changes:
            store(c,key,original)
            summary(c,row['jid'])
    return dict(changes=changes,missing=issues(original))

@app.post('/item/{key}')
def edit(key:int,body:dict):
    with db() as c:
        c.execute('begin immediate')
        row=c.execute("select * from items where id=? and status='ok'",(key,)).fetchone()
        if not row:raise HTTPException(404,'找不到商品')
        if 'star' in body:
            c.execute('update items set star=? where id=?',(int(bool(body['star'])),key))
            return True
        g=json.loads(row['payload'])
        def clean(x,n):
            if not isinstance(x,str) or len(x)>n:raise HTTPException(400,'字段过长或无效')
            return x.strip()
        g['title']=clean(body.get('title'),2000)
        new_text=clean(body.get('description'),100000)
        if new_text!=g['description']:
            g.pop('description_html',None)
        g['description']=new_text
        vs=body.get('variants')
        if not g['title'] or not isinstance(vs,list) or len(vs)!=len(g['variants']):raise HTTPException(400,'检查标题与变体数量')
        for v,patch in zip(g['variants'],vs):
            if 'compare_at' in patch:v['compare_at']=clean(patch['compare_at'],100)
            for k in ('sku','price','currency','option'):
                v[k]=clean(patch.get(k),500)
        store(c,key,g)
        summary(c,row['jid'])
    return True

def result_iter(keys,by_item):
    with db() as c:
        for k in keys:
            col='id' if by_item else 'jid'
            for r in c.execute(f"select payload from items where {col}=? and status='ok' order by id",(k,)):
                yield json.loads(r[0])

def standard(goods):
    yield ['商品标题','平台','品牌','规格','SKU','价格','币种','库存状态','商品链接','图片链接','描述','变体图片','待核对字段','原价','规格名称','详情图']
    for g in goods:
        missing='、'.join(issues(g))
        for v in g['variants']:
            yield [g['title'],g['platform'],g['brand'],v['option'],v['sku'],v['price'],v['currency'],v['stock'],g['url'],' | '.join(g['images']),g['description'],v.get('image',''),missing,v.get('compare_at',''),' / '.join(g.get('option_names',[])),' | '.join(g.get('detail_images',[]))]

def chunks(keys,by_item,fmt):
    goods=result_iter(keys,by_item)
    if fmt=='shopify':goods=verify(goods)
    if fmt=='json':
        yield '['
        for i,g in enumerate(goods):
            yield (',' if i else '')+json.dumps(g,ensure_ascii=False)
        yield ']'
        return
    buf=io.StringIO()
    buf.write('\ufeff')
    writer=csv.writer(buf)
    for row in rows(goods) if fmt=='shopify' else standard(goods):
        writer.writerow(["'"+x if x.lstrip().startswith(('=','+','-','@')) else x for x in map(str,row)])
        if buf.tell()>65536:
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate()
    yield buf.getvalue()

@app.get('/export')
def export(ids:str,fmt:str='csv',by_item:bool=False):
    keys=list(dict.fromkeys(int(i) for i in ids.split(',') if i.isdecimal() and len(i)<18))
    if not 1<=len(keys)<=500:raise HTTPException(400,'请选择 1–500 条')
    if fmt not in ('csv','shopify','json'):raise HTTPException(400,'未知格式')
    ext='json' if fmt=='json' else 'csv'
    stream=chunks(keys,by_item,fmt)
    if fmt=='shopify':
        # Prepare the entire file before sending headers; invalid rows must not leave partial downloads.
        buffer=tempfile.SpooledTemporaryFile(max_size=4*1024*1024)
        try:
            for part in stream:buffer.write(part.encode('utf8'))
        except ValueError as exc:
            buffer.close()
            raise HTTPException(422,str(exc))
        except Exception:
            buffer.close()
            raise
        buffer.seek(0)
        def blocks():
            with buffer:
                yield from iter(lambda:buffer.read(65536),b'')
        stream=blocks()
    return StreamingResponse(stream,media_type='application/octet-stream',headers={'Content-Disposition':f'attachment; filename="storepick-{fmt}.{ext}"'})

if __name__=='__main__':
    import uvicorn
    uvicorn.run(app,host=os.getenv('BIND','127.0.0.1'),port=8731)
