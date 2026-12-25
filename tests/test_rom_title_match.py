"""Offline regression for public thumbnail metadata; no network or game files."""
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]

class RomTitleMatchTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('g++'), 'C++ compiler unavailable')
    def test_public_thumbnail_filenames(self):
        with tempfile.TemporaryDirectory() as d:
            binary = pathlib.Path(d) / ('match.exe' if os.name == 'nt' else 'match')
            subprocess.run(['g++', '-std=c++17', '-O2', str(ROOT/'tests/rom_title_match_test.cpp'), '-o', str(binary)], check=True, timeout=60)
            subprocess.run([str(binary)], check=True, timeout=15)
