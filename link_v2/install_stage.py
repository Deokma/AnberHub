"""Stage a verified official PortMaster ZIP into an existing autoinstall folder.

This does not install, extract, execute or modify the console's running software.
The selected SD path or already authenticated SFTP storage alias is the trust
boundary. Source catalog eligibility mirrors device/AnberHub.sh and the legacy
src/main.cpp installable() rules. Only a verified temporary ZIP is published,
and an existing destination is never overwritten.
"""
from dataclasses import dataclass
import ctypes
import errno
import hashlib
import os
from pathlib import Path
import posixpath
import stat
import sys
import tempfile
import uuid

from link import store_discovery, transport
from link_v2.packages import package_from

_MAX_LEGACY_SIZE = 4 * 1024**3
_TEMP_PREFIX = ".anberhub-install-"
_BLOCK = transport.BLOCK


@dataclass(frozen=True)
class StageResult:
    destination: str
    already_present: bool


def package_for_install(entry):
    """Return a validated Package, or raise without any device write."""
    try:
        pkg = package_from(entry)
        if (entry.get("source") != "PortMaster" or
                entry.get("compatible") != "RG40XX H / muOS" or
                pkg is None or pkg.size > _MAX_LEGACY_SIZE or
                pkg.id != "pm:" + pkg.name.lower()):
            raise ValueError("Not an eligible official PortMaster package")
        transport._component(pkg.name)
        return pkg
    except (AttributeError, KeyError, TypeError) as err:
        raise ValueError("Invalid catalog package") from err


def installable(entry):
    try:
        package_for_install(entry)
        return True
    except ValueError:
        return False


def _sd_child(parent, name):
    matches = [p for p in parent.iterdir() if transport._key(p.name) == transport._key(name)]
    if len(matches) > 1:
        raise ValueError("Ambiguous SD path: " + str(parent / name))
    if not matches:
        return None
    if not store_discovery._plain(matches[0], True):
        raise ValueError("Not a real local directory: " + str(matches[0]))
    return matches[0]


def discover_sd(selected):
    """Resolve only existing ports/autoinstall or ROMS/Ports/autoinstall.

    An explicitly selected ports or autoinstall folder is also accepted, since
    it resolves the storage choice without guessing other mounted volumes.
    All path components must be real local directories, not links/junctions.
    """
    selected = Path(selected)
    if not store_discovery._plain(selected, True):
        raise ValueError("Select a real local SD folder or volume")
    if transport._key(selected.name) == "autoinstall":
        if transport._key(selected.parent.name) != "ports" or _sd_child(selected.parent, "autoinstall") != selected:
            raise ValueError("Select an existing ports/autoinstall folder")
        return selected
    if transport._key(selected.name) == "ports":
        roots = [selected]
    else:
        roots = []
        direct = _sd_child(selected, "ports")
        roms = _sd_child(selected, "roms")
        nested = _sd_child(roms, "ports") if roms else None
        roots.extend(p for p in (direct, nested) if p is not None)
    candidates = [auto for p in roots if (auto := _sd_child(p, "autoinstall")) is not None]
    if len(candidates) != 1:
        raise ValueError("Ambiguous PortMaster autoinstall folders" if candidates
                         else "No existing PortMaster autoinstall folder; install PortMaster first")
    return candidates[0]


def discover_sftp(client, storage):
    """Read-only detection inside one explicitly selected muOS alias."""
    if storage not in transport.STORAGE:
        raise ValueError("Invalid storage selection")
    root = transport._directory(client, "/", storage)
    if root is None:
        raise ValueError("Storage not mounted: " + storage)
    roms = transport._directory(client, root, "ROMS")
    candidates = []
    for card in (root, roms):
        if card is None:
            continue
        ports = transport._directory(client, card, "ports")
        auto = transport._directory(client, ports, "autoinstall") if ports else None
        if auto is not None:
            candidates.append(auto)
    if len(candidates) != 1:
        raise ValueError("Ambiguous PortMaster autoinstall folders" if candidates
                         else "No existing PortMaster autoinstall folder; install PortMaster first")
    return candidates[0]


