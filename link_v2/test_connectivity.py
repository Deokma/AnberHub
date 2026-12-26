"""Focused deterministic and native Qt-loop tests; no adapter is disabled."""
import time
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication
from link_v2.connectivity import Connectivity


class ConnectivityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def test_countdown_manual_and_automatic_retry(self):
        now=[0.0]
        callbacks=[]
        monitor=Connectivity(probe=callbacks.append,clock=lambda:now[0])
        events=[]
        monitor.reloaded.connect(lambda:events.append("reload"))
        monitor.setActive(True)
        self.assertTrue(monitor.checking)
        callbacks.pop()(False)
        self.assertTrue(monitor.offline)
        self.assertEqual(monitor.seconds,10)
        now[0]=4
        monitor._tick()
        self.assertEqual(monitor.seconds,6)
        monitor.retry()
        self.assertTrue(monitor.checking)
        callbacks.pop()(False)
        self.assertEqual(monitor.seconds,10)
        now[0]=14
        monitor._tick()
        self.assertTrue(monitor.checking)
        callbacks.pop()(True)
        self.assertFalse(monitor.offline)
        self.assertEqual(events,["reload"])
        self.assertEqual(monitor.seconds,0)
        monitor.setActive(False)
        now[0]=100
        monitor._tick()
        self.assertFalse(callbacks)

    def test_late_result_is_ignored_when_market_closed(self):
        callbacks=[]
        monitor=Connectivity(probe=callbacks.append)
        monitor.setActive(True)
        late=callbacks.pop()
        monitor.setActive(False)
        late(False)
        self.assertFalse(monitor.offline)
        self.assertFalse(monitor.checking)

    def test_http_response_is_online_even_if_source_returns_403(self):
        class Fixture(BaseHTTPRequestHandler):
            def do_HEAD(self):
                self.send_response(403)
                self.end_headers()
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(("127.0.0.1",0), Fixture)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        monitor=Connectivity()
        replies=[]
        monitor.checked.connect(replies.append)
        try:
            with patch("link_v2.connectivity.CHECK_URLS",(f"http://127.0.0.1:{server.server_port}/",)):
                monitor.setActive(True)
                deadline=time.monotonic()+5
                while not replies and time.monotonic()<deadline:
                    self.app.processEvents()
                    time.sleep(.01)
                self.assertEqual(replies,[True])
                self.assertFalse(monitor.offline)
                monitor.setActive(False)
        finally:
            server.shutdown()
            server.server_close()


if __name__=="__main__":
    unittest.main()