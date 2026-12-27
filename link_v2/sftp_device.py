"""Firmware-specific read-only SFTP connection. No shell or device writes."""
import base64
import hashlib
import re
import socket
import stat

from link import transport


def connect(host,port,password,approve,firmware="muos",username=None):
    """Authenticate only after explicit fingerprint approval of a LAN address.

    muOS uses its normal alias transport; KNULLI supports an explicitly
    designated account with root as the documented default. No credentials
    are retained by this adapter.
    """
    if firmware=="muos":
        if username not in (None,"muos"):
            raise ValueError("muOS uses the muos SFTP account")
        return transport.connect(host,port,password,approve)
    if firmware!="knulli":
        raise ValueError("Unsupported SFTP firmware")
    username=username or "root"
    if not isinstance(username,str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,32}",username):
        raise ValueError("Invalid KNULLI SFTP username")
    import paramiko
    addr=transport.private_address(host,port)
    sock=socket.create_connection((addr,port),timeout=10)
    connection=None
    try:
        connection=paramiko.Transport(sock)
        connection.banner_timeout=25
        connection.handshake_timeout=25
        connection.auth_timeout=10
        try:
            connection.start_client(timeout=27)
            key=connection.get_remote_server_key()
        except (paramiko.SSHException,EOFError,OSError) as exc:
            raise ConnectionError("KNULLI SSH handshake did not complete (check console Wi-Fi/SSH; no password was sent)") from exc
        fingerprint="SHA256:"+base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode("ascii").rstrip("=")
        if approve(addr,fingerprint) is not True:
            raise InterruptedError("Device fingerprint not approved")
        connection.auth_password(username,password,fallback=False)
        client=paramiko.SFTPClient.from_transport(connection)
        client.get_channel().settimeout(30)
        return connection,client
    except BaseException:
        if connection is not None:
            connection.close()
        sock.close()
        raise


def knulli_identity(client):
    """Verify KNULLI firmware using only bounded read-only OS metadata."""
    path="/usr/lib/os-release"  # /etc/os-release is a standard fixed symlink on KNULLI
    info=transport._existing(client,path)
    if info is None:
        path="/etc/os-release"
        info=client.lstat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_size>16384:
        raise ValueError("KNULLI firmware identity is not safely readable")
    with client.open(path,"rb") as stream:
        raw=stream.read(16385)
    if len(raw)>16384:
        raise ValueError("Firmware identity exceeds metadata limit")
    release=raw.decode("utf-8","replace")
    if not re.search(r'^OS_NAME=["\']?knulli["\']?\s*$',release,re.M|re.I):
        raise ValueError("Connected SFTP device is not confirmed as KNULLI")
    version=re.search(r'^VERSION=["\']?([A-Za-z0-9._-]+)',release,re.M)
    return version.group(1) if version else "unknown"


def knulli_rom_root(client):
    root=transport._directory(client,"/","userdata")
    roms=transport._directory(client,root,"roms") if root else None
    if roms is None:
        raise ValueError("KNULLI ROM storage /userdata/roms is not accessible")
    return roms