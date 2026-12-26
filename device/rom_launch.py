"""Run a selected local ROM and retain the manager until the emulator exits."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import rom_install
import systems

# Probe fixed locations on each launch. Firmware changes and card swaps can
# invalidate both the executable and core paths stored by older releases.
RETROARCH_CANDIDATES = (
    "retroarch",
    "/opt/muos/bin/retroarch",
    "/usr/bin/retroarch",
    "/usr/local/bin/retroarch",
    "/bin/retroarch",
    "/mnt/mmc/ROMS/Ports/retroarch/retroarch",
)
CORE_SEARCH_PATHS = (
    "/opt/muos/retroarch/cores",
    "/opt/muos/share/core",
    "/run/muos/storage/core",
    "/mnt/mmc/MUOS/core",
    "/usr/lib/libretro",
    "/usr/lib/retroarch/cores",
    "/usr/local/lib/retroarch/cores",
    "/var/lib/retroarch/cores",
    "/mnt/mmc/ROMS/Cores",
    "/mnt/mmc/ROMS/BIOS",
)
_COMPONENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,119}\Z")


def _component(value):
    if not isinstance(value, str) or not _COMPONENT.fullmatch(value):
        raise ValueError("Invalid launch configuration")
    return value


def _find_emulator(name):
    name = _component(name)
    candidates = RETROARCH_CANDIDATES if name == "retroarch" else (
        name, f"/usr/bin/{name}", f"/usr/local/bin/{name}", f"/opt/muos/bin/{name}",
        f"/mnt/mmc/ROMS/Ports/{name}/{name}",
    )
    for candidate in candidates:
        path = shutil.which(candidate)
        if path and Path(path).is_file():
            return path
    return None


def _find_core(name):
    name = _component(name)
    patterns = (name,) if name.endswith(".so") else (
        name, name + ".so", name + "_libretro.so", "libretro_" + name + ".so",
    )
    for pattern in patterns:
        for directory in CORE_SEARCH_PATHS:
            path = Path(directory) / pattern
            if path.is_file() and os.access(path, os.R_OK):
                return str(path)
    return None


def _resolve(spec):
    # The bundled registry is the single source of defaults, including for
    # systems with a local override explicitly reverting launch to null.
    config = spec.get("launch") or systems.SYSTEMS[spec["id"]]["launch"]
    name = config["emulator"]
    emulator = _find_emulator(name)
    core = config.get("core") if name == "retroarch" else None
    return emulator, _find_core(core) if core else None, bool(core)


def launch(app, system_id, rom_name, status=None):
    """Wait for a local emulator. Report startup and late failures to the UI."""
    rows = systems.load_systems(app)
    if not isinstance(system_id, str) or system_id not in rows:
        raise ValueError("Unknown system")
    spec = rows[system_id]
    rom_install._safe_name(rom_name)
    allowed = set(spec["extensions"]) - set(spec["archive_extensions"])
    if not systems.extension(rom_name, allowed):
        raise ValueError("Unsupported ROM extension")

    target, _ = systems.rom_target(app, system_id, create=False)
    try:
        with systems.open_directory(target) as directory:
            with rom_install._open_regular(dir_fd=directory, name=rom_name) as (_, info):
                rom_install._size_ok(info.st_size, spec)
    except OSError:
        raise ValueError("ROM file not found") from None

    emulator, core, needs_core = _resolve(spec)
    if not emulator:
        raise ValueError("Emulator not found")
    if needs_core and not core:
        raise ValueError("Emulator core not found")
    command = [emulator]
    if core:
        command.extend(["-L", core])
    command.append(str(target / rom_name))
    if status:
        status.write("launching", f"Launching {rom_name}")
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        raise ValueError("Emulator failed to start") from None
    if result.returncode:
        raise ValueError("Emulator exited with an error")
    return result


def test_emulator_availability(app, system_id=None):
    """Return {system_id: (emulator_found, core_found)} without launching."""
    results = {}
    for sid, spec in systems.load_systems(app).items():
        if system_id is None or sid == system_id:
            emulator, core, needs_core = _resolve(spec)
            results[sid] = (bool(emulator), not needs_core or bool(core))
    return results
