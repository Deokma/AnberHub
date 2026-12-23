import json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from sync_catalog import portmaster,oldbits,write_catalog,package_url,port_art
class Tests(unittest.TestCase):
    def test_portmaster(self):
        raw={"ports":{"demo.zip":{"name":"demo.zip","attr":{"title":" Demo\nGame","rtr":True,"avail":["rg40xx-h:ALL"]},"source":{"url":"https://github.com/PortsMaster/PortMaster-New/releases/download/test/demo.zip","size":20,"md5":"a"*32}}}}
        r=portmaster(json.dumps(raw).encode())
        self.assertEqual(r[0]["title"],"Demo Game")
        self.assertEqual(r[0]["package"],"demo.zip")
        self.assertFalse(package_url("https://github.com.evil.example/PortsMaster/PortMaster-New/releases/download/x/demo.zip","demo.zip"))
        self.assertFalse(package_url("https://github.com/PortsMaster/PortMaster-New/releases/download/x/demo.zip","../demo.zip"))
        raw["ports"]["demo.zip"]["source"]["url"]="https://example.com/demo.zip"
        self.assertEqual(portmaster(json.dumps(raw).encode())[0]["url"],"")
    def test_port_art(self):
        url="https://github.com/PortsMaster/PortMaster-New/releases/download/test/demo.zip"
        self.assertEqual(port_art("demo.zip",url,{"image":{"covers":["cover.png"]}}),"https://raw.githubusercontent.com/PortsMaster/PortMaster-New/refs/heads/main/ports/demo/cover.png")
        self.assertTrue(port_art("demo.zip",url,{"image":{"covers":["../unsafe.png"],"screenshot":"shot.jpg"}}).endswith("/demo/shot.jpg"))
        self.assertEqual(port_art("demo.zip","",{"image":{"covers":["cover.png"]}}),"")
    def test_oldbits(self):
        r=oldbits(b'<ul><li><a href="/games/example">Example &amp; More</a> (Xbox, Coming soon)</li><li><a href="/games/secret">???</a> (PC)</li></ul>')
        self.assertEqual(len(r),1);self.assertEqual(r[0]["status"],"Coming soon");self.assertEqual(r[0]["url"],"")
        with tempfile.TemporaryDirectory() as d:
            write_catalog(r,Path(d));self.assertEqual(json.loads((Path(d)/"catalog.json").read_text())["entries"][0]["id"],"ob:example")
            self.assertTrue((Path(d)/"catalog.tsv").read_text().startswith("ANBERHUB\t1"))
    def test_oldbits_available_is_metadata_only(self):
        r=oldbits(b'<li><a href="/games/example">Example</a> (Xbox)</li>')
        self.assertEqual(r[0]["status"],"Available")
        self.assertEqual(r[0]["package"],"")
        self.assertEqual(r[0]["url"],"")
    def test_deokma_catalog(self):
        from sync_catalog import deokma_ports
        import hashlib
        entries=deokma_ports()
        self.assertEqual(len(entries),5)
        by_id={e["id"]:e for e in entries}
        self.assertEqual(set(by_id),{"deokma:everlastingsummer","deokma:sonicdx","deokma:graveyardkeeper","deokma:tinybunny","deokma:harrypotter"})
        for key in ("deokma:graveyardkeeper","deokma:tinybunny","deokma:harrypotter"):
            self.assertEqual(by_id[key]["url"],"")
        e=by_id["deokma:everlastingsummer"]
        raw=(Path(__file__).resolve().parents[1]/"docs/download/ports/everlastingsummer.zip").read_bytes()
        self.assertEqual(len(raw),e["size"])
        self.assertEqual(hashlib.sha256(raw).hexdigest(),e["checksum"])
        import zipfile
        e=by_id["deokma:sonicdx"]
        assets=Path(__file__).resolve().parents[1]/"docs/download/ports"
        raw=(assets/e["package"]).read_bytes()
        self.assertEqual(len(raw),e["size"])
        self.assertEqual(hashlib.sha256(raw).hexdigest(),e["checksum"])
        self.assertEqual(e["url"],"https://deokma.github.io/AnberHub/download/ports/"+e["package"])
        with zipfile.ZipFile(assets/e["package"]) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read("sonicdx/sonic-dx.aarch64"),(assets/"sonic-dx-r12-ui-cache.aarch64").read_bytes())
        self.assertTrue((assets/"sonicdx-muos-r12-ui-cache-source.tar.gz").is_file())

if __name__=="__main__": unittest.main()
