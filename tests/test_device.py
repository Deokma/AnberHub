#!/usr/bin/env python3
"""Offline tests for package queue and updater; curl replaced with a file-only fixture."""
import hashlib,io,os,pathlib,shutil,subprocess,tarfile,tempfile,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
class DeviceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.base=pathlib.Path(self.temp.name)
        self.bin=self.base/"bin";self.bin.mkdir()
        self.assets=self.base/"assets";self.assets.mkdir()
        script=self.bin/"curl"
        script.write_text("""#!/bin/sh
set -eu
out=""; url=""
while [ "$#" -gt 0 ]; do
  case "$1" in -o) out="$2";shift;; https://*) url="$1";; esac
  shift
done
[ -n "$out" ] && [ -n "$url" ] || exit 1
cp "$FIXTURES/$(basename "$url")" "$out"
""")
        script.chmod(0o755)
        self.env=dict(os.environ,PATH=str(self.bin)+":"+os.environ["PATH"],FIXTURES=str(self.assets))
    def tearDown(self): self.temp.cleanup()
    def run_script(self,*args,ok=True):
        result=subprocess.run(["sh",*map(str,args)],env=self.env,capture_output=True,text=True)
        if ok:self.assertEqual(result.returncode,0,result.stderr)
        else:self.assertNotEqual(result.returncode,0)
        return result
    def test_queue(self):
        d=self.base/"autoinstall";d.mkdir()
        payload=b"fake legal package fixture";(self.assets/"demo.zip").write_bytes(payload)
        script=ROOT/"device/manage.sh";link="https://github.com/PortsMaster/PortMaster-New/releases/download/ver/demo.zip"
        self.run_script(script,"queue",d,"demo.zip",link,len(payload),hashlib.md5(payload).hexdigest())
        self.assertEqual((d/"demo.zip").read_bytes(),payload)
        self.run_script(script,"queue",d,"demo.zip",link,len(payload),hashlib.md5(payload).hexdigest(),ok=False)
        self.run_script(script,"queue",d,"../bad.zip",link,len(payload),hashlib.md5(payload).hexdigest(),ok=False)
        self.run_script(script,"queue",d,"bad.zip","https://example.com/bad.zip",len(payload),"0"*32,ok=False)
    def test_own_download(self):
        d=self.base/"downloads"
        payload=b"fake public port fixture";(self.assets/"everlastingsummer.zip").write_bytes(payload)
        script=ROOT/"device/manage.sh";link="https://deokma.github.io/AnberHub/download/ports/everlastingsummer.zip"
        self.run_script(script,"own",d,"everlastingsummer.zip",link,len(payload),"0"*64,ok=False)
        self.assertFalse((d/"everlastingsummer.zip").exists())
        self.run_script(script,"own",d,"everlastingsummer.zip",link,len(payload),hashlib.sha256(payload).hexdigest())
        self.assertEqual((d/"everlastingsummer.zip").read_bytes(),payload)
        self.run_script(script,"own",d,"everlastingsummer.zip",link,len(payload),hashlib.sha256(payload).hexdigest())
        self.run_script(script,"own",d,"everlastingsummer.zip","https://example.com/everlastingsummer.zip",len(payload),hashlib.sha256(payload).hexdigest(),ok=False)

    def test_sonic_update(self):
        # The real R12 binary is verified by the system sha256sum. Only the
        # deliberately synthetic R11 fixture gets a mock legacy digest.
        d=self.base/"sonicdx-r10-test";d.mkdir()
        old=b"test-only R11 executable"
        bin=d/"sonic-dx.aarch64";bin.write_bytes(old)
        (d/"saves").mkdir();(d/"saves/game.gci").write_bytes(b"save")
        (d/"data").mkdir();(d/"data/disc.rvz").write_bytes(b"own game")
        prev=d/"sonic-dx.aarch64.before-r12"
        payload=(ROOT/"docs/download/ports/sonic-dx-r12-ui-cache.aarch64").read_bytes()
        fixture=self.assets/"sonic-dx-r12-ui-cache.aarch64"
        # SHA fixture is only used for the former executable and its backup.
        real=shutil.which("sha256sum")
        helper=self.bin/"sha256sum"
        helper.write_text("#!/bin/sh\nif [ -f \"$1\" ] && [ \"$(wc -c < \"$1\")\" = 24 ] && [ \"$(cat \"$1\")\" = 'test-only R11 executable' ]; then printf '%s  %s\\n' b81e37c9f54252b05b644a12b1d6d21a984428c75ca9988168288398c14c9ebf \"$1\"; else exec '"+real+"' \"$@\"; fi\n")
        helper.chmod(0o755)
        script=ROOT/"device/manage.sh"
        fixture.write_bytes(bytes(len(payload)))
        self.run_script(script,"sonic-update",d,ok=False)
        self.assertEqual(bin.read_bytes(),old);self.assertFalse(prev.exists())
        fixture.write_bytes(payload)
        prev.write_bytes(b"another backup")
        self.run_script(script,"sonic-update",d,ok=False)
        self.assertEqual(prev.read_bytes(),b"another backup");self.assertEqual(bin.read_bytes(),old)
        prev.unlink()
        self.run_script(script,"sonic-update",d)
        self.assertEqual(bin.read_bytes(),payload);self.assertEqual(prev.read_bytes(),old)
        self.assertEqual((d/"saves/game.gci").read_bytes(),b"save")
        self.assertEqual((d/"data/disc.rvz").read_bytes(),b"own game")
        fixture.unlink()
        self.run_script(script,"sonic-update",d)
        self.assertEqual(prev.read_bytes(),old)
        bin.write_bytes(b"unknown build")
        self.run_script(script,"sonic-update",d,ok=False)
        self.assertEqual(bin.read_bytes(),b"unknown build")
        self.assertFalse(any(d.glob(".anberhub-*")))

    def test_updater(self):
        app=self.base/"app";app.mkdir();versions=app/"versions";versions.mkdir()
        script=app/"update.sh";shutil.copyfile(ROOT/"device/update.sh",script)
        for v in ("0.0.1","0.1.0"):
            d=versions/v;d.mkdir();(d/".anberhub-owned").write_text(v+"\n");(d/"anberhub").write_text("old")
        unknown=versions/"0.0.2";unknown.mkdir();(unknown/"user-note").write_text("untouched")
        (app/"current").write_text("0.1.0\n");(app/"catalog.tsv").write_text("personal cache")
        archive=self.assets/"anberhub-0.1.1.tar.gz"
        with tarfile.open(archive,"w:gz") as t:
            for n,p in [("anberhub",b"synthetic executable"),("catalog.tsv",b"ANBERHUB\t1\n"),("manage.sh",b"#!/bin/sh\n")]:
                info=tarfile.TarInfo(n);info.size=len(p);t.addfile(info,io.BytesIO(p))
        raw=archive.read_bytes();m=self.assets/"release.tsv"
        m.write_text(f"ANBERHUB-RELEASE\t1\n0.1.1\t{'0'*64}\t{len(raw)}\n")
        self.run_script(script,ok=False);self.assertEqual((app/"current").read_text(),"0.1.0\n")
        m.write_text(f"ANBERHUB-RELEASE\t1\n0.1.1\t{hashlib.sha256(raw).hexdigest()}\t{len(raw)}\n")
        self.run_script(script);self.assertEqual((app/"current").read_text(),"0.1.1\n")
        self.assertEqual((app/"previous").read_text(),"0.1.0\n");self.assertFalse((versions/"0.0.1").exists());self.assertTrue((unknown/"user-note").is_file());self.assertEqual((app/"catalog.tsv").read_text(),"personal cache")
        self.run_script(script,"--rollback");self.assertEqual((app/"current").read_text(),"0.1.0\n");self.assertTrue((app/"auto-update.disabled").is_file())
if __name__=="__main__":unittest.main()
