import unittest
from unittest.mock import patch
from link_v2.adb_device import ADB, choose_device, inspect_rom
from link_v2.rom_environment import plan

DEVICE = "fixture-console-a device product:occam model:Nexus_4 device:mako transport_id:1"


class USBTest(unittest.TestCase):
    def test_select_only_one_confirmed_candidate(self):
        self.assertEqual(choose_device(DEVICE), "fixture-console-a")
        self.assertEqual(choose_device(DEVICE+"\nphone device product:pixel model:Pixel device:pixel"), "fixture-console-a")
        for listing in ("", DEVICE.replace(" device ", " unauthorized ", 1),
                        DEVICE+"\n"+DEVICE.replace("fixture-console-a","fixture-console-b")):
            with self.assertRaises(RuntimeError):
                choose_device(listing)

    def test_fail_closed_on_unconfirmed_firmware(self):
        with patch.object(ADB,"run",return_value=DEVICE.encode()), patch.object(ADB,"shell",return_value=b'OS_NAME="other"'):
            with self.assertRaisesRegex(RuntimeError,"not confirmed"):
                ADB(path="fake-adb")

    def test_legacy_pty_status(self):
        dev=object.__new__(ADB)
        dev.serial="fixture"
        with patch("link_v2.adb_device.uuid.uuid4") as u, patch.object(ADB,"run") as run:
            u.return_value.hex="test"
            run.return_value=b"yes\r\r\n__LINK_test_0\r\r\n"
            self.assertEqual(dev.shell("printf yes"),b"yes")
            run.return_value=b"\r\r\n__LINK_test_1\r\r\n"
            with self.assertRaises(RuntimeError):
                dev.shell("false")
            run.return_value=b"no trailer"
            with self.assertRaises(RuntimeError):
                dev.shell("false")

    def test_actual_knulli_core_alias_and_folder(self):
        with patch("link_v2.adb_device.ADB") as factory:
            dev=factory.return_value
            present={"/userdata/roms","/userdata/roms/virtualboy","/usr/lib/libretro",
                     "/usr/lib/libretro/vb_libretro.so","/usr/bin/retroarch","/userdata/bios"}
            dev.exists.side_effect=lambda path,kind="f":path in present
            env=inspect_rom(plan("virtualboy"),"fixture")
            self.assertEqual(env.rom_directory,"/userdata/roms/virtualboy")
            self.assertTrue(env.directory_exists)
            self.assertEqual(env.core_name,"vb_libretro.so")
            self.assertEqual(env.core_state,"present")
            self.assertEqual(env.firmware,"knulli")


if __name__=="__main__":
    unittest.main()