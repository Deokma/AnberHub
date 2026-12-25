"""Launch installed ROM files with appropriate emulators.

Auto-detects emulator paths and cores for RetroArch and standalone emulators.
Supports systems.json launch configuration override.
"""
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import systems

Path = pathlib.Path

# Cache for found emulators and cores
_EMULATOR_CACHE = {}
_CORE_CACHE = {}

# Common RetroArch executable paths
RETROARCH_CANDIDATES = [
    "retroarch",
    "/opt/muos/bin/retroarch",
    "/mnt/mmc/ROMS/Ports/retroarch/retroarch",
    "/usr/bin/retroarch",
    "/usr/local/bin/retroarch",
    "/bin/retroarch",
]

# Common core search paths
CORE_SEARCH_PATHS = [
    "/opt/muos/retroarch/cores",
    "/mnt/mmc/ROMS/BIOS",
    "/mnt/mmc/ROMS/Cores",
    "/usr/lib/retroarch/cores",
    "/usr/local/lib/retroarch/cores",
    "/var/lib/retroarch/cores",
]

def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _find_retroarch():
    """Find RetroArch executable."""
    if "retroarch" in _EMULATOR_CACHE:
        return _EMULATOR_CACHE["retroarch"]
    
    for candidate in RETROARCH_CANDIDATES:
        if shutil.which(candidate) is not None:
            _EMULATOR_CACHE["retroarch"] = candidate
            return candidate
    
    # Try find command as last resort
    try:
        result = subprocess.run(
            ["find", "/", "-name", "retroarch", "-type", "f", "-executable"],
            capture_output=True,
            text=True,
            timeout=5
        )
        if result.returncode == 0 and result.stdout.strip():
            paths = [p.strip() for p in result.stdout.split('\n') if p.strip()]
            # Prefer system paths
            for path in paths:
                if "/opt/" in path or "/usr/" in path or "/mnt/mmc/" in path:
                    _EMULATOR_CACHE["retroarch"] = path
                    return path
            _EMULATOR_CACHE["retroarch"] = paths[0]
            return paths[0]
    except (subprocess.TimeoutExpired, FileNotFoundError, PermissionError):
        pass
    
    return None


def _find_core(core_name):
    """Find RetroArch core library."""
    cache_key = f"core:{core_name}"
    if cache_key in _CORE_CACHE:
        return _CORE_CACHE[cache_key]
    
    # Check standard core name patterns
    core_patterns = [
        core_name,
        f"{core_name}.so",
        f"{core_name}_libretro.so",
        f"libretro_{core_name}.so",
    ]
    
    for pattern in core_patterns:
        for search_path in CORE_SEARCH_PATHS:
            candidate = Path(search_path) / pattern
            if candidate.exists() and os.access(candidate, os.R_OK):
                _CORE_CACHE[cache_key] = str(candidate)
                return str(candidate)
    
    # Try find command as last resort
    try:
        for pattern in core_patterns:
            result = subprocess.run(
                ["find", "/", "-name", pattern, "-type", "f"],
                capture_output=True,
                text=True,
                timeout=5
            )
            if result.returncode == 0 and result.stdout.strip():
                paths = [p.strip() for p in result.stdout.split('\n') if p.strip()]
                # Prefer system paths
                for path in paths:
                    if "/opt/" in path or "/usr/" in path or "/mnt/mmc/" in path:
                        _CORE_CACHE[cache_key] = path
                        return path
                _CORE_CACHE[cache_key] = paths[0]
                return paths[0]
    except (subprocess.TimeoutExpired, FileNotFoundError, PermissionError):
        pass
    
    return None


def _find_emulator(emulator_name):
    """Find standalone emulator executable."""
    if emulator_name in _EMULATOR_CACHE:
        return _EMULATOR_CACHE[emulator_name]
    
    # Check PATH first
    path = shutil.which(emulator_name)
    if path:
        _EMULATOR_CACHE[emulator_name] = path
        return path
    
    # Common standalone emulator paths
    candidates = [
        f"/usr/bin/{emulator_name}",
        f"/usr/local/bin/{emulator_name}",
        f"/opt/muos/bin/{emulator_name}",
        f"/mnt/mmc/ROMS/Ports/{emulator_name}/{emulator_name}",
    ]
    
    for candidate in candidates:
        if os.path.exists(candidate) and os.access(candidate, os.X_OK):
            _EMULATOR_CACHE[emulator_name] = candidate
            return candidate
    
    # Try find command
    try:
        result = subprocess.run(
            ["find", "/", "-name", emulator_name, "-type", "f", "-executable"],
            capture_output=True,
            text=True,
            timeout=5
        )
        if result.returncode == 0 and result.stdout.strip():
            paths = [p.strip() for p in result.stdout.split('\n') if p.strip()]
            # Prefer system paths
            for path in paths:
                if "/opt/" in path or "/usr/" in path or "/mnt/mmc/" in path:
                    _EMULATOR_CACHE[emulator_name] = path
                    return path
            _EMULATOR_CACHE[emulator_name] = paths[0]
            return paths[0]
    except (subprocess.TimeoutExpired, FileNotFoundError, PermissionError):
        pass
    
    return None


def _save_cache(app):
    """Save emulator and core cache to file."""
    cache_file = Path(app) / ".emulator-cache.json"
    cache_data = {
        "emulators": _EMULATOR_CACHE,
        "cores": _CORE_CACHE,
        "timestamp": time.time()
    }
    try:
        with open(cache_file, "w") as f:
            json.dump(cache_data, f)
    except (IOError, OSError):
        pass


def _load_cache(app):
    """Load emulator and core cache from file."""
    global _EMULATOR_CACHE, _CORE_CACHE
    cache_file = Path(app) / ".emulator-cache.json"
    try:
        if cache_file.exists():
            with open(cache_file, "r") as f:
                cache_data = json.load(f)
                # Only use cache if it's less than 1 hour old
                if time.time() - cache_data.get("timestamp", 0) < 3600:
                    _EMULATOR_CACHE.update(cache_data.get("emulators", {}))
                    _CORE_CACHE.update(cache_data.get("cores", {}))
    except (IOError, OSError, json.JSONDecodeError):
        pass


def launch(app, system_id, rom_name, status=None):
    """Launch a ROM file with appropriate emulator.
    
    Args:
        app: Application directory path
        system_id: System ID (e.g., 'nes', 'snes')
        rom_name: ROM filename (must exist in system's ROM directory)
        status: Optional status callback for progress updates
    
    Returns:
        subprocess.CompletedProcess or None if launched successfully
        
    Raises:
        ValueError: If ROM not found or emulator not available
        FileNotFoundError: If ROM file doesn't exist
    """
    # Load cache
    _load_cache(app)
    
    # Get system configuration
    rows = systems.load_systems(app)
    _require(isinstance(system_id, str) and system_id in rows, "Unknown system")
    spec = rows[system_id]
    
    # Get ROM path
    target, fallback = systems.rom_target(app, system_id, create=False)
    rom_path = target / rom_name
    
    _require(rom_path.exists() and rom_path.is_file(), f"ROM file not found: {rom_name}")
    
    # Get launch configuration
    launch_config = spec.get("launch")
    
    # Determine emulator and core
    emulator = None
    core = None
    args = []
    
    if launch_config:
        # Use explicit launch configuration
        emulator_name = launch_config.get("emulator")
        core_name = launch_config.get("core")
        
        if emulator_name == "retroarch":
            emulator = _find_retroarch()
            if core_name:
                core = _find_core(core_name)
                if not core:
                    raise ValueError(f"Core not found: {core_name}")
                args = ["-L", core, str(rom_path)]
            else:
                args = [str(rom_path)]
        else:
            emulator = _find_emulator(emulator_name)
            if not emulator:
                raise ValueError(f"Emulator not found: {emulator_name}")
            args = [str(rom_path)]
    else:
        # Auto-detect based on system
        emulator = _find_retroarch()
        if not emulator:
            raise ValueError("RetroArch not found")
        
        # Map system to default core
        core_map = {
            "nes": "nestopia_libretro",
            "snes": "snes9x_libretro",
            "gb": "gambatte_libretro",
            "gbc": "gambatte_libretro",
            "gba": "mgba_libretro",
            "megadrive": "genesis_plus_gx_libretro",
            "segacd": "genesis_plus_gx_libretro",
            "sega32x": "picodrive_libretro",
            "psx": "pcsx_rearmed_libretro",
            "nds": "melonds_libretro",
            "psp": "ppsspp_libretro",
            "n64": "mupen64plus_next_libretro",
            "dreamcast": "flycast_libretro",
            "mame": "mame2003_plus_libretro",
            "fbneo": "fbneo_libretro",
            "pico8": "fake08_libretro",
            "scummvm": "",  # Standalone
            "doom": "prboom_libretro",
            "pcengine": "mednafen_pce_libretro",
            "ngpc": "mednafen_ngp_libretro",
            "wonderswan": "mednafen_wswan_libretro",
            "vb": "mednafen_vb_libretro",
        }
        
        core_name = core_map.get(system_id)
        if core_name:
            core = _find_core(core_name)
            if not core:
                # Try alternative cores
                alt_cores = {
                    "nes": "fceumm_libretro",
                    "megadrive": "picodrive_libretro",
                    "mame": "mame2010_libretro",
                }
                if system_id in alt_cores:
                    core = _find_core(alt_cores[system_id])
            
            if not core:
                raise ValueError(f"No suitable core found for {system_id}")
            
            args = ["-L", core, str(rom_path)]
        else:
            args = [str(rom_path)]
    
    if not emulator:
        raise ValueError(f"No emulator available for {system_id}")
    
    # Update status if provided
    if status:
        status.write("launching", f"Launching {rom_name}")
    
    # Save cache for future use
    _save_cache(app)
    
    # Launch the emulator
    try:
        # For RetroArch with -L flag, or standalone emulator
        process = subprocess.Popen(
            [emulator] + args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True
        )
        
        # Wait a moment to ensure process started
        time.sleep(0.5)
        
        # Check if process is still running
        if process.poll() is not None:
            return_code = process.returncode
            if return_code != 0:
                raise ValueError(f"Emulator exited with code {return_code}")
        
        return process
        
    except FileNotFoundError:
        raise ValueError(f"Emulator not found: {emulator}")
    except PermissionError:
        raise ValueError(f"Permission denied executing: {emulator}")
    except OSError as e:
        raise ValueError(f"Failed to launch emulator: {e}")


