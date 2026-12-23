"""Read-only, offline installed-game discovery. Never logs into a store.

discover(recipe) queries install metadata, not the user's complete account
library. Explicit roots provide a test seam; manual selection belongs to the UI.
"""
from pathlib import Path
import os
import re
import stat

try:
    from .recipes import DEFAULT_RECIPE
except ImportError:  # standalone companion / PyInstaller
    from recipes import DEFAULT_RECIPE


def _component(value):
    return (isinstance(value, str) and 0 < len(value) <= 255
            and value not in (".", "..") and not value.endswith((" ", "."))
            and not any(c in '<>:"/\\|?*' or ord(c) < 32 for c in value))


def _local(path):
    if not path.is_absolute() or str(path).startswith(("\\\\", "//")) or ".." in path.parts:
        return False
    if os.name == "nt":
        # Mapped network drives are not local even without a UNC path.
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(str(path.anchor)) not in (2, 3, 5, 6):
            return False
    return True


def _plain(path, directory):
    try:
        if not _local(path):
            return False
        for parent in reversed(path.parents):
            st = parent.lstat()
            if (not stat.S_ISDIR(st.st_mode)
                    or getattr(st, "st_file_attributes", 0) & 0x400):
                return False
        st = path.lstat()
        return (not getattr(st, "st_file_attributes", 0) & 0x400
                and (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)))
    except (OSError, ValueError):
        return False


def source_matches(root, recipe=DEFAULT_RECIPE):
    """Recognize the expected *layout*, not the owner's edition or its contents."""
    root = Path(root)
    if not _plain(root, True):
        return False
    wanted = {n.casefold() for n in (*recipe.required_files, *recipe.required_dirs)}
    files = {}
    incompatible = set()
    if recipe.catalog_id == "pm:fallout1.zip":
        incompatible = {"fallout2.exe", "fallout2.cfg", "fallout2hr.exe"}
    elif recipe.catalog_id == "pm:fallout2.zip":
        incompatible = {"falloutw.exe"}
    try:
        for i, p in enumerate(root.iterdir()):
            if i >= 20000:
                return False
            name = p.name.casefold()
            if name in incompatible:
                return False
            if name in wanted:
                if name in files:  # would be ambiguous on a case-sensitive filesystem
                    return False
                files[name] = p
        for n in recipe.required_files:
            p = files[n.casefold()]
            if not _plain(p, False) or p.stat().st_size == 0:
                return False
        if not all(_plain(files[n.casefold()], True) for n in recipe.required_dirs):
            return False
        if recipe.catalog_id=="pm:stardewvalleymainline.zip":
            import json
            # The legacy compatibility / non-Windows build is not the documented target.
            cfg=json.loads(_metadata(files["stardew valley.runtimeconfig.json"],65536))
            if cfg.get("runtimeOptions",{}).get("tfm")!="net6.0":return False
            with files["stardew valley.exe"].open("rb") as f:
                if f.read(2)!=b"MZ":return False
        if recipe.catalog_id=="pm:riddledcorpses.zip":
            if not any(p.suffix.casefold()==".ogg" and _plain(p,False) and p.stat().st_size>0 for p in root.iterdir()):
                return False
        return True
    except (KeyError, OSError, ValueError, TypeError, AttributeError, RecursionError):
        return False


def _metadata(path, limit):
    if not _plain(path, False):
        return ""
    with path.open("rb") as f:
        buf = f.read(limit + 1)
    if len(buf) > limit:
        return ""
    return buf.decode("utf-8-sig")


# Store metadata is ordinary (quoted keys, quoted values and nested sections)
# Steam KeyValues. Do not regex-match arbitrary nested "appid"/"installdir".
_TOKEN = re.compile(r'\s+|//[^\r\n]*|[{}]|"(?:\\.|[^"\\])*"')
_ESCAPED = re.compile(r'\\(["\\])')


def _kv(text):
    tokens = []
    pos = 0
    for m in _TOKEN.finditer(text):
        if m.start() != pos or len(tokens) > 160000:
            raise ValueError("Invalid metadata")
        pos = m.end()
        raw = m.group()
        if raw[0].isspace() or raw.startswith("//"):
            continue
        tokens.append(raw)
    if pos != len(text):
        raise ValueError("Invalid metadata")

    def section(i, depth):
        result = {}
        while i < len(tokens) and tokens[i] != "}":
            k = tokens[i]
            if not k.startswith('"') or i + 1 == len(tokens):
                raise ValueError("Invalid metadata key")
            key = _ESCAPED.sub(r"\1", k[1:-1]).casefold()
            val = tokens[i+1]
            i += 2
            if val == "{":
                if depth == 12:
                    raise ValueError("Metadata too deep")
                val, i = section(i, depth + 1)
            elif val.startswith('"'):
                val = _ESCAPED.sub(r"\1", val[1:-1])
            else:
                raise ValueError("Missing metadata value")
            if key in result:
                raise ValueError("Ambiguous metadata key")
            result[key] = val
        if depth:
            if i == len(tokens):
                raise ValueError("Unclosed section")
            i += 1
        elif i != len(tokens):
            raise ValueError("Extra section end")
        return result, i

    return section(0, 0)[0]