def _hash_stream(stream, pkg, cancel, progress, phase, offset, expected_sha=None, out=None):
    """Verify exact size, ZIP signature and catalog MD5; also compare SHA-256."""
    checksum = hashlib.md5(usedforsecurity=False)
    sha = hashlib.sha256()
    count = 0
    header = bytearray()
    while True:
        transport._check(cancel)
        block = stream.read(min(_BLOCK, pkg.size - count + 1))
        if not block:
            break
        count += len(block)
        if count > pkg.size:
            raise ValueError("Package exceeds catalog size")
        if len(header) < 4:
            header.extend(block[:4-len(header)])
        checksum.update(block)
        sha.update(block)
        if out is not None:
            written = out.write(block)
            if isinstance(written, int) and written != len(block):
                raise OSError("Short write while staging package")
        progress(offset + count, 3 * pkg.size, phase)
    transport._check(cancel)
    digest = sha.hexdigest()
    if (count != pkg.size or checksum.hexdigest() != pkg.checksum or
            bytes(header) not in (b"PK\x03\x04", b"PK\x05\x06")):
        raise ValueError("Package size, checksum or ZIP signature does not match the catalog")
    if expected_sha is not None and digest != expected_sha:
        raise ValueError("Package bytes changed during staging")
    return digest


def _same_dir(path, identity):
    try:
        info = path.lstat()
        return (store_discovery._plain(path, True) and
                (info.st_dev, info.st_ino) == identity)
    except OSError:
        return False


def _local_dest(parent, name):
    matches = [p for p in parent.iterdir() if transport._key(p.name) == transport._key(name)]
    if len(matches) > 1:
        raise FileExistsError("Ambiguous existing package: " + name)
    return matches[0] if matches else None


def _verify_local_existing(path, pkg, sha, cancel, progress):
    if path is None:
        return None
    try:
        with transport._source(path) as src:
            _hash_stream(src, pkg, cancel, progress, "verify_readback", 2*pkg.size, sha)
    except InterruptedError:
        raise
    except (OSError, ValueError) as err:
        raise FileExistsError("Existing package differs or is unsafe; nothing overwritten: " + str(path)) from err
    return StageResult(str(path), True)


def _verify_remote_existing(client, path, pkg, sha, cancel, progress):
    if path is None:
        return None
    info = client.lstat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_size != pkg.size:
        raise FileExistsError("Existing package differs or is unsafe; nothing overwritten: " + path)
    try:
        with client.open(path, "rb") as stream:
            _hash_stream(stream, pkg, cancel, progress, "verify_readback", 2*pkg.size, sha)
    except ValueError as err:
        raise FileExistsError("Existing package differs; nothing overwritten: " + path) from err
    return StageResult(path, True)


def _rename_noreplace(source, target):
    """Publish without overwrite, including on FAT/exFAT SD cards.

    Windows os.rename is non-replacing. Linux/macOS use native exclusive
    rename where available. A no-overwrite hard link is also safe on file
    systems that support it; otherwise fail closed rather than use os.replace.
    """
    if os.name == "nt":
        os.rename(source, target)
        return
    libc = ctypes.CDLL(None, use_errno=True)
    src, dst = os.fsencode(source), os.fsencode(target)
    native = None
    if sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        fn = libc.renameat2
        fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        fn.restype = ctypes.c_int
        native = lambda: fn(-100, src, -100, dst, 1)  # RENAME_NOREPLACE
    elif sys.platform == "darwin" and hasattr(libc, "renamex_np"):
        fn = libc.renamex_np
        fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        fn.restype = ctypes.c_int
        native = lambda: fn(src, dst, 0x00000004)  # RENAME_EXCL
    if native is not None:
        if native() == 0:
            return
        err = ctypes.get_errno()
        if err not in (errno.ENOSYS, errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP):
            raise OSError(err, os.strerror(err), str(target))
    # Fallback is atomic and exclusive, never a copy to a final .zip name.
    os.link(source, target, follow_symlinks=False)


def stage_sd(entry, source_path, selected, cancel=lambda:False, progress=lambda *_:None):
    """Verify and stage on selected SD. progress(done,total,phase); total=3*ZIP bytes."""
    pkg = package_for_install(entry)
    transport._check(cancel)
    parent = discover_sd(selected)
    info = parent.lstat()
    identity = (info.st_dev, info.st_ino)
    temp = None
    temp_identity = None
    try:
        with transport._source(Path(source_path)) as source:
            sha = _hash_stream(source, pkg, cancel, progress, "verify_source", 0)
            if discover_sd(selected) != parent or not _same_dir(parent, identity):
                raise ValueError("Autoinstall folder changed")
            existing = _verify_local_existing(_local_dest(parent, pkg.name), pkg, sha, cancel, progress)
            if existing is not None:
                progress(3*pkg.size, 3*pkg.size, "already_present")
                return existing
            transport._check(cancel)
            fd, name = tempfile.mkstemp(prefix=_TEMP_PREFIX, suffix=".part", dir=parent)
            temp = Path(name)
            created = os.fstat(fd)
            temp_identity = (created.st_dev, created.st_ino)
            with os.fdopen(fd, "wb") as out:
                source.seek(0)
                _hash_stream(source, pkg, cancel, progress, "copy", pkg.size, sha, out)
                out.flush()
                os.fsync(out.fileno())
        with transport._source(temp) as readback:
            written_info = os.fstat(readback.fileno())
            _hash_stream(readback, pkg, cancel, progress, "verify_readback", 2*pkg.size, sha)
            verified_info = os.fstat(readback.fileno())
            if (verified_info.st_size,verified_info.st_mtime_ns) != (written_info.st_size,written_info.st_mtime_ns):
                raise ValueError("Temporary package changed during readback")
        if discover_sd(selected) != parent or not _same_dir(parent, identity):
            raise ValueError("Autoinstall folder changed")
        info = temp.lstat()
        if (not stat.S_ISREG(info.st_mode) or (info.st_dev, info.st_ino) != temp_identity or
                info.st_size != pkg.size or info.st_mtime_ns != verified_info.st_mtime_ns):
            raise ValueError("Temporary package changed before publish")
        existing = _verify_local_existing(_local_dest(parent,pkg.name),pkg,sha,cancel,lambda *_:None)
        if existing is not None:
            progress(3*pkg.size, 3*pkg.size, "already_present")
            return existing
        transport._check(cancel)
        target = parent / pkg.name
        _rename_noreplace(temp, target)
        progress(3*pkg.size, 3*pkg.size, "staged")
        return StageResult(str(target), False)
    finally:
        if temp is not None and _same_dir(parent, identity):
            try:
                info = temp.lstat()
                if (info.st_dev, info.st_ino) == temp_identity:
                    temp.unlink()
            except OSError:
                # A disconnect or removal leaves at most this unique .part.
                pass


def _remote_dest(client, parent, name):
    found = transport._lookup(client, parent, name)
    return posixpath.join(parent, found) if found else None


def stage_sftp(entry, source_path, client, storage, cancel=lambda:False, progress=lambda *_:None):
    """Use an already authenticated SFTP client; no login/session ownership here."""
    pkg = package_for_install(entry)
    transport._check(cancel)
    parent = discover_sftp(client, storage)
    temp = posixpath.join(parent, _TEMP_PREFIX + uuid.uuid4().hex + ".part")
    created = False
    try:
        with transport._source(Path(source_path)) as source:
            sha = _hash_stream(source, pkg, cancel, progress, "verify_source", 0)
            if discover_sftp(client, storage) != parent:
                raise ValueError("Autoinstall folder changed")
            existing = _verify_remote_existing(client,_remote_dest(client,parent,pkg.name),pkg,sha,cancel,progress)
            if existing is not None:
                progress(3*pkg.size,3*pkg.size,"already_present")
                return existing
            transport._check(cancel)
            with client.open(temp, "wxb") as out:
                created = True
                source.seek(0)
                _hash_stream(source,pkg,cancel,progress,"copy",pkg.size,sha,out)
        info = client.lstat(temp)
        if not stat.S_ISREG(info.st_mode) or info.st_size != pkg.size:
            raise ValueError("Temporary package size or type changed")
        written_mtime = info.st_mtime
        with client.open(temp, "rb") as readback:
            _hash_stream(readback,pkg,cancel,progress,"verify_readback",2*pkg.size,sha)
        if discover_sftp(client, storage) != parent:
            raise ValueError("Autoinstall folder changed")
        existing = _verify_remote_existing(client,_remote_dest(client,parent,pkg.name),pkg,sha,cancel,lambda *_:None)
        if existing is not None:
            progress(3*pkg.size,3*pkg.size,"already_present")
            return existing
        info = client.lstat(temp)
        if not stat.S_ISREG(info.st_mode) or info.st_size != pkg.size or info.st_mtime != written_mtime:
            raise ValueError("Temporary package changed before publish")
        transport._check(cancel)
        target = posixpath.join(parent,pkg.name)
        # Standard non-overwriting SFTP rename; NEVER use posix_rename.
        client.rename(temp,target)
        created = False
        progress(3*pkg.size,3*pkg.size,"staged")
        return StageResult(target, False)
    finally:
        if created:
            try:
                if discover_sftp(client,storage)==parent:
                    client.remove(temp)
            except (OSError,ValueError,EOFError):
                # If the connection died, only this unique .part may remain.
                pass