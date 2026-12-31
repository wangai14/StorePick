import hashlib,html,re
COLUMNS="""Handle,Title,Body (HTML),Vendor,Product Category,Type,Tags,Published,Option1 Name,Option1 Value,Option1 Linked To,Option2 Name,Option2 Value,Option2 Linked To,Option3 Name,Option3 Value,Option3 Linked To,Variant SKU,Variant Grams,Variant Inventory Tracker,Variant Inventory Qty,Variant Inventory Policy,Variant Fulfillment Service,Variant Price,Variant Compare At Price,Variant Requires Shipping,Variant Taxable,Variant Barcode,Image Src,Image Position,Image Alt Text,Gift Card,SEO Title,SEO Description,Google Shopping / Google Product Category,Google Shopping / Gender,Google Shopping / Age Group,Google Shopping / MPN,Google Shopping / Condition,Google Shopping / Custom Product,Google Shopping / Custom Label 0,Google Shopping / Custom Label 1,Google Shopping / Custom Label 2,Google Shopping / Custom Label 3,Google Shopping / Custom Label 4,Variant Image,Variant Weight Unit,Variant Tax Code,Cost per item,Included / United States,Price / United States,Compare At Price / United States,Included / International,Price / International,Compare At Price / International,Collection,Status""".split(',')
from decimal import Decimal

def amount(value):
    text=str(value).strip()
    # Do not silently interpret ranges, signs, or a single three-digit decimal.
    unit=r'(?:USD|EUR|GBP|JPY|CNY|RMB|HKD|AUD|CAD|KRW|TWD|SGD|US\$|[€£¥￥$₩円])'
    m=re.fullmatch(unit+r'?\s*([0-9][0-9,.]*)\s*'+unit+'?',text,re.I)
    if not m:return ''
    n=m[1]
    if re.fullmatch(r'\d+(?:[.,]\d{1,2})?',n):return n.replace(',','.')
    if re.fullmatch(r'[1-9]\d{0,2}(?:,\d{3})+(?:\.\d{1,2})?',n):return n.replace(',','')
    if re.fullmatch(r'[1-9]\d{0,2}(?:\.\d{3})+,\d{1,2}',n):return n.replace('.','').replace(',','.')
    return ''

def price_ok(v):
    n=amount(v.get('price',''))
    return bool(n) and len(n)<=20 and not (v.get('currency','').upper() in ('JPY','KRW') and Decimal(n)%1)

def verify(goods):
    currency=None
    seen=set()
    for g in goods:
        title=g['title'][:32]
        if g['url'] in seen:raise ValueError(f'{title}：重复商品链接，请只选择一个版本')
        seen.add(g['url'])
        if not g['variants']:raise ValueError(f'{title}：缺少商品变体')
        options=set()
        for i,v in enumerate(g['variants'],1):
            label=f'{title} · {v.get("sku") or i}'
            if not price_ok(v):raise ValueError(label+'：价格缺失或格式有歧义，请填单一数字')
            code=v.get('currency','').strip().upper()
            if not re.fullmatch('[A-Z]{3}',code):raise ValueError(label+'：请填写三位币种代码')
            if currency and currency!=code:raise ValueError('所选商品含多种币种，请按币种分开导出')
            currency=code
            option=(v.get('option') or v.get('sku') or '').strip().casefold()
            if len(g['variants'])>1 and (not option or option in options):
                raise ValueError(label+'：请补全或区分重复规格')
            options.add(option)
        yield g

def body(g):
    text=html.escape(g.get('description','')).replace('\n','<br>')
    rich=g.get('description_html','')
    if rich and re.sub(r'<[^>]+>','',rich).strip():return rich
    pics=''.join('<img src="'+html.escape(u)+'" alt="">' for u in g.get('detail_images',[]))
    return text+pics

def rows(goods):
    yield COLUMNS
    seen=set()
    for g in goods:
        handle='item-'+hashlib.sha256(g['url'].encode()).hexdigest()[:16]
        if handle in seen:continue
        seen.add(handle)
        vs=g['variants']
        pics=g['images']
        opts=[(v['option'] or v['sku'] or 'Default Title').split(' / ',2) for v in vs]
        if len(set(map(len,opts)))!=1 or len(set(map(tuple,opts)))!=len(opts):
            opts=[[f"{' / '.join(x)} ({i+1})"] for i,x in enumerate(opts)]
        for i in range(max(len(vs),len(pics))):
            d={'Handle':handle}
            if not i:d.update({'Title':g['title'],'Body (HTML)':body(g),'Vendor':g['brand'],'Published':'FALSE','Status':'draft','Gift Card':'FALSE'})
            if i<len(vs):
                v=vs[i]
                d.update({'Variant SKU':v['sku'],'Variant Price':amount(v['price']),'Variant Image':v.get('image',''),'Variant Fulfillment Service':'manual','Variant Inventory Policy':'deny','Variant Requires Shipping':'TRUE','Variant Taxable':'TRUE','Variant Weight Unit':'g'})
                original=amount(v.get('compare_at',''))
                if original and amount(v['price']) and Decimal(original)>Decimal(amount(v['price'])):
                    d['Variant Compare At Price']=original
                names=g.get('option_names',[])
                for j,x in enumerate(opts[i],1):
                    d[f'Option{j} Name']='Title' if x=='Default Title' else (names[j-1] if len(names)==len(opts[i]) and names[j-1] else f'规格{j}')
                    d[f'Option{j} Value']=x
            if i<len(pics):d.update({'Image Src':pics[i],'Image Position':i+1,'Image Alt Text':g['title']})
            yield [d.get(col,'') for col in COLUMNS]
