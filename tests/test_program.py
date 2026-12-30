"""Run from the main folder: python3 -m unittest discover -s tests   (needs Tesseract and its language data)"""
import json,os,pathlib,subprocess,sys,tempfile,unittest,zipfile
H=os.path.dirname(os.path.abspath(__file__)); CMD=os.environ.get('SCANTOTEXT_COMMAND','').split() or [sys.executable,'-m','scantotext']
def run(*a): return subprocess.run([*CMD,*a],capture_output=True,text=True,cwd=os.path.dirname(H))
class Program(unittest.TestCase):
    def convert(self,n,*a):
        with tempfile.TemporaryDirectory() as d:
            o=[d+'/x'+e for e in('.txt','.pdf','.odt')]; r=run('convert',f'{H}/{n}.pdf','--auto','--json',*a,*[x for f in o for x in('-o',f)]); self.assertEqual(r.returncode,0,r.stderr)
            self.assertEqual(pathlib.Path(o[1]).read_bytes()[:5],b'%PDF-'); z=zipfile.ZipFile(o[2]); self.assertEqual(z.namelist()[0],'mimetype'); self.assertIn('content.xml',z.namelist())
            return json.loads(r.stdout),' '.join(pathlib.Path(o[0]).read_text('utf8').split())
    def test_english(self):
        r,t=self.convert('english'); self.assertEqual(r['languages'],['eng']); self.assertGreater(r['words'],100)
    def test_latin(self):
        r,t=self.convert('latin'); self.assertIn('lat',r['languages'])
    def test_columns(self):
        r,t=self.convert('columns'); self.assertIn('columns',r['tools']); self.assertIn('They follow the order of synagogue usages. The reading of the Old Testament was not the only reminiscence of the synagogue.',t)
    def test_scan_kept(self):
        r=run('convert',H+'/english.pdf','-o',H+'/english.pdf'); self.assertEqual(r.returncode,2)
    def test_wrong_use(self):
        self.assertEqual(run('convert','missing.pdf','-o','/tmp/x.odt').returncode,2); self.assertEqual(run('convert',H+'/english.pdf','--tools','nonsense','-o','/tmp/x.odt').returncode,2)
    def test_tools(self):
        self.assertEqual(len(json.loads(run('tools','--json').stdout)['tools']),15)
    def test_doublecheck(self):
        r,t=self.convert('latin','--with','doublecheck'); self.assertIn('double_check',r); self.assertFalse(r['double_check']['failed'])
    @unittest.skipIf(os.environ.get('SCANTOTEXT_COMMAND'),'needs the source folder')
    def test_rules(self):
        sys.path.insert(0,os.path.dirname(H))
        from scantotext.engine import recheck as K
        L=K.lexicon(('eng','lat')); self.assertEqual(K.settle('sunary',['sundry']*3,None,L,False)[0],'sundry'); self.assertIsNone(K.settle('understanded',[],'understood',L,False)[0]); self.assertIsNone(K.settle('Locuste',[],'Locusta',L,False)[0])
    @unittest.skipIf(os.environ.get('SCANTOTEXT_COMMAND'),'needs the source folder')
    def test_model_folder(self):
        sys.path.insert(0,os.path.dirname(H))
        from scantotext.model import find,FILES
        from scantotext.source import ScanError
        def says(d,t):
            with self.assertRaises(ScanError) as e: find(d)
            self.assertIn(t,str(e.exception))
        def put(d,k,n):
            with open(d+'/'+k['name'],'wb') as f: f.truncate(n)
        with tempfile.TemporaryDirectory() as d:
            m,q=FILES; says(d,'no model file'); put(d,m,m['size']); says(d,'picture part is missing'); put(d,q,1000); says(d,'not complete'); put(d,q,q['size']); self.assertEqual([os.path.basename(x) for x in find(d)],[m['name'],q['name']]); os.remove(d+'/'+m['name']); says(d,'model file itself is missing')
    @unittest.skipIf(os.environ.get('SCANTOTEXT_COMMAND'),'needs the source folder')
    def test_photographs(self):
        sys.path.insert(0,os.path.dirname(H))
        import numpy as np
        from PIL import Image
        from scantotext import mobile,photo
        from scantotext.source import Source
        with tempfile.TemporaryDirectory() as top:
            d=top+'/photos'; os.mkdir(d); q=Source(H+'/english.pdf'); g=q.render(1,300); q.close(); h,w=g.shape; im=Image.fromarray(np.minimum(g,235)); W,Hh=w*5//4,h*5//4; Q=np.array([(.12,.1),(.86,.14),(.92,.93),(.08,.9)])*[W,Hh]; A=[]; b=[]
            for (X,Y),(x,y) in zip([(0,0),(w,0),(w,h),(0,h)],Q): A+=[[x,y,1,0,0,0,-X*x,-X*y],[0,0,0,x,y,1,-Y*x,-Y*y]]; b+=[X,Y]
            t=im.transform((W,Hh),Image.PERSPECTIVE,tuple(np.linalg.solve(np.array(A,float),np.array(b,float))),Image.BICUBIC,fillcolor=60)
            c=photo.corners(t); self.assertIsNotNone(c); self.assertLess(np.abs(c*[W,Hh]-Q).max(),.02*Hh)
            Image.fromarray(g).save(d+'/scan.jpg',dpi=(300,300)); s=Source(d+'/scan.jpg'); s.render(1,300); self.assertEqual(s.kept,{}); s.close()          # an ordinary scan is left alone
            os.environ['SCANTOTEXT_PHOTOS']=d; call=lambda n,**a:json.loads(mobile.call(n,json.dumps(a))); N=[f'photo_{i}.jpg' for i in range(12)]
            for n in N: t.save(d+'/'+n)
            self.assertEqual(call('photoadd',files=[[n,n] for n in N[::-1]])['ok'],N); O=N[::-1]; self.assertEqual(call('photoorder',names=O)['ok'],O)
            self.assertEqual(call('photo',name=N[0])['ok']['warn'],''); self.assertEqual(call('photoorder',names=O[1:],gone=O[:1])['ok'],O[1:]); self.assertFalse(os.path.exists(d+'/'+O[0]))
            self.assertEqual(call('photouse')['ok']['pages'],11); self.assertEqual([os.path.basename(p) for p,_ in mobile.A.src.pages],O[1:]); mobile.A.src.close(); mobile.A.src=None
    @unittest.skipIf(os.environ.get('SCANTOTEXT_COMMAND'),'needs the source folder')
    def test_text_survives(self):
        sys.path.insert(0,os.path.dirname(H))
        import time
        from scantotext import mobile
        with tempfile.TemporaryDirectory() as top:
            os.environ.update(SCANTOTEXT_PHOTOS=top+'/photos',SCANTOTEXT_MODEL=top+'/model'); os.mkdir(top+'/photos')
            def call(n,**a): r=json.loads(mobile.call(n,json.dumps(a))); self.assertIn('ok',r,r); return r['ok']
            mobile.A=mobile.App(); self.assertIsNone(call('info')['scan']); call('open',paths=[H+'/english.pdf'],name='A book'); call('convert',tools=[],langs=['eng'])
            while call('status')['busy']: time.sleep(.2)
            self.assertEqual(call('status')['error'],''); t=call('page',page=1)['text']; self.assertGreater(len(t),500); mobile.A.src.close()
            mobile.A=mobile.App(); self.assertEqual(call('info')['scan'],dict(name='A book',pages=1)); self.assertTrue(call('status')['result']); self.assertEqual(call('page',page=1)['text'],t); call('export',path=top+'/x.odt')
            call('open',paths=[H+'/latin.pdf']); self.assertFalse(os.path.exists(mobile.A.kept())); mobile.A.src.close(); mobile.A=mobile.App()
if __name__=='__main__': unittest.main()