def _section(path, root, limit):
    try:
        section = _kv(_metadata(path, limit)).get(root, {})
        return section if isinstance(section, dict) else {}
    except (OSError, ValueError):
        return {}


def _steam(recipe, steam_roots):
    if not recipe.appid:
        return
    seen = set()
    for base in map(Path, steam_roots):
        libraries = [base]
        folder_config = _section(base / "steamapps/libraryfolders.vdf", "libraryfolders", 2*1024*1024)
        for key, entry in folder_config.items():
            if not key.isdecimal():
                continue
            value = entry.get("path") if isinstance(entry, dict) else entry
            if isinstance(value, str) and value and len(value) < 1024:
                path = Path(value)
                if _local(path):
                    libraries.append(path)
        for lib in libraries:
            if lib in seen:
                continue
            seen.add(lib)
            apps = lib / "steamapps"
            state = _section(apps / f"appmanifest_{recipe.appid}.acf", "appstate", 256*1024)
            folder = state.get("installdir")
            if state.get("appid") != recipe.appid or not _component(folder):
                continue
            game = apps / "common" / folder
            if source_matches(game, recipe):
                yield "Steam", game


def _system_roots(recipe):
    steam, gog_roots, registered = [], [], []
    if os.name != "nt":
        home = Path.home()
        return ([home/".local/share/Steam", home/".steam/steam",
                 home/".var/app/com.valvesoftware.Steam/.local/share/Steam"],
                [home/"GOG Games"], [])

    import winreg
    names = {name.casefold() for name in recipe.source_names}
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(hive, r"Software\Valve\Steam", 0, winreg.KEY_READ | view) as k:
                    for n in ("SteamPath", "InstallPath"):
                        try:
                            value = winreg.QueryValueEx(k, n)[0]
                            if isinstance(value, str): steam.append(Path(value))
                        except OSError:
                            pass
            except OSError:
                pass
            try:
                with winreg.OpenKey(hive, r"Software\GOG.com\Games", 0, winreg.KEY_READ | view) as games:
                    for i in range(min(winreg.QueryInfoKey(games)[0], 8192)):
                        try:
                            with winreg.OpenKey(games, winreg.EnumKey(games, i)) as k:
                                if str(winreg.QueryValueEx(k, "gameName")[0]).strip().casefold() not in names:
                                    continue
                                value = winreg.QueryValueEx(k, "path")[0]
                                if isinstance(value, str): registered.append(Path(value))
                        except OSError:
                            pass
            except OSError:
                pass
    for key in ("ProgramFiles", "ProgramFiles(x86)"):
        if (p := os.environ.get(key)):
            p = Path(p)
            steam.append(p/"Steam")
            gog_roots.extend((p/"GOG Galaxy/Games", p/"GOG Games"))
    gog_roots.append(Path(os.environ.get("SystemDrive", "C:") + "/GOG Games"))
    return steam, gog_roots, registered


def _gog_title(folder, names):
    # Only inspect install metadata immediately inside an expected local folder,
    # never the Galaxy database or credentials/configuration in the user profile.
    import json
    if not _plain(folder, True):
        return False
    try:
        for i, p in enumerate(folder.iterdir()):
            if i >= 20000:
                return False
            match = re.fullmatch(r"goggame-(\d{1,20})\.info", p.name, re.I)
            if not match:
                continue
            try:
                doc = json.loads(_metadata(p, 256*1024))
                if (isinstance(doc, dict) and str(doc.get("gameId")) == match[1]
                        and str(doc.get("name", "")).strip().casefold() in names):
                    return True
            except (OSError, ValueError, RecursionError):
                continue
    except OSError:
        pass
    return False


def discover(recipe=DEFAULT_RECIPE, *, steam_roots=None, gog_roots=None):
    """Return unique (store, asset folder) entries. Never contacts a store.

    Supplying either roots argument disables ambient registry/default discovery;
    tests can inject synthetic Steam/GOG library roots independently.
    """
    if steam_roots is None and gog_roots is None:
        steam_roots, gog_roots, registered = _system_roots(recipe)
    else:
        registered = ()
    result = dict(_dedup_key_items(_steam(recipe, steam_roots or ())))
    if recipe.catalog_id=="pm:stardewvalleymainline.zip":
        return list(result.values())
    names = {n.casefold() for n in recipe.source_names}
    folders = list(registered)
    for base in map(Path, gog_roots or ()):
        for name in recipe.source_names:
            if not _component(name):
                continue
            f = base / name
            if _gog_title(f, names):
                folders.append(f)
    for f in folders:
        # GOG Linux installers frequently place actual game data one level below.
        for p in (f, f/"game"):
            if source_matches(p, recipe):
                result.setdefault(os.path.normcase(str(p)), ("GOG", p))
                break
    return list(result.values())


def _dedup_key_items(candidates):
    for label, p in candidates:
        yield os.path.normcase(str(p)), (label, p)



def steam_candidates(roots, recipe=DEFAULT_RECIPE):
    """Legacy helper: paths only, no default registry roots."""
    return [p for _, p in _steam(recipe, roots)]
