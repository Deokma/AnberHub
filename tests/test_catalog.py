import json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from sync_catalog import portmaster,oldbits,write_catalog,package_url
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
    def test_oldbits(self):
        r=oldbits(b'<ul><li><a href="/games/example">Example &amp; More</a> (Xbox, Coming soon)</li><li><a href="/games/secret">???</a> (PC)</li></ul>')
        self.assertEqual(len(r),1);self.assertEqual(r[0]["status"],"Coming soon");self.assertEqual(r[0]["url"],"")
        with tempfile.TemporaryDirectory() as d:
            write_catalog(r,Path(d));self.assertEqual(json.loads((Path(d)/"catalog.json").read_text())["entries"][0]["id"],"ob:example")
            self.assertTrue((Path(d)/"catalog.tsv").read_text().startswith("ANBERHUB\t1"))
if __name__=="__main__": unittest.main()
