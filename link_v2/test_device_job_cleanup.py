"""Successful operations disappear from the visible list after five seconds."""
import time,unittest
from PySide6.QtCore import QCoreApplication
from link_v2.packages import PackageQueue

class DeviceJobCleanupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QCoreApplication.instance() or QCoreApplication([])
    def wait(self,seconds):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            self.app.processEvents();time.sleep(.01)
        self.app.processEvents()
    def test_only_final_success_disappears_and_old_timer_isolated(self):
        q=PackageQueue([],preview=True)
        def row(i,state="queued"):return {"id":i,"title":i,"operation":"install","state":state,"percent":0,"message":"","backup":""}
        q._start_device_jobs([row(x) for x in ("ok","staged","error","verified","new")])
        q._receive_device_job("ok","complete",100,"Установлено","/fixture/backup")
        q._receive_device_job("staged","staged",100,"Передано","")
        q._receive_device_job("error","error",0,"Ошибка","")
        q._receive_device_job("verified","verified",100,"Проверено","")
        q._receive_device_job("new","running",30,"Перенос","")
        self.wait(4.0)
        self.assertEqual(len(q.deviceJobs),5)
        self.wait(1.4)
        self.assertEqual([x["id"] for x in q.deviceJobs],["error","verified","new"])
        self.assertEqual(q._completed_device_history[0]["backup"],"/fixture/backup")
        # A stale callback from another queue generation cannot clear a new job.
        generation=q._device_job_generation
        q._receive_device_job("new","complete",100,"Готово","")
        token=q._device_job_tokens["new"]
        q._start_device_jobs([row("new","running")])
        q._remove_completed_device_job("new",generation,token)
        self.assertEqual(q.deviceJobs[0]["state"],"running")

if __name__=="__main__":unittest.main()
