import json,tempfile,unittest
from pathlib import Path
from link_v2.installed_metadata import marker, xml_cover_map, sd_port, is_owned, image_url

class InstalledMetadataTests(unittest.TestCase):
    def test_exact_manifest_and_safe_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); launcher=root/'Fixture.sh'; header=b'#!/bin/sh\n# PORTMASTER: fixture.zip, Fixture.sh\n'; launcher.write_bytes(header)
            folder=root/'fixture';folder.mkdir();manifest=folder/'port.json';manifest.write_text(json.dumps({'name':'fixture.zip','items':['Fixture.sh','fixture/']}))
            (folder/'game.dat').write_bytes(b'12345678');(folder/'cover.png').write_bytes(b'\x89PNG\r\n\x1a\nfixture')
            row={}; sd_port(row,root,launcher.name,header)
            self.assertTrue(row['installedSizeKnown']); self.assertEqual(row['sizeBytes'],sum(p.stat().st_size for p in (launcher,*folder.iterdir())))
            self.assertTrue(row['art'].startswith('data:image/png;base64,'))
            manifest.write_text(json.dumps({'name':'fixture.zip','items':['Fixture.sh','fixture/','other/']}))
            row={}; sd_port(row,root,launcher.name,header); self.assertEqual(row,{})
    def test_marker_and_xml_reject_mismatch_traversal_duplicates(self):
        self.assertIsNone(marker(b'# PORTMASTER: fixture.zip, other.sh','Fixture.sh'))
        self.assertFalse(is_owned(b'{"name":"fixture.zip","items":["Fixture.sh","../fixture/"]}','fixture.zip','Fixture.sh','fixture'))
        raw=b'<gameList><game><path>./A.gba</path><image>./images/A.png</image></game><game><path>./B.gba</path><image>./images/../B.png</image></game><game><path>./C.gba</path><image>./images/C.png</image></game><game><path>./C.gba</path><image>./images/other.png</image></game></gameList>'
        self.assertEqual(xml_cover_map(raw),{'A.gba':'A.png'})
        self.assertEqual(xml_cover_map(b'<!DOCTYPE x><gameList/>'),{})
        self.assertFalse(image_url(b'not an image'))