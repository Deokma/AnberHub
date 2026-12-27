"""Read-only, dynamic Steam/GOG inventory and conservative PortMaster matches.

The user's installed apps are never uploaded. Local manifests establish only
installation, not ownership. Steam's optional consented Web API request is
separate; titles matched by name alone are candidates, never transfer recipes.
"""
from pathlib import Path
import os
import re
import hashlib
import json
import sys
import unicodedata
from urllib.parse import urlencode, urlsplit
from xml.etree import ElementTree as ET
from html.parser import HTMLParser
from urllib.request import build_opener, HTTPRedirectHandler, Request

from link import store_discovery as sd
from link.recipes import RECIPES

MAX_LIBRARIES = 128
MAX_APPS = 20000
MAX_RESPONSE = 8 * 1024 * 1024
APP_ID = re.compile(r"[1-9][0-9]{0,9}")
STEAM_ID = re.compile(r"[0-9]{17}")
STEAM_ID_BASE=76561197960265728
COMMUNITY='https://steamcommunity.com'
VANITY=re.compile(r'[A-Za-z0-9_-]{2,64}')
API_KEY = re.compile(r"[A-Fa-f0-9]{32}")
MANIFEST = re.compile(r"appmanifest_([1-9][0-9]{0,9})\.acf", re.I)
GOG_INFO = re.compile(r"goggame-([0-9]{1,20})\.info", re.I)
# Exact, confirmed store mapping, NOT an additional transfer recipe. The
# official Celeste port requires compatible DRM-free game files.
EXACT_STEAM = {r.appid: r.catalog_id for r in RECIPES.values() if r.appid}
EXACT_STEAM["504230"] = "pm:celeste.zip"


def _id(value):
    """Steam AppID is an unsigned 32-bit positive integer."""
    if type(value) is int:
        value = str(value)
    return value if isinstance(value, str) and APP_ID.fullmatch(value) and int(value) <= 4294967295 else ""


def _title(value):
    if not isinstance(value, str) or not 0 < len(value) <= 300 or any(ord(c) < 32 or ord(c) == 127 for c in value):
        return ""
    return value.strip()


def _key(title):
    clean = _title(title).replace("™", "").replace("®", "")
    return " ".join(unicodedata.normalize("NFKC", clean).casefold().split())


def _root_key(path):
    return os.path.normcase(str(path))


def _default_roots():
    # Reuse the legacy discovery defaults, but read only install registration
    # metadata for all games, never Galaxy's user database or credentials.
    recipe = next(iter(RECIPES.values()))
    steam, gog, _ = sd._system_roots(recipe)
    if sys.platform == "darwin":
        steam = [Path.home() / "Library/Application Support/Steam", *steam]
    registered = []
    if os.name == "nt":
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
                try:
                    with winreg.OpenKey(hive, r"Software\GOG.com\Games", 0, winreg.KEY_READ | view) as games:
                        for i in range(min(winreg.QueryInfoKey(games)[0], MAX_APPS)):
                            try:
                                game_id = winreg.EnumKey(games, i)
                                with winreg.OpenKey(games, game_id) as reg:
                                    path = winreg.QueryValueEx(reg, "path")[0]
                                    name = winreg.QueryValueEx(reg, "gameName")[0]
                                if isinstance(path, str) and re.fullmatch(r"[0-9]{1,20}", game_id) and _title(name):
                                    registered.append((game_id, name, Path(path)))
                            except (OSError, ValueError):
                                continue
                except OSError:
                    pass
    return steam, gog, registered


def _valid_steamid(value):
    return (isinstance(value,str) and bool(STEAM_ID.fullmatch(value))
            and STEAM_ID_BASE < int(value) <= STEAM_ID_BASE+4294967295)


