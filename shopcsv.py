import hashlib,html,re
COLUMNS="""Handle,Title,Body (HTML),Vendor,Product Category,Type,Tags,Published,Option1 Name,Option1 Value,Option1 Linked To,Option2 Name,Option2 Value,Option2 Linked To,Option3 Name,Option3 Value,Option3 Linked To,Variant SKU,Variant Grams,Variant Inventory Tracker,Variant Inventory Qty,Variant Inventory Policy,Variant Fulfillment Service,Variant Price,Variant Compare At Price,Variant Requires Shipping,Variant Taxable,Variant Barcode,Image Src,Image Position,Image Alt Text,Gift Card,SEO Title,SEO Description,Google Shopping / Google Product Category,Google Shopping / Gender,Google Shopping / Age Group,Google Shopping / MPN,Google Shopping / Condition,Google Shopping / Custom Product,Google Shopping / Custom Label 0,Google Shopping / Custom Label 1,Google Shopping / Custom Label 2,Google Shopping / Custom Label 3,Google Shopping / Custom Label 4,Variant Image,Variant Weight Unit,Variant Tax Code,Cost per item,Included / United States,Price / United States,Compare At Price / United States,Included / International,Price / International,Compare At Price / International,Collection,Status""".split(',')
def amount(value):
    parts=re.findall(r'\d+(?:[.,]\d+)*',value)
    if len(parts)!=1:return ''
    text=parts[0]
    if re.search(r',\d{1,2}$',text):return text.replace('.','').replace(',','.')
    return text.replace(',','')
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
            if not i:d.update({'Title':g['title'],'Body (HTML)':html.escape(g['description']),'Vendor':g['brand'],'Published':'FALSE','Status':'draft','Gift Card':'FALSE'})
            if i<len(vs):
                v=vs[i]
                d.update({'Variant SKU':v['sku'],'Variant Price':amount(v['price']),'Variant Image':v.get('image',''),'Variant Fulfillment Service':'manual','Variant Inventory Policy':'deny','Variant Requires Shipping':'TRUE','Variant Taxable':'TRUE','Variant Weight Unit':'g'})
                for j,x in enumerate(opts[i],1):
                    d[f'Option{j} Name']='Title' if x=='Default Title' else f'规格{j}'
                    d[f'Option{j} Value']=x
            if i<len(pics):d.update({'Image Src':pics[i],'Image Position':i+1,'Image Alt Text':g['title']})
            yield [d.get(col,'') for col in COLUMNS]
