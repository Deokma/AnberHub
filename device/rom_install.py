"""Install user-authorized ROM files without invoking emulators.

Archives are verified/extracted in private staging using the port installer's
bounded readers. Only descriptors and ROM suffixes registered for a platform
are published. Publication never replaces existing files.
"""
import contextlib
import errno
import hashlib
import os
import pathlib
import re
import secrets
import shlex
import shutil
import stat
import tempfile
import time

import systems
from systems import MAX_ROM_ARCHIVE

Path = pathlib.Path
MAX_ROM_FILES = 8
MAX_LIST_ROM_FILES = 4096
MAX_DESCRIPTOR = 1024 * 1024
_CHUNK = 1024 * 1024
_ARCHIVES = {".zip", ".7z", ".rar"}
_DESCRIPTORS = {".cue", ".gdi", ".m3u", ".scummvm"}
_LINK_UNSUPPORTED = {errno.EPERM, errno.EACCES, errno.EXDEV, errno.ENOSYS,
                     errno.EINVAL, errno.EOPNOTSUPP, errno.EMLINK,
                     getattr(errno, "ENOTSUP", errno.EOPNOTSUPP)}
_RESERVED = re.compile(r"^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", re.I)


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _safe_name(name):
    _require(isinstance(name, str) and 0 < len(name.encode("utf-8", errors="surrogatepass")) <= 240
             and not name.startswith(".") and not name.endswith((" ", "."))
             and not any(ch in name for ch in '/\\:<>"|?*')
             and not any(ord(ch) < 32 or ord(ch) == 127 or 0xD800 <= ord(ch) <= 0xDFFF for ch in name)
             and not _RESERVED.match(name), "Unsafe ROM file")
    return name


@contextlib.contextmanager
def _open_regular(path=None, *, dir_fd=None, name=None):
    if name is None:
        name = path
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    try:
        fd = os.open(name, flags, dir_fd=dir_fd)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise ValueError("Unsafe ROM file") from None
        raise
    try:
        st = os.fstat(fd)
        _require(stat.S_ISREG(st.st_mode), "Unsafe ROM file")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            yield handle, st
    finally:
        os.close(fd)


