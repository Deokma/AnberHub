"""Bounded marketplace connectivity monitor; never touches device connectivity."""
import math
import time

from PySide6.QtCore import QObject, Property, QTimer, QUrl, Signal, Slot
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest

# Independent HTTPS hosts already used by the catalog. Any actual HTTP response
# (including 403, 404, or server error) demonstrates network reachability.
CHECK_URLS = ("https://raw.githubusercontent.com/", "https://oldbits.net/", "https://romsfun.com/")


class Connectivity(QObject):
    changed = Signal()
    reloaded = Signal()
    checked = Signal(bool)

    def __init__(self, preview=False, parent=None, *, probe=None, clock=time.monotonic):
        super().__init__(parent)
        self._preview = preview
        self._probe = probe
        self._clock = clock
        self._active = False
        self._offline = False
        self._checking = False
        self._seconds = 0
        self._due = 0.0
        self._last_check = float("-inf")
        self._serial = 0
        self._reload_requested = False
        self._remaining = set()
        self._manager = QNetworkAccessManager(self)
        self._ticker = QTimer(self)
        self._ticker.setInterval(250)
        self._ticker.timeout.connect(self._tick)
        self._timeout = QTimer(self)
        self._timeout.setSingleShot(True)
        self._timeout.setInterval(4000)
        self._timeout.timeout.connect(self._timed_out)

    @Property(bool, notify=changed)
    def offline(self):
        return self._offline

    @Property(bool, notify=changed)
    def checking(self):
        return self._checking

    @Property(int, notify=changed)
    def seconds(self):
        return self._seconds

    @Slot(bool)
    def setActive(self, active):
        if self._preview or self._active == active:
            return
        self._active = active
        if active:
            self._ticker.start()
            self._begin()
        else:
            self._ticker.stop()
            self._serial += 1
            self._cancel_replies()
            self._checking = False
            self.changed.emit()

    @Slot()
    def retry(self):
        if not self._active or self._preview or self._checking:
            return
        self._reload_requested = True
        self._begin()

    @Slot()
    def observeImageFailure(self):
        # A missing picture alone is not evidence that the whole network is down.
        # Probe at most once per 8 seconds, independently of the failed URL.
        if self._active and not self._checking and not self._offline and self._clock() - self._last_check >= 8:
            self._begin()

    def _tick(self):
        if not self._active or self._checking:
            return
        remaining = max(0, math.ceil(self._due - self._clock()))
        if self._offline and self._seconds != remaining:
            self._seconds = remaining
            self.changed.emit()
        if self._clock() >= self._due:
            self._begin()

    def _begin(self):
        if self._checking:
            return
        self._checking = True
        self._seconds = 0
        self._last_check = self._clock()
        self._serial += 1
        serial = self._serial
        self.changed.emit()
        self._timeout.start()
        if self._probe:
            # Injected async probe for deterministic tests; separate from real OS networking.
            self._probe(lambda reachable: self._finish(serial, bool(reachable)))
            return
        for address in CHECK_URLS:
            request = QNetworkRequest(QUrl(address))
            request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute,
                                 QNetworkRequest.CacheLoadControl.AlwaysNetwork)
            request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                                 QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
            request.setTransferTimeout(3500)
            request.setRawHeader(b"User-Agent", b"AnberHub-Link/2")
            reply = self._manager.head(request)
            self._remaining.add(reply)
            reply.finished.connect(lambda r=reply, s=serial: self._reply_finished(r, s))

    def _reply_finished(self, reply, serial):
        if serial != self._serial or reply not in self._remaining:
            return
        self._remaining.discard(reply)
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        # Proxy authentication isn't proof that any external catalog is reachable.
        reachable = isinstance(status, int) and 100 <= status <= 599 and status != 407
        reply.deleteLater()
        if reachable or not self._remaining:
            self._finish(serial, reachable)

    def _timed_out(self):
        if self._checking:
            self._finish(self._serial, False)

    def _cancel_replies(self):
        self._timeout.stop()
        replies = tuple(self._remaining)
        self._remaining.clear()
        for reply in replies:
            reply.abort()
            reply.deleteLater()

    def _finish(self, serial, reachable):
        if serial != self._serial or not self._checking:
            return
        self._cancel_replies()
        was_offline = self._offline
        manual = self._reload_requested
        self._reload_requested = False
        self._checking = False
        self._offline = not reachable
        self._seconds = 0 if reachable else 10
        self._due = self._clock() + (15 if reachable else 10)
        self.changed.emit()
        self.checked.emit(reachable)
        if reachable and (was_offline or manual):
            self.reloaded.emit()