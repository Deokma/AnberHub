"""ROM platform metadata and symlink-safe target discovery.

No emulator execution and no network I/O. Only single-component platform
directories are admitted; the application-local override cannot add systems
or introduce file types beyond those in the built-in registry.
"""
import contextlib
import copy
import json
import os
import re
import stat
from pathlib import Path

MAX_REGISTRY_BYTES = 64 * 1024
MAX_SCAN_ENTRIES = 16384
MAX_ROM_ARCHIVE = 8 * 1024**3
ROOT_CANDIDATES = (
    "/mnt/mmc/ROMS", "/mnt/mmc/roms", "/mnt/sdcard/ROMS",
    "/mnt/sdcard/roms", "/roms", "~/roms", "~/ROMS", "/userdata/roms",
)
_FIELDS = {"id", "name", "folder_candidates", "extensions",
           "archive_extensions", "emulator_hint", "max_size_mb", "aliases", "launch"}
_REQUIRED = _FIELDS - {"max_size_mb", "aliases", "launch"}
_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}\Z")
_EXT = re.compile(r"\.[a-z0-9]{1,12}(?:\.[a-z0-9]{1,12})?\Z")
_FOLDER = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,63}\Z")
_EXCLUDED = {"save", "saves", "savestate", "savestates", "save states",
             "states", "bios", "ports", "system", "cache", "config"}
_ERR = "Invalid systems registry"


def _require(ok, reason=_ERR):
    if not ok:
        raise ValueError(reason)


def _label(value, limit):
    return (isinstance(value, str) and 0 < len(value) <= limit
            and all(ord(ch) >= 32 and ord(ch) != 127 for ch in value))


def extension(name, extensions):
    """Match the longest allowed suffix, including '.p8.png'."""
    if not isinstance(name, str):
        return None
    folded = name.casefold()
    return next((suffix for suffix in sorted(extensions, key=len, reverse=True)
                 if folded.endswith(suffix) and len(name) > len(suffix)), None)


def _folder_component(name):
    return (isinstance(name, str) and _FOLDER.fullmatch(name) is not None
            and not name.endswith((".", " ")) and ".." not in name
            and name.casefold() not in _EXCLUDED)


def _validate(row, base=None):
    _require(isinstance(row, dict) and set(row) <= _FIELDS)
    _require(isinstance(row.get("id"), str) and _ID.fullmatch(row["id"]))
    if base is not None:
        _require(row["id"] == base["id"])
        row = {**base, **row}
    _require(_REQUIRED <= set(row))
    _require(_label(row["name"], 80) and _label(row["emulator_hint"], 120))
    aliases = row.get("aliases", [])
    _require(isinstance(aliases, list) and len(aliases) <= 16
             and all(isinstance(alias, str) and _ID.fullmatch(alias) for alias in aliases)
             and len(set(aliases)) == len(aliases))
    if base is not None:
        _require(aliases == base.get("aliases", []))
    dirs = row["folder_candidates"]
    _require(isinstance(dirs, list) and 1 <= len(dirs) <= 8
             and all(_folder_component(name) for name in dirs)
             and len({name.casefold() for name in dirs}) == len(dirs))
    for key in ("extensions", "archive_extensions"):
        items = row[key]
        _require(isinstance(items, list) and len(items) <= 32
                 and all(isinstance(ext, str) and _EXT.fullmatch(ext) for ext in items)
                 and len(set(items)) == len(items))
    _require(bool(row["extensions"]) and set(row["archive_extensions"]) <= set(row["extensions"]))
    _require(set(row["archive_extensions"]) <= {".zip", ".7z", ".rar"})
    if base is not None:
        _require(set(row["extensions"]) <= set(base["extensions"]))
        _require(set(row["archive_extensions"]) <= set(base["archive_extensions"]))
        # A local edit may remove accepted kinds, never reinterpret an archive
        # type as unvalidated data or turn an ordinary ROM into an archive.
        _require(set(row["archive_extensions"]) ==
                 set(row["extensions"]) & set(base["archive_extensions"]))
    maximum = row.get("max_size_mb", MAX_ROM_ARCHIVE // 1024**2)
    _require(type(maximum) is int and 1 <= maximum <= MAX_ROM_ARCHIVE // 1024**2)
    if base is not None:
        _require(maximum <= base.get("max_size_mb", MAX_ROM_ARCHIVE // 1024**2))
    # Validate launch configuration if present
    launch = row.get("launch")
    if launch is not None:
        _require(isinstance(launch, dict), "Invalid launch configuration")
        _require("emulator" in launch and isinstance(launch["emulator"], str) and _label(launch["emulator"], 120), "Invalid emulator in launch configuration")
        if launch.get("core"):
            _require(isinstance(launch["core"], str) and _label(launch["core"], 120), "Invalid core in launch configuration")
    return copy.deepcopy(row)


def _unique_pairs(pairs):
    out = {}
    for key, value in pairs:
        _require(key not in out)
        out[key] = value
    return out


def _decode(data):
    _require(len(data) <= MAX_REGISTRY_BYTES)
    try:
        obj = json.loads(data, object_pairs_hook=_unique_pairs)
    except (ValueError, UnicodeError, RecursionError):
        raise ValueError(_ERR) from None
    _require(isinstance(obj, dict) and set(obj) == {"systems"}
             and isinstance(obj["systems"], list) and len(obj["systems"]) <= 64)
    return obj["systems"]


def _validate_unique_folders(rows):
    used = set()
    for row in rows.values():
        for name in row["folder_candidates"]:
            key = name.casefold()
            _require(key not in used)
            used.add(key)


def _builtin():
    # Path(__file__) works for the development tree. Zipimport's get_data
    # works for the same file when embedded inside the packaged Python zipapp.
    path = os.path.join(os.path.dirname(__file__), "systems.json")
    try:
        loader = globals().get("__loader__")
        data = loader.get_data(path) if hasattr(loader, "get_data") else Path(path).read_bytes()
    except OSError:
        raise ValueError(_ERR) from None
    rows = {}
    for raw in _decode(data):
        row = _validate(raw)
        _require(row["id"] not in rows)
        rows[row["id"]] = row
    _require(bool(rows))
    _validate_unique_folders(rows)
    return rows


def _system_aliases(rows):
    aliases = {}
    for canonical, row in rows.items():
        for alias in row.get("aliases", []):
            _require(alias not in rows and alias not in aliases)
            aliases[alias] = canonical
    return aliases


SYSTEMS = _builtin()
SYSTEM_ALIASES = _system_aliases(SYSTEMS)


def _absolute(path):
    path = Path(path)
    if not path.is_absolute():
        path = Path.cwd() / path
    _require(".." not in path.parts, "Unsafe ROM folder")
    return path


@contextlib.contextmanager
def open_directory(path):
    """Open each component without following symlinks, retaining the dirfd."""
    path = _absolute(path)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open(path.anchor, flags)
    try:
        for component in path.parts[1:]:
            nextfd = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = nextfd
        yield fd
    finally:
        os.close(fd)


def _exists_directory(path):
    try:
        with open_directory(path):
            return True
    except FileNotFoundError:
        return False
    except OSError:
        raise ValueError("Unsafe ROM folder") from None


def load_systems(app=None):
    """Return built-ins merged with an optional, bounded local systems.json.

    Overrides may be partial rows with a known id, not a way to add paths,
    executable types or relax the built-in size/archive limits.
    """
    rows = copy.deepcopy(SYSTEMS)
    if app is None:
        return rows
    try:
        with open_directory(app) as directory:
            try:
                fd = os.open("systems.json", os.O_RDONLY | os.O_NOFOLLOW
                             | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=directory)
            except FileNotFoundError:
                return rows
            with os.fdopen(fd, "rb") as handle:
                st = os.fstat(handle.fileno())
                _require(stat.S_ISREG(st.st_mode) and st.st_size <= MAX_REGISTRY_BYTES)
                data = handle.read(MAX_REGISTRY_BYTES + 1)
    except FileNotFoundError:
        raise ValueError("ROM folder not found") from None
    except OSError:
        raise ValueError(_ERR) from None
    seen = set()
    for raw in _decode(data):
        _require(isinstance(raw, dict) and isinstance(raw.get("id"), str))
        key = raw["id"]
        _require(key in rows and key not in seen)
        seen.add(key)
        rows[key] = _validate(raw, rows[key])
    _validate_unique_folders(rows)
    return rows


def scan_names(fd):
    """Bound even directory enumeration on large or malformed storage roots."""
    names = []
    with os.scandir(fd) as entries:
        for entry in entries:
            _require(len(names) < MAX_SCAN_ENTRIES, "Too many ROM files")
            names.append(entry.name)
    return names


def _child_path(parent, names, create=False):
    """Case-insensitively find the first existing platform candidate."""
    if not _exists_directory(parent):
        return parent / names[0]
    with open_directory(parent) as fd:
        children = scan_names(fd)
        for name in names:
            found = [child for child in children if child.casefold() == name.casefold()]
            _require(len(found) <= 1, "Ambiguous ROM folder")
            if found:
                target = parent / found[0]
                _require(_exists_directory(target), "Unsafe ROM folder")
                return target
        target = parent / names[0]
        if create:
            try:
                os.mkdir(names[0], mode=0o755, dir_fd=fd)
            except FileExistsError:
                # A concurrent creation must still be a plain directory.
                pass
            _require(_exists_directory(target), "Unsafe ROM folder")
        return target


def rom_root(app, create=False):
    app = _absolute(app)
    _require(_exists_directory(app), "ROM folder not found")
    explicit = os.environ.get("ANBERHUB_ROMS")
    if explicit:
        path = Path(explicit).expanduser()
        _require(path.is_absolute() and path != Path(path.anchor) and path != app
                 and not any(part.casefold() in _EXCLUDED for part in path.parts[1:]),
                 "Unsafe ROM folder")
        _require(_exists_directory(path), "ROM folder not found")
        return path, False
    for candidate in ROOT_CANDIDATES:
        path = Path(candidate).expanduser()
        try:
            if _exists_directory(path):
                return path, False
        except ValueError:
            # Firmware aliases may be links; never use them as a write target.
            continue
    return _child_path(app, ["roms"], create), True


def rom_target(app, system_id, create=False):
    rows = load_systems(app)
    _require(isinstance(system_id, str) and system_id in rows, "Unknown system")
    root, fallback = rom_root(app, create=create)
    target = _child_path(root, rows[system_id]["folder_candidates"], create)
    return target, fallback
