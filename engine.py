"""Single-process scheduler. Persist discovery before fetching, then commit one item at a time."""
import json,sqlite3,threading,time,os,logging
from contextlib import contextmanager
from urllib.parse import urlsplit
from collector import single,read_page,rendered_page
from platforms import discover,canonical
from shopcsv import amount,price_ok

DB=os.environ.get('STOREPICK_DB','data/jobs.db')
@contextmanager
def db():
    c=sqlite3.connect(DB,timeout=15,check_same_thread=False)
    c.row_factory=sqlite3.Row
    try:
        with c:yield c
    finally:c.close()

def issues(g):
    vs=g['variants']
    return [k for k,bad in [
        ('价格',not vs or any(not price_ok(v) for v in vs)),
        ('币种',any(not v['currency'] for v in vs)),
        ('SKU',any(not v['sku'].strip() for v in vs)),
        ('商品图',not g['images']),
        ('描述',not g['description'].strip()),
        ('规格',len(vs)>1 and any(not v['option'] for v in vs)),
        ('重复规格',len({v['option'].strip().casefold() for v in vs if v['option']})<sum(bool(v['option']) for v in vs)),
        ('变体图',len(vs)>1 and any(not v.get('image') for v in vs))
    ] if bad]

def store(c,key,g):
    missing='、'.join(issues(g))
    search=' '.join([g['title'],g['platform'],g['brand'],g['url']]+[v['sku'] for v in g['variants']])
    c.execute("update items set status='ok',payload=?,missing=?,search=?,err='' where id=?",
              (json.dumps(g,ensure_ascii=False),missing,search,key))

def summary(c,jid):
    r=c.execute("""select count(*) n,count(case when status='ok' then 1 end) good,
        count(case when status='bad' then 1 end) bad,count(case when missing<>'' then 1 end) review
        from items where jid=?""",(jid,)).fetchone()
    first=c.execute("select payload from items where jid=? and status='ok' order by id limit 1",(jid,)).fetchone()
    g=json.loads(first[0]) if first else {}
    c.execute('update jobs set total=?,review=?,failed=?,expected=?,title=?,platform=?,progress=? where id=?',
       (r['good'],r['review'],r['bad'],r['n'],g.get('title',''),g.get('platform',''),f"{r['good']+r['bad']}/{r['n']}",jid))
    return r

def init():
    with db() as c:
        c.execute('pragma journal_mode=WAL')
        c.execute('begin immediate')
        c.execute("""create table if not exists jobs(id integer primary key,url text,mode text,created real,started real,state text,
        title text default '',platform text default '',progress text default '',seconds real default 0,total integer default 0,
        error text default '',output text default '[]')""")
        cols={r[1] for r in c.execute('pragma table_info(jobs)')}
        for name,typ in [('hint',"text default 'auto'"),('cap','integer default 30'),('review','integer default 0'),('failed','integer default 0'),('expected','integer default 0'),('method',"text default 'static'"),('incremental','integer default 0'),('skipped','integer default 0')]:
            if name not in cols:c.execute(f'alter table jobs add column {name} {typ}')
        c.execute("""create table if not exists items(id integer primary key,jid integer,url text,status text default 'todo',
            payload text,missing text default '',search text default '',err text default '',star integer default 0,unique(jid,url))""")
        c.execute('create index if not exists queue_items on items(jid,status,id)')
        c.execute('create index if not exists queue_jobs on jobs(state,id)')
        for j in c.execute("select id,output from jobs where output <> '[]'").fetchall():
            for g in json.loads(j['output']):
                c.execute("insert or ignore into items(jid,url) values(?,?)",(j['id'],g['url']))
                key=c.execute('select id from items where jid=? and url=?',(j['id'],g['url'])).fetchone()[0]
                store(c,key,g)
            summary(c,j['id'])
            c.execute("update jobs set output='[]' where id=?",(j['id'],))
        if c.execute('pragma user_version').fetchone()[0]<3:
            for row in c.execute("select id,payload from items where status='ok'"):
                gaps='、'.join(issues(json.loads(row['payload'])))
                c.execute('update items set missing=? where id=?',(gaps,row['id']))
            c.execute("update jobs set review=(select count(*) from items where jid=jobs.id and missing<>'')")
            c.execute('pragma user_version=3')
        c.execute("update jobs set state='wait' where state='run'")

def control(jid,action):
    states={'pause':(('wait','run'),'paused'),'resume':(('paused',),'wait'),
            'cancel':(('wait','run','paused'),'cancelled'),'retry':(('fail','ok','cancelled'),'wait')}
    if action not in states:return False
    before,after=states[action]
    with db() as c:
        c.execute('begin immediate')
        j=c.execute('select * from jobs where id=?',(jid,)).fetchone()
        if not j or j['state'] not in before:return False
        if action=='retry':
            if j['state']=='ok' and not j['failed'] and j['total']==j['expected']:return False
            c.execute("update items set status='todo',err='' where jid=? and status='bad'",(jid,))
            summary(c,jid)
        c.execute("update jobs set state=?,error=case when ?='wait' then '' else error end where id=?",(after,after,jid))
    return True

