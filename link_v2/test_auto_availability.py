"""Bounded automatically checked catalog pages. Only synthetic HTML is used."""
import threading,time,tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from PySide6.QtCore import QCoreApplication,QSettings
from link_v2.details import Details
from link_v2.test_availability_page import entry

class AutoAvailabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QCoreApplication.instance() or QCoreApplication([])
    def wait(self,condition,timeout=4):
        deadline=time.monotonic()+timeout
        while not condition() and time.monotonic()<deadline:
            self.app.processEvents();time.sleep(.005)
        self.app.processEvents()
        self.assertTrue(condition())
    def test_auto_skips_fresh_and_detail_reuses_metadata(self):
        d=Details();d._record_availability(entry(0)["id"],"available")
        with patch("link_v2.details.get",return_value=b"<html/>") as get,patch("link_v2.details.source_availability",return_value=("unavailable","explicit_unavailable")),patch("link_v2.details._AVAILABILITY_AUTO_PAUSE",0):
            rows=[entry(i) for i in range(3)]
            d.ensureAvailabilityPage(rows)
            d.ensureAvailabilityPage(rows)
            self.wait(lambda:d.availabilityPageState=="complete")
            self.assertEqual((d.availabilityPageDone,d.availabilityPageTotal),(3,3))
            self.assertEqual(get.call_count,2)
            d.ensureAvailabilityPage(rows)
            self.assertEqual(get.call_count,2)
            d.load(entry(1))
            self.assertEqual(d.state,"complete")
            self.assertEqual(d.data["sourceAvailability"],"unavailable")
            self.assertEqual(get.call_count,2)
    def test_navigation_cancels_old_page_and_only_checks_latest(self):
        d=Details();started=threading.Event();release=threading.Event();calls=[]
        def get(url,*a,**kw):
            calls.append(url)
            if len(calls)==1:started.set();release.wait(2)
            return b"<html/>"
        with patch("link_v2.details.get",side_effect=get),patch("link_v2.details.source_availability",return_value=("available","listed_links")),patch("link_v2.details._AVAILABILITY_AUTO_PAUSE",0):
            d.ensureAvailabilityPage([entry(0),entry(1)])
            self.assertTrue(started.wait(1))
            d.ensureAvailabilityPage([entry(2)])
            d.ensureAvailabilityPage([entry(3),entry(4)])
            release.set()
            self.wait(lambda:d.availabilityPageState=="complete" and d.availabilityPageTotal==2)
            self.assertEqual(calls,[entry(i)["info"] for i in (0,3,4)])
            self.assertEqual(d.availabilityPendingIds,[])
    def test_leave_no_background_network_then_resume(self):
        d=Details();started=threading.Event();release=threading.Event();calls=[]
        def get(url,*a,**kw):
            calls.append(url)
            if len(calls)==1:started.set();release.wait(2)
            return b"<html/>"
        with patch("link_v2.details.get",side_effect=get),patch("link_v2.details.source_availability",return_value=("available","listed_links")),patch("link_v2.details._AVAILABILITY_AUTO_PAUSE",0):
            rows=[entry(0),entry(1)]
            d.ensureAvailabilityPage(rows)
            self.assertTrue(started.wait(1));d.leaveAvailabilityPage();release.set()
            self.wait(lambda:d.availabilityPageState=="cancelled")
            self.assertEqual(len(calls),1)
            d.ensureAvailabilityPage(rows)
            self.wait(lambda:d.availabilityPageState=="complete")
            self.assertEqual(len(calls),2)
    def test_backoff_after_429_does_not_scan_next_page(self):
        d=Details()
        with patch("link_v2.details.get",side_effect=HTTPError(entry(0)["info"],429,"Too Many Requests",None,None)) as get:
            d.ensureAvailabilityPage([entry(0),entry(1)])
            self.wait(lambda:d.availabilityPageState=="stopped")
            d.ensureAvailabilityPage([entry(2)])
            d.checkAvailabilityPage([entry(2)])
            self.assertEqual(get.call_count,1)
            self.assertEqual(d.availabilityById,{})
            self.assertEqual(d.availabilityPendingIds,[])
    def test_manual_cancel_suspends_auto_same_page(self):
        d=Details();started=threading.Event();release=threading.Event()
        def get(*a,**kw):
            started.set();release.wait(2);return b"<html/>"
        with patch("link_v2.details.get",side_effect=get) as mocked,patch("link_v2.details.source_availability",return_value=("available","listed_links")),patch("link_v2.details._AVAILABILITY_AUTO_PAUSE",0),patch("link_v2.details._AVAILABILITY_PAUSE",0):
            rows=[entry(0),entry(1)]
            d.ensureAvailabilityPage(rows);self.assertTrue(started.wait(1))
            d.cancelAvailabilityPage();release.set()
            self.wait(lambda:d.availabilityPageState=="cancelled")
            d.ensureAvailabilityPage(rows)
            self.assertEqual(mocked.call_count,1)
            d.checkAvailabilityPage(rows)
            self.wait(lambda:d.availabilityPageState=="complete")
            self.assertEqual(mocked.call_count,3)
    def test_locally_cached_status_survives_restart(self):
        with tempfile.TemporaryDirectory() as td:
            store=QSettings(str(Path(td)/"test.ini"),QSettings.IniFormat)
            with patch("link_v2.details.QSettings",return_value=store),patch("link_v2.details.QCoreApplication.organizationName",return_value="AnberHub"):
                a=Details();a._record_availability(entry(0)["id"],"available");a._record_availability(entry(1)["id"],"unknown")
                store.sync()
                b=Details()
                self.assertEqual(b.availabilityById,{entry(0)["id"]:"available"})
                self.assertTrue(b._is_fresh(entry(0)["id"]))
                self.assertFalse(b._is_fresh(entry(1)["id"]))

if __name__=="__main__":unittest.main()