def _active_steam_id():
    """Only the public local user id of a confirmed running Steam executable."""
    if os.name!="nt":return ""
    try:
        import winreg
        import ctypes
        from ctypes import wintypes
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r"Software\Valve\Steam\ActiveProcess") as key:
            user=winreg.QueryValueEx(key,"ActiveUser")[0]
            pid=winreg.QueryValueEx(key,"pid")[0]
        if type(user) is not int or not 0<user<=4294967295 or type(pid) is not int or pid<=0:return ""
        kernel=ctypes.WinDLL("kernel32",use_last_error=True)
        kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
        kernel.OpenProcess.restype=wintypes.HANDLE
        kernel.QueryFullProcessImageNameW.argtypes=[wintypes.HANDLE,wintypes.DWORD,wintypes.LPWSTR,ctypes.POINTER(wintypes.DWORD)]
        kernel.QueryFullProcessImageNameW.restype=wintypes.BOOL
        kernel.CloseHandle.argtypes=[wintypes.HANDLE]
        handle=kernel.OpenProcess(0x1000,False,pid)
        if not handle:return ""
        try:
            path=ctypes.create_unicode_buffer(32768);size=wintypes.DWORD(len(path))
            if not kernel.QueryFullProcessImageNameW(handle,0,path,ctypes.byref(size)):return ""
            if Path(path.value).name.casefold()!="steam.exe":return ""
        finally:kernel.CloseHandle(handle)
        return str(STEAM_ID_BASE+user)
    except (OSError,ValueError,TypeError,AttributeError):
        return ""


def local_steam_id(roots=None):
    """Prefill only an unambiguous most-recent public SteamID, never a secret."""
    if roots is None:
        active=_active_steam_id()
        if active:return active
        roots, _, _ = _default_roots()
    recent = set()
    for base in map(Path, roots):
        users = sd._section(base / "config/loginusers.vdf", "users", 512 * 1024)
        for steam_id, row in users.items():
            if _valid_steamid(steam_id) and isinstance(row, dict) and row.get("mostrecent") == "1":
                recent.add(steam_id)
    return next(iter(recent)) if len(recent) == 1 else ""


def _steam_libraries(roots):
    seen = set()
    for base in map(Path, roots):
        if not sd._plain(base, True):
            continue
        libraries = [base]
        folders = sd._section(base / "steamapps/libraryfolders.vdf", "libraryfolders", 2*1024*1024)
        for key, entry in folders.items():
            if not key.isdecimal():
                continue
            path = entry.get("path") if isinstance(entry, dict) else entry
            if isinstance(path, str) and 0 < len(path) < 1024:
                p = Path(path)
                if sd._plain(p, True):
                    libraries.append(p)
        for library in libraries:
            key = _root_key(library)
            if key in seen:
                continue
            if len(seen) >= MAX_LIBRARIES:
                return
            seen.add(key)
            yield library


def _steam_apps(roots):
    rows = []
    for library in _steam_libraries(roots):
        apps = library / "steamapps"
        if not sd._plain(apps, True):
            continue
        try:
            for i, manifest in enumerate(apps.iterdir()):
                if i >= MAX_APPS or len(rows) >= MAX_APPS:
                    break
                match = MANIFEST.fullmatch(manifest.name)
                if not match:
                    continue
                state = sd._section(manifest, "appstate", 256 * 1024)
                appid, title, folder = _id(state.get("appid")), _title(state.get("name")), state.get("installdir")
                if not appid or appid != match[1] or not title or not sd._component(folder):
                    continue
                try:
                    flags = int(state.get("stateflags", "0"))
                except (ValueError, TypeError):
                    continue
                path = apps / "common" / folder
                # Partial downloads and orphaned manifests are not installed.
                if not (flags & 4) or flags < 0 or flags > 4294967295 or not sd._plain(path, True):
                    continue
                rows.append(dict(store="Steam", appId=appid, originalTitle=title, path=path))
        except OSError:
            continue
    return rows


def _gog_info(path):
    if not sd._plain(path, True):
        return []
    found = []
    try:
        for i, metadata in enumerate(path.iterdir()):
            if i >= MAX_APPS:
                break
            match = GOG_INFO.fullmatch(metadata.name)
            if not match:
                continue
            try:
                payload = json.loads(sd._metadata(metadata, 256*1024))
                if (isinstance(payload, dict) and str(payload.get("gameId")) == match[1]
                        and _title(payload.get("name"))):
                    found.append((match[1], _title(payload["name"]), path))
            except (OSError, ValueError, RecursionError):
                continue
    except OSError:
        pass
    return found


