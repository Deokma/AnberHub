#!/usr/bin/env python3
import io, os, pathlib, sys, tempfile, subprocess, tarfile, unittest, stat, zipfile
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'device'))
import store_install as s
sys.path.insert(0,str(ROOT/"tools"))
import package as pack
class OwnedStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=pathlib.Path(self.tmp.name);self.app=self.root/'anberhub';self.app.mkdir();self.ports=self.root/'ports';self.ports.mkdir()
        self.recipe=s.RECIPES['pm:sonic.mania.zip'];self.dest=self.ports/'sonicmania';self.dest.mkdir()
        self.inbox=self.app/'import'/'sonicmania';self.inbox.mkdir(parents=True);(self.inbox/'Data.rsdk').write_bytes(b'fixture only')
        self.status=s.Status(self.app/'.store-status')
    def test_local(self):
        self.assertEqual(s.main(['local',str(self.app),str(self.ports),self.recipe.catalog_id]),0)
        self.assertEqual((self.dest/'Data.rsdk').read_bytes(),b'fixture only')
        self.assertIn('complete',self.status.path.read_text())
        self.assertEqual(s.main(['local',str(self.app),str(self.ports),self.recipe.catalog_id]),0)
        (self.dest/'Data.rsdk').write_bytes(b'existing');self.assertEqual(s.main(['local',str(self.app),str(self.ports),self.recipe.catalog_id]),1)
        self.assertEqual((self.dest/'Data.rsdk').read_bytes(),b'existing')
    def test_qr(self):
        p=s.QrCollector();p.feed('Use the Steam Mobile App to sign in with this QR code:\n')
        matrix=['0'*29]*4+['0'*4+'1'*21+'0'*4]*21+['0'*29]*4
        for row in matrix:result=p.feed(''.join('██' if x=='1' else '  ' for x in row)+'\n')
        self.assertEqual(result,tuple(matrix));self.status.write('qr','Scan with Steam Guard',result)
        self.assertEqual(self.status.path.read_text().splitlines()[2:],matrix)
        self.status.write('downloading','Downloading game files');self.assertNotIn(matrix[4],self.status.path.read_text())
        p.feed('Use the Steam Mobile App to sign in with this QR code:\n');self.assertIsNone(p.feed('unrelated secret\n'))
    def test_filelist(self):
        import re
        lines=s.filelist(s.RECIPES['pm:fallout2.zip']).splitlines();patterns=[re.compile(x[6:]) for x in lines]
        for path in ('master.dat','CRITTER.DAT','Data/foo.txt','data\\foo.txt'):self.assertTrue(any(x.fullmatch(path) for x in patterns),path)
        for path in ('other.dll','datax/foo','path/master.dat'):self.assertFalse(any(x.fullmatch(path) for x in patterns),path)
    def test_steam_approved_fixture(self):
        helper=self.root/'fake-depot';helper.write_text(r"""#!/usr/bin/env python3
import os,sys,pathlib
if sys.argv[1:]==['--version']:sys.exit(0)
a=sys.argv[1:];assert '-qr' in a and '-remember-password' not in a and '-password' not in a
assert a[a.index('-app')+1]=='584400'
assert pathlib.Path(a[a.index('-filelist')+1]).read_text()=='regex:(?i)^Data\\.rsdk$\n'
assert os.environ['HOME']==os.getcwd()
print('Use the Steam Mobile App to sign in with this QR code:')
for i in range(29):print('  '*29 if i<4 or i>24 else '  '*4+'██'*21+'  '*4)
print('Success! Next time you can login with -username synthetic -remember-password instead of -qr.')
print('100%')
d=pathlib.Path(a[a.index('-dir')+1]);(d/'Data.rsdk').write_bytes(b'synthetic authorized download')
""");helper.chmod(0o755)
        with patch.object(s,'ensure_steam',return_value=helper):
            self.assertEqual(s.main(['steam',str(self.app),str(self.ports),self.recipe.catalog_id]),0)
        self.assertEqual((self.dest/'Data.rsdk').read_bytes(),b'synthetic authorized download')
        self.assertNotIn('synthetic',self.status.path.read_text())
    def test_custom_source(self):
        blob=io.BytesIO()
        with zipfile.ZipFile(blob,'w') as z:z.writestr('Game/Data.rsdk',b'original synthetic data')
        class Response(io.BytesIO):
            headers={'Content-Length':str(len(blob.getvalue()))}
            def geturl(self):return 'https://example.test/owned.zip'
        class Opener:
            def open(self,req,timeout):
                assert req.full_url=='https://example.test/owned.zip'
                return Response(blob.getvalue())
        args=['custom',str(self.app),str(self.ports),self.recipe.catalog_id,'https://example.test/owned.zip']
        with patch.object(s.urllib.request,'build_opener',return_value=Opener()):
            self.assertEqual(s.main(args),0)
            self.assertEqual((self.dest/'Data.rsdk').read_bytes(),b'original synthetic data')
            self.assertEqual(s.main(args),0)
            (self.dest/'Data.rsdk').write_bytes(b'existing')
            self.assertEqual(s.main(args),1)
            self.assertEqual((self.dest/'Data.rsdk').read_bytes(),b'existing')
        self.assertEqual(list((self.app/'custom-cache').iterdir()),[])
    def test_bad_zip_and_url(self):
        for url in ('http://example.test/a.zip','file:///tmp/a.zip','https://user:pass@example.test/a.zip','https://example.test/a.zip?token=abc','https://example.test/a.zip#frag'):
            with self.assertRaises(ValueError):s.custom_url(url)
        with self.assertRaises(ValueError):s.custom_url('https://example.test:8443/data/a.zip')
        self.assertEqual(s.custom_url('https://example.test:443/data/a.zip'),'https://example.test:443/data/a.zip')
        for n,names in enumerate((['../outside'],['/absolute'],['C:/absolute'],['foo\\bar'],['a','A'])):
            zpath=self.root/f'bad{n}.zip';out=self.root/f'out{n}';out.mkdir()
            with zipfile.ZipFile(zpath,'w') as z:
                for name in names:z.writestr(name,b'x')
            with self.assertRaises(ValueError):s.extract_custom(zpath,out)
            self.assertEqual(list(out.iterdir()),[])
        zpath=self.root/'link.zip';out=self.root/'outlink';out.mkdir()
        with zipfile.ZipFile(zpath,'w') as z:
            info=zipfile.ZipInfo('link');info.create_system=3;info.external_attr=(stat.S_IFLNK|0o777)<<16;z.writestr(info,'/etc/passwd')
        with self.assertRaises(ValueError):s.extract_custom(zpath,out)
        with self.assertRaises(ValueError):s.HttpsRedirect().redirect_request(None,None,302,'',{},'http://example.test/a.zip')
    def test_no_port(self):
        self.dest.rmdir()
        with patch.object(s,'ensure_steam',side_effect=AssertionError('should not download')):
            self.assertEqual(s.main(['steam',str(self.app),str(self.ports),self.recipe.catalog_id]),1)
    def test_packaged_manager(self):
        # Build a fresh archive with the actual production manager and serializer.
        # The binary member is a non-executable test fixture; real releases still
        # require an AArch64 ELF in package.main(). No prebuilt/local archive needed.
        archive=self.root/'manager-test.tar.gz'
        pack.write_update_archive(archive,{'anberhub':b'test fixture only',
            'catalog.tsv':b'ANBERHUB\t1\n','manage.sh':pack.build_manager()})
        with tarfile.open(archive) as a:
            self.assertEqual(sorted(a.getnames()),['anberhub','catalog.tsv','manage.sh'])
            self.assertEqual(a.getmember('manage.sh').mode,0o755)
            embedded=a.extractfile('manage.sh').read()
            self.assertIn(b'ANBERHUB_OWNED_STORE',embedded)
            self.assertNotIn(b'# EMBED_STORE_BACKEND',embedded)
            manager=self.root/'manage.sh';manager.write_bytes(embedded)
        subprocess.run(['sh','-n',manager],check=True)
        subprocess.run(['sh',manager,'store','local',self.app,self.ports,self.recipe.catalog_id],check=True,timeout=15)
        self.assertEqual((self.dest/'Data.rsdk').read_bytes(),b'fixture only')
if __name__=='__main__':unittest.main()
