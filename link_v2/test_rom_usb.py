from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from link_v2.rom_environment import RomEnvironment, plan
from link_v2.rom_usb import ready, stage_usb

ENV=RomEnvironment("gba","Game Boy Advance","knulli","/userdata/roms","/userdata/roms/gba",True,
    "mgba_libretro.so","present","/usr/lib/libretro/mgba_libretro.so","present","/usr/bin/retroarch",
    "not_found_on_visible_storage",(),("/usr/lib/libretro",),("/userdata/bios",))

class RomUsbTest(unittest.TestCase):
    def test_environment_gate(self):
        self.assertTrue(ready(ENV))
        for env in (replace(ENV,core_state="unknown"),replace(ENV,emulator_state="unknown"),
                    replace(ENV,directory_exists=False),replace(ENV,firmware="unknown")):
            self.assertFalse(ready(env))
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/"test.gba";p.write_bytes(b"fixture")
                with patch("link_v2.rom_usb.inspect_rom",return_value=env),patch("link_v2.rom_usb.USB") as usb:
                    with self.assertRaises(ValueError):stage_usb(plan("gba"),p,"test")
                    usb.assert_not_called()

    def test_cancel_before_device_access(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"test.gba";p.write_bytes(b"fixture")
            with patch("link_v2.rom_usb.inspect_rom") as inspect:
                with self.assertRaises(InterruptedError):stage_usb(plan("gba"),p,"test",cancel=lambda:True)
                inspect.assert_not_called()

if __name__=="__main__":unittest.main()
