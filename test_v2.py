import unittest,tempfile,json,csv,io,sqlite3
from unittest.mock import patch
from pathlib import Path
import engine as e
import app
class EngineTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        old=e.DB
        self.addCleanup(setattr,e,'DB',old)
        e.DB=str(Path(temp.name)/'jobs.db')
        e.init()
        self.q=e.Queue()
        app.add(dict(mode='catalog',urls=['https://example.org/list']))
        self.urls=['https://example.org/products/'+str(i) for i in range(3)]
        self.g=dict(title='demo',platform='Shopline',brand='brand',description='',images=[],variants=[dict(price='99',currency='JPY',sku='SKU',option='',stock='')],url=self.urls[0])
    def run_job(self):
        with patch.object(e,'read_page',return_value=('https://example.org','')),patch.object(e,'discover',return_value=self.urls):
            self.q.run(self.q.claim())
    def test_resume(self):
        def interruption(url,hint):
            if url==self.urls[1]:e.control(1,'pause')
            return dict(self.g,url=url)
        with patch.object(e,'single',side_effect=interruption):self.run_job()
        self.assertEqual(app.jobs()[0]['state'],'paused')
        self.assertEqual(app.library()['total'],1)
        self.assertTrue(e.control(1,'resume'))
        self.q=e.Queue()
        self.q.claim()
        e.init()
        self.q=e.Queue()
        with patch.object(e,'single',side_effect=lambda url,h:dict(self.g,url=url)) as f:self.run_job()
        self.assertEqual([c.args[0] for c in f.call_args_list],self.urls[1:])
        self.assertEqual(app.jobs()[0]['review'],3)
        self.assertEqual(app.jobs()[0]['total'],3)
        app.edit(1,dict(self.g,title='changed'))
        self.assertEqual(app.library(q='changed')['total'],1)
        self.assertEqual(len(json.loads(''.join(app.chunks([1],False,'json')))),3)
        self.assertTrue(all(len(r)==57 for r in csv.reader(io.StringIO(''.join(app.chunks([1],False,'shopify'))))))
    def test_retry(self):
        with patch.object(e,'single',side_effect=[self.g,ValueError('err'),self.g]):self.run_job()
        self.assertEqual(app.jobs()[0]['failed'],1)
        self.assertTrue(e.control(1,'retry'))
        self.q=e.Queue()
        with patch.object(e,'single',return_value=self.g) as f:self.run_job()
        f.assert_called_once_with(self.urls[1],'auto')
        self.assertEqual(app.jobs()[0]['total'],3)
    def test_claim(self):
        app.add(dict(mode='single',urls=[self.urls[0],'https://other.test/x']))
        self.assertEqual(self.q.claim()['id'],1)
        self.assertEqual(self.q.claim()['id'],3)
        self.assertIsNone(self.q.claim())
        self.assertTrue(e.control(2,'cancel'))
    def test_migration(self):
        with e.db() as c:c.execute("update jobs set state='ok',output=?",(json.dumps([self.g]),))
        e.init()
        e.init()
        self.assertEqual(app.library()['total'],1)
        self.assertEqual(app.products(1)[0]['title'],'demo')
if __name__=='__main__':unittest.main()
