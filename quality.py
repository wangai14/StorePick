"""Product enrichment and conservative matching for re-fetches."""
from bs4 import BeautifulSoup, NavigableString, Comment
from urllib.parse import urljoin,urlsplit
from collections import Counter
from html import escape
import re

ALLOWED=set('p div h2 h3 h4 ul ol li table thead tbody tfoot tr td th strong em b i span br img'.split())

def details(dom,base,embedded,product):
    selectors='.product-description,.product__description,#tab-description,#productDescription,[itemprop=description],.product-detail-description,.product-desc,#description'
    candidates=[n for n in dom.select(selectors) if n.name not in ('meta','script')]
    for raw in (embedded.get('description'),product.get('description')):
        if isinstance(raw,str) and '<' in raw:
            candidates.append(BeautifulSoup(raw,'html.parser'))
    if not candidates:return [],''
    root=max(candidates,key=lambda n:len(n.select('img'))*60+len(n.get_text(strip=True)))
    pics=[]
    def clean(n,level=0):
        if level>40 or isinstance(n,Comment):return ''
        if isinstance(n,NavigableString):return escape(str(n))
        tag=n.name
        if tag in ('script','style','template','iframe','form','object','svg','noscript'):return ''
        if tag=='img':
            src=n.get('data-original') or n.get('data-src') or n.get('data-lazy-src') or n.get('src')
            if not src:return ''
            u=urljoin(base,src)
            p=urlsplit(u)
            if p.scheme not in ('http','https') or not p.hostname or p.username or u in pics:return ''
            pics.append(u)
            return '<img src="'+escape(u)+'" alt="'+escape(n.get('alt',''))+'">'
        if tag=='br':return '<br>'
        inner=''.join(clean(c,level+1) for c in n.children)
        if tag not in ALLOWED or not inner.strip():return inner
        return '<'+tag+'>'+inner+'</'+tag+'>'
    return_html=clean(root).strip()
    return pics,return_html

def names(dom,embedded):
    opts=embedded.get('options')
    if isinstance(opts,list) and opts:
        return [str(n.get('name','') if isinstance(n,dict) else n) for n in opts[:3]]
    result=[]
    for n in dom.select('legend.variant-picker__group-label,variant-selects legend,.variations label,.product-form__input legend'):
        label=re.split(r'[：:]',n.get_text(' ',strip=True))[0].strip()
        if label and label not in result:result.append(label)
    return result[:3]

def merge_missing(old,new):
    """Never replace populated values. Ambiguous or changed variants stay untouched."""
    if urlsplit(old['url']).hostname!=urlsplit(new['url']).hostname:
        raise ValueError('商品跳转到其他站点，请单独采集')
    updates=[]
    def fill(dst,src,k,label):
        if not dst.get(k) and src.get(k):
            dst[k]=src[k]
            updates.append(label)
    if not old.get('description'):
        fill(old,new,'description_html','详情排版')
    for k,label in [('description','描述'),('brand','品牌'),('detail_images','详情图'),('option_names','规格名称')]:
        fill(old,new,k,label)
    if not old.get('images'):fill(old,new,'images','商品图')
    for pic in old.get('detail_images',[]):
        if pic not in old['images']:old['images'].append(pic)
    a,b=old['variants'],new['variants']
    keys=('sku','option')
    matches={}
    for k in keys:
        ca=Counter(v.get(k) for v in a)
        cb=Counter(v.get(k) for v in b)
        matches[k]={v[k]:v for v in b if v.get(k) and ca[v[k]]==cb[v[k]]==1}
    for v in a:
        source=matches['sku'].get(v.get('sku')) or matches['option'].get(v.get('option'))
        if not source and len(a)==len(b)==1:source=b[0]
        if not source:continue
        if any(v.get(k) and source.get(k) and v[k]!=source[k] for k in keys):continue
        for k,label in [('image','变体图'),('sku','SKU'),('option','规格'),('stock','库存')]:
            fill(v,source,k,label)
        if v.get('image') and v['image'] not in old['images']:old['images'].append(v['image'])
        if not v.get('price') and (not v.get('currency') or v['currency']==source.get('currency')):
            fill(v,source,'price','价格')
        if v.get('price')==source.get('price'):
            fill(v,source,'currency','币种')
            if v.get('currency')==source.get('currency'):fill(v,source,'compare_at','原价')
    return dict(Counter(updates))

def completeness(gaps):
    weights={'价格':25,'币种':10,'SKU':10,'商品图':15,'描述':15,'规格':10,'变体图':10,'重复规格':5}
    return max(0,100-sum(weights.get(k,5) for k in gaps))