def test_emulator_availability(app, system_id=None):
    """Test emulator availability for system(s).
    
    Returns dict mapping system_id to (emulator_found, core_found) status.
    """
    _load_cache(app)
    rows = systems.load_systems(app)
    
    results = {}
    
    if system_id:
        systems_to_check = [system_id] if system_id in rows else []
    else:
        systems_to_check = list(rows.keys())
    
    for sid in systems_to_check:
        spec = rows[sid]
        launch_config = spec.get("launch")
        
        emulator_found = False
        core_found = False
        
        if launch_config:
            emulator_name = launch_config.get("emulator")
            core_name = launch_config.get("core")
            
            if emulator_name == "retroarch":
                emulator_found = _find_retroarch() is not None
                if core_name:
                    core_found = _find_core(core_name) is not None
                else:
                    core_found = True  # No core required
            else:
                emulator_found = _find_emulator(emulator_name) is not None
                core_found = True  # Standalone emulators don't use cores
        else:
            emulator_found = _find_retroarch() is not None
            if emulator_found:
                # Check if we have a default core
                core_map = {
                    "nes": "nestopia_libretro",
                    "snes": "snes9x_libretro",
                    "gb": "gambatte_libretro",
                    "gbc": "gambatte_libretro",
                    "gba": "mgba_libretro",
                    "megadrive": "genesis_plus_gx_libretro",
                    "segacd": "genesis_plus_gx_libretro",
                    "sega32x": "picodrive_libretro",
                    "psx": "pcsx_rearmed_libretro",
                    "nds": "melonds_libretro",
                    "psp": "ppsspp_libretro",
                    "n64": "mupen64plus_next_libretro",
                    "dreamcast": "flycast_libretro",
                    "mame": "mame2003_plus_libretro",
                    "fbneo": "fbneo_libretro",
                    "pico8": "fake08_libretro",
                    "doom": "prboom_libretro",
                    "pcengine": "mednafen_pce_libretro",
                    "ngpc": "mednafen_ngp_libretro",
                    "wonderswan": "mednafen_wswan_libretro",
                    "vb": "mednafen_vb_libretro",
                }
                
                core_name = core_map.get(sid)
                if core_name:
                    core_found = _find_core(core_name) is not None
                    if not core_found:
                        # Try alternatives
                        alt_cores = {
                            "nes": "fceumm_libretro",
                            "megadrive": "picodrive_libretro",
                            "mame": "mame2010_libretro",
                        }
                        if sid in alt_cores:
                            core_found = _find_core(alt_cores[sid]) is not None
                else:
                    core_found = True  # No core required (e.g., scummvm)
        
        results[sid] = (emulator_found, core_found)
    
    _save_cache(app)
    return results