"""Production PackageQueue UI slots/signals with synthetic USB removal backend."""
import hashlib,tempfile,threading,time,unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QCoreApplication
from link_v2.packages import PackageQueue
from link_v2.device_batch import plan_device_batch,run_device_batch
from link_v2.device_remove import inspect_device_removal,remove_device_game,PORTS
from link_v2.rom_inventory import record_rom,SYSTEMS
from link_v2.test_device_remove import Fixture

class PackageBatchQueueTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QCoreApplication.instance() or QCoreApplication([])
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.usb=Fixture(Path(self.tmp.name)/'console');self.factory=lambda serial:self.usb
        self.port={'id':'installed:'+hashlib.sha256(self.usb.launcher.encode()).hexdigest()[:24],'title':'Fixture Port','recordType':'port','catalogId':'pm:fixture.zip','package':'fixture.zip','location':self.usb.launcher}
        self.rom=record_rom(SYSTEMS['gba'],'Fixture.gba',self.usb.rom,self.usb.p(self.usb.rom).stat().st_size)
        self.inspect_gate=None;self.remove_gate=None;self.inspection_entered=threading.Event();self.removal_entered=threading.Event()
        for target,replacement in [('link_v2.device_remove._official_id',lambda p:p=='fixture.zip'),('link_v2.device_remove.read_adb',lambda dev,path,limit:dev.p(path).read_bytes() if dev.p(path).is_file() else None),('link_v2.device_batch.plan_device_batch',self.plan),('link_v2.device_batch.run_device_batch',self.run_batch)]:
            mock=patch(target,replacement);mock.start();self.addCleanup(mock.stop)
        self.queue=PackageQueue([],folder=Path(self.tmp.name)/'packages');self.summaries=[];self.errors=[];self.states=[];self.preflight=[]
        self.queue.batchFinished.connect(self.summaries.append);self.queue.operationFailed.connect(self.errors.append)
        self.queue.deviceJobsChanged.connect(lambda:self.states.append([(r['id'],r['state']) for r in self.queue.deviceJobs]))
        self.queue.batchRemovalChanged.connect(lambda:self.preflight.append(dict(self.queue.batchRemoval)))
        self.wait(lambda:self.queue.cacheState=='complete')
    def wait(self,predicate,timeout=5):
        start=time.monotonic()
        while not predicate() and time.monotonic()-start<timeout:
            self.app.processEvents();time.sleep(.005)
        self.app.processEvents();self.assertTrue(predicate())
    def inspect(self,serial,row):
        if self.inspect_gate is not None:
            self.inspection_entered.set();assert self.inspect_gate.wait(3)
        return inspect_device_removal(serial,row,device_factory=self.factory)
    def remove(self,serial,row,**kwargs):
        if self.remove_gate is not None:
            self.removal_entered.set();assert self.remove_gate.wait(3)
        return remove_device_game(serial,row,device_factory=self.factory,**kwargs)
    def plan(self,serial,records,**kwargs):return plan_device_batch(serial,records,inspect_fn=self.inspect,**kwargs)
    def run_batch(self,plan,**kwargs):return run_device_batch(plan,inspect_fn=self.inspect,remove_fn=self.remove,**kwargs)
    def ready(self,records):
        self.queue.checkBatchRemoval('fixture',records)
        self.wait(lambda:self.queue.batchRemoval.get('state')=='ready')
        self.assertEqual(self.usb.mutations,[])
        return [r['id'] for r in self.queue.batchRemoval['items'] if r['eligible']]
    def test_ui_slots_success_and_exact_confirm(self):
        ids=self.ready([self.port,self.rom]);self.assertEqual(self.queue.batchRemoval['eligibleCount'],2)
        self.queue.removeBatchUSB('fixture',list(reversed(ids)));self.assertFalse(self.queue.installing);self.assertEqual(self.usb.mutations,[])
        self.queue.removeBatchUSB('wrong-serial',ids);self.assertFalse(self.queue.installing)
        self.queue.removeBatchUSB('fixture',ids);self.assertTrue(self.queue.installing)
        self.wait(lambda:bool(self.summaries));summary=self.summaries[0]
        self.assertEqual((summary['completed'],summary['errors'],summary['cancelled'],summary['blocked']),(2,0,0,0));self.assertFalse(self.queue.installing);self.assertEqual(self.errors,[])
        self.assertEqual([r['state'] for r in self.queue.deviceJobs],['complete','complete'])
        self.assertTrue(all(r['percent']==100 and r['backup'] for r in self.queue.deviceJobs))
        self.assertTrue(any((ids[0],'running') in s for s in self.states));self.assertTrue(any((ids[1],'running') in s for s in self.states))
        self.assertEqual(self.usb.p(summary['items'][0]['backup']+'/fixture/save.dat').read_bytes(),b'user save')
        self.assertEqual(self.usb.p(summary['items'][1]['backup']+'/Fixture.gba').read_bytes(),b'synthetic game')
    def test_cancel_during_running_waits_for_current_then_cancels(self):
        ids=self.ready([self.port,self.rom]);self.remove_gate=threading.Event();self.addCleanup(self.remove_gate.set)
        self.queue.removeBatchUSB('fixture',ids)
        self.wait(lambda:self.removal_entered.is_set() and self.queue.deviceJobs[0]['state']=='running')
        self.queue.cancelInstall();self.remove_gate.set();self.wait(lambda:bool(self.summaries))
        self.assertEqual([r['state'] for r in self.queue.deviceJobs],['complete','cancelled'])
        self.assertEqual((self.summaries[0]['completed'],self.summaries[0]['cancelled']),(1,1));self.assertTrue(self.usb.p(self.usb.rom).exists())
    def test_blocked_row_summary_and_recheck(self):
        ids=self.ready([self.port,self.rom,{'id':'bad','title':'Missing','location':'/userdata/roms/gba/missing.gba','recordType':'rom'}]);self.assertEqual(self.queue.batchRemoval['blockedCount'],1)
        self.usb.p(self.usb.rom).write_bytes(b'changed record after preflight')
        self.queue.removeBatchUSB('fixture',ids);self.wait(lambda:bool(self.summaries))
        self.assertEqual([r['state'] for r in self.queue.deviceJobs],['complete','error','blocked'])
        self.assertEqual((self.summaries[0]['completed'],self.summaries[0]['errors'],self.summaries[0]['blocked']),(1,1,1))
        self.assertTrue(self.usb.p(self.usb.rom).exists())
    def test_preflight_cancel_does_not_write(self):
        self.inspect_gate=threading.Event();self.addCleanup(self.inspect_gate.set)
        self.queue.checkBatchRemoval('fixture',[self.port,self.rom]);self.wait(lambda:self.inspection_entered.is_set())
        self.queue.cancelBatchCheck();self.inspect_gate.set();self.wait(lambda:self.queue.batchRemoval.get('state')!='checking')
        self.assertEqual(self.usb.mutations,[])
        self.assertEqual(self.queue.batchRemoval.get('state'),'cancelled')
        self.assertEqual(self.queue.batchRemoval.get('eligibleCount'),0)
        self.assertIsNone(self.queue._batch_plan)
        self.queue.removeBatchUSB('fixture',[self.port['id']])
        self.assertFalse(self.queue.installing)
        self.assertEqual(self.usb.mutations,[])
    def test_uncertain_transaction_stops_remaining_queue(self):
        ids=self.ready([self.port,self.rom]);self.usb.fail_move=True
        self.queue.removeBatchUSB('fixture',ids);self.wait(lambda:bool(self.summaries))
        self.assertEqual([r['state'] for r in self.queue.deviceJobs],['error','cancelled'])
        self.assertEqual((self.summaries[0]['errors'],self.summaries[0]['cancelled']),(1,1))
        self.assertRegex(self.queue.deviceJobs[0]['backup'],r'/userdata/\.anberhub-game-removed-[0-9a-f]{32}')
        self.assertTrue(self.usb.p(self.usb.rom).exists());self.assertTrue(self.usb.p(self.usb.launcher).exists())
