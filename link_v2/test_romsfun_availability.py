import time
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from PySide6.QtCore import QCoreApplication
from link_v2.details import Details,page_metadata
from link_v2.romsfun import source_availability
from link_v2.rom_environment import plan
from link_v2.rom_inventory import system_for_folder
from link_v2.rom_collection import validate,find

URL="https://romsfun.com/roms/nintendo-64/example.html"
INTERMEDIATE="https://romsfun.com/download/example-123"
GAME='<a href="'+INTERMEDIATE+'"><svg><path/></svg>Download ROM</a>'
NO='<p><span>Sorry.</span> Content not available.</p>'
YES='''<h2>Normal download links</h2><table><thead><tr><th>Filename</th>
<th>Type</th><th>Size</th></tr></thead><tbody><tr>
<td><a href="/unused-file-target">Example</a></td><td>Example type</td><td>1.5MB</td>
</tr></tbody></table>'''


class AvailabilityTests(unittest.TestCase):
    def test_explicit_and_listed_states(self):
        for html,state,reason in ((NO,"unavailable","explicit_unavailable"),
                                  (YES,"available","listed_links")):
            seen=[]
            def loader(url):
                seen.append(url);return html
            meta=page_metadata(GAME,"RomsFun",URL,loader)
            self.assertEqual((meta["sourceAvailability"],meta["sourceAvailabilityReason"]),(state,reason))
            self.assertEqual(seen,[INTERMEDIATE])
            self.assertNotIn("unused-file-target",str(meta))

    def test_unknown_not_unavailable_on_network_error(self):
        def loader(url):raise OSError()
        self.assertEqual(source_availability(GAME,URL,loader),("unknown","metadata_error"))
        self.assertEqual(source_availability('<script>"Sorry. Content not available."</script>',URL)[0],"unknown")
        self.assertEqual(source_availability('<p hidden>Sorry. Content not available.</p>',URL)[0],"unknown")
        self.assertEqual(source_availability(GAME,URL,lambda _: '<p>Download page temporarily down.</p>')[0],"unknown")

    def test_no_follow_foreign_or_unrelated_intermediate(self):
        def forbidden(url):self.fail("Unexpected metadata request")
        for u in ("https://external.invalid/download/example-1",
                  "https://romsfun.com/download/other-1",
                  "https://romsfun.com/download/example-1.zip"):
            self.assertEqual(source_availability('<a href="'+u+'">Download ROM</a>',URL,forbidden)[0],"unknown")

    def test_real_controller_slot(self):
        app=QCoreApplication.instance() or QCoreApplication([])
        d=Details()
        with patch("link_v2.details.get",return_value=GAME.encode()),patch("link_v2.details.source_availability",return_value=("unavailable","explicit_unavailable")):
            d.load({"id":"rf:nintendo-64:example","source":"RomsFun","info":URL})
            until=time.monotonic()+3
            while d.state=="busy" and time.monotonic()<until:
                app.processEvents();time.sleep(.01)
            app.processEvents()
            self.assertEqual(d.state,"complete")
            self.assertEqual(d.data["sourceAvailability"],"unavailable")


class SegaProfiles(unittest.TestCase):
    def test_separate_platforms(self):
        self.assertEqual(plan("sega-genesis").id,"megadrive")
        self.assertEqual(plan("sega-master-system").extensions,(".sms",))
        self.assertEqual(plan("sega-game-gear").extensions,(".gg",))
        self.assertEqual(system_for_folder("mastersystem").id,"mastersystem")
        self.assertEqual(system_for_folder("gamegear").id,"gamegear")
        self.assertIsNone(plan("sega-saturn"))
        self.assertIsNone(plan("sega-pico"))

    def test_sega_raw_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).absolute()
            b=bytearray(32768)
            b[0x7ff0:0x7ff8]=b"TMR SEGA"
            b[0x7fff]=0x40
            p=root/"Sonic.sms";p.write_bytes(b)
            self.assertEqual(find(root,plan("sega-master-system"),"Sonic").state,"found")
            p=root/"Sonic.gg";p.write_bytes(b)
            self.assertEqual(find(root,plan("sega-game-gear"),"Sonic").state,"invalid")
            b[0x7fff]=0x60;p.write_bytes(b)
            self.assertEqual(validate(plan("sega-game-gear"),p,require_strict=True),32768)
            p.write_bytes(bytes(32768))
            self.assertEqual(validate(plan("sega-game-gear"),p),32768)
            self.assertEqual(find(root,plan("sega-game-gear"),"Sonic").state,"invalid")
            b=bytearray(512);b[0x100:0x104]=b"SEGA"
            p=root/"Sonic.md";p.write_bytes(b)
            self.assertEqual(find(root,plan("sega-genesis"),"Sonic").state,"found")

if __name__=="__main__":unittest.main()
