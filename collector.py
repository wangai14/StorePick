from quality import details,names,merge_missing
from platforms import identify,field,rules,enhance,discover
import json, re, socket, ipaddress, time
from urllib.parse import urlsplit, urljoin, urldefrag
import urllib3
from bs4 import BeautifulSoup

def check(url):
    p=urlsplit(url)
    if p.scheme not in ('http','https') or not p.hostname or p.username is not None or p.port not in (None,80,443) or '\\' in url or len(url)>3000:
        raise ValueError('请使用标准 HTTP(S) 商品链接')
    return p

import threading
_gate=threading.Lock()
_next={}
def pace(host):
    with _gate:
        now=time.monotonic()
        due=max(now,_next.get(host,now))
        _next[host]=due+1.2
    time.sleep(due-now)

def fetch(url,binary=False,restricted_host=None):
    for _ in range(5):
        p=check(url)
        if restricted_host and p.hostname!=restricted_host:raise ValueError('跨站重定向')
        host=p.hostname.encode('idna').decode()
        tls=p.scheme=='https'
        port=p.port or (443 if tls else 80)
        ips=[ipaddress.ip_address(i[4][0]) for i in socket.getaddrinfo(host,port,type=socket.SOCK_STREAM)]
        if not ips or any(not a.is_global or a.is_multicast or getattr(a,'ipv4_mapped',None) or getattr(a,'sixtofour',None) for a in ips):
            raise ValueError('仅支持公网地址')
        ip=str(sorted(ips,key=lambda a:a.version)[0])
        pool=urllib3.HTTPSConnectionPool(ip,port,server_hostname=host,assert_hostname=host) if tls else urllib3.HTTPConnectionPool(ip,port)
        pace(host)
        with pool:
            r=pool.urlopen('GET',p._replace(scheme='',netloc='',fragment='').geturl() or '/',headers={'Host':host+(':'+str(port) if p.port else ''),'User-Agent':'StorePick/2.4','Accept-Encoding':'identity'},redirect=False,retries=False,preload_content=False,timeout=urllib3.Timeout(connect=6,read=12))
            with r:
                if r.status in (301,302,303,307,308) and r.headers.get('Location'):
                    url=urljoin(url,r.headers['Location'])
                    continue
                if r.status!=200:
                    raise ValueError(f'站点返回 HTTP {r.status}，请检查链接或站点访问限制')
                if binary:
                    data=r.read(32*1024**2+1)
                    if len(data)>32*1024**2:raise ValueError('单个素材超过 32 MB')
                    return url,data
                data=r.read(6000001)
                if len(data)>6000000: raise ValueError('页面超过 6 MB')
                return url,data.decode('utf8','replace')
    raise ValueError('重定向过多')

def items(x):
    return x if isinstance(x,list) else [x] if x else []

def nodes(x):
    for obj in items(x):
        if isinstance(obj,dict):
            yield obj
            for k in ('@graph','mainEntity','itemListElement','item'):
                yield from nodes(obj.get(k))