def _size_ok(size, spec):
    _require(0 < size <= min(MAX_ROM_ARCHIVE, spec.get("max_size_mb", MAX_ROM_ARCHIVE // 1024**2) * 1024**2),
             "ROM file too large for system")


def _archive_magic(head):
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        return ".zip"
    if head.startswith(b"7z\xbc\xaf\x27\x1c"):
        return ".7z"
    if head.startswith(b"Rar!\x1a\x07"):
        return ".rar"
    return None


def _check_data(head, suffix):
    magic = _archive_magic(head)
    if suffix in _ARCHIVES or suffix == ".pk3":
        _require(magic == (".zip" if suffix == ".pk3" else suffix),
                 "Unsupported ROM extension")
    else:
        # A failed HTTP page must not be installed as a raw ROM.
        clean = head.lstrip().lower()
        _require(not clean.startswith((b"<!doctype html", b"<html", b"<head")), "Unsupported ROM extension")
        _require(magic is None, "Unsupported ROM extension")


def _archive_members(path, stage, suffix):
    # Lazy import: store_install imports the ROM subsystem only on ROM actions.
    from store_install import extract_custom, core
    import archive_reader
    dest = stage / "contents"
    dest.mkdir()
    if suffix == ".zip":
        extract_custom(path, dest)
    else:
        archive_reader.unpack_bounded(path, dest, safe_component=core.safe_component,
                                      max_files=core.MAX_FILES, max_bytes=MAX_ROM_ARCHIVE)
    return dest


def _archive_candidates(dest, spec):
    items = []
    raw_exts = set(spec["extensions"]) - set(spec["archive_extensions"])
    # Do not recursively unpack nested archives even if registered.
    for base, directories, files in os.walk(dest, followlinks=False):
        for directory in directories:
            st = (Path(base) / directory).lstat()
            _require(stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode),
                     "Unsafe ROM file")
        for filename in files:
            path = Path(base) / filename
            st = path.lstat()
            _require(stat.S_ISREG(st.st_mode) and not stat.S_ISLNK(st.st_mode), "Unsafe ROM file")
            suffix = systems.extension(filename, raw_exts)
            if suffix is None or suffix in _ARCHIVES or suffix == ".pk3":
                # Nested compressed containers are never opened recursively.
                # Doom PK3 and arcade sets are supported as direct downloads.
                continue
            _safe_name(filename)
            _size_ok(st.st_size, spec)
            with _open_regular(path) as (handle, _):
                _check_data(handle.read(256), suffix)
            items.append((filename, path, st.st_size, suffix))
            _require(len(items) <= MAX_ROM_FILES, "Too many ROM files in archive")
    _require(bool(items), "No matching ROM files in archive")
    return sorted(items, key=lambda item: item[0].casefold())


def _digest(handle):
    digest = hashlib.sha256()
    for block in iter(lambda: handle.read(_CHUNK), b""):
        digest.update(block)
    return digest.digest()


def _case_match(fd, name):
    found = [entry for entry in systems.scan_names(fd) if entry.casefold() == name.casefold()]
    _require(len(found) <= 1, "ROM file already exists")
    return found[0] if found else None


def _descriptor_refs(handle, suffix):
    st = os.fstat(handle.fileno())
    _require(st.st_size <= MAX_DESCRIPTOR, "Unsafe ROM descriptor")
    handle.seek(0)
    try:
        raw = handle.read(MAX_DESCRIPTOR + 1)
        _require(len(raw) <= MAX_DESCRIPTOR, "Unsafe ROM descriptor")
        body = raw.decode("utf-8-sig")
    except UnicodeError:
        raise ValueError("Unsafe ROM descriptor") from None
    expected = hashlib.sha256(raw).digest()
    _require(not any(ord(ch) < 32 and ch not in "\r\n\t" for ch in body)
             and "\\" not in body, "Unsafe ROM descriptor")
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    refs = []
    if suffix == ".cue":
        for line in lines:
            if re.match(r"FILE(?:\s|$)", line, re.I):
                match = re.fullmatch(r'FILE\s+(?:"([^"]+)"|(\S+))\s+([A-Za-z0-9_]+)', line, re.I)
                _require(match is not None, "Unsafe ROM descriptor")
                refs.append(match.group(1) or match.group(2))
    elif suffix == ".gdi":
        _require(bool(lines) and re.fullmatch(r"[1-9][0-9]{0,2}", lines[0]) is not None,
                 "Unsafe ROM descriptor")
        _require(int(lines[0]) == len(lines) - 1, "Unsafe ROM descriptor")
        for line in lines[1:]:
            try:
                fields = shlex.split(line)
            except ValueError:
                raise ValueError("Unsafe ROM descriptor") from None
            _require(len(fields) == 6 and all(field.isdecimal() for field in fields[:4] + fields[5:]),
                     "Unsafe ROM descriptor")
            refs.append(fields[4])
    elif suffix == ".m3u":
        refs = [line for line in lines if not line.startswith("#")]
    elif suffix == ".scummvm":
        # A launcher identifier only, never an arbitrary path or settings file.
        _require(len(lines) == 1 and re.fullmatch(r"[A-Za-z0-9_-]+(?::[A-Za-z0-9_.-]+)?", lines[0]),
                 "Unsafe ROM descriptor")
        return [], expected
    _require(1 <= len(refs) <= MAX_ROM_FILES, "Unsafe ROM descriptor")
    return refs, expected


def _check_descriptors(items, handles, spec, fd):
    # Flatten archives only when their descriptors refer to same-directory
    # basenames. Never permit a cue/playlist to read saves, arbitrary paths,
    # links, URLs, or external directory trees.
    names = {item[0].casefold(): item[0] for item in items}
    direct_exts = set(spec["extensions"]) - set(spec["archive_extensions"]) - _ARCHIVES
    verified = {}
    for name, _, _, suffix in items:
        if suffix not in _DESCRIPTORS:
            continue
        refs, expected = _descriptor_refs(handles[name], suffix)
        verified[name] = expected
        for ref in refs:
            try:
                _safe_name(ref)
            except ValueError:
                raise ValueError("Unsafe ROM descriptor") from None
            ref_ext = systems.extension(ref, direct_exts)
            _require(ref_ext is not None and ref_ext not in (".m3u", ".scummvm")
                     and ref.casefold() != name.casefold()
                     and (suffix == ".m3u" or ref_ext not in _DESCRIPTORS),
                     "Unsafe ROM descriptor")
            existing = names.get(ref.casefold())
            if existing is not None:
                _require(existing == ref, "Unsafe ROM descriptor")
            else:
                found = _case_match(fd, ref)
                _require(found == ref, "Unsafe ROM descriptor")
                with _open_regular(dir_fd=fd, name=found) as (_, st):
                    _size_ok(st.st_size, spec)
    return verified


def _same_inode(st, other):
    return st.st_dev == other.st_dev and st.st_ino == other.st_ino


def _unlink_own(fd, name, st):
    try:
        now = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if stat.S_ISREG(now.st_mode) and _same_inode(now, st):
            os.unlink(name, dir_fd=fd)
    except FileNotFoundError:
        pass
    except OSError:
        # Never try a broader cleanup path.
        pass


def _temporary(fd):
    for _ in range(16):
        name = ".anberhub-rom-" + secrets.token_hex(12)
        try:
            handle = os.open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                             0o644, dir_fd=fd)
            return name, handle
        except FileExistsError:
            continue
    raise ValueError("ROM copy verification failed")