def _gog_apps(roots, registered):
    candidates = []
    for base in map(Path, roots):
        if not sd._plain(base, True):
            continue
        # The root can itself be an installed game or one directory of games.
        candidates.extend(_gog_info(base))
        try:
            for i, path in enumerate(base.iterdir()):
                if i >= MAX_APPS or len(candidates) >= MAX_APPS:
                    break
                if sd._plain(path, True):
                    candidates.extend(_gog_info(path))
        except OSError:
            pass
    for gid, title, path in registered:
        # Windows official GOG registry is an install-location registry;
        # use its exact title and local existing directory. If .info exists
        # with a conflicting identity, disregard the registration.
        if sd._plain(path, True):
            info = _gog_info(path)
            if not info or any(r[0] == gid and _key(r[1]) == _key(title) for r in info):
                candidates.append((gid, title, path))
    return [dict(store="GOG", appId=gid, originalTitle=title, path=path)
            for gid, title, path in candidates[:MAX_APPS]]


def _dedup(rows):
    seen = set()
    for row in rows:
        key = (row["store"], row["appId"], _root_key(row["path"]))
        if key not in seen:
            seen.add(key)
            yield row


def _catalog_index(entries):
    # Only game-data ports benefit from Steam Bridge. Do not equate a
    # self-contained free port with a paid application of the same name.
    by_id, by_name, aliases = {}, {}, {}
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("source") != "PortMaster":
            continue
        if entry.get("kind", "").strip().casefold() not in ("game files required", "files required"):
            continue
        cid, title = entry.get("id"), _key(entry.get("title"))
        if not isinstance(cid, str) or not cid.startswith("pm:") or not title:
            continue
        by_id[cid] = entry
        by_name.setdefault(title, set()).add(cid)
    for recipe in RECIPES.values():
        if recipe.catalog_id in by_id:
            for name in recipe.source_names:
                aliases.setdefault(_key(name), set()).add(recipe.catalog_id)
    return by_id, by_name, aliases


def _find_matches(row, by_id, by_name, aliases):
    if row["store"] == "Steam":
        cid = EXACT_STEAM.get(row["appId"])
        if cid:
            return [(cid, True)] if cid in by_id else []
    name = _key(row["originalTitle"])
    # Verified GOG recipe aliases refer to actual install registration titles.
    if row["store"] == "GOG":
        candidates = aliases.get(name, set())
        if len(candidates) == 1:
            return [(next(iter(candidates)), True)]
    candidates = by_name.get(name, set())
    return [(next(iter(candidates)), False)] if len(candidates) == 1 else []


def _owned_rows(owned_games):
    if not isinstance(owned_games, dict) or owned_games.get("state") != "visible":
        return False, []
    rows = []
    for game in owned_games.get("games", [])[:MAX_APPS]:
        if not isinstance(game, dict):
            continue
        appid, title = _id(game.get("appId")), _title(game.get("name"))
        if appid and title:
            rows.append(dict(store="Steam", appId=appid, originalTitle=title, path=None))
    return True, rows


