"""Public page adapters. Each profile has detection markers, product route and DOM fallback."""
import re,json
from urllib.parse import urlsplit,urljoin,parse_qs
from bs4 import BeautifulSoup
from defusedxml.ElementTree import fromstring

groups={'SaaS 独立站':'Shopify OEMCart 店匠 ShopBase Shopline Shopyy Shoplus Ueeshop'.split(),
        '电商平台':"1688 Amazon AliExpress Alibaba Macy's Walmart Wayfair Shopee Lazada eBay Costco Etsy 淘宝 Temu".split()+['Smyths Toys'],
        '开源 / 自建站':'WordPress OpenCart CODX ONERS'.split()}
rules={
'Shopify':('cdn.shopify|myshopify.com|shopify.theme',r'/products/', '.product__title','.price-item--sale,.price-item--regular','.product__media img'),
'OEMCart':('oemcart',r'/products?/|/goods/', '.product-name','.product-price','.product-gallery img'),
'店匠':('shoplazza|shoplaz|myshoplaza|shoplaza',r'/products/', '.product-title','.product-info__price,.product-price','.product-img img'),
'ShopBase':('shopbase|onshopbase|onshopstatic',r'/products/', '.product__name','.product__price','.product__gallery img'),
'Shopline':('shopline|myshopline',r'/products/', '.product-title','.price__regular,.product-price','.media-gallery__image'),
'Shopyy':('shopyy|shoplus.org',r'/products?/|_p\d+', '.product-name','.sale-price','#goods_gallery img'),
'Shoplus':('shoplus',r'/products?/|/goods/', '.goods-title','.goods-price','.goods-gallery img'),
'Ueeshop':('ueeshop|ueeshop.ly200|ly200-cdn',r'/products?/|_p\d+', '.prod_info_name','.prod_info_price,.price_data','.prod_img img'),
'1688':('1688.com',r'/offer/\d+', '.title-text,.d-title','.price-text,.price-num','.detail-gallery img'),
'Amazon':('amazon.|amzn.',r'/(?:dp|gp/product|gp/aw/d)/', '#productTitle','#corePrice_feature_div .a-offscreen,#priceblock_ourprice,.a-price .a-offscreen','#landingImage,#altImages img'),
'AliExpress':('aliexpress.',r'/item/\d+', '[data-pl="product-title"] h1','[class*="price-default--current"],.product-price-value','[class*="slider--img"] img'),
'Alibaba':('alibaba.com',r'/product-detail/', '.product-title','.price,.price-range','.detail-gallery img'),
"Macy's":('macys.com',r'/shop/product/', '[data-auto="product-name"]','.price-sale,.lowest-sale-price,.price','.product-images img'),
'Walmart':('walmart.',r'/ip/', '[itemprop=name]','[itemprop=price],[data-testid=price-wrap]','[data-testid=hero-image] img'),
'Wayfair':('wayfair.',r'/pdp/', '[data-enzyme-id=ProductName]','.ProductPricing,.BasePrice','[data-enzyme-id=ImageGallery] img'),
'Shopee':('shopee.',r'/product/\d+/\d+|-i\.\d+\.\d+', '.product-title','[itemprop=price],.product-price','.product-briefing img'),
'Lazada':('lazada.',r'/products/.*-i\d+', '.pdp-mod-product-badge-title','.pdp-price','.pdp-mod-common-image'),
'eBay':('ebay.',r'/itm/', '.x-item-title__mainTitle','.x-price-primary,.notranslate[itemprop=price]','.ux-image-carousel-item img'),
'Costco':('costco.',r'\.product\.|/p/', '#product-title','#pull-right-price,.value.price','#productImage'),
'Etsy':('etsy.com',r'/listing/\d+', '[data-buy-box-listing-title]','[data-buy-box-region=price] p,.wt-text-title-larger','[data-carousel] img'),
'淘宝':('taobao.com|tmall.com',r'/item\.htm|/detail\.htm', '.tb-main-title,[class*=mainTitle]','.tb-rmb-num,[class*=priceText]','#J_ImgBooth'),
'Temu':('temu.com',r'-g-\d+|/goods\.html', '[data-testid=goods-title]','[data-testid=goods-price],[itemprop=price]','[data-testid=goods-gallery] img'),
'Smyths Toys':('smythstoys.com',r'/p/\d+', '.product-name','.product-price,.price','.product-gallery img'),
'WordPress':('woocommerce|wp-content|wp-includes',r'/product/|[?&]product=', '.product_title','.summary .price ins,.summary .price','.woocommerce-product-gallery img'),
'OpenCart':('opencart|catalog/view/theme/|route=product/product',r'product_id=\d+|/product/', '#content h1','#content .list-unstyled h2,.price-new','.thumbnails img'),
'CODX':('codx',r'/products?/|/goods/', '.product-title','.sale-price,.price','.product-slider img'),
'ONERS':('oners',r'/products?/|/goods/', '.goods-name','.goods-price,.price','.goods-images img')}
def identify(url,source,hint):
    if hint in rules: return hint
    host='.'+urlsplit(url).hostname.lower()
    for k in groups['电商平台']:
        if any('.'+s in host for s in rules[k][0].split('|')): return k
    text=host+' '+source.lower()
    for k in groups['SaaS 独立站']+groups['开源 / 自建站']:
        if any(s in text for s in rules[k][0].split('|')): return k
    return '通用网页'

