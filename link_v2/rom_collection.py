"""Find a single matching raw ROM in an explicitly selected local collection.

No remote requests, metadata inference beyond conservative filename matching,
network paths, archive extraction, or traversal through links/reparse points.
A valid cartridge header does not prove authenticity, ownership or playability.
"""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import unicodedata

from link import store_discovery, transport
from link_v2.rom_environment import _validate_source, _check_header

_MAX_ENTRIES = 100_000
_MAX_DEPTH = 24
_AUTO_SYSTEMS = {"nes", "gb", "gbc", "gba", "n64", "nds", "megadrive", "mastersystem", "gamegear"}
# Only recognized region labels may be ignored, not version/revision, hacks,
# translations or other variants. Multiple region matches remain ambiguous.
_REGIONS = {"usa", "europe", "japan", "world", "asia", "australia",
            "korea", "china", "taiwan", "brazil", "canada", "france",
            "germany", "italy", "spain", "uk", "united kingdom", "russia"}


@dataclass(frozen=True)
class Match:
    state: str
    path: Path | None = None
    size: int = 0


def title_key(name):
    name = unicodedata.normalize("NFKD", str(name).casefold())
    name = "".join(c for c in name if not unicodedata.combining(c))
    while True:
        m = re.search(r"\s*\(([^()]*)\)\s*$", name)
        if not m or not set(x.strip() for x in m[1].split(",")) <= _REGIONS:
            break
        name = name[:m.start()]
    tokens = re.findall(r"[^\W_]+", name)
    # Catalogs may omit the generic English cartridge title suffix 'Version'.
    if len(tokens) > 1 and tokens[-1] == "version":
        tokens.pop()
    return " ".join(tokens)


def validate(spec, path, *, require_strict=False):
    """Check a local regular file and recognized raw cartridge header."""
    path, _ = _validate_source(spec, path)
    with transport._source(path) as stream:
        size = os.fstat(stream.fileno()).st_size
        if not 0 < size <= spec.max_size:
            raise ValueError("ROM size is outside the system limits")
        b = stream.read(512)
        _check_header(b)
        system = spec.id
        valid = None
        if system == "nes":
            if path.suffix.casefold() == ".nes":
                # Classic iNES, exact length; NES 2.0 requires a separate parser.
                valid = (len(b) >= 16 and b[:4] == b"NES\x1a"
                         and b[7] & 12 != 8 and b[4] > 0
                         and size == 16 + 16384*b[4] + 8192*b[5] + (512 if b[6]&4 else 0))
            else:
                valid = (len(b) >= 32 and b[:4] == b"UNIF")
        elif system in {"gb", "gbc"}:
            valid = (size >= 32768 and size % 16384 == 0 and len(b) >= 0x150
                     and b[0x104:0x108] == bytes.fromhex("ceed6666")
                     and b[0x14d] == (-sum(b[0x134:0x14d])-25)&255
                     and (system != "gbc" or b[0x143] in (0x80,0xc0)))
        elif system == "gba":
            # Official GBA fixed byte/checksum; logo prefix is identifying
            # metadata and not executed. Tiny valid homebrew is supported.
            valid = (size >= 192 and size % 4 == 0 and len(b) >= 192
                     and b[4:8] == bytes.fromhex("24ffae51")
                     and b[0xb2] == 0x96 and b[0xbd] == (-sum(b[0xa0:0xbd])-25)&255)
        elif system == "n64":
            valid = size >= 4096 and size % 4 == 0 and b[:4] in (
                bytes.fromhex("80371240"), bytes.fromhex("37804012"), bytes.fromhex("40123780"))
        elif system == "megadrive" and path.suffix.casefold() != ".smd":
            valid = size >= 512 and b[0x100:0x104] == b"SEGA"
        elif system in {"mastersystem", "gamegear"}:
            # Sega cartridge identification and region nibble. Some older
            # homebrew omits this header, so explicit manual choice can use
            # raw format/size checking, not automatic title matching.
            regions = {3,4} if system == "mastersystem" else {5,6,7}
            for offset in (0x7ff0,0x3ff0,0x1ff0):
                if size >= offset+16:
                    stream.seek(offset)
                    head=stream.read(16)
                    if head[:8] == b"TMR SEGA":
                        valid = (head[15] >> 4) in regions
                        break
        elif system == "nds":
            # ROM header: ARM9/ARM7 file offsets and sizes must lie inside ROM.
            def word(offset):
                return int.from_bytes(b[offset:offset+4], "little")
            valid = (size >= 512 and len(b) >= 512
                     and b[0xC0:0xC4] == bytes.fromhex("24ffae51")
                     and all(0x200 <= word(o) < size and 0 < word(s) <= size-word(o)
                             for o,s in ((0x20,0x2c),(0x30,0x3c))))
        if valid is False:
            raise ValueError("ROM header does not match the selected system")
        if require_strict and valid is None:
            raise ValueError("Automatic verification is unsupported for this format")
        return size


def find(root, spec, title, *, cancel=lambda: False,recursive=True):
    if spec.id not in _AUTO_SYSTEMS:
        return Match("unsupported")
    root = Path(root)
    if not store_discovery._plain(root, True):
        return Match("error")
    key = title_key(title)
    if not key:
        return Match("not-found")
    matches, invalid, count = [], 0, 0
    stack = [(root, 0)]
    try:
        while stack:
            if cancel():
                return Match("cancelled")
            directory, depth = stack.pop()
            if depth > _MAX_DEPTH:
                return Match("error")
            # Refuse a changed or linked directory before reading it.
            if not store_discovery._plain(directory, True):
                return Match("error")
            with os.scandir(directory) as entries:
                for entry in entries:
                    count += 1
                    if count > _MAX_ENTRIES or cancel():
                        return Match("cancelled" if cancel() else "error")
                    path = Path(entry.path)
                    info = entry.stat(follow_symlinks=False)
                    if entry.is_symlink() or getattr(info, "st_file_attributes", 0)&0x400:
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if recursive and not entry.name.startswith("."):
                            stack.append((path, depth+1))
                        continue
                    if (not entry.is_file(follow_symlinks=False) or path.suffix.casefold() not in spec.extensions
                            or title_key(path.stem) != key):
                        continue
                    try:
                        size = validate(spec, path, require_strict=True)
                    except (OSError, ValueError):
                        invalid += 1
                        continue
                    matches.append((path, size))
                    if len(matches) > 1:
                        return Match("ambiguous")
    except (OSError, ValueError):
        return Match("error")
    if len(matches) == 1:
        return Match("found", *matches[0])
    return Match("invalid" if invalid else "not-found")
