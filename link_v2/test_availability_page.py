import time
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from PySide6.QtCore import QCoreApplication
from link_v2.details import Details

def entry(i):
    return {"id":f"rf:gba:game-{i}","source":"RomsFun","info":f"https://romsfun.com/roms/gba/game-{i}.html"}

class PageCheckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QCoreApplication.instance() or QCoreApplication([])

    def wait(self,d):
        deadline=time.monotonic()+3
        while d.availabilityPageState in ("running","cancelling") and time.monotonic()<deadline:
            self.app.processEvents();time.sleep(.005)
        self.app.processEvents()
        self.assertNotIn(d.availabilityPageState,("running","cancelling"))

    def test_limit_exact_urls_and_only_availability_updated(self):
        d=Details()
        invalid={"source":"RomsFun","id":"rf:gba:other","info":"https://external.invalid/test"}
        entries=[invalid,entry(0),entry(0),*[entry(i) for i in range(1,20)]]
        with patch("link_v2.details.get",return_value=b"<html/>") as get,patch("link_v2.details.source_availability",return_value=("available","listed_links")),patch("link_v2.details._AVAILABILITY_PAUSE",0):
            d.checkAvailabilityPage(entries);self.wait(d)
        self.assertEqual(d.availabilityPageState,"complete")
        self.assertEqual((d.availabilityPageDone,d.availabilityPageTotal),(12,12))
        self.assertEqual(len(d.availabilityById),12)
        self.assertEqual(get.call_count,12)
        self.assertTrue(all(c.kwargs=={"html_only":True} for c in get.call_args_list))
        self.assertEqual(d.state,"idle");self.assertEqual(d.data,{})

    def test_429_or_intermediate_failure_stops_and_unknown(self):
        for main in (True,False):
            d=Details();d._record_availability(entry(1)["id"],"available")
            side=[b"<html/>",HTTPError(entry(1)["info"],429,"Too Many Requests",None,None)] if main else [b"<html/>"]*3
            values=[("unavailable","explicit_unavailable"),("unknown","metadata_error")]
            with patch("link_v2.details.get",side_effect=side) as get,patch("link_v2.details.source_availability",side_effect=values),patch("link_v2.details._AVAILABILITY_PAUSE",0):
                d.checkAvailabilityPage([entry(0),entry(1),entry(2)]);self.wait(d)
            self.assertEqual(d.availabilityPageState,"stopped")
            self.assertEqual((d.availabilityPageDone,d.availabilityPageTotal),(2,3))
            self.assertEqual(get.call_count,2)
            self.assertEqual(d.availabilityById,{entry(0)["id"]:"unavailable"})

    def test_cancel_during_inflight_no_next_request(self):
        d=Details();started=threading.Event();release=threading.Event()
        def get(*args,**kwargs):
            started.set();release.wait(2);return b"<html/>"
        with patch("link_v2.details.get",side_effect=get) as mocked,patch("link_v2.details.source_availability",return_value=("available","listed_links")):
            d.checkAvailabilityPage([entry(0),entry(1)])
            self.assertTrue(started.wait(1))
            d.cancelAvailabilityPage();release.set();self.wait(d)
        self.assertEqual(d.availabilityPageState,"cancelled")
        self.assertEqual(mocked.call_count,1)

    def test_preview_no_network_and_busy_guard(self):
        with patch("link_v2.details.get") as get:
            d=Details(preview=True);d.checkAvailabilityPage([entry(1)])
        self.assertEqual(d.availabilityPageState,"stopped");get.assert_not_called()

if __name__=="__main__":unittest.main()