def _copy_verified(fd, target_fd, source_handle, size, expected):
    digest = hashlib.sha256()
    total = 0
    source_handle.seek(0)
    with os.fdopen(target_fd, "wb", closefd=False) as out:
        while True:
            block = source_handle.read(_CHUNK)
            if not block:
                break
            total += len(block)
            _require(total <= size, "ROM copy verification failed")
            digest.update(block)
            out.write(block)
        out.flush()
        os.fsync(out.fileno())
    _require(total == size and digest.digest() == expected, "ROM copy verification failed")
    _require(os.fstat(target_fd).st_size == size, "ROM copy verification failed")
    os.lseek(target_fd, 0, os.SEEK_SET)
    with os.fdopen(target_fd, "rb", closefd=False) as inp:
        _require(_digest(inp) == expected, "ROM copy verification failed")


def _install_items(items, app, system_id, spec, status, *, stable_handles=None,
                   archive_digest=None):
    names = [name.casefold() for name, _, _, _ in items]
    _require(len(set(names)) == len(names), "ROM file already exists")
    _require(sum(size for _, _, size, _ in items) <= MAX_ROM_ARCHIVE, "ROM file too large for system")
    # Open and retain each validated source inode before examining descriptors,
    # hashing, or publishing. A path swap cannot substitute a different file.
    handles = dict(stable_handles or {})
    with contextlib.ExitStack() as stack:
        for name, path, size, suffix in items:
            if name not in handles:
                source, _ = stack.enter_context(_open_regular(path))
                handles[name] = source
            source = handles[name]
            _require(os.fstat(source.fileno()).st_size == size, "ROM copy verification failed")
            source.seek(0)
            _check_data(source.read(256), suffix)
        return _publish_items(items, handles, app, system_id, spec, status, archive_digest)


