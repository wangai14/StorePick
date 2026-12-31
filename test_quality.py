import json
import unittest
from unittest.mock import patch

from collector import parse, single
from quality import merge_missing
from shopcsv import amount, rows, verify


class ProductTests(unittest.TestCase):
    def setUp(self):
        self.url='https://demo.myshopify.com/products/shirt'
        obj={'title':'Shirt','options':['Color','Size'],'variants':[
            {'sku':'red','options':['Red','XL'],'price':1250,'compare_at_price':1500,'featured_image':{'src':'/red.jpg'}},
            {'sku':'blue','options':['Blue','L'],'price':950,'featured_image':{'src':'/blue.jpg'}}]}
        self.obj=obj
        page='<script type="application/json">'+json.dumps(obj)+'</script>'
        page+='<meta property="product:price:currency" content="USD">'
        page+='<div class="product__description"><table><tr><td>XL</td></tr></table><script>bad()</script><img data-src="/more.jpg" onerror="bad()"><img src="javascript:bad()"></div>'
        self.g=parse(self.url,page)

    def test_clean_rich_description(self):
        header,first,*_=list(rows(verify([self.g])))
        d=dict(zip(header,first))
        self.assertEqual(57,len(header))
        self.assertIn('<table>',d['Body (HTML)'])
        self.assertNotIn('bad()',d['Body (HTML)'])
        self.assertEqual(self.g['detail_images'],['https://demo.myshopify.com/more.jpg'])
        self.assertEqual(d['Option1 Name'],'Color')
        self.assertEqual(d['Variant Price'],'12.50')
        self.assertEqual(d['Variant Compare At Price'],'15.00')

    def test_merge_order_and_manual_edits(self):
        old=json.loads(json.dumps(self.g))
        old['description']='manual'
        old['variants'].reverse()
        old['variants'][0].update(price='555',image='')
        merge_missing(old,self.g)
        self.assertEqual(old['variants'][0]['image'],'https://demo.myshopify.com/blue.jpg')
        self.assertEqual(old['variants'][0]['price'],'555')
        self.assertEqual(old['description'],'manual')
        self.assertEqual(merge_missing(old,self.g),{})

    def test_conflicting_variant(self):
        old=json.loads(json.dumps(self.g))
        old['variants'][0].update(option='changed',image='')
        merge_missing(old,self.g)
        self.assertFalse(old['variants'][0]['image'])

    def test_prices(self):
        self.assertEqual(amount('€1.299,50'),'1299.50')
        self.assertEqual(amount('¥6,980'),'6980')
        self.assertEqual(amount('$1,299.90'),'1299.90')
        for x in ('-10','19.90 - 30.00','1.299','','12.35.67'):
            self.g['variants'][1]['price']=x
            with self.assertRaises(ValueError):list(verify([self.g]))

    def test_different_currencies(self):
        self.g['variants'][1]['currency']='JPY'
        with self.assertRaises(ValueError):list(verify([self.g]))

    def test_grouped_price(self):
        html='<script type="application/ld+json">{"@type":"Product","name":"A","offers":[{"price":"16"},{"sku":"B"}]}</script>'
        g=parse('https://demo.test/p',html)
        self.assertEqual(g['variants'][1]['price'],'')

    def test_json_fallback(self):
        src='<h1>Shirt</h1><meta property="product:price:amount" content="12.50"><meta property="product:price:currency" content="USD">'
        with patch('collector.read_page',side_effect=[(self.url,src),(self.url+'.js',json.dumps(self.obj))]):
            g=single(self.url,'auto')
        self.assertEqual([v['sku'] for v in g['variants']],['red','blue'])
        self.assertEqual(g['variants'][1]['currency'],'USD')
