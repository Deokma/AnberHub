"""RomsFun committed-page and cache behavior using no external network."""
import threading
import time
import unittest
from urllib.error import HTTPError
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication
from link_v2.services import Services

PLATFORMS=[
    {"slug":"game-boy-advance","title":"GBA"},
    {"slug":"nintendo-3ds","title":"3DS"},
    {"slug":"empty","title":"Empty"},
]


def page_data(slug,page):
    if slug=="empty":
        return [],False,0,0,0
    count=2721 if slug=="game-boy-advance" else 1679
    start=(page-1)*12+1
    end=start+11
    return [{"id":f"{slug}:{i}","title":f"Game {i}","art":""} for i in range(start,end+1)],True,count,start,end


class RomsFunStateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.s=Services([])
        self.events=[]
        self.s.romsfunContentChanged.connect(lambda:self.events.append(("content",self.snapshot())))
        self.s.romsfunChanged.connect(lambda:self.events.append(("status",self.s.romsfunState)))
        self.calls=[]
        self.gate=threading.Event()
        self.gate.set()
        self.error=None
        def fetch(slug,label,page,*,include_counts=False):
            self.calls.append((slug,page))
            if not self.gate.wait(5):
                raise ValueError("fixture timeout")
            if self.error:
                raise self.error
            return page_data(slug,page)
        self.addCleanup(self.gate.set)
        self.p1=patch("link_v2.services.get_platforms",lambda:PLATFORMS)
        self.p2=patch("link_v2.services.get_games",fetch)
        self.p1.start();self.p2.start()
        self.addCleanup(self.p2.stop);self.addCleanup(self.p1.stop)

    def snapshot(self):
        return (self.s.romsfunSelected,self.s.romsfunPage,self.s.romsfunGames,
                self.s.romsfunHasNext,self.s.romsfunTotal,self.s.romsfunStart,self.s.romsfunEnd)

    def wait(self,predicate):
        deadline=time.monotonic()+3
        while not predicate() and time.monotonic()<deadline:
            self.app.processEvents()
            time.sleep(.005)
        self.assertTrue(predicate())

    def seed(self):
        self.s.checkRomsfun()
        self.wait(lambda:self.s.romsfunState=="complete")
        self.assertTrue(self.s.romsfunHasCommittedPage)
        self.assertEqual(self.s.romsfunSelected,"game-boy-advance")
        self.assertEqual(self.s.romsfunTotal,2721)
        self.assertEqual(self.s.romsfunPage,1)
        self.assertEqual(self.s.romsfunStart,1)
        self.assertEqual(self.s.romsfunEnd,12)
        self.events.clear()

    def test_uncached_navigation_keeps_visible_page_and_commits_once(self):
        self.seed()
        before=self.snapshot()
        self.gate.clear()
        self.s.loadRomsfun("game-boy-advance",2)
        self.assertEqual(self.s.romsfunState,"busy")
        self.assertEqual(self.s.romsfunPendingPage,2)
        self.assertEqual(self.s.romsfunPendingSelected,"game-boy-advance")
        self.assertEqual(self.snapshot(),before)
        self.assertEqual([x[0] for x in self.events],["status"])
        self.gate.set()
        self.wait(lambda:self.s.romsfunState=="complete")
        self.assertEqual(self.s.romsfunPage,2)
        self.assertEqual((self.s.romsfunStart,self.s.romsfunEnd,self.s.romsfunTotal),(13,24,2721))
        self.assertEqual(self.s.romsfunPendingPage,0)
        self.assertEqual([x[0] for x in self.events],["status","content","status"])

    def test_failure_retains_page_count_platform_and_retries_requested_target(self):
        self.seed()
        before=self.snapshot()
        self.error=HTTPError("https://romsfun.com/",429,"Too Many Requests",None,None)
        self.s.loadRomsfun("nintendo-3ds",1)
        self.wait(lambda:self.s.romsfunState=="blocked")
        self.assertEqual(self.snapshot(),before)
        self.assertEqual(self.s.romsfunPendingSelected,"nintendo-3ds")
        self.assertEqual(self.s.romsfunPendingPage,1)
        self.assertFalse(any(x[0]=="content" for x in self.events))
        self.error=None
        self.s.checkRomsfun()
        self.wait(lambda:self.s.romsfunState=="complete")
        self.assertEqual(self.calls[-1],("nintendo-3ds",1))
        self.assertEqual(self.s.romsfunSelected,"nintendo-3ds")
        self.assertEqual(self.s.romsfunTotal,1679)
        self.assertEqual(self.s.romsfunPendingPage,0)

    def test_fresh_cached_navigation_is_atomic_and_avoids_refetch(self):
        self.seed()
        first=self.snapshot()
        self.s.loadRomsfun("game-boy-advance",2)
        self.wait(lambda:self.s.romsfunState=="complete")
        second=self.snapshot()
        self.events.clear()
        self.s.loadRomsfun("game-boy-advance",1)
        self.assertEqual(self.s.romsfunState,"complete")
        self.assertEqual(self.snapshot(),first)
        self.assertEqual(len(self.calls),2)
        self.assertEqual([x[0] for x in self.events],["content","status"])
        self.s.loadRomsfun("game-boy-advance",2)
        self.assertEqual(self.snapshot(),second)
        self.assertEqual(len(self.calls),2)

    def test_expired_cached_page_commits_then_revalidates_without_extra_notification(self):
        self.seed()
        first=self.snapshot()
        self.s.loadRomsfun("game-boy-advance",2)
        self.wait(lambda:self.s.romsfunState=="complete")
        key=("game-boy-advance",1)
        _,stored=self.s._romsfun_cache[key]
        self.s._romsfun_cache[key]=(time.monotonic()-301,stored)
        self.events.clear()
        self.gate.clear()
        self.s.loadRomsfun(*key)
        self.assertEqual(self.s.romsfunState,"busy")
        self.assertEqual(self.snapshot(),first)
        self.assertEqual([x[0] for x in self.events],["content","status"])
        self.gate.set()
        self.wait(lambda:self.s.romsfunState=="complete")
        self.assertEqual(self.snapshot(),first)
        self.assertEqual([x[0] for x in self.events],["content","status","status"])

    def test_refresh_identical_or_failed_does_not_notify_content(self):
        self.seed()
        first=self.snapshot()
        self.s.checkRomsfun()
        self.wait(lambda:self.s.romsfunState=="complete")
        self.assertEqual(self.snapshot(),first)
        self.assertEqual([x[0] for x in self.events],["status","status"])
        self.events.clear()
        self.error=ValueError("test")
        self.s.checkRomsfun()
        self.wait(lambda:self.s.romsfunState=="unavailable")
        self.assertEqual(self.snapshot(),first)
        self.assertEqual([x[0] for x in self.events],["status","status"])

    def test_offline_navigation_cached_and_uncached(self):
        self.seed()
        first=self.snapshot()
        self.s.loadRomsfun("game-boy-advance",2)
        self.wait(lambda:self.s.romsfunState=="complete")
        self.s.connectivity._offline=True
        self.s.loadRomsfun("game-boy-advance",1)
        self.assertEqual(self.snapshot(),first)
        self.assertEqual(len(self.calls),2)
        self.s.loadRomsfun("nintendo-3ds",3)
        self.assertEqual(self.s.romsfunState,"unavailable")
        self.assertEqual(self.snapshot(),first)
        self.assertEqual(self.s.romsfunPendingPage,3)
        self.assertEqual(len(self.calls),2)
        self.s.connectivity._offline=False
        self.s.checkRomsfun()
        self.wait(lambda:self.s.romsfunState=="complete")
        self.assertEqual(self.calls[-1],("nintendo-3ds",3))
        self.assertEqual(self.s.romsfunPage,3)

    def test_zero_page_is_a_committed_snapshot(self):
        self.seed()
        self.s.loadRomsfun("empty",1)
        self.wait(lambda:self.s.romsfunState=="complete")
        self.assertTrue(self.s.romsfunHasCommittedPage)
        self.assertEqual((self.s.romsfunTotal,self.s.romsfunStart,self.s.romsfunEnd),(0,0,0))
        self.assertEqual(self.s.romsfunGames,[])
        before=self.snapshot()
        self.error=ValueError("test")
        self.s.loadRomsfun("nintendo-3ds",1)
        self.wait(lambda:self.s.romsfunState=="unavailable")
        self.assertEqual(self.snapshot(),before)


if __name__=="__main__":
    unittest.main()