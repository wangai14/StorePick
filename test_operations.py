import base64
import json
import os
from pathlib import Path
import secrets
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import app
import engine
import operations as op
from platforms import canonical,discover
from collector import parse
from dynamic import render

class OperationTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root=Path(d.name)
        for module,key,value in [(engine,'DB',str(self.root/'test.db')),(op,'SNAPS',self.root/'snapshots'),(op,'ARCHIVES',self.root/'archives'),(op,'tasks',{})]:
            p=patch.object(module,key,value)
            p.start()
            self.addCleanup(p.stop)
        engine.init()

    def test_access(self):
        with patch.dict(os.environ,{'STOREPICK_DOMAIN':'demo.example','STOREPICK_PASSWORD':''}):
            self.assertRaises(RuntimeError,op.config)
        with patch.dict(os.environ,{'STOREPICK_DOMAIN':'demo.example','STOREPICK_USER':'user','STOREPICK_PASSWORD':secrets.token_hex(24)}):
            _,credential=op.config()
            self.assertFalse(op.authorized('',credential))
            self.assertFalse(op.authorized('Basic @malformed',credential))
            self.assertTrue(op.authorized('Basic '+base64.b64encode(credential).decode(),credential))

    def test_snapshot(self):
        app.add(dict(mode='single',urls=['https://demo.invalid/products/1']))
        snap=op.snapshot(auto=True)
        self.assertEqual(snap,op.snapshot(auto=True))
        conn=sqlite3.connect(snap)
        try:self.assertEqual(conn.execute('select count(*) from jobs').fetchone()[0],1)
        finally:conn.close()

    def test_discovery(self):
        url='https://demo.invalid/'
        seen={canonical(url+'products/old')}
        skipped=set()
        def reader(link):
            if 'sitemap' in link:return link,'<urlset><url><loc>https://demo.invalid/products/old</loc></url></urlset>'
            return link,'<a href="/products/new">New</a>'
        out=discover(url,'<a href="/collections/all">Shop</a><a href="/products/old?utm_source=abc">Old</a>','auto',1,reader,str,str,store=True,known=seen,skipped=skipped)
        self.assertEqual(out,[url+'products/new'])
        self.assertEqual(skipped,seen)

    def test_archive(self):
        g=parse('https://demo.invalid/products/1','<h1>X</h1><meta itemprop="price" content="1"><meta property="og:image" content="/a.jpg"><video><source src="/a.mp4"></video>')
        g['variants'][0]['image']=g['images'][0]
        with engine.db() as c:
            c.execute("insert into items(id,jid,status,payload) values(1,1,'ok',?)",(json.dumps(g),))
        token=secrets.token_hex(10)
        op.tasks[token]=dict(done=0,bytes=0,errors=0)
        with patch.object(op,'fetch',side_effect=[('',b'\xff\xd8\xffimage'),('',b'\x00\x00\x00\x18ftypisomdata')]) as reader:
            op.archive(token,[1])
            self.assertEqual(reader.call_count,2)
        self.assertEqual(op.tasks[token]['state'],'ready')
        with ZipFile(next(op.ARCHIVES.glob('*.zip'))) as z:
            manifest=json.loads(z.read('item-1/manifest.json'))
            self.assertEqual(len(manifest),3)
            self.assertEqual(manifest[0]['path'],manifest[1]['path'])
            self.assertTrue(manifest[2]['path'].endswith('.mp4'))

    @unittest.skipUnless(os.getenv('TEST_BROWSER')=='1','optional: install Chromium first')
    def test_browser(self):
        page=render('https://demo.invalid/products/a',"""<body><h1>Demo</h1>
            <script>document.body.innerHTML+='<span itemprop="price">129</span>'</script></body>""")
        self.assertEqual(parse('https://demo.invalid/products/a',page)['variants'][0]['price'],'129')

if __name__=='__main__':unittest.main()
