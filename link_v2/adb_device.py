"""Read-only USB discovery and ROM environment inspection for KNULLI.

ADB is an optional system dependency. Never auto-select an Android phone,
write to the device, or execute a discovered launcher.
"""
import os
import ipaddress
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import uuid

from link_v2.rom_environment import RomEnvironment, _trusted

SERIAL = re.compile(r"[A-Za-z0-9._-]{1,128}")
ROM_ROOT = "/userdata/roms"
PORTS = ROM_ROOT + "/ports"
CORES = "/usr/lib/libretro"
BIOS = "/userdata/bios"
SYSTEM_FOLDERS = {"wonderswan": "wswan", "vb": "virtualboy"}
CORE_ALIASES = {
    "megadrive": "genesisplusgx_libretro.so",
    "mastersystem": "genesisplusgx_libretro.so",
    "gamegear": "genesisplusgx_libretro.so",
    "n64": "mupen64plus-next_libretro.so",
    "pcengine": "pce_libretro.so",
    "vb": "vb_libretro.so",
}


def adb_path():
    paths = [shutil.which("adb")]
    for variable in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if os.environ.get(variable):
            paths.append(Path(os.environ[variable]) / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb"))
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        paths.append(Path(os.environ["LOCALAPPDATA"]) / "Android/Sdk/platform-tools/adb.exe")
    paths.append(Path.home() / "Library/Android/sdk/platform-tools/adb")
    for path in paths:
        if path and Path(path).is_file():
            return str(path)
    raise RuntimeError("ADB not found. Install Android SDK Platform-Tools.")


def choose_device(output):
    # KNULLI presents as a Nexus 4; verify the firmware before reading userdata.
    candidates = []
    for line in output.splitlines():
        bits = line.split()
        if len(bits) >= 3 and bits[1] == "device" and SERIAL.fullmatch(bits[0]):
            if {"product:occam", "model:Nexus_4", "device:mako"}.issubset(bits[2:]):
                candidates.append(bits[0])
    if len(candidates) != 1:
        raise RuntimeError("Connect exactly one KNULLI console in USB ADB mode.")
    return candidates[0]


class ADB:
    def __init__(self, path=None, serial=None):
        self.path = path or adb_path()
        found = choose_device(self.run("devices", "-l").decode("utf-8", "replace"))
        if serial is not None and found != serial:
            raise RuntimeError("USB console changed; scan again.")
        self.serial = found
        release = self.shell("cat /etc/os-release").decode("utf-8", "replace")
        if not re.search(r'^OS_NAME=["\']?knulli["\']?\s*$', release, re.M | re.I):
            raise RuntimeError("Connected USB device is not confirmed as KNULLI.")
        version = re.search(r'^VERSION=["\']?([A-Za-z0-9._-]+)', release, re.M)
        self.version = version.group(1) if version else "unknown"

    def run(self, *args):
        process = subprocess.run([self.path, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if process.returncode:
            raise RuntimeError("ADB operation failed: " + process.stderr.decode("utf-8", "replace").strip()[:180])
        if len(process.stdout) > 1024 * 1024:
            raise RuntimeError("ADB response exceeds inventory limit.")
        return process.stdout

    def shell(self, command):
        # Gladiator II only supports the legacy PTY shell service. Use a
        # per-call status trailer because old ADB does not forward exit codes.
        marker = "__LINK_" + uuid.uuid4().hex + "_"
        script = command + "; rc=$?; printf '\n%s%d\n' " + shlex.quote(marker) + ' "$rc"'
        data = self.run("-s", self.serial, "shell", script)
        match = re.search(rb"\r*\n" + marker.encode() + rb"(\d+)\r*\n$", data)
        if not match or int(match.group(1)):
            raise RuntimeError("ADB shell command did not complete successfully.")
        return data[:match.start()]

    def exists(self, path, kind="f"):
        if kind not in {"d", "f", "x"}:
            raise ValueError("Invalid path type")
        q = shlex.quote(path)
        return self.shell(f'if test -{kind} {q} && test ! -L {q}; then printf yes; fi') == b"yes"

    def _name(self, raw, directory):
        try:
            path=raw.decode("utf-8","strict")
        except UnicodeError:
            return None
        prefix=directory+"/"
        if not path.startswith(prefix):
            raise ValueError("Unexpected ADB path")
        name=path[len(prefix):]
        if not name or "/" in name or any(ord(c)<32 or ord(c)==127 or c in "\\:" for c in name):
            return None
        return name

    def names(self, directory, pattern):
        if not self.exists(directory, "d"):
            return []
        data = self.shell("find " + shlex.quote(directory) + " -maxdepth 1 -type f -name " + shlex.quote(pattern) + " -print0")
        names=[name for raw in data.split(b"\0") if raw and (name:=self._name(raw,directory)) is not None]
        if len(names) > 4096:
            raise ValueError("ADB directory exceeds inventory limit")
        return names

    def directories(self, directory):
        if not self.exists(directory,"d"):
            return []
        data=self.shell("find "+shlex.quote(directory)+" -mindepth 1 -maxdepth 1 -type d -print0")
        names=[name for raw in data.split(b"\0") if raw and (name:=self._name(raw,directory)) is not None]
        if len(names)>16384:
            raise ValueError("ADB ROM root exceeds inventory limit")
        return names

    def file_metadata(self,directory,extensions):
        # Only known ROM suffixes, only one directory level. stat emits sizes
        # and names via a NUL-delimited protocol: never open/read ROM contents.
        if not self.exists(directory,"d"):
            return []
        if not 0<len(extensions)<=32 or any(not re.fullmatch(r"\.[a-z0-9.]{1,16}",ext) for ext in extensions):
            raise ValueError("Invalid ROM inventory suffix")
        patterns=" -o ".join("-iname "+shlex.quote("*"+ext) for ext in extensions)
        script='for f; do [ ! -L "$f" ] || continue; s=$(stat -c %s "$f") || exit 1; printf "%s\\0%s\\0" "$s" "$f"; done'
        command="find "+shlex.quote(directory)+" -maxdepth 1 -type f \\( "+patterns+" \\) -exec sh -c "+shlex.quote(script)+" sh '{}' +"
        raw=self.shell(command).split(b"\0")
        if raw and raw[-1]==b"":
            raw.pop()
        if len(raw)%2 or len(raw)>8192:
            raise ValueError("Invalid or oversized ADB ROM metadata")
        result=[]
        for i in range(0,len(raw),2):
            if not re.fullmatch(rb"[0-9]{1,20}",raw[i]):
                raise ValueError("Invalid ADB ROM size")
            name=self._name(raw[i+1],directory)
            if name is not None:
                result.append((name,int(raw[i])))
        return result

def network_host(dev):
    """Return one verified private wlan IPv4 on the attached KNULLI, or blank."""
    try:
        # Metadata only; do not enable networking or probe another address.
        output=dev.shell("ip -o -4 addr show scope global").decode("utf-8","replace")
        from link import transport
        ips=set()
        for value in re.findall(r"\bwlan\d+\s+inet\s+([0-9.]+)/[0-9]+",output):
            try:
                ip=ipaddress.IPv4Address(value)
                if not ip.is_loopback and any(ip in net for net in transport._NETWORKS):
                    ips.add(str(ip))
            except ValueError:
                continue
        return next(iter(ips)) if len(ips)==1 else ""
    except Exception:
        return ""


def scan(entries,serial=None,progress=lambda *_:None):
    from link_v2.services import catalog_index, record, shell_launcher
    from link_v2.rom_inventory import adb_inventory,system_for_folder
    from link_v2.installed_metadata import adb_port
    progress("Проверка подключения и прошивки",0,0)
    dev = ADB(serial=serial)
    if not dev.exists(ROM_ROOT, "d"):
        raise RuntimeError("KNULLI ROM storage is not accessible.")
    index = catalog_index(entries)
    result = []
    folders = set(dev.directories(PORTS))
    names=dev.names(PORTS, "*.sh")
    rom_folders=[folder for folder in dev.directories(ROM_ROOT) if system_for_folder(folder) is not None]
    total=len(names)+len(rom_folders)+1
    done=0
    progress("Проверка установленных портов",done,total)
    for name in names:
        path = PORTS + "/" + name
        if dev.exists(path):
            header = dev.shell("head -c 192 " + shlex.quote(path))
            if shell_launcher(name, header):
                row = record(name, path, index,header=header)
                adb_port(dev,row,PORTS,name,header,folders,artwork=len(result)<16)
                result.append(row)
        done+=1
        progress("Проверка установленных портов",done,total)
    if len(result) > 1024:
        raise RuntimeError("Too many installed launchers.")
    def rom_progress(folder):
        nonlocal done
        done+=1
        progress("Чтение ROM: "+folder,done,total)
    progress("Чтение ROM и обложек",done,total)
    result.extend(adb_inventory(dev,ROM_ROOT,folders=rom_folders,progress=rom_progress))
    progress("Проверка сведений об устройстве",done,total)
    target = {"kind": "adb", "serial": dev.serial, "firmware": "knulli", "version": dev.version, "readOnly": True}
    target["usbStageSupported"] = dev.version=="gladiator-ii" and dev.exists(PORTS+"/autoinstall","d")
    if target["usbStageSupported"]:
        queued=set(dev.names(PORTS+"/autoinstall","*.zip"))
        target["queuedPackageIds"]=sorted(e["id"] for e in entries if e.get("source")=="PortMaster" and e.get("package") in queued)
    target["hubPresent"] = dev.exists(PORTS+"/AnberHub.sh") or dev.exists(PORTS+"/anberhub","d")
    current=PORTS+"/anberhub/current"
    if target["hubPresent"] and dev.exists(current):
        version=dev.shell("head -c 32 "+shlex.quote(current)).decode("ascii","replace").strip()
        if re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}",version):
            target["hubVersion"]=version
    host=network_host(dev)
    if host:
        target.update(networkHost=host,networkPort=22)
    progress("Библиотека прочитана",total,total)
    return sorted(result, key=lambda x:x["title"].casefold()), "KNULLI " + dev.version + " / USB", target


def inspect_rom(spec, serial):
    spec = _trusted(spec)
    dev = ADB(serial=serial)
    if not dev.exists(ROM_ROOT, "d"):
        raise RuntimeError("KNULLI ROM storage is not accessible.")
    folder = ROM_ROOT + "/" + SYSTEM_FOLDERS.get(spec.id, spec.id)
    directory_exists = dev.exists(folder, "d")
    core_dir = dev.exists(CORES, "d")
    names = (CORE_ALIASES.get(spec.id, spec.core), spec.core)
    core_path = next((CORES+"/"+name for name in dict.fromkeys(names) if core_dir and dev.exists(CORES+"/"+name)), "")
    core_state = "present" if core_path else "not_found_on_visible_storage" if core_dir else "unknown"
    retroarch = "/usr/bin/retroarch"
    emulator_present = dev.exists(retroarch, "x")
    bios_dir = dev.exists(BIOS, "d")
    bios_paths = tuple(BIOS+"/"+name for name in spec.bios_names if bios_dir and dev.exists(BIOS+"/"+name))
    bios_state = ("not_checked" if not spec.bios_names else
                  "files_present" if len(bios_paths)==len(spec.bios_names) else
                  "some_files_present" if bios_paths else
                  "not_found_on_visible_storage" if bios_dir else "unknown")
    return RomEnvironment(spec.id,spec.name,"knulli",ROM_ROOT,folder,directory_exists,
                          Path(core_path).name if core_path else names[0],core_state,core_path,
                          "present" if emulator_present else "unknown",retroarch if emulator_present else "",
                          bios_state,bios_paths,(CORES,) if core_dir else (), (BIOS,) if bios_dir else ())