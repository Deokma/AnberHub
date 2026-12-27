"""Stage a single user-selected ROM on a verified KNULLI USB device.

Only a known existing system directory and emulator/core are accepted. No
BIOS/core acquisition, firmware edits, archive extraction, or overwrite.
"""
import os
from pathlib import Path
import tempfile
import uuid

from link import transport
from link_v2.adb_device import inspect_rom
from link_v2.rom_environment import (
    _trusted, _validate_source, _hash_stream, _size, RomStageResult,
)
from link_v2.usb_installs import USB, _q


def ready(env):
    return (env.firmware == "knulli" and env.directory_exists
            and env.core_state == "present" and env.emulator_state == "present")


def stage_usb(spec, source_path, serial, cancel=lambda: False, progress=lambda *_: None):
    spec = _trusted(spec)
    source, name = _validate_source(spec, source_path)
    transport._check(cancel)
    env = inspect_rom(spec, serial)
    if not ready(env):
        raise ValueError("KNULLI ROM folder, RetroArch and the registered core must be present before installation.")
    usb = USB(serial)
    folder = env.rom_directory
    if usb.identity(folder).split(":")[0] != usb.roots["/userdata/roms"].split(":")[0]:
        raise ValueError("ROM directory is on an unexpected filesystem.")
    extra = ((folder, usb.identity(folder)),)
    destination = folder + "/" + name
    # Stage from an immutable, local copy whose byte count and hash were checked.
    with tempfile.TemporaryDirectory(prefix="anberhub-rom-usb-") as tmp:
        snapshot = Path(tmp) / "rom.bin"
        with transport._source(source) as stream, snapshot.open("xb") as out:
            size = _size(spec, stream)
            digest = _hash_stream(stream, size, cancel, progress, "verify_source", 0, out=out)
        if usb.alias_exists(destination):
            if not usb.exists(destination, "f"):
                raise FileExistsError("Destination is not an ordinary file")
            usb.readback(destination, size, digest, cancel, extra)
            progress(3*size, 3*size, "already_present")
            return RomStageResult(destination, True, digest, env)
        directory = folder + "/.anberhub-rom-" + uuid.uuid4().hex
        identity = usb.mkdir(directory, extra)
        guarded = (*extra, (directory, identity))
        staged = directory + "/rom.part"
        try:
            usb.push(snapshot, staged, cancel, guarded)
            progress(2*size, 3*size, "copy")
            usb.readback(staged, size, digest, cancel, guarded)
            progress(3*size, 3*size, "verify_readback")
            transport._check(cancel)
            # Recheck the device's directory and core before publishing.
            fresh = inspect_rom(spec, serial)
            if not ready(fresh) or fresh.rom_directory != folder or fresh.core_path != env.core_path:
                raise ValueError("ROM environment changed during transfer")
            usb.publish(staged, destination, guarded)
            usb.readback(destination, size, digest, cancel=lambda: False, extra=extra)
            progress(3*size, 3*size, "staged")
            return RomStageResult(destination, False, digest, fresh)
        finally:
            usb.unlink_temp(staged, guarded)
            usb.rmdir_temp(directory, extra)