def _publish_items(items, handles, app, system_id, spec, status, archive_digest):
    # Resolve and create only the platform-specific folder after all archive
    # path/extension checks have succeeded.
    target, _ = systems.rom_target(app, system_id, create=True)
    with systems.open_directory(target) as fd:
        descriptor_hashes = _check_descriptors(items, handles, spec, fd)
        pending = []
        total = sum(size for _, _, size, _ in items)
        # Preflight every conflict before publishing any file. Digests only
        # verify local identity and copy integrity, not a game's provenance.
        for name, path, size, suffix in items:
            source = handles[name]
            before = os.fstat(source.fileno())
            _require(before.st_size == size, "ROM copy verification failed")
            source.seek(0)
            expected = _digest(source)
            after = os.fstat(source.fileno())
            _require((before.st_size, before.st_mtime_ns, before.st_ctime_ns) ==
                     (after.st_size, after.st_mtime_ns, after.st_ctime_ns),
                     "ROM copy verification failed")
            _require(descriptor_hashes.get(name, expected) == expected
                     and (archive_digest is None or archive_digest == expected),
                     "ROM copy verification failed")
            found = _case_match(fd, name)
            if found:
                with _open_regular(dir_fd=fd, name=found) as (existing, st):
                    _require(found == name and st.st_size == size and _digest(existing) == expected,
                             "ROM file already exists")
            else:
                pending.append((name, path, size, expected))
        needed = sum(row[2] for row in pending)
        if pending:
            _require(shutil.disk_usage(target).free >= needed + max((row[2] for row in pending), default=0) + 8*1024**2,
                     "Not enough space on SD card")
        copied = total - needed
        status.write("installing", f"Installing ROM files {copied*100//max(1,total)}%")
        published = []
        # Hold an fd for each newly published file until the transaction
        # completes so only our own unchanged inode may be removed on error.
        try:
            for name, path, size, expected in pending:
                _require(_case_match(fd, name) is None, "ROM file already exists")
                tmp, tmp_fd = _temporary(fd)
                tmp_st = os.fstat(tmp_fd)
                try:
                    source = handles[name]
                    _require(os.fstat(source.fileno()).st_size == size, "ROM copy verification failed")
                    _copy_verified(fd, tmp_fd, source, size, expected)
                    try:
                        os.link(tmp, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
                    except FileExistsError:
                        raise ValueError("ROM file already exists") from None
                    except OSError as exc:
                        if exc.errno not in _LINK_UNSUPPORTED:
                            raise
                        # FAT/exFAT have no hard links. Reserve the final name
                        # exclusively and remove only our own file if copying fails.
                        try:
                            final_fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                                               | os.O_CLOEXEC, 0o644, dir_fd=fd)
                        except FileExistsError:
                            raise ValueError("ROM file already exists") from None
                        final_st = os.fstat(final_fd)
                        published.append((name, final_fd, final_st))
                        with os.fdopen(tmp_fd, "rb", closefd=False) as source:
                            _copy_verified(fd, final_fd, source, size, expected)
                    else:
                        # Keep a duplicate of the staging inode open and ensure
                        # publication still names our inode, even during rollback.
                        published.append((name, os.dup(tmp_fd), tmp_st))
                    _require(_case_match(fd, name) == name, "ROM file already exists")
                    now = os.stat(name, dir_fd=fd, follow_symlinks=False)
                    _require(stat.S_ISREG(now.st_mode) and _same_inode(now, published[-1][2]),
                             "ROM copy verification failed")
                    copied += size
                    status.write("installing", f"Installing ROM files {copied*100//max(1,total)}%")
                finally:
                    _unlink_own(fd, tmp, tmp_st)
                    os.close(tmp_fd)
        except BaseException:
            for name, _, own in reversed(published):
                _unlink_own(fd, name, own)
            raise
        finally:
            for _, handle, _ in published:
                os.close(handle)
    status.write("complete", f"Installed {len(items)} ROM file(s)")
    return [item[0] for item in items]


def rom_install(path, app, system_id, status, *, filename=None):
    """Install a verified download/local file by its explicit safe basename."""
    path = Path(path)
    rows = systems.load_systems(app)
    _require(isinstance(system_id, str) and system_id in rows, "Unknown system")
    spec = rows[system_id]
    name = _safe_name(path.name if filename is None else filename)
    suffix = systems.extension(name, spec["extensions"])
    _require(suffix is not None, "Unsupported ROM extension")
    status.write("checking", "Checking ROM file")
    with _open_regular(path) as (handle, st):
        size = st.st_size
        _require(0 < size <= MAX_ROM_ARCHIVE, "ROM file too large for system")
        _check_data(handle.read(256), suffix)
        # Pass an already-open stable inode to archive readers on Linux.
        stable = Path(f"/proc/self/fd/{handle.fileno()}")
        archive = stable if stable.exists() else path
        if suffix in spec["archive_extensions"] or suffix in _ARCHIVES or suffix == ".pk3":
            verified_archive = None
            if suffix not in spec["archive_extensions"]:
                # Preserve only the same bytes whose archive structure was
                # inspected, even if a writer modifies the open inode in place.
                _size_ok(size, spec)
                handle.seek(0)
                verified_archive = _digest(handle)
            with tempfile.TemporaryDirectory(prefix=".rom-stage-", dir=Path(app)) as directory:
                dest = _archive_members(archive, Path(directory), ".zip" if suffix == ".pk3" else suffix)
                if suffix in spec["archive_extensions"]:
                    items = _archive_candidates(dest, spec)
                    return _install_items(items, app, system_id, spec, status)
                # Arcade cores need original compressed ROM sets. Decode once
                # solely to check paths, CRCs, size and member types; never publish
                # the individual files or recursively unpack nested members.
                _require(any(p.is_file() for p in dest.rglob("*")), "No matching ROM files in archive")
                _size_ok(size, spec)
                return _install_items([(name, path, size, suffix)], app, system_id, spec, status,
                                      stable_handles={name: handle}, archive_digest=verified_archive)
        _size_ok(size, spec)
        return _install_items([(name, path, size, suffix)], app, system_id, spec, status,
                              stable_handles={name: handle})


