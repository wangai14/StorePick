import unittest
from platforms import groups,rules,discover,identify
from collector import parse
from shopcsv import rows

class Tests(unittest.TestCase):
    def test_profiles(self):
        names=[n for group in groups.values() for n in group]
        self.assertEqual(set(names),set(rules))
        self.assertEqual(len(names),27)
        for n in names:
            with self.subTest(platform=n):
                url='https://example.com/x'
                g=parse(url,'<h1>A</h1><meta itemprop="price" content="19.50">',n)
                self.assertEqual(g['platform'],n)
                self.assertEqual(g['variants'][0]['price'],'19.50')
    def test_market(self):
        g=parse('https://www.amazon.co.jp/dp/DEMO','<div id="productTitle">test</div><input id="ASIN" value="ABC"><div class="a-price"><span class="a-offscreen">$42.50</span></div>')
        self.assertEqual(g['variants'][0]['sku'],'ABC')
        self.assertEqual(g['platform'],'Amazon')
    def test_paging(self):
        a='<a href="/item.htm?id=1">a</a><a rel="next" href="/p2">n</a>'
        b='<a href="/item.htm?id=2">b</a><a href="https://other.test/item.htm?id=3">c</a>'
        urls=discover('https://shop.taobao.com/',a,'auto',10,lambda u:(u,b),str,str)
        self.assertEqual(len(urls),2)
    def test_map(self):
        source='<urlset><url><loc>https://demo.test/products/shirt</loc></url></urlset>'
        self.assertEqual(len(discover('https://demo.test/sitemap.xml',source,'auto',1,None,str,str)),1)
    def test_shopify(self):
        g=parse('https://demo.myshopify.com/products/test','<script type="application/json">{"title":"Demo","variants":[{"price":1230,"sku":"test","options":["red","XL"],"featured_image":{"src":"/test.jpg"}}]}</script>')
        h,r=list(rows([g]))
        self.assertEqual(len(h),57)
        d=dict(zip(h,r))
        self.assertEqual(d['Variant Price'],'12.30')
        self.assertEqual(d['Option2 Value'],'XL')
        self.assertEqual(d['Variant Image'],'https://demo.myshopify.com/test.jpg')
if __name__=='__main__':unittest.main()
