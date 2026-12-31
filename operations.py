"""Local snapshots, deployment checks and background media archives."""
import base64
import datetime as dt
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time
import zipfile
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse
from collector import fetch
from engine import db

ROOT=Path('data')
SNAPS=ROOT/'backups'
ARCHIVES=ROOT/'archives'
snapshot_lock=threading.Lock()
media_lock=threading.Lock()
tasks={}

def config():
    domain=os.getenv('STOREPICK_DOMAIN','').strip().lower()
    user=os.getenv('STOREPICK_USER','admin')
    password=os.getenv('STOREPICK_PASSWORD','')
    if domain and not re.fullmatch(r'[a-z0-9][a-z0-9.-]*[a-z0-9]',domain):
        raise RuntimeError('STOREPICK_DOMAIN 只填写域名')
    if domain or password or os.getenv('STOREPICK_REQUIRE_AUTH')=='1':
        if not user or ':' in user or len(password.strip())<16:
            raise RuntimeError('请配置管理员账号及至少 16 位密码')
    return domain,(user+':'+password).encode() if password else None

def authorized(header,expected):
    if expected is None:return True
    try:
        scheme,token=header.split(' ',1)
        return scheme.lower()=='basic' and secrets.compare_digest(base64.b64decode(token,validate=True),expected)
    except (ValueError,TypeError):return False

def snapshot(auto=False):
    with snapshot_lock:
        SNAPS.mkdir(parents=True,exist_ok=True)
        stamp=dt.datetime.now(dt.timezone.utc)
        name=stamp.strftime('daily-%Y%m%d.db' if auto else 'manual-%Y%m%d-%H%M%S-%f.db')
        dest=SNAPS/name
        if dest.exists():return dest
        part=dest.with_suffix('.partial')
        try:
            with db() as source:
                target=sqlite3.connect(part)
                try:
                    source.backup(target,pages=256)
                    if target.execute('pragma quick_check').fetchone()[0]!='ok':
                        raise RuntimeError('备份校验未通过')
                    target.execute('pragma journal_mode=DELETE')
                finally:target.close()
            part.replace(dest)
        finally:part.unlink(missing_ok=True)
        if auto:
            for old in sorted(SNAPS.glob('daily-????????.db'),reverse=True)[7:]:
                old.unlink(missing_ok=True)
        return dest

def maintenance(stop):
    while not stop.is_set():
        try:snapshot(True)
        except Exception:logging.exception('备份失败')
        try:
            for f in ARCHIVES.glob('media-*'):
                if re.fullmatch(r'media-[0-9a-f]{20}\.(zip|part)',f.name) and f.stat().st_mtime<time.time()-86400:
                    f.unlink(missing_ok=True)
        except OSError:logging.exception('归档清理失败')
        stop.wait(1800)

def filetype(b):
    for prefix,ext in [(b'\xff\xd8\xff','jpg'),(b'\x89PNG\r\n\x1a\n','png'),(b'GIF8','gif')]:
        if b.startswith(prefix):return ext
    if b[:4]==b'RIFF' and b[8:12]==b'WEBP':return 'webp'
    if b[4:8]==b'ftyp':
        if b[8:12] in (b'avif',b'avis'):return 'avif'
        if b[8:12] in (b'isom',b'iso2',b'mp41',b'mp42',b'avc1',b'M4V '):return 'mp4'
    if b.startswith(b'\x1aE\xdf\xa3'):return 'webm'
    raise ValueError('不支持的文件格式')

def files(g):
    details=set(g.get('detail_images',[]))
    for i,u in enumerate(g['images'],1):
        yield ('详情图' if u in details else '商品图')+f'/{i:03d}',u
    for i,v in enumerate(g['variants'],1):
        if v.get('image'):yield f'变体图/{i:03d}',v['image']
    for i,u in enumerate(g.get('videos',[]),1):yield f'视频/{i:03d}',u

def archive(token,keys):
    task=tasks[token]
    part=ARCHIVES/('media-'+token+'.part')
    try:
        ARCHIVES.mkdir(parents=True,exist_ok=True)
        todo=[]
        with db() as c:
            for key in keys:
                r=c.execute("select payload from items where status='ok' and id=?",(key,)).fetchone()
                if r:todo.append((key,json.loads(r[0])))
        task['total']=sum(1 for _,g in todo for _ in files(g))
        if not task['total']:raise ValueError('所选商品没有素材')
        if task['total']>500:raise ValueError('单包最多 500 个文件，请减少商品数')
        if shutil.disk_usage(ARCHIVES).free<512*1024**2:raise ValueError('磁盘可用空间不足 512 MB')
        with zipfile.ZipFile(part,'w') as z:
            for key,g in todo:
                prefix=f'item-{key}/'
                z.writestr(prefix+'product.json',json.dumps(g,ensure_ascii=False,indent=2))
                index=[]
                cache={}
                for label,url in files(g):
                    try:
                        if url not in cache:
                            _,data=fetch(url,binary=True)
                            ext=filetype(data)
                            dest=prefix+label+'.'+ext
                            if task['bytes']+len(data)>300*1024**2:
                                raise OverflowError('素材超过 300 MB，请分批下载')
                            z.writestr(dest,data)
                            task['bytes']+=len(data)
                            cache[url]=dest
                        index.append(dict(label=label,url=url,path=cache[url]))
                    except OverflowError:raise
                    except Exception as exc:
                        index.append(dict(label=label,url=url,error=str(exc)[:250]))
                        task['errors']+=1
                        if 'HTTP 429' in str(exc) or 'HTTP 403' in str(exc):
                            raise ValueError('素材站点限制访问，本批已停止') from exc
                    task['done']+=1
                z.writestr(prefix+'manifest.json',json.dumps(index,ensure_ascii=False,indent=2))
        if not task['bytes']:raise ValueError('没有下载到受支持的素材')
        part.replace(part.with_suffix('.zip'))
        task['state']='ready'
    except Exception as exc:
        task.update(state='failed',error=str(exc)[:250])
    finally:part.unlink(missing_ok=True)

def routes(app):
    @app.get('/healthz')
    def health():
        with db() as c:c.execute('select id from jobs limit 1').fetchone()
        return {'ok':True}

    @app.get('/system')
    def status():
        from dynamic import available
        return dict(auth=config()[1] is not None,dynamic=available(),
            free=round(shutil.disk_usage(ROOT).free/1024**3,1),
            snapshots=[dict(name=f.name,size=f.stat().st_size) for f in sorted(SNAPS.glob('*.db'),key=lambda f:f.stat().st_mtime,reverse=True)[:12]])

    @app.post('/backup')
    def backup():return snapshot().name

    @app.get('/backup/{name}')
    def retrieve(name:str):
        if not re.fullmatch(r'(daily|manual)-[0-9-]+\.db',name) or not (SNAPS/name).is_file():raise HTTPException(404)
        return FileResponse(SNAPS/name,filename=name)

    @app.post('/archives')
    def create(body:dict):
        keys=body.get('keys',[])
        if not isinstance(keys,list) or not 1<=len(keys)<=20 or not all(type(i)==int and 0<i<2**63 for i in keys):
            raise HTTPException(400,'请选择 1–20 件商品')
        with media_lock:
            if any(t['state']=='running' for t in tasks.values()):raise HTTPException(409,'已有打包任务，请稍后再试')
            token=secrets.token_hex(10)
            tasks[token]=dict(state='running',total=0,done=0,errors=0,bytes=0)
            threading.Thread(target=archive,args=(token,list(dict.fromkeys(keys))),daemon=True).start()
        return token

    @app.get('/archives')
    def listing():
        with media_lock:
            out=[]
            for t,v in reversed(list(tasks.items())):
                if v['state']=='ready' and not (ARCHIVES/f'media-{t}.zip').exists():continue
                out.append(dict(token=t,**v))
            for f in sorted(ARCHIVES.glob('media-*.zip'),key=lambda f:f.stat().st_mtime,reverse=True):
                t=f.stem[6:]
                if t not in tasks and re.fullmatch('[a-f0-9]{20}',t):
                    out.append(dict(token=t,state='ready',bytes=f.stat().st_size))
            return out[:10]

    @app.get('/archives/{token}')
    def download(token:str):
        dest=ARCHIVES/f'media-{token}.zip'
        if not re.fullmatch('[a-f0-9]{20}',token) or not dest.is_file():raise HTTPException(404)
        return FileResponse(dest,filename=dest.name)