def list_roms(app, system_id):
    rows = systems.load_systems(app)
    _require(isinstance(system_id, str) and system_id in rows, "Unknown system")
    spec = rows[system_id]
    
    # Get current target path
    target, _ = systems.rom_target(app, system_id, create=False)
    allowed = set(spec["extensions"]) - set(spec["archive_extensions"])
    result = []
    
    # First, check current target
    try:
        with systems.open_directory(target) as fd:
            for name in systems.scan_names(fd):
                if systems.extension(name, allowed) is None:
                    continue
                try:
                    _safe_name(name)
                    st = os.stat(name, dir_fd=fd, follow_symlinks=False)
                except (ValueError, FileNotFoundError):
                    continue
                if stat.S_ISREG(st.st_mode):
                    result.append((name, st.st_size, str(target)))  # Add path info
                    _require(len(result) <= MAX_LIST_ROM_FILES, "Too many ROM files")
    except FileNotFoundError:
        # Target doesn't exist yet
        pass
    except OSError:
        raise ValueError("Unsafe ROM folder") from None
    
    # Check for legacy /roms path if current target is not a good muOS path
    good_paths = ["/mnt/mmc/ROMS", "/mnt/mmc/roms", "/mnt/sdcard/ROMS", "/mnt/sdcard/roms"]
    is_good_path = any(str(target).startswith(path) for path in good_paths)
    
    if not is_good_path:
        legacy_path = Path("/roms") / system_id
        if legacy_path.exists() and legacy_path.is_dir():
            try:
                with systems.open_directory(legacy_path) as fd:
                    for name in systems.scan_names(fd):
                        if systems.extension(name, allowed) is None:
                            continue
                        try:
                            _safe_name(name)
                            st = os.stat(name, dir_fd=fd, follow_symlinks=False)
                        except (ValueError, FileNotFoundError):
                            continue
                        if stat.S_ISREG(st.st_mode):
                            # Check if file already in result (from target)
                            already_exists = any(r[0] == name for r in result)
                            if not already_exists:
                                result.append((name, st.st_size, str(legacy_path)))  # Add path info
                                _require(len(result) <= MAX_LIST_ROM_FILES, "Too many ROM files")
            except (FileNotFoundError, OSError):
                # Legacy path not accessible
                pass
    
    # Sort by filename case-insensitively
    return sorted(result, key=lambda item: (item[0].casefold(), item[0]))


def delete_rom(app, system_id, filename):
    """Delete exactly one user-confirmed listed ROM, never a directory/link."""
    rows = systems.load_systems(app)
    _require(isinstance(system_id, str) and system_id in rows, "Unknown system")
    spec = rows[system_id]
    _safe_name(filename)
    allowed = set(spec["extensions"]) - set(spec["archive_extensions"])
    _require(systems.extension(filename, allowed) is not None, "Unsupported ROM extension")
    target, _ = systems.rom_target(app, system_id, create=False)
    try:
        with systems.open_directory(target) as fd:
            _require(_case_match(fd, filename) == filename, "ROM folder not found")
            with _open_regular(dir_fd=fd, name=filename) as (_, opened):
                now = os.stat(filename, dir_fd=fd, follow_symlinks=False)
                _require(stat.S_ISREG(now.st_mode) and _same_inode(now, opened), "Unsafe ROM file")
                os.unlink(filename, dir_fd=fd)
    except FileNotFoundError:
        raise ValueError("ROM folder not found") from None


def migrate_legacy_roms(app, system_id, status=None):
    """Migrate ROMs from legacy /roms/<id> to /mnt/mmc/ROMS/<id> if needed.
    
    Args:
        app: Application directory path
        system_id: System ID to check for migration
        status: Optional status callback for progress updates
    
    Returns:
        List of migrated filenames
    """
    rows = systems.load_systems(app)
    _require(isinstance(system_id, str) and system_id in rows, "Unknown system")
    
    # Get current target (should be muOS path)
    current_target, current_fallback = systems.rom_target(app, system_id, create=False)
    
    # Check if we're already using a good path
    good_paths = ["/mnt/mmc/ROMS", "/mnt/mmc/roms", "/mnt/sdcard/ROMS", "/mnt/sdcard/roms"]
    is_good_path = any(str(current_target).startswith(path) for path in good_paths)
    
    if is_good_path:
        return []  # Already using a good path
    
    # Check for legacy /roms path
    legacy_path = Path("/roms") / system_id
    if not legacy_path.exists() or not legacy_path.is_dir():
        return []
    
    # Get list of ROMs in legacy directory
    spec = rows[system_id]
    allowed = set(spec["extensions"]) - set(spec["archive_extensions"])
    legacy_files = []
    
    try:
        with systems.open_directory(legacy_path) as fd:
            for name in systems.scan_names(fd):
                if systems.extension(name, allowed) is None:
                    continue
                try:
                    _safe_name(name)
                    st = os.stat(name, dir_fd=fd, follow_symlinks=False)
                except (ValueError, FileNotFoundError):
                    continue
                if stat.S_ISREG(st.st_mode):
                    legacy_files.append((name, st.st_size))
    except (FileNotFoundError, OSError):
        return []
    
    if not legacy_files:
        return []
    
    # Ensure current target exists
    if status:
        status.write("checking", f"Migrating {len(legacy_files)} ROM(s) from legacy location")
    
    target, fallback = systems.rom_target(app, system_id, create=True)
    migrated = []
    
    try:
        with systems.open_directory(target) as target_fd:
            for filename, size in legacy_files:
                # Check if file already exists in target
                found = _case_match(target_fd, filename)
                if found:
                    # File already exists in target, skip
                    continue
                
                # Try to move file from legacy location
                try:
                    with _open_regular(dir_fd=None, name=legacy_path / filename) as (src_handle, src_st):
                        # Verify file integrity
                        src_handle.seek(0)
                        expected = _digest(src_handle)
                        
                        # Create temporary file in target
                        tmp_name, tmp_fd = _temporary(target_fd)
                        tmp_st = os.fstat(tmp_fd)
                        
                        try:
                            # Copy file
                            src_handle.seek(0)
                            _copy_verified(target_fd, tmp_fd, src_handle, size, expected)
                            
                            # Link or move to final location
                            try:
                                os.link(tmp_name, filename, src_dir_fd=target_fd, dst_dir_fd=target_fd, follow_symlinks=False)
                            except OSError as exc:
                                if exc.errno not in _LINK_UNSUPPORTED:
                                    raise
                                # FAT/exFAT - create new file
                                final_fd = os.open(filename, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                                                   | os.O_CLOEXEC, 0o644, dir_fd=target_fd)
                                final_st = os.fstat(final_fd)
                                with os.fdopen(tmp_fd, "rb", closefd=False) as source:
                                    _copy_verified(target_fd, final_fd, source, size, expected)
                                os.close(final_fd)
                            
                            # Verify file was created
                            now = os.stat(filename, dir_fd=target_fd, follow_symlinks=False)
                            _require(stat.S_ISREG(now.st_mode), "Migration failed")
                            
                            # Remove from legacy location
                            try:
                                os.unlink(str(legacy_path / filename))
                            except OSError:
                                # If we can't remove, at least we copied it
                                pass
                            
                            migrated.append(filename)
                            
                            if status and len(migrated) % 5 == 0:
                                status.write("checking", f"Migrated {len(migrated)}/{len(legacy_files)} ROMs")
                            
                        finally:
                            _unlink_own(target_fd, tmp_name, tmp_st)
                            os.close(tmp_fd)
                            
                except (OSError, ValueError) as e:
                    # Skip this file but continue with others
                    continue
    
    except (OSError, ValueError):
        # Migration failed, but that's OK
        pass
    
    if status and migrated:
        status.write("checking", f"Migrated {len(migrated)} ROM(s) to new location")
    
    return migrated


def check_and_migrate_all_systems(app, status=None):
    """Check all systems for legacy ROMs and migrate if possible."""
    rows = systems.load_systems(app)
    total_migrated = 0
    
    for system_id in rows:
        migrated = migrate_legacy_roms(app, system_id, status)
        total_migrated += len(migrated)
    
    return total_migrated
