import tempfile
from pathlib import Path
import unittest
from PySide6.QtCore import QCoreApplication,QSettings
from link_v2.catalog_filters import groups,filtered
from link_v2.main import Catalog
from link_v2.romsfun import get_games
from link_v2.details import Details
from link_v2.watchlist import Watchlist

P={"source":"PortMaster","id":"p","kind":"Ready to run"}
O={"source":"OldBits","id":"o","kind":"Xbox","status":"Available"}
R={"source":"RomsFun","id":"rf:gba:one","kind":"GBA","canonicalPlatform":"gba","genres":["Adventure","Role-Playing"],"romType":"Hack"}
D={"source":"Deokma","id":"d"}
STATE={R["id"]:"available"}

class FilterTests(unittest.TestCase):
 def test_provider_scoped_OR_AND(self):
    a=[P,O,R,D]
    self.assertEqual(filtered(a,["status|PortMaster|ready to run","status|OldBits|available"],STATE),[P,O])
    self.assertEqual(filtered(a,["status|RomsFun|available","genre|RomsFun|role-playing"],STATE),[R])
    self.assertEqual(filtered(a,["status|RomsFun|unknown"],{}),[R])
    self.assertEqual(filtered(a,["status|RomsFun|unavailable"],{}),[])
    self.assertEqual(filtered(a,["genre|RomsFun|adventure","platform|OldBits|xbox"],STATE),[])
    self.assertEqual(filtered(a,[],STATE),a)

 def test_all_groups_no_ratings_invented(self):
    g=groups("Watchlist",[P,O],{})
    self.assertEqual(set(x["key"] for x in g),{"status","platform"})
    statuses=next(x for x in g if x["key"]=="status")["options"]
    self.assertTrue(all(any(o["key"]=="status|RomsFun|"+v for o in statuses) for v in ("available","unavailable","unknown")))
    self.assertEqual(groups("By Developer",[P,O,R],STATE),[])

 def test_before_limit_and_extra_rows(self):
    c=Catalog()
    result=c.filteredCatalog("PortMaster","",["status|PortMaster|ready to run"],{},2,[])
    self.assertEqual(len(result["items"]),2);self.assertEqual(result["total"],sum(e["ready"] for e in c.entries if e["source"]=="PortMaster"))
    self.assertEqual(c.filteredCatalog("All","",["status|RomsFun|available"],STATE,200,[R,R])["total"],1)
    self.assertEqual(c.filteredCatalog("OldBits","",["status|RomsFun|available"],STATE,200,[R])["total"],0)

 def test_individual_availability_map_updates(self):
    app=QCoreApplication.instance() or QCoreApplication([])
    d=Details()
    d._receive((R["id"],"complete",{"sourceAvailability":"available"}))
    self.assertEqual(d.availabilityById,STATE)
    d._receive((R["id"],"unavailable",{"sourceAvailability":"unknown"}))
    self.assertEqual(d.availabilityById,{})

 def test_listing_card_and_watchlist_preserve_genuine_fields(self):
    h='''<div class="rf-results"><div class="rf-li">
    <a class="rf-li-th" href="/roms/gba/one.html"><img alt="Game"></a>
    <h3 class="rf-li-title"><a href="/roms/gba/one.html">Game</a></h3>
    <span class="rf-li-genre"><a href="?genres[]=1">Adventure</a><a href="?genres[]=2">Role-Playing</a></span>
    <a class="rf-type-chip" href="/roms/">Hack</a>
    </div><div class="rf-li"><a class="rf-li-th" href="/roms/gba/two.html"><img alt="Other"></a>
    <h3 class="rf-li-title"><a href="/roms/gba/two.html">Other</a></h3></div></div>'''
    rows=get_games("gba","GBA",loader=lambda _:h)[0]
    self.assertEqual(rows[0]["genres"],["Adventure","Role-Playing"])
    self.assertEqual(rows[0]["romType"],"Hack")
    self.assertNotIn("genres",rows[1])
    app=QCoreApplication.instance() or QCoreApplication([])
    with tempfile.TemporaryDirectory() as tmp:
        settings=QSettings(str(Path(tmp)/"settings.ini"),QSettings.Format.IniFormat)
        w=Watchlist([],settings);w.toggle(rows[0])
        copy=Watchlist([],settings)
        self.assertEqual(copy.entries[0]["genres"],rows[0]["genres"])
        self.assertEqual(copy.entries[0]["romType"],"Hack")
        self.assertEqual(filtered(copy.entries,["genre|RomsFun|adventure"],{}),copy.entries)

if __name__=="__main__":unittest.main()