class Halt(Exception):pass
class Queue:
    def __init__(self):
        self.lock=threading.Lock()
        self.busy={}
        self.stop=threading.Event()
        self.threads=[]
    def start(self):
        for _ in range(max(1,min(6,int(os.getenv('STOREPICK_WORKERS','3'))))):
            t=threading.Thread(target=self.loop,daemon=True)
            self.threads.append(t)
            t.start()
    def claim(self):
        with self.lock,db() as c:
            c.execute('begin immediate')
            for j in c.execute("select * from jobs where state='wait' order by id"):
                host=urlsplit(j['url']).hostname
                if host in self.busy or j['id'] in self.busy.values():continue
                c.execute("update jobs set state='run',started=? where id=?",(time.time(),j['id']))
                self.busy[host]=j['id']
                return j
    def loop(self):
        while not self.stop.is_set():
            try:
                j=self.claim()
                if not j:
                    self.stop.wait(.65)
                    continue
                try:self.run(j)
                finally:
                    with self.lock:self.busy.pop(urlsplit(j['url']).hostname,None)
            except Exception:
                logging.exception('队列异常')
                self.stop.wait(2)
    def run(self,j):
        jid=j['id']
        start=time.monotonic()
        def guard(c):
            if self.stop.is_set() or c.execute('select state from jobs where id=?',(jid,)).fetchone()[0]!='run':raise Halt()
        def progress(msg):
            with db() as c:
                guard(c)
                c.execute("update jobs set progress=? where id=? and state='run'",(msg,jid))
        try:
            with db() as c:
                guard(c)
                existing=c.execute('select 1 from items where jid=? limit 1',(jid,)).fetchone()
            if not existing:
                links=[j['url']]
                skipped=set()
                if j['mode'] in ('catalog','store'):
                    known=set()
                    if j['incremental']:
                        with db() as c:
                            known={canonical(row[0]) for row in c.execute("select url from items where status='ok' and url is not null")}
                    reader=rendered_page if j['method']=='dynamic' else read_page
                    base,source=reader(j['url'])
                    args=dict(store=j['mode']=='store',known=known,skipped=skipped)
                    links=discover(base,source,j['hint'],j['cap'],reader,progress,time.sleep,**args)
                    if not links and not skipped and j['method']=='auto':
                        base,source=rendered_page(j['url'])
                        links=discover(base,source,j['hint'],j['cap'],rendered_page,progress,time.sleep,**args)
                    if not links and not skipped:raise ValueError('没有发现商品，请检查目录或商品 sitemap')
                with db() as c:
                    c.execute('begin immediate')
                    guard(c)
                    c.execute('update jobs set skipped=? where id=?',(len(skipped),jid))
                    if not links and skipped:
                        c.execute("update jobs set state='ok',progress='无新增商品' where id=?",(jid,))
                        return
                    c.executemany('insert or ignore into items(jid,url) values(?,?)',((jid,u) for u in links))
                    summary(c,jid)
            blocked=''
            while True:
                with db() as c:
                    guard(c)
                    r=c.execute("select id,url from items where jid=? and status='todo' order by id limit 1",(jid,)).fetchone()
                if not r:break
                try:
                    g=single(r['url'],j['hint']) if j['method']=='static' else single(r['url'],j['hint'],j['method'])
                    if not g['images'] and not any(v['sku'] or amount(v['price']) for v in g['variants']):
                        raise ValueError('未找到价格、SKU 或图片，请确认商品页面')
                    failure=''
                except Exception as e:
                    failure=str(e)[:500] or '商品解析失败'
                    if 'HTTP 429' in failure or 'HTTP 403' in failure:blocked='站点限制访问，已停止本次采集'
                with db() as c:
                    c.execute('begin immediate')
                    guard(c)
                    if failure:c.execute("update items set status='bad',err=? where id=?",(failure,r['id']))
                    else:store(c,r['id'],g)
                    c.execute("""update jobs set total=total+?,failed=failed+?,review=review+?,
                       progress=(total+failed+1)||'/'||expected,
                       title=case when total=0 then ? else title end,
                       platform=case when total=0 then ? else platform end where id=?""",
                       (int(not failure),int(bool(failure)),0 if failure else int(bool(issues(g))),
                        '' if failure else g['title'],'' if failure else g['platform'],jid))
                if blocked:break
            with db() as c:
                c.execute('begin immediate')
                guard(c)
                r=summary(c,jid)
                errors=[x['url']+'：'+x['err'] for x in c.execute("select url,err from items where jid=? and status='bad' limit 5",(jid,))]
                if r['bad']>5:errors.append('共 %s 件失败，可单独重试'%r['bad'])
                if blocked:errors.insert(0,blocked)
                c.execute('update jobs set state=?,error=? where id=?',('ok' if r['good'] else 'fail','\n'.join(errors),jid))
        except Halt:pass
        except Exception as e:
            with db() as c:c.execute("update jobs set state='fail',error=? where id=? and state='run'",(str(e)[:600],jid))
        finally:
            with db() as c:c.execute('update jobs set seconds=round(seconds+?,1) where id=?',(time.monotonic()-start,jid))