def parse(url,html,hint="auto"):
    s=BeautifulSoup(html,'html.parser')
    def txt(sel):
        n=s.select_one(sel)
        return n.get_text(' ',strip=True) if n else ''
    def meta(name):
        n=s.find('meta',property=name) or s.find('meta',attrs={'name':name})
        return n.get('content','') if n else ''
    product={}
    embedded={}
    for t in s.find_all('script'):
        if not t.string: continue
        if 'ld+json' in t.get('type',''):
            try:
                for obj in nodes(json.loads(t.string.strip())):
                    if set(items(obj.get('@type'))) & {'Product','ProductGroup','Book'} and not product: product=obj
            except (ValueError,TypeError): pass
        elif 'json' in t.get('type',''):
            try:
                d=json.loads(t.string)
                if isinstance(d,dict) and d.get('variants') and d.get('title'): embedded=d
            except ValueError: pass
    platform=identify(url,html,hint)
    _,_,title_css,price_css,image_css=rules.get(platform,('','','h1','[itemprop=price]','[itemprop=image]'))
    title=product.get('name') or embedded.get('title') or field(s,title_css) or meta('og:title') or txt('h1')
    offers=items(product.get('offers'))
    first=offers[0] if offers and isinstance(offers[0],dict) else {}
    price=first.get('price',first.get('lowPrice'))
    if price is None: price=meta('product:price:amount') or field(s,price_css) or field(s,'[itemprop=price],meta[property="og:price:amount"]') or txt('.product_main .price_color,.summary .price,.product-price,[itemprop=price]')
    currency=first.get('priceCurrency') or meta('product:price:currency') or field(s,'[itemprop=priceCurrency]') or ('GBP' if '£' in str(price) else '')
    if not title or not (product or embedded or (price is not None and str(price)) or 'product' in meta('og:type')): raise ValueError('未找到商品数据，请检查链接；页面可能依赖动态渲染')
    desc=''
    for raw in (product.get('description'),embedded.get('description'),txt('#product_description + p,.product-description,.woocommerce-product-details__short-description,.product__description,#tab-description,#productDescription,[itemprop=description],#feature-bullets'),meta('og:description'),meta('description')):
        if not isinstance(raw,str):continue
        clean=BeautifulSoup(raw,'html.parser').get_text(' ',strip=True).replace(chr(8203),'').strip()
        if clean and clean!=title:
            desc=clean
            break
    brand=product.get('brand') or embedded.get('vendor') or meta('og:site_name')
    if isinstance(brand,dict): brand=brand.get('name','')
    imgs=[urljoin(url,n.get('data-old-hires') or n.get('data-src') or n.get('src') or n.get('content')) for n in s.select(image_css) if n.get('data-old-hires') or n.get('data-src') or n.get('src') or n.get('content')]
    imgs=[x for x in imgs if x.startswith(('https://','http://'))]
    for pic in items(product.get('image'))+items(embedded.get('images'))+[meta('og:image')]+[n.get('src') for n in s.select('img.media-gallery__image,.product-description img,.product_gallery img,#product_gallery img,.woocommerce-product-gallery img')]:
        if isinstance(pic,dict): pic=pic.get('url') or pic.get('src')
        if isinstance(pic,str) and pic:
            src=urljoin(url,pic)
            if src.startswith(('https://','http://')) and src not in imgs: imgs.append(src)
    detail_images,description_html=details(s,url,embedded,product)
    imgs.extend(detail_images)
    labels={}
    if platform=='Shopline':
        for key,array in re.findall(r'"id":\s*"(\d+)",\s*"options":\s*(\[[^\]]+\])',html):
            try: labels[key]=' / '.join(json.loads(array))
            except (ValueError,TypeError): pass
    variants=[]
    raw_variants=items(embedded.get('variants')) or items(product.get('hasVariant')) or items(first.get('offers')) or offers or [{}]
    for v in raw_variants:
        if not isinstance(v,dict): continue
        o=(items(v.get('offers')) or [v])[0]
        if not isinstance(o,dict): continue
        cost=o.get('price',price if len(raw_variants)==1 else '')
        original=v.get('compare_at_price') or ''
        if embedded and platform=='Shopify' and v in embedded.get('variants',[]):
            if isinstance(cost,int):cost=f'{cost/100:.2f}'
            if isinstance(original,int):original=f'{original/100:.2f}'
        variants.append(dict(compare_at=str(original),offer_url=str(o.get('url','')),image=v.get('featured_image') or v.get('image') or o.get('image'),option=str(' / '.join(map(str,v.get('options') or [])) or v.get('title') or v.get('name') or o.get('name') or labels.get(str(o.get('url','')).split('sku=')[-1].split('&')[0],'')),sku=str(v.get('sku') or o.get('sku') or product.get('sku') or field(s,'[itemprop=sku],#ASIN,.sku') or ''),price=str(cost if cost is not None else ''),currency=str(o.get('priceCurrency') or currency),stock=str(o.get('availability') or '').split('/')[-1]))
    videos=[]
    sources=[n.get('src') or n.get('data-src') for n in s.select('video,video source')]
    sources.extend(v.get('contentUrl') for v in items(product.get('video')) if isinstance(v,dict))
    for src in sources:
        if not isinstance(src,str) or not src:continue
        link=urljoin(url,src)
        if link.startswith(('http://','https://')) and link not in videos:videos.append(link)
    return enhance(dict(videos=videos,detail_images=detail_images,description_html=description_html,option_names=names(s,embedded),title=str(title),platform=platform,brand=str(brand),description=desc,images=imgs,variants=variants or [dict(option='',sku='',price=str(price),currency=currency,stock='')],url=url),s,html)

def read_page(url):
    try:return fetch(url)
    except (urllib3.exceptions.HTTPError,TimeoutError,socket.gaierror):
        time.sleep(2)
        return fetch(url)
    except ValueError as e:
        if not re.search(r'HTTP 50[0234]',str(e)):raise
        time.sleep(2)
        return fetch(url)

def extract(url,hint):
    base,source=read_page(url)
    current=None
    failure=None
    try:
        current=parse(base,source,hint)
    except ValueError as exc:
        failure=exc
    shopify=identify(base,source,hint)=='Shopify' and '/products/' in urlsplit(base).path
    if current and (not shopify or (current['description'] and current['images'] and all(v['sku'] and v['price'] and v['image'] for v in current['variants']))):
        return current
    if shopify:
        endpoint=urlsplit(base)._replace(query='',fragment='').geturl().rstrip('/')+'.js'
        try:
            _,raw=read_page(endpoint)
            obj=json.loads(raw)
            if not obj.get('variants'):raise ValueError()
            import html as markup
            payload='<script type="application/json">'+json.dumps(obj).replace('</','<\\/')+'</script><meta property="product:price:currency" content="'+markup.escape(str(obj.get("currency","")))+'">'
            extra=parse(base,payload,'Shopify')
            if current is None:return extra
            merge_missing(current,extra)
            if len(extra['variants'])>len(current['variants']) and len(current['variants'])==1 and not current['variants'][0]['option']:
                code=current['variants'][0]['currency']
                for v in extra['variants']:
                    v['currency']=v['currency'] or code
                current['variants']=extra['variants']
                current['images']=list(dict.fromkeys(current['images']+extra['images']))
        except (ValueError,AttributeError,KeyError,TypeError,urllib3.exceptions.HTTPError,OSError):
            pass
    if current:return current
    raise failure

def rendered_page(url):
    from dynamic import render
    base,source=read_page(url)
    if '<urlset' in source[:1500] or '<sitemapindex' in source[:1500]:return base,source
    return base,render(base,source)

def single(url,hint,method='static'):
    if method=='static':return extract(url,hint)
    if method=='dynamic':
        base,source=rendered_page(url)
        return parse(base,source,hint)
    try:
        current=extract(url,hint)
    except ValueError as exc:
        if '未找到商品数据' not in str(exc):raise
        return single(url,hint,'dynamic')
    if not current['images'] or any(not v['price'] or not v['sku'] for v in current['variants']) or not current['description']:
        try:
            extra=single(url,hint,'dynamic')
            merge_missing(current,extra)
        except Exception as exc:
            current['render_warning']=str(exc)[:160]
    return current