def _row(catalog, game, exact, installed, visible_owned):
    cid = catalog["id"]
    recipe = RECIPES.get(cid)
    path, reason = game["path"], ""
    match_state = "candidate"
    if not installed:
        match_state = "not_installed"
        reason = "The Steam library lists this game; install it in the official client first."
    elif exact and recipe:
        candidates = (path,) if game["store"] == "Steam" else (path, path/"game")
        valid = [p for p in candidates if sd.source_matches(p, recipe)]
        if valid:
            match_state, path = "verified", valid[0]
            reason = "A known recipe and its required file layout were found; playability is not verified."
        else:
            match_state = "layout_mismatch"
            reason = "The required files or supported edition do not match."
    elif cid == "pm:celeste.zip":
        if game["store"] == "Steam":
            reason = "The official port requires compatible DRM-free itch.io Linux or Epic Windows files; this Steam edition is not verified."
            if path is not None and sd._plain(path/"Celeste.exe", False) and sd._plain(path/"steam_api.dll", False) and not sd._plain(path/"FNA.dll", False):
                match_state = "layout_mismatch"
                reason = "Installed Steam Windows/XNA layout is not the documented DRM-free port input."
            elif path is not None and sd._plain(path/"Celeste.exe", False) and sd._plain(path/"FNA.dll", False) and sd._plain(path/"Steamworks.NET.dll", False):
                # The OpenGL beta fixes XNA vs FNA, but the game still refers
                # to Steamworks. PortMaster documents DRM-free retail input,
                # not the Steam client-dependent edition; no transfer recipe.
                reason = "Steam OpenGL/FNA build detected, but Steamworks/client compatibility is unverified. PortMaster requires a supported DRM-free edition."
        else:
            reason = "The official port requires compatible DRM-free itch.io Linux or Epic Windows files; no verified transfer recipe."
    else:
        reason = "Exact title match only; no verified transfer recipe for this installation."
    # Only a verified exact Steam mapping plus account library response
    # exposes install navigation. The Steam client handles its own auth and
    # installation confirmation. Never download via this bridge itself.
    install_uri = ("steam://install/" + game["appId"]
                   if not installed and visible_owned and exact and game["store"] == "Steam" else "")
    identity = "|".join((cid, game["store"], game["appId"]))
    row = dict(catalog)
    row.update(catalogId=cid, rowId="bridge:"+hashlib.sha256(identity.encode("ascii")).hexdigest()[:24],
               originalTitle=game["originalTitle"], store=game["store"], appId=game["appId"],
               installed=installed, ownership="visible" if visible_owned else "unknown",
               matchState=match_state, matchReason=reason,
               requiredPathCount=(len(recipe.required_files)+len(recipe.required_dirs)) if recipe and exact else 0,
               installUri=install_uri, path=str(path) if path is not None else "",
               exactMatch=exact, transferReady=match_state == "verified")
    return row


def steam_artwork(appid, roots):
    if not _id(appid):return ""
    from PySide6.QtGui import QImageReader
    for root in map(Path,roots):
        cache=root/"appcache"/"librarycache"
        paths=[cache/appid/"library_header.jpg",cache/appid/"library_600x900.jpg",
               cache/(appid+"_header.jpg"),cache/(appid+"_library_600x900.jpg")]
        for path in paths:
            try:
                if not sd._plain(path,False) or not 0<path.stat().st_size<=16*1024*1024:continue
                reader=QImageReader(str(path))
                dim=reader.size()
                if not dim.isValid() or not 0<dim.width()<=4096 or not 0<dim.height()<=4096:continue
                if reader.read().isNull():continue
                return path.as_uri()
            except (OSError,ValueError):continue
    return ""


def scan(entries, *, steam_roots=None, gog_roots=None, owned_games=None):
    """Return only real detected matches, plus installed/compatible counts.

    Supply explicit roots in tests to avoid ambient registry discovery.
    owned_games is an optional result from fetch_owned_games, not a local
    install-provenance claim; ordinary scan never performs network I/O.
    """
    if steam_roots is None and gog_roots is None:
        steam_roots, gog_roots, registered = _default_roots()
    else:
        registered = ()
    installed = list(_dedup(_steam_apps(steam_roots or ()) + _gog_apps(gog_roots or (), registered)))
    installed_keys = {(r["store"], r["appId"]) for r in installed}
    installed_counts = {store: len({r["appId"] for r in installed if r["store"] == store})
                        for store in ("Steam", "GOG")}
    owned_available, owned = _owned_rows(owned_games)
    owned_ids = {r["appId"] for r in owned}
    by_id, by_name, aliases = _catalog_index(entries)
    items = {}
    groups = {}
    for row in installed:
        groups.setdefault((row["store"], row["appId"]), []).append(row)
    for game in installed + [r for r in owned if (r["store"], r["appId"]) not in installed_keys]:
        is_installed = game["path"] is not None
        visible_owned = game["store"] == "Steam" and game["appId"] in owned_ids
        for cid, exact in _find_matches(game, by_id, by_name, aliases):
            row = _row(by_id[cid], game, exact, is_installed, visible_owned)
            if game["store"]=="Steam" and exact:
                row["bridgeArt"]=steam_artwork(game["appId"],steam_roots or ())
            key = (cid, game["store"], game["appId"])
            if len(groups.get((game["store"], game["appId"]), [])) > 1:
                # More than one physical install: let the user choose a
                # path instead of silently staging files from the wrong copy.
                row.update(matchState="candidate", transferReady=False, path="",
                           matchReason="Multiple local installations found; select and verify one before transfer.")
            items.setdefault(key, row)
    result = sorted(items.values(), key=lambda r: (not r["installed"], r["title"].casefold(), r["store"]))
    compatible = {store: sum(r["store"] == store for r in result) for store in ("Steam", "GOG")}
    return dict(items=result, installedCounts=installed_counts, compatibleCounts=compatible, ownedAvailable=owned_available,
                publicCount=len(owned) if owned_available else None,
                ownedState=owned_games.get("state", "unavailable") if isinstance(owned_games, dict) else "not_requested")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Steam API redirects are not accepted.")


