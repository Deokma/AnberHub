"""Built-in, offline recipes for already installed PortMaster ports.

Only user-selected original game assets are copied. The port shell, binaries,
accounts, saves, and store clients are not distributed or installed by recipes.
Required paths are relative to the selected game folder. Recipe components use
the destination casing; source lookup is case-insensitive.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Recipe:
    catalog_id: str
    title: str
    appid: str
    port_dir: str
    destination_suffix: tuple[str, ...]
    source_names: tuple[str, ...]
    required_files: tuple[str, ...]
    required_dirs: tuple[str, ...]
    file_patterns: tuple[str, ...]
    copy_tree_dirs: tuple[str, ...]
    source_url: str


def _recipe(package, title, appid, directory, names, files, trees=(), suffix=(), patterns=()):
    return Recipe(
        catalog_id=f"pm:{package}.zip", title=title, appid=appid, port_dir=directory,
        destination_suffix=suffix, source_names=names, required_files=files,
        required_dirs=trees, file_patterns=patterns, copy_tree_dirs=trees,
        source_url=f"https://portmaster.games/port/?name={package}",
    )


# Windows mainline game data only: explicit runtime namespaces and retail files.
# Never import Mods, ModSource, save-backups, smapi-internal, StardewModdingAPI
# or an unrecognized file at the root of a modded installation.
STARDEW_REQUIRED = ("Stardew Valley.exe", "Stardew Valley.dll", "Stardew Valley.deps.json",
    "Stardew Valley.runtimeconfig.json", "StardewValley.GameData.dll", "MonoGame.Framework.dll",
    "Steamworks.NET.dll", "steam_api64.dll")
STARDEW_PATTERNS = ("System.*.dll", "Microsoft.*.dll", "api-ms-win-*.dll",
    "Stardew Valley.xml", "StardewValley.GameData.xml", "MonoGame.Framework.xml",
    "BmFont.dll", "CPExtBmFont.dll", "Galaxy64.dll", "GalaxyCSharp.dll", "GalaxyCSharpGlue.dll",
    "Lidgren.Network.dll", "liblwjgl_lz4.dll", "libopenal.1.dylib", "libopenal.so.1",
    "libSDL2-2.0.0.dylib", "libSDL2-2.0.so.0", "libSkiaSharp.dll", "SDL2.dll",
    "SkiaSharp.dll", "soft_oal.dll", "lwjgl_license.txt", "lz4_license.txt", "TextCopy.dll", "xTile.dll",
    "mscorlib.dll", "netstandard.dll", "WindowsBase.dll", "clretwrc.dll", "clrjit.dll",
    "coreclr.dll", "createdump.exe", "dbgshim.dll", "hostfxr.dll", "hostpolicy.dll",
    "mscordaccore*.dll", "mscordbi.dll", "mscorrc.dll", "msquic.dll", "ucrtbase.dll", "steam_appid.txt")

# A recipe is a file layout, not a proof of purchase or a version guarantee.
# Retail Diablo I only. Hellfire has additional files and is not part of this recipe.
# Sonic Mania is not Sonic Adventure DX; the latter does not accept Data.rsdk.
_ENTRIES = (
    _recipe("fallout2", "Fallout 2", "38410", "fallout2", ("Fallout 2", "Fallout2"),
            ("critter.dat", "master.dat", "patch000.dat"), ("data",)),
    _recipe("fallout1", "Fallout 1", "38400", "fallout1",
            ("Fallout", "Fallout 1", "Fallout Classic", "Fallout: A Post Nuclear Role Playing Game"),
            ("critter.dat", "master.dat"), ("data",)),
    _recipe("sonic.mania", "Sonic Mania", "584400", "sonicmania",
            ("Sonic Mania", "SonicMania"), ("Data.rsdk",)),
    _recipe("devilutionx", "DevilutionX (Diablo)", "", "devilutionx",
            ("Diablo", "Diablo Classic", "Diablo + Hellfire"), ("diabdat.mpq",)),
    _recipe("stardewvalleymainline", "Stardew Valley", "413150", "stardewvalleymainline",
            ("Stardew Valley", "StardewValley"), STARDEW_REQUIRED, ("Content",),
            suffix=("gamedata",), patterns=STARDEW_PATTERNS),
    _recipe("duke.nukem.3d", "Duke Nukem 3D", "", "rednukem",
            ("Duke Nukem 3D Atomic Edition", "Duke Nukem 3D"), ("duke3d.grp","duke.rts"),
            suffix=("gamedata",)),
    _recipe("riddledcorpses", "Riddled Corpses", "369890", "riddledcorpses",
            ("Riddled Corpses", "RiddledCorpses"), ("data.win",), suffix=("assets",), patterns=("*.ogg",)),
)
RECIPES = {r.catalog_id: r for r in _ENTRIES}
DEFAULT_RECIPE = RECIPES["pm:fallout2.zip"]
