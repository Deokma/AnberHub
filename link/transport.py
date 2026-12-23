"""Read-only host verification and recoverable SFTP delivery of user-selected assets.

The selected muOS alias is the trust boundary. Only an already-installed port is
accepted. All file bytes are staged and read back before the first publish.
SFTP v3 cannot atomically publish a tree: after a disconnect, repeat the same
plan to validate published files and reuse its completed pending files.
"""
import base64
import errno
import hashlib
import ipaddress
import os
from pathlib import Path
import posixpath
import re
import socket
import stat
import unicodedata
import uuid

STORAGE = ('Primary Storage', 'Secondary Storage', 'External Storage')
BLOCK = 256 * 1024
_PREFIX = '.anberhub-link-'
_NETWORKS = tuple(ipaddress.ip_network(n) for n in
                  ('127.0.0.0/8', '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '169.254.0.0/16'))


def private_address(host, port):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('Invalid port')
    if not isinstance(host, str) or not re.fullmatch(r'[A-Za-z0-9.-]{1,253}', host):
        raise ValueError('Use a LAN IPv4 or device name')
    answers = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
    ips = [ipaddress.ip_address(a[4][0]) for a in answers]
    if not ips or not all(any(ip in network for network in _NETWORKS) for ip in ips):
        raise ValueError('Only local network destinations are supported')
    return str(ips[0])


def connect(host, port, password, approve):
    """approve(validated_IP, SHA256_fingerprint) must explicitly return True before authentication."""
    import paramiko
    addr = private_address(host, port)
    sock = socket.create_connection((addr, port), timeout=10)
    transport = None
    try:
        transport = paramiko.Transport(sock)
        transport.banner_timeout = transport.auth_timeout = 10
        transport.start_client(timeout=10)
        key = transport.get_remote_server_key()
        fp = 'SHA256:' + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode('ascii').rstrip('=')
        if approve(addr, fp) is not True:
            raise InterruptedError('Device fingerprint not approved')
        transport.auth_password('muos', password, fallback=False)
        client = paramiko.SFTPClient.from_transport(transport)
        client.get_channel().settimeout(30)
        return transport, client
    except BaseException:
        if transport is not None:
            transport.close()
        sock.close()
        raise


def _key(name):
    return unicodedata.normalize('NFC', name).casefold()


def _component(name):
    if (not isinstance(name, str) or not name or len(name.encode('utf-8')) > 255 or
            name in ('.', '..') or name.endswith(('.', ' ')) or
            any(ord(c) < 32 or ord(c) == 127 or c in '/\\:*?"<>|' for c in name) or
            _key(name).startswith(_PREFIX) or
            re.fullmatch(r'(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?', name, re.I)):
        raise ValueError('Unsafe file name in transfer plan')
    return name


def _check(cancel):
    if cancel():
        raise InterruptedError('Cancelled')


def _existing(client, path):
    try:
        return client.lstat(path)
    except OSError as err:
        if isinstance(err, FileNotFoundError) or err.errno == errno.ENOENT:
            return None
        raise


def _lookup(client, parent, name, cache=None):
    if cache is not None and parent in cache:
        listing = cache[parent]
    else:
        listing = {}
        for actual in client.listdir(parent):
            listing.setdefault(_key(actual), []).append(actual)
        if cache is not None:
            cache[parent] = listing
    matches = listing.get(_key(name), ())
    if len(matches) > 1:
        raise ValueError('Ambiguous device name: ' + posixpath.join(parent, name))
    return matches[0] if matches else None


def _directory(client, parent, name, cache=None):
    actual = _lookup(client, parent, name, cache)
    if actual is None:
        return None
    path = posixpath.join(parent, actual)
    if not stat.S_ISDIR(client.lstat(path).st_mode):
        raise ValueError('Not a real device directory: ' + path)
    return path


def _port(client, storage, recipe):
    if storage not in STORAGE:
        raise ValueError('Invalid storage selection')
    port_dir = _component(recipe.port_dir if recipe is not None else 'fallout2')
    suffix = recipe.destination_suffix if recipe is not None else ()
    if not isinstance(suffix, tuple):
        raise ValueError('Invalid recipe destination suffix')
    suffix = tuple(_component(p) for p in suffix)
    root = _directory(client, '/', storage)
    if root is None:
        raise ValueError('Storage not mounted: ' + storage)
    candidates = []
    roms = _directory(client, root, 'ROMS')
    for card in (root, roms):
        if card is not None:
            ports = _directory(client, card, 'Ports')
            if ports is not None:
                folder = _directory(client, ports, port_dir)
                if folder is not None:
                    candidates.append(folder)
    if len(candidates) != 1:
        if candidates:
            raise ValueError('Ambiguous installation: port exists in both /ports and /ROMS/Ports on ' + storage)
        raise ValueError('Install the port first on ' + storage + ': ' + port_dir)
    return candidates[0], suffix


def _parents(client, root, components, create=False, cache=None, exact=False):
    parent = root
    for i, part in enumerate(components):
        found = _directory(client, parent, part, cache)
        if found is None:
            if not create:
                return posixpath.join(parent, *components[i:]), False
            new = posixpath.join(parent, part)
            client.mkdir(new)
            if cache is not None:
                cache.pop(parent, None)
            found = _directory(client, parent, part, cache)
            if found is None:
                raise ValueError('Could not verify device folder: ' + new)
        if exact and posixpath.basename(found) != part:
            raise ValueError('Device directory has different spelling: ' + found)
        parent = found
    return parent, True


def device_folder(client, storage, recipe=None):
    root, suffix = _port(client, storage, recipe)
    return _parents(client, root, suffix)[0]


def remote_sha(client, path, cancel):
    hashed = hashlib.sha256()
    with client.open(path, 'rb') as stream:
        while True:
            _check(cancel)
            chunk = stream.read(BLOCK)
            if not chunk:
                return hashed.hexdigest()
            hashed.update(chunk)


def _identical(client, path, info, item, cancel):
    return (stat.S_ISREG(info.st_mode) and info.st_size == item.size and
            remote_sha(client, path, cancel) == item.sha256)


def _validate(items):
    items = list(items)
    if not items or len(items) > 20000:
        raise ValueError('Empty or oversized transfer plan')
    seen = set()
    dirs = {}
    for item in items:
        if not isinstance(item.name, str):
            raise ValueError('Invalid asset name')
        pieces = tuple(_component(p) for p in item.name.split('/'))
        if len(pieces) > 64 or len(item.name.encode('utf-8')) > 2048:
            raise ValueError('Asset path too long')
        if type(item.size) is not int or item.size < 0 or not re.fullmatch('[a-f0-9]{64}', item.sha256):
            raise ValueError('Invalid asset size or SHA-256')
        key = tuple(map(_key, pieces))
        if key in seen or key in dirs:
            raise ValueError('Duplicate or colliding asset path: ' + item.name)
        for i in range(1, len(key)):
            if key[:i] in seen or dirs.setdefault(key[:i], pieces[:i]) != pieces[:i]:
                raise ValueError('Colliding folder: ' + item.name)
        seen.add(key)
    return items


def _source(path):
    path = Path(path).absolute()
    for part in (*reversed(path.parents), path):
        s = part.lstat()
        if stat.S_ISLNK(s.st_mode) or getattr(s, 'st_file_attributes', 0) & 0x400:
            raise ValueError('Linked source path refused: ' + str(part))
    if not stat.S_ISREG(s.st_mode):
        raise ValueError('Source is not a regular file')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NONBLOCK', 0)
    fd = os.open(path, flags)
    try:
        actual = os.fstat(fd)
        if not stat.S_ISREG(actual.st_mode) or (s.st_dev, s.st_ino) != (actual.st_dev, actual.st_ino):
            raise ValueError('Source file changed before opening')
        return os.fdopen(fd, 'rb')
    except BaseException:
        os.close(fd)
        raise


def transfer(client, storage, items, cancel=lambda: False, progress=lambda *_: None, recipe=None):
    """progress(bytes_staged_or_present, total_bytes, current_action); returns absolute game-data path.

    Pending slots are derived from item name and expected SHA-256, never trusted
    without readback. Interrupted staging does not publish final names. Transfer
    is additive; conflicting regular files and links are never replaced.
    """
    items = _validate(items)
    _check(cancel)
    root, suffix = _port(client, storage, recipe)
    total, done = sum(i.size for i in items), 0
    pending = []
    cache = {}
    raw_dirs = ('data',) if recipe is None else getattr(recipe, 'required_dirs', ())
    required = [tuple(_component(p) for p in name.split('/')) for name in raw_dirs]
    files = {tuple(_key(p) for p in i.name.split('/')) for i in items}
    for path in required:
        if any(tuple(map(_key, path[:i])) in files for i in range(1, len(path) + 1)):
            raise ValueError('Required directory conflicts with a planned file')
        target, available = _parents(client, root, suffix, cache=cache)
        if available:
            _parents(client, target, path, cache=cache, exact=True)
    for item in items:
        _check(cancel)
        pieces = tuple(item.name.split('/'))
        parent, exists = _parents(client, root, suffix + pieces[:-1], cache=cache)
        name = _lookup(client, parent, pieces[-1], cache) if exists else None
        if name is not None:
            dest = posixpath.join(parent, name)
            if not _identical(client, dest, client.lstat(dest), item, cancel):
                raise ValueError('Existing file differs; nothing overwritten: ' + item.name)
            done += item.size
            progress(done, total, 'Already present: ' + item.name)
        else:
            pending.append((item, pieces))

    staged = []
    stage_dirs = {}
    for item, pieces in pending:
        _check(cancel)
        parent, _ = _parents(client, root, suffix + pieces[:-1], create=True, cache=stage_dirs)
        token = hashlib.sha256((item.name + '\0' + item.sha256).encode()).hexdigest()
        ready = posixpath.join(parent, _PREFIX + token + '.pending')
        info = _existing(client, ready)
        if info is not None:
            if not _identical(client, ready, info, item, cancel):
                raise ValueError('Conflicting pending file, not overwritten: ' + ready)
            progress(done + item.size, total, 'Recovered: ' + item.name)
        else:
            tmp = posixpath.join(parent, _PREFIX + uuid.uuid4().hex + '.part')
            created = False
            try:
                with _source(item.source) as source, client.open(tmp, 'wxb') as out:
                    created = True
                    sent, hashed = 0, hashlib.sha256()
                    while True:
                        _check(cancel)
                        chunk = source.read(BLOCK)
                        if not chunk:
                            break
                        sent += len(chunk)
                        if sent > item.size:
                            raise ValueError('Source changed: ' + item.name)
                        out.write(chunk)
                        hashed.update(chunk)
                        progress(done + sent, total, 'Sending ' + item.name)
                if sent != item.size or hashed.hexdigest() != item.sha256:
                    raise ValueError('Source changed: ' + item.name)
                if not _identical(client, tmp, client.lstat(tmp), item, cancel):
                    raise ValueError('Verification failed: ' + item.name)
                _check(cancel)
                # Standard SFTP rename (never use the overwriting POSIX extension).
                client.rename(tmp, ready)
                created = False
            finally:
                if created:
                    try:
                        client.remove(tmp)
                    except OSError:
                        # If the connection died, only this unique .part may remain.
                        pass
        done += item.size
        staged.append((item, pieces, ready))

    # Catch late conflicts or a removed port before any publish. Keep verified
    # pending files intact on cancellation/error so retry is cheap and safe.
    if staged:
        if _port(client, storage, recipe) != (root, suffix):
            raise ValueError('Port location changed during transfer')
    # One directory listing per phase, not per file: extracted game data can
    # contain thousands of files in a single directory. lstat is always fresh.
    publish_cache = {}
    for item, pieces, ready in staged:
        _check(cancel)
        parent, exists = _parents(client, root, suffix + pieces[:-1], cache=publish_cache)
        if not exists or _lookup(client, parent, pieces[-1], publish_cache) is not None:
            raise ValueError('Destination changed: ' + item.name)
        if not _identical(client, ready, client.lstat(ready), item, cancel):
            raise ValueError('Pending file changed before publish: ' + ready)
    _check(cancel)
    target, _ = _parents(client, root, suffix, create=True)
    for path in required:
        _check(cancel)
        _parents(client, target, path, create=True, exact=True)
    for item, pieces, ready in staged:
        _check(cancel)
        parent, exists = _parents(client, root, suffix + pieces[:-1], cache=publish_cache)
        if not exists or _existing(client, posixpath.join(parent, pieces[-1])) is not None:
            raise ValueError('Destination changed: ' + item.name)
        info = client.lstat(ready)
        if not stat.S_ISREG(info.st_mode) or info.st_size != item.size:
            raise ValueError('Pending file changed before publish: ' + ready)
        client.rename(ready, posixpath.join(parent, pieces[-1]))
        progress(total, total, 'Verified ' + item.name)
    return _parents(client, root, suffix)[0]
