"""Synthetic fixtures only: these tests do not read real libraries or contact stores."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "link"))
from recipes import DEFAULT_RECIPE, RECIPES
from store_discovery import discover, source_matches, steam_candidates


class RecipeDiscoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sonic = RECIPES["pm:sonic.mania.zip"]

    def asset_tree(self, path, recipe):
        path.mkdir(parents=True, exist_ok=True)
        for f in recipe.required_files:
            (path / f.swapcase()).write_bytes(b"synthetic fixture")
        for d in recipe.required_dirs:
            (path / d).mkdir()
        return path

    def manifest(self, base, recipe, folder, *, appid=None, extra=""):
        apps = base / "steamapps"
        apps.mkdir(parents=True, exist_ok=True)
        manifest = apps / f"appmanifest_{recipe.appid}.acf"
        manifest.write_text(f'"AppState" {{ "appid" "{appid or recipe.appid}" '
                            f'"installdir" "{folder}" {extra} }}', encoding="utf-8-sig")
        return manifest

    def test_curated_files_and_destinations(self):
        expected = {
            "pm:fallout2.zip": ("fallout2", ("critter.dat", "master.dat", "patch000.dat"), ("data",)),
            "pm:fallout1.zip": ("fallout1", ("critter.dat", "master.dat"), ("data",)),
            "pm:sonic.mania.zip": ("sonicmania", ("Data.rsdk",), ()),
            "pm:devilutionx.zip": ("devilutionx", ("diabdat.mpq",), ()),
        }
        self.assertEqual(DEFAULT_RECIPE.catalog_id, "pm:fallout2.zip")
        self.assertTrue(set(expected).issubset(RECIPES))
        for key, (folder, files, recursive) in expected.items():
            r = RECIPES[key]
            self.assertEqual((r.port_dir, r.required_files, r.copy_tree_dirs), (folder, files, recursive))
            self.assertEqual(r.required_dirs, recursive)
            self.assertEqual(r.destination_suffix, ())
            self.assertEqual(r.file_patterns, ())
            self.assertEqual(r.source_url, "https://portmaster.games/port/?name=" + key[3:-4])
            with self.subTest(key=key):
                self.assertTrue(source_matches(self.asset_tree(self.root/folder, r), r))

    def test_new_recipe_safety_and_layout(self):
        import link_core as core
        r=RECIPES["pm:stardewvalleymainline.zip"]
        root=self.root/"stardew";root.mkdir()
        for name in r.required_files:(root/name).write_bytes(b"fixture")
        (root/"Stardew Valley.exe").write_bytes(b"MZfixture")
        (root/"Stardew Valley.runtimeconfig.json").write_text(json.dumps({"runtimeOptions":{"tfm":"net6.0"}}))
        (root/"Content").mkdir();(root/"Content"/"sample.xnb").write_bytes(b"demo")
        (root/"System.Runtime.dll").write_bytes(b"runtime")
        for d in ("Mods","ModSource","save-backups","smapi-internal"):
            (root/d).mkdir();(root/d/"private.txt").write_bytes(b"exclude")
        (root/"StardewModdingAPI.dll").write_bytes(b"exclude")
        (root/"private.txt").write_bytes(b"exclude")
        self.assertTrue(source_matches(root,r))
        names={x.name for x in core.prepare(root,recipe=r)}
        self.assertIn("Content/sample.xnb",names);self.assertIn("System.Runtime.dll",names)
        self.assertFalse(any("mod" in x.casefold() or "backup" in x.casefold() or "private" in x.casefold() for x in names))
        self.assertEqual(r.destination_suffix,("gamedata",))
        (root/"Stardew Valley.runtimeconfig.json").write_text(json.dumps({"runtimeOptions":{"tfm":"net48"}}))
        self.assertFalse(source_matches(root,r))
        r=RECIPES["pm:riddledcorpses.zip"];root=self.root/"riddled";root.mkdir()
        (root/"data.win").write_bytes(b"fixture")
        self.assertFalse(source_matches(root,r))
        (root/"track.ogg").write_bytes(b"audio")
        self.assertEqual({i.name for i in core.prepare(root,recipe=r)},{"data.win","track.ogg"})
        self.assertEqual(r.destination_suffix,("assets",))
        r=RECIPES["pm:duke.nukem.3d.zip"]
        root=self.asset_tree(self.root/"duke",r)
        self.assertEqual({i.name for i in core.prepare(root,recipe=r)},{"duke3d.grp","duke.rts"})
        self.assertEqual((r.port_dir,r.destination_suffix),("rednukem",("gamedata",)))

    def test_multi_library_vdf_with_unicode_and_duplicate_records(self):
        base, extra = self.root/"Steam", self.root/"Мои игры"
        (base/"steamapps").mkdir(parents=True)
        s = str(extra).replace("\\", "\\\\")
        (base/"steamapps/libraryfolders.vdf").write_text(
            '"libraryfolders" { // extra data\n'
            f'"0" {{ "path" "{s}" "apps" {{ "123" "42" }} }} "1" "{s}" }}',
            encoding="utf-8-sig")
        game = self.asset_tree(extra/"steamapps/common/Sonic Mania", self.sonic)
        self.manifest(extra, self.sonic, "Sonic Mania")
        with patch("store_discovery._system_roots", side_effect=AssertionError):
            self.assertEqual(discover(self.sonic, steam_roots=[base, extra]), [("Steam", game)])
            self.assertEqual(steam_candidates([base, extra], self.sonic), [game])

    def test_manifest_identity_and_unsafe_install_folders(self):
        steam = self.root/"steam"
        self.asset_tree(steam/"steamapps/common/ok", self.sonic)
        for name, appid, extra in (("ok", "999", ""), ("../ok", self.sonic.appid, ""),
                                   ("ok", self.sonic.appid, '"installdir" "ok"')):
            self.manifest(steam, self.sonic, name, appid=appid, extra=extra)
            self.assertEqual(discover(self.sonic, steam_roots=[steam]), [])
        self.manifest(steam, self.sonic, "ok", extra='"UserConfig" { "installdir" "ignored" }')
        self.assertEqual(len(discover(self.sonic, steam_roots=[steam])), 1)

    def test_incomplete_or_wrong_fallout_game(self):
        path = self.asset_tree(self.root/"f2", DEFAULT_RECIPE)
        (path/"Fallout2.exe").write_bytes(b"fixture")
        self.assertFalse(source_matches(path, RECIPES["pm:fallout1.zip"]))
        (path/"MASTER.DAT").write_bytes(b"")
        self.assertFalse(source_matches(path, DEFAULT_RECIPE))

    def test_known_gog_metadata_and_linux_game_subfolder(self):
        r = RECIPES["pm:devilutionx.zip"]
        base = self.root / "GOG Games"
        path = self.asset_tree(base/"Diablo/game", r)
        doc = path.parent/"goggame-42.info"
        # A guessed folder name is not proof of a GOG installation.
        self.assertEqual(discover(r, gog_roots=[base]), [])
        for gid, title in (("999", "Diablo"), ("42", "Unrelated game")):
            doc.write_text(json.dumps({"gameId": gid, "name": title}))
            self.assertEqual(discover(r, gog_roots=[base]), [])
        doc.write_text(json.dumps({"gameId": "42", "name": "Diablo"}), encoding="utf-8-sig")
        self.assertEqual(discover(r, gog_roots=[base, base]), [("GOG", path)])
        self.assertTrue(source_matches(path, r))  # manual source needs no store

    def test_invalid_or_oversized_manifest(self):
        steam = self.root / "steam"
        self.asset_tree(steam/"steamapps/common/ok", self.sonic)
        p = self.manifest(steam, self.sonic, "ok")
        for content in (b" "*(256*1024+1), b"\xff", b'"AppState" {', b"x unquoted",
                        (b'"a" {' * 15) + (b'}' * 15)):
            p.write_bytes(content)
            self.assertEqual(discover(self.sonic, steam_roots=[steam]), [])

    def test_source_links_refused(self):
        path = self.asset_tree(self.root/"real", self.sonic)
        fake = self.root/"alias"
        try:
            fake.symlink_to(path, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("directory symlinks unavailable")
        self.assertFalse(source_matches(fake, self.sonic))
        subdir = path/"sub"
        self.asset_tree(subdir, self.sonic)
        self.assertFalse(source_matches(fake/"sub", self.sonic))


if __name__ == "__main__":
    unittest.main()