def fetch_owned_games(steam_id, api_key, consent=False, *, _opener=None):
    """Optional Steam Web API request. No secret persisted/logged or URL key.

    Returns {state: visible|unavailable|invalid|consent_required, games: [...]}
    'visible' with [] is an explicitly returned game_count of zero. A missing
    library is unavailable/private, not falsely reported as empty.
    """
    failure = dict(state="unavailable", games=[])
    if consent is not True:
        return dict(state="consent_required", games=[])
    if (not isinstance(steam_id, str) or not STEAM_ID.fullmatch(steam_id)
            or not isinstance(api_key, str) or not API_KEY.fullmatch(api_key)):
        return dict(state="invalid", games=[])
    params = {"steamid": steam_id, "include_appinfo": True, "include_played_free_games": False}
    url = "https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/?" + urlencode({"input_json": json.dumps(params, separators=(",", ":"))})
    request = Request(url, headers={"x-webapi-key": api_key, "Accept": "application/json"}, method="GET")
    try:
        opener = _opener or build_opener(_NoRedirect())
        with opener.open(request, timeout=15) as response:
            if response.geturl() != url:
                return failure
            data = response.read(MAX_RESPONSE + 1)
        if len(data) > MAX_RESPONSE:
            return failure
        result = json.loads(data)
        library = result.get("response") if isinstance(result, dict) else None
        if not isinstance(library, dict):
            return failure
        count = library.get("game_count")
        games = library.get("games", [] if count == 0 else None)
        if type(count) is not int or not 0 <= count <= MAX_APPS or not isinstance(games, list) or len(games) != count:
            return failure
        found = {}
        for game in games:
            if not isinstance(game, dict):
                return failure
            appid, title = _id(game.get("appid")), _title(game.get("name"))
            if not appid or not title or appid in found:
                return failure
            found[appid] = dict(appId=appid, name=title)
        return dict(state="visible", games=list(found.values()))
    except (OSError, ValueError, TypeError, RecursionError, AttributeError):
        # Do not log exceptions or request details: keys are sensitive.
        return failure


def public_profile(value):
    """Accept an exact SteamID64 or explicit official public profile URL."""
    if not isinstance(value,str):return None
    value=value.strip()
    if _valid_steamid(value):return ("profiles",value)
    try:u=urlsplit(value)
    except ValueError:return None
    if u.scheme!="https" or u.netloc!="steamcommunity.com" or u.fragment or u.query not in ("","tab=all"):
        return None
    m=re.fullmatch(r"/(profiles|id)/([^/]+)(?:/games)?/?",u.path)
    if not m:return None
    kind,handle=m.groups()
    if not (_valid_steamid(handle) if kind=="profiles" else VANITY.fullmatch(handle)):return None
    return kind,handle


class _LoginRequired(ValueError):pass


class _CommunityNoRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        url=urlsplit(newurl)
        if url.scheme=="https" and url.netloc=="steamcommunity.com" and url.path.rstrip("/")=="/login":
            raise _LoginRequired()
        raise ValueError("Unexpected Community redirect")


def _public_result(games, *, appid_key="appid",name_key="name"):
    if not isinstance(games,list) or len(games)>MAX_APPS:return None
    found={}
    for game in games:
        if not isinstance(game,dict):return None
        appid,title=_id(game.get(appid_key)),_title(game.get(name_key))
        if not appid or not title or appid in found:return None
        found[appid]={"appId":appid,"name":title}
    return list(found.values())


def _public_xml(data,profile):
    if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():return None
    try:root=ET.fromstring(data)
    except ET.ParseError:return None
    error=(root.findtext("error") or (root.text if root.tag=="error" else "") or "").strip().casefold()
    if error:
        if error in {"this profile is private.","this profile is private","this user's game list is not public.",
                     "game details are private.","games list is private.","this user's profile is private."}:
            return dict(state="private",games=[])
        return dict(state="unavailable",games=[])
    if root.tag!="gamesList":return None
    identity=root.findtext("steamID64")
    if not _valid_steamid(identity) or (profile[0]=="profiles" and identity!=profile[1]):return None
    games=root.find("games")
    if games is None:return None
    rows=_public_result([{"appid":g.findtext("appID"),"name":g.findtext("name")} for g in games.findall("game")])
    if rows is None or any(g.tag!="game" for g in games):return None
    return dict(state="visible",games=rows)


def _public_html(data,profile):
    # A legacy, explicit embedded game list only: never evaluate script,
    # scrape arbitrary app links or infer an empty list from missing content.
    class InlineScripts(HTMLParser):
        def __init__(self):super().__init__(convert_charrefs=False);self.active=False;self.parts=[]
        def handle_starttag(self,tag,attrs):
            if tag=="script" and not dict(attrs).get("src"):self.active=True
        def handle_endtag(self,tag):
            if tag=="script":self.active=False
        def handle_data(self,text):
            if self.active:self.parts.append(text)
    parser=InlineScripts();parser.feed(data.decode("utf-8","replace"))
    html="\n".join(parser.parts)
    decoder=json.JSONDecoder()
    def variable(name):
        marker=re.compile(r"\b(?:var\s+)?"+re.escape(name)+r"\s*=\s*")
        matches=list(marker.finditer(html))
        if len(matches)!=1:return None
        try:value,_=decoder.raw_decode(html[matches[0].end():]);return value
        except (ValueError,RecursionError):return None
    profile_data=variable("g_rgProfileData")
    if not isinstance(profile_data,dict):return None
    steamid=str(profile_data.get("steamid",""))
    if not _valid_steamid(steamid):return None
    if profile[0]=="profiles":
        if steamid!=profile[1]:return None
    elif public_profile(str(profile_data.get("url","")))!=profile:
        return None
    values=variable("g_rgGames")
    if values is None:values=variable("rgGames")
    rows=_public_result(values)
    return dict(state="visible",games=rows) if rows is not None else None


def fetch_public_games(profile_url,consent=False,*,_opener=None):
    """Anonymous, read-only Steam Community metadata. No cookies or login.

    The legacy public endpoint may now require Steam login even when the
    profile is public. Do not follow its login redirect or call it empty.
    Only exact public XML or known explicit embedded game-list JSON is accepted.
    """
    if consent is not True:return dict(state="consent_required",games=[])
    profile=public_profile(profile_url)
    if not profile:return dict(state="invalid",games=[])
    url=COMMUNITY+"/"+"/".join(profile)+"/games?tab=all&xml=1"
    request=Request(url,headers={"Accept":"application/xml,text/xml,text/html","User-Agent":"AnberHub-Link/2"},method="GET")
    failure=dict(state="unavailable",games=[])
    try:
        op=_opener or build_opener(_CommunityNoRedirect())
        with op.open(request,timeout=15) as response:
            if response.geturl()!=url:return failure
            if response.headers.get("Content-Disposition"):return failure
            ctype=response.headers.get_content_type()
            if ctype not in ("application/xml","text/xml","text/html"):return failure
            data=response.read(MAX_RESPONSE+1)
        if len(data)>MAX_RESPONSE:return failure
        result=_public_xml(data,profile)
        if result is None and ctype=="text/html":result=_public_html(data,profile)
        return result or failure
    except _LoginRequired:
        return dict(state="login_required",games=[])
    except (OSError,ValueError,TypeError,AttributeError,RecursionError):
        # Never log account identifiers, raw response, request URLs or keys.
        return failure