def field(dom,css):
    for sel in css.split(','):
        n=dom.select_one(sel)
        if n:
            val=n.get('content') or n.get('value') or n.get_text(' ',strip=True)
            if val:return val
    return ''

def enhance(product,s,source):
    url=product['url']
    def full(pic):
        if isinstance(pic,dict):pic=pic.get('src') or pic.get('url')
        if not isinstance(pic,str) or not pic:return ''
        link=urljoin(url,pic)
        return link if link.startswith(('http://','https://')) else ''
    images={}
    for n in s.select('[data-media-id] img'):
        images[n.find_parent(attrs={'data-media-id':True})['data-media-id']]=full(n.get('src'))
    mapping=dict(re.findall(r'"id":\s*"(\d+)",\s*"options":\s*\[[^\]]+\][^{}]{0,500}?"featured_media_id":\s*"(\d+)"',source))
    for v in product['variants']:
        vid=parse_qs(urlsplit(v.pop('offer_url','')).query).get('sku',[''])[0]
        v['image']=full(v.get('image')) or images.get(mapping.get(vid),'')
    form=s.select_one('[data-product_variations]')
    if form:
        try:
            variants=[]
            for d in json.loads(form['data-product_variations']):
                variants.append(dict(sku=str(d.get('sku') or d['variation_id']),option=' / '.join(d['attributes'].values()),price=str(d['display_price']),currency=product['variants'][0]['currency'],stock='InStock' if d['is_in_stock'] else 'OutOfStock',image=full(d.get('image'))))
            if variants:product['variants']=variants
        except (TypeError,ValueError,KeyError,AttributeError):pass
    seen=set()
    unique=[]
    for src in product['images']+[v['image'] for v in product['variants']]:
        if not src:continue
        p=urlsplit(src)
        key=p._replace(query='').geturl() if p.hostname and p.hostname.endswith('myshopline.com') else src
        if key not in seen:seen.add(key);unique.append(src)
    product['images']=unique
    return product

def canonical(url):
    from urllib.parse import parse_qsl,urlencode
    p=urlsplit(url)
    keep=[(k,v) for k,v in parse_qsl(p.query,keep_blank_values=True)
          if not k.lower().startswith('utm_') and k.lower() not in ('fbclid','gclid','ref','spm','_pos','_sid','_ss')]
    path=re.sub(r'^/collections/[^/]+/products/', '/products/',p.path).rstrip('/')
    return p._replace(netloc=p.netloc.lower(),path=path,query=urlencode(sorted(keep)),fragment='').geturl()

def discover(base,source,hint,limit,fetch,progress,pause,store=False,known=None,skipped=None):
    host=urlsplit(base).hostname
    pending=[(base,source)]
    visited=set()
    found={}
    def same(link):
        return urlsplit(link).hostname==host and urlsplit(link).scheme in ('http','https')
    def enqueue(url):
        if same(url) and url not in visited and len(pending)<500 and (url,None) not in pending:pending.append((url,None))
    def remember(url):
        if same(url) and len(found)<limit:
            p=urlsplit(url)
            key=canonical(url)
            if known is not None and key in known:
                skipped.add(key)
                return
            found.setdefault(key,url)
    while pending and len(visited)<500 and len(found)<limit:
        url,src=pending.pop(0)
        if url in visited:continue
        visited.add(url)
        if src is None:
            pause(1)
            try:url,src=fetch(url)
            except ValueError as exc:
                if store and ('HTTP 404' in str(exc) or 'HTTP 410' in str(exc)):continue
                raise
            if not same(url):continue
        progress(f'扫描 {len(visited)} 页 · {len(found)} 件')
        platform=identify(url,src,hint)
        route=rules.get(platform,('',r'/products?/|/goods/|/item/'))[1]
        if re.search(r'<(?:sitemapindex|urlset)\b',src[:1500]):
            root=fromstring(src)
            for loc in root.findall('.//{*}loc'):
                link=urljoin(url,(loc.text or '').strip())
                if root.tag.endswith('sitemapindex'):
                    if re.search('product|goods|item|sitemap[-_]?\\d',link,re.I):enqueue(link)
                elif re.search(route,link,re.I) or 'product' in urlsplit(url).path:remember(link)
            continue
        dom=BeautifulSoup(src,'html.parser')
        if store and len(visited)==1:
            enqueue(urljoin(url,'/sitemap.xml'))
        for n in dom.select('a[href]'):
            link=urljoin(url,n['href']).split('#')[0]
            p=urlsplit(link)
            if store and re.search(r'/(collections|category|product-category|categories|catalog|shop)(/|$)',p.path,re.I) and not re.search(route,p.path,re.I):
                enqueue(link)
            if re.search(route,p.path+'?'+p.query,re.I) or n.find_parent(class_=['product_pod','product-thumb','product-card']) or n.select_one('.woocommerce-loop-product__title'):
                remember(link)
            if len(found)>=limit:break
        nxt=dom.select_one('a[rel~=next],link[rel~=next],.next a,a.next,a.s-pagination-next,a[aria-label="Next"]')
        if nxt and nxt.get('href'):enqueue(urljoin(url,nxt['href']))
        if len(visited)==1 and not found and not pending and urlsplit(url).path in ('','/'):
            enqueue(urljoin(url,'/sitemap.xml'))
    return list(found.values())
