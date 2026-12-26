"""Offline checks for the ROM helper, using a local dummy emulator."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "device"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import package
import rom_launch


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux device helper")
class RomLaunchTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.app = Path(work.name)
        root = self.app / "roms"
        self.folder = root / "Famicom"
        self.folder.mkdir(parents=True)
        self.game = self.folder / "Example & Friends (USA).NES"
        self.game.write_bytes(b"fixture")
        self.emulator = self.app / "retroarch"
        self.emulator.write_text('#!/bin/sh\nsleep 0.6\nprintf "%s\\n" "$@" > "$LOG"\nexit "$CODE"\n')
        self.emulator.chmod(0o755)
        self.log = self.app / "args"
        self.core = self.app / "nestopia_libretro.so"
        self.core.touch()
        for change in (
            patch.dict(os.environ, ANBERHUB_ROMS=str(root), LOG=str(self.log), CODE="0"),
            patch.object(rom_launch, "RETROARCH_CANDIDATES", [str(self.emulator)]),
            patch.object(rom_launch, "CORE_SEARCH_PATHS", [str(self.app)]),
        ):
            change.start()
            self.addCleanup(change.stop)

    def launch(self, name=None):
        return rom_launch.launch(self.app, "nes", self.game.name if name is None else name)

    def test_waits_until_exit_and_preserves_arguments(self):
        stale = self.app / ".emulator-cache.json"
        stale.write_text('{"emulators":{"retroarch":"/unavailable"},"timestamp":9999999999}')
        result = self.launch()
        self.assertEqual(self.log.read_text().splitlines(), ["-L", str(self.core), str(self.game)])
        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.game.read_bytes(), b"fixture")
        self.assertIn("/unavailable", stale.read_text())

    def test_late_failure_reported(self):
        with patch.dict(os.environ, CODE="3"):
            with self.assertRaisesRegex(ValueError, "exited with an error"):
                self.launch()

    def test_packaged_manager_runs_standalone_without_ports(self):
        manager = self.app / "manage.sh"
        manager.write_bytes(package.build_manager())
        standalone = self.app / "fixture-emulator"
        standalone.write_text('#!/bin/sh\nprintf "%s" "$1" > "$LOG"\nexit "$CODE"\n')
        standalone.chmod(0o755)
        override = {"id": "nes", "launch": {"emulator": standalone.name}}
        (self.app / "systems.json").write_text(json.dumps({"systems": [override]}))
        command = ["sh", manager, "store", "rom-launch", self.app, self.app / "missing",
                   "nes", self.game.name]
        for code, expected, state in [("0", 0, "complete"), ("3", 1, "error")]:
            env = dict(os.environ, PATH=str(self.app) + ":" + os.environ["PATH"], CODE=code)
            result = subprocess.run(command, cwd=self.app, env=env, timeout=10)
            self.assertEqual(result.returncode, expected)
            self.assertEqual(self.log.read_text(), str(self.game))
            status = (self.app / ".store-status").read_text().splitlines()[1]
            self.assertEqual(status.split("\t")[0], state)

    def test_no_recursive_search_or_stale_cache(self):
        with patch.object(rom_launch.subprocess, "run") as run:
            self.assertEqual(rom_launch.test_emulator_availability(self.app, "nes"), {"nes": (True, True)})
            self.core.unlink()
            with self.assertRaisesRegex(ValueError, "core not found"):
                self.launch()
            self.emulator.unlink()
            with self.assertRaisesRegex(ValueError, "Emulator not found"):
                self.launch()
            run.assert_not_called()

    def test_only_selected_platform_regular_files(self):
        (self.folder / "link.nes").symlink_to(self.game)
        (self.folder / "set.zip").write_bytes(b"fixture")
        (self.folder / "empty.nes").touch()
        (self.app / "roms" / "outside.nes").write_bytes(b"fixture")
        with patch.object(rom_launch.subprocess, "run") as run:
            for name in ("../outside.nes", str(self.game), "link.nes", "set.zip", "empty.nes", "gone.nes"):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    self.launch(name)
            run.assert_not_called()

    def test_local_override(self):
        def config(**launch):
            (self.app / "systems.json").write_text(json.dumps({"systems": [{"id": "nes", "launch": launch}]}))
        config(emulator="retroarch", core="nestopia")
        self.assertEqual(rom_launch.test_emulator_availability(self.app, "nes"), {"nes": (True, True)})
        for choice in (dict(emulator="/tmp/other"), dict(emulator="retroarch", core="../other.so")):
            config(**choice)
            with self.assertRaisesRegex(ValueError, "Invalid launch configuration"):
                self.launch()
