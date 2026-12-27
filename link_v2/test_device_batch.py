"""Batch entrypoint exercises synthetic console and real single-game backend."""
import hashlib,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from link_v2.device_batch import plan_device_batch,run_device_batch
from link_v2.device_remove import inspect_device_removal,remove_device_game,PORTS
from link_v2.rom_inventory import record_rom,SYSTEMS
from link_v2.test_device_remove import Fixture

class BatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.usb=Fixture(Path(self.tmp.name));self.factory=lambda serial:self.usb
        self.port={'id':'installed:'+hashlib.sha256(self.usb.launcher.encode()).hexdigest()[:24],'title':'Fixture Port','recordType':'port','catalogId':'pm:fixture.zip','package':'fixture.zip','location':self.usb.launcher,'art':'large omitted artwork'}
        self.rom=record_rom(SYSTEMS['gba'],'Fixture.gba',self.usb.rom,self.usb.p(self.usb.rom).stat().st_size)
        for target,replacement in [('link_v2.device_remove._official_id',lambda p:p=='fixture.zip'),('link_v2.device_remove.read_adb',lambda dev,path,limit:dev.p(path).read_bytes() if dev.p(path).is_file() else None)]:
            mock=patch(target,replacement);mock.start();self.addCleanup(mock.stop)
    def inspect(self,serial,row):return inspect_device_removal(serial,row,device_factory=self.factory)
    def remove(self,serial,row,**kwargs):return remove_device_game(serial,row,device_factory=self.factory,**kwargs)
    def plan(self,rows,**kwargs):return plan_device_batch('fixture',rows,inspect_fn=self.inspect,**kwargs)
    def run_plan(self,plan,**kwargs):return run_device_batch(plan,inspect_fn=self.inspect,remove_fn=self.remove,**kwargs)
    def test_batch_preflight_no_write_and_real_entrypoint_backups(self):
        plan=self.plan([self.port,self.rom]);self.assertEqual(plan.eligibleCount,2);self.assertEqual(self.usb.mutations,[])
        self.assertNotIn('art',dict(plan.items[0].record));events=[]
        result=self.run_plan(plan,on_state=lambda item:events.append((item.index,item.state)))
        self.assertEqual(events,[(0,'running'),(0,'complete'),(1,'running'),(1,'complete')]);self.assertEqual(result.completedCount,2)
        self.assertEqual(self.usb.p(result.items[0].backup+'/fixture/save.dat').read_bytes(),b'user save')
        self.assertEqual(self.usb.p(result.items[1].backup+'/Fixture.gba').read_bytes(),b'synthetic game')
        self.assertTrue(self.usb.p(PORTS+'/Other.sh').exists())
    def test_cancel_between_not_during_transactions(self):
        plan=self.plan([self.port,self.rom]);flag=[False]
        def state(item):
            if item.state=='running':flag[0]=True
        result=self.run_plan(plan,cancel=lambda:flag[0],on_state=state)
        self.assertEqual([x.state for x in result.items],['complete','cancelled']);self.assertTrue(self.usb.p(self.usb.rom).exists())
    def test_duplicate_and_invalid_rows_blocked(self):
        p=self.plan([self.rom,self.rom,{'id':'unmatched','location':'/userdata/roms/gba/wrong.gba'},self.port]);self.assertEqual(p.eligibleCount,1);self.assertEqual(p.blockedCount,3)
        self.assertEqual(self.usb.mutations,[]);result=self.run_plan(p);self.assertEqual(result.completedCount,1);self.assertEqual(result.blockedCount,3)
    def test_recheck_changed_record_independent_next_still_valid(self):
        plan=self.plan([self.rom,self.port]);self.usb.p(self.usb.rom).write_bytes(b'changed ROM payload')
        result=self.run_plan(plan);self.assertEqual([x.state for x in result.items],['error','complete']);self.assertEqual(self.usb.p(self.usb.rom).read_bytes(),b'changed ROM payload')
    def test_uncertain_transaction_stops_batch(self):
        plan=self.plan([self.port,self.rom]);self.usb.fail_move=True
        result=self.run_plan(plan);self.assertEqual([x.state for x in result.items],['error','cancelled']);self.assertRegex(result.items[0].backup,r'/userdata/\.anberhub-game-removed-[0-9a-f]{32}');self.assertTrue(self.usb.p(self.usb.rom).exists());self.assertTrue(self.usb.p(self.usb.launcher).exists())
    def test_cancel_preflight_and_malformed_input(self):
        plan=self.plan([self.port,self.rom],cancel=lambda:True);self.assertEqual(plan.cancelledCount,2);self.assertEqual(plan.eligibleCount,0)
        self.assertEqual(self.run_plan(plan).cancelledCount,2);self.assertEqual(self.usb.mutations,[])
        plan=self.plan([{'id':3,'location':4},self.rom]);self.assertEqual(plan.blockedCount,1)
