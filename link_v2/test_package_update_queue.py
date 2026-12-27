"""Exercise the actual PackageQueue update slots with an entirely synthetic USB fixture."""
from pathlib import Path
import shutil,time,unittest
from unittest.mock import patch
from PySide6.QtCore import QCoreApplication
from link_v2.packages import PackageQueue,package_from,cache_path
from link_v2.test_verified_port_update import UpdateTests as Fixture
from link_v2.port_updates import check_updates_usb as real_check
from link_v2.verified_port_update import update_verified_usb as real_update
from link_v2.usb_installs import PORTS

class UpdateQueueTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QCoreApplication.instance() or QCoreApplication([])
    def setUp(self):
        self.fx=Fixture(methodName="test_exact_swap_retains_backup")
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        fx=self.fx
        folder=fx.base/"cache";folder.mkdir()
        old=package_from(fx.old_entry);assert old
        shutil.copyfile(fx.old,cache_path(folder,old))
        def check(serial,records,**kw):
            return real_check(serial,records,root=fx.base,device_factory=fx.factory,catalog_fetch=fx.latest,**kw)
        def update(serial,record,old_source,new_source,**kw):
            return real_update(serial,record,old_source,new_source,root=fx.base,device_factory=fx.factory,catalog_fetch=fx.latest,**kw)
        def download(pkg,folder,cancel,progress):
            self.assertEqual(pkg.checksum,fx.new_entry["checksum"])
            progress(100)
            return fx.new
        for target,fn in [("link_v2.port_updates.check_updates_usb",check),("link_v2.verified_port_update.update_verified_usb",update),("link_v2.packages.download",download)]:
            obj=patch(target,fn);obj.start();self.addCleanup(obj.stop)
        self.queue=PackageQueue([fx.old_entry],folder=folder)
        self.checked=[];self.applied=[];self.errors=[]
        self.queue.updatesFinished.connect(self.checked.append)
        self.queue.updatesApplied.connect(self.applied.append)
        self.queue.operationFailed.connect(self.errors.append)
        self.wait(lambda:self.queue.cacheState=="complete")
    def wait(self,predicate):
        until=time.monotonic()+8
        while not predicate() and time.monotonic()<until:
            self.app.processEvents();time.sleep(.005)
        self.app.processEvents();self.assertTrue(predicate())
    def check(self):
        self.queue.checkUpdatesUSB("fixture",[self.fx.record])
        self.wait(lambda:bool(self.checked))
        self.assertEqual(self.checked[0]["available"],1)
        self.assertTrue(self.queue.updateChecks[self.fx.record["id"]]["updateInstallEligible"])
    def test_confirmed_update_runs_and_retains_backup(self):
        self.check()
        self.queue.applyUpdatesUSB("wrong-device",[self.fx.record])
        self.assertFalse(self.queue.installing)
        self.queue.applyUpdatesUSB("fixture",[self.fx.record])
        self.wait(lambda:bool(self.applied))
        self.assertEqual(self.applied[0],{"completed":1,"errors":0,"cancelled":0})
        self.assertTrue(self.fx.usb.p(PORTS+"/game/game").read_bytes().endswith(b"new"))
        row=self.queue.deviceJobs[0];self.assertEqual(row["state"],"complete")
        self.assertEqual(self.fx.usb.p(row["backup"]+"/game/game").read_bytes(),self.fx.oldbytes)
    def test_save_blocks_update_and_stays_intact(self):
        self.check()
        save=self.fx.usb.p(PORTS+"/game/save.dat");save.write_bytes(b"fixture user save")
        self.queue.applyUpdatesUSB("fixture",[self.fx.record])
        self.wait(lambda:bool(self.applied))
        self.assertEqual(self.applied[0]["errors"],1)
        self.assertEqual(self.queue.deviceJobs[0]["state"],"error")
        self.assertEqual(save.read_bytes(),b"fixture user save")
        self.assertEqual(self.fx.usb.p(PORTS+"/game/game").read_bytes(),self.fx.oldbytes)

if __name__=="__main__":unittest.main()
