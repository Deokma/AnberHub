import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from link_v2.steam_bridge import fetch_owned_games, scan, local_steam_id, _key


def entry(cid, title, kind="Game files required"):
    return dict(id=cid, title=title, source="PortMaster", kind=kind)


CATALOG = [
    entry("pm:fallout2.zip", "Fallout 2"),
    entry("pm:celeste.zip", "Celeste"),
    entry("pm:other.zip", "Candidate Game"),
    entry("pm:samea.zip", "Ambiguous Game"),
    entry("pm:sameb.zip", "Ambiguous Game"),
    entry("pm:free.zip", "Free Game", "Ready to run"),
    entry("pm:sonic.mania.zip", "Sonic Mania"),
]


def steam_install(root, appid, title, *, folder=None, flags=4):
    apps = root / "steamapps"
    folder = folder or title
    path = apps / "common" / folder
    path.mkdir(parents=True)
    (apps / ("appmanifest_" + str(appid) + ".acf")).write_text(
        f'"AppState" {{ "appid" "{appid}" "name" "{title}" "StateFlags" "{flags}" "installdir" "{folder}" }}',
        encoding="utf-8")
    return path


def fallout_files(path):
    for name in ("critter.dat", "master.dat", "patch000.dat"):
        (path/name).write_bytes(b"fixture")
    (path/"data").mkdir()


class DynamicScanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.steam = self.root / "Steam"
        self.gog = self.root / "GOG"

    def run_scan(self, **kw):
        return scan(CATALOG, steam_roots=[self.steam], gog_roots=[self.gog], **kw)

    def test_recent_steam_id_only_unique(self):
        config=self.steam/"config"
        config.mkdir(parents=True)
        file=config/"loginusers.vdf"
        file.write_text('"users" { "76561198000000000" { "MostRecent" "1" } "76561198000000001" { "MostRecent" "0" } }')
        self.assertEqual(local_steam_id([self.steam]),"76561198000000000")
        file.write_text('"users" { "76561198000000000" { "MostRecent" "1" } "76561198000000001" { "MostRecent" "1" } }')
        self.assertEqual(local_steam_id([self.steam]),"")

    def test_title_normalization(self):
        self.assertEqual(_key("Game™"),_key("Game"))
        self.assertEqual(_key("Game®"),_key("Game"))
        self.assertNotEqual(_key("River"),_key("Rive"))

    def test_empty_has_no_hardcoded_rows(self):
        result = self.run_scan()
        self.assertEqual(result["items"], [])
        self.assertEqual(result["installedCounts"], {"Steam":0,"GOG":0})
        self.assertFalse(result["ownedAvailable"])

    def test_exact_verified_mismatch_candidate_and_exclusions(self):
        fallout_files(steam_install(self.steam, "38410", "Fallout 2"))
        celeste = steam_install(self.steam, "504230", "Celeste")
        (celeste/"Celeste.exe").write_bytes(b"fixture")
        (celeste/"steam_api.dll").write_bytes(b"fixture")
        steam_install(self.steam, "999998", "Candidate Game")
        steam_install(self.steam, "999997", "Ambiguous Game")
        steam_install(self.steam, "999996", "Free Game")
        # A partial Steam download is not an installed app.
        steam_install(self.steam, "584400", "Sonic Mania", flags=2)
        result = self.run_scan()
        rows = {r["catalogId"]:r for r in result["items"]}
        self.assertEqual(set(rows), {"pm:fallout2.zip","pm:celeste.zip","pm:other.zip"})
        self.assertEqual(result["installedCounts"]["Steam"],5)
        self.assertEqual(rows["pm:fallout2.zip"]["matchState"],"verified")
        self.assertTrue(rows["pm:fallout2.zip"]["transferReady"])
        self.assertEqual(rows["pm:fallout2.zip"]["requiredPathCount"],4)
        self.assertEqual(rows["pm:celeste.zip"]["matchState"],"layout_mismatch")
        self.assertFalse(rows["pm:celeste.zip"]["transferReady"])
        self.assertEqual(rows["pm:other.zip"]["matchState"],"candidate")
        self.assertFalse(rows["pm:other.zip"]["exactMatch"])
        self.assertTrue(all(r["ownership"]=="unknown" for r in rows.values()))

    def test_celeste_fna_is_candidate_not_transfer_recipe(self):
        celeste = steam_install(self.steam,"504230","Celeste")
        for name in ("Celeste.exe","FNA.dll","Steamworks.NET.dll","steam_api.dll"):
            (celeste/name).write_bytes(b"fixture")
        r = self.run_scan()["items"][0]
        self.assertEqual(r["matchState"],"candidate")
        self.assertFalse(r["transferReady"])
        self.assertIn("Steam OpenGL/FNA",r["matchReason"])

    def test_owned_only_exact_steam_mapping_opens_client(self):
        owned = dict(state="visible",games=[
            dict(appId="504230",name="Celeste"),
            dict(appId="584400",name="Sonic Mania"),
            dict(appId="77777",name="Candidate Game")])
        result = self.run_scan(owned_games=owned)
        self.assertTrue(result["ownedAvailable"])
        items = {r["catalogId"]:r for r in result["items"]}
        self.assertEqual(items["pm:celeste.zip"]["installUri"],"steam://install/504230")
        self.assertEqual(items["pm:sonic.mania.zip"]["installUri"],"steam://install/584400")
        self.assertEqual(items["pm:other.zip"]["installUri"],"")
        self.assertTrue(all(not r["installed"] and r["matchState"]=="not_installed" for r in items.values()))

    def test_gog_verified_and_metadata_identity(self):
        folder = self.gog/"Fallout 2"
        folder.mkdir(parents=True)
        fallout_files(folder)
        (folder/"goggame-12345.info").write_text(json.dumps({"gameId":"12345","name":"Fallout 2"}))
        bad = self.gog/"Celeste"
        bad.mkdir()
        (bad/"goggame-333.info").write_text(json.dumps({"gameId":"444","name":"Celeste"}))
        r = self.run_scan()
        self.assertEqual(len(r["items"]),1)
        self.assertEqual(r["items"][0]["store"],"GOG")
        self.assertEqual(r["items"][0]["matchState"],"verified")

    def test_libraryfolders_and_duplicate_ambiguous_path(self):
        fallout_files(steam_install(self.steam, "38410", "Fallout 2"))
        extra = self.root/"ExtraLibrary"
        fallout_files(steam_install(extra, "38410", "Fallout 2"))
        escaped = str(extra).replace("\\","\\\\")
        (self.steam/"steamapps/libraryfolders.vdf").write_text(f'"libraryfolders" {{ "1" {{ "path" "{escaped}" }} }}')
        r = self.run_scan()
        self.assertEqual(r["installedCounts"]["Steam"],1)
        self.assertEqual(len(r["items"]),1)
        self.assertEqual(r["items"][0]["matchState"],"candidate")
        self.assertEqual(r["items"][0]["path"],"")

    def test_ownership_never_inferred_from_local_disk(self):
        steam_install(self.steam, "504230", "Celeste")
        r = self.run_scan(owned_games={"state":"visible","games":[]})
        self.assertTrue(r["ownedAvailable"])
        self.assertEqual(r["items"][0]["ownership"],"unknown")
        self.assertEqual(r["items"][0]["installUri"],"")


class _Response:
    def __init__(self, data, url):
        self.data, self.url = data, url
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def geturl(self):
        return self.url
    def read(self, size):
        return self.data[:size]


class _Opener:
    def __init__(self, payload, redirect=None):
        self.payload, self.redirect = payload, redirect
        self.request = None
    def open(self, request, timeout):
        self.request = request
        self.timeout = timeout
        return _Response(json.dumps(self.payload).encode(), self.redirect or request.full_url)


class OwnedApiTests(unittest.TestCase):
    steamid = "76561198000000000"
    key = "a"*32

    def test_consent_and_key_validation_precede_network(self):
        with patch("link_v2.steam_bridge.build_opener") as factory:
            self.assertEqual(fetch_owned_games(self.steamid,self.key,False)["state"],"consent_required")
            self.assertEqual(fetch_owned_games("bad",self.key,True)["state"],"invalid")
            self.assertEqual(fetch_owned_games(self.steamid,"secret",True)["state"],"invalid")
            factory.assert_not_called()

    def test_owned_header_not_query_and_empty_vs_private(self):
        fake = _Opener({"response":{"game_count":1,"games":[{"appid":504230,"name":"Celeste","playtime_forever":100}]}})
        got = fetch_owned_games(self.steamid,self.key,True,_opener=fake)
        self.assertEqual(got,dict(state="visible",games=[dict(appId="504230",name="Celeste")]))
        self.assertNotIn(self.key,fake.request.full_url)
        self.assertEqual(fake.request.get_header("X-webapi-key"),self.key)
        self.assertTrue(fake.request.full_url.startswith("https://api.steampowered.com/"))
        self.assertEqual(fake.timeout,15)
        private = fetch_owned_games(self.steamid,self.key,True,_opener=_Opener({"response":{}}))
        empty = fetch_owned_games(self.steamid,self.key,True,_opener=_Opener({"response":{"game_count":0}}))
        self.assertEqual(private["state"],"unavailable")
        self.assertEqual(empty,dict(state="visible",games=[]))

    def test_redirect_rejected(self):
        fake = _Opener({"response":{"game_count":0}},redirect="https://invalid.example/")
        self.assertEqual(fetch_owned_games(self.steamid,self.key,True,_opener=fake)["state"],"unavailable")


if __name__ == "__main__":
    unittest.main()
