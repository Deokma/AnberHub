# AnberHub

Independent game library for Anbernic Linux handhelds, targeting **RG40XX H / muOS** first. A single gamepad-friendly catalog for ports, downloads, installation and updates.

**0.1.8 preview. Not an official PortMaster or OldBits product. Tested on PC and ARM64 QEMU; physical handheld verification is pending.**

## What's implemented

- Official PortMaster catalog, public OldBits metadata and Deokma Ports with source filters, ready-to-run filter and keyboard search.
- Classic Explorer/Aero theme, floating light bands, antialiased DejaVu Sans, animated selection and detail transitions. Asynchronous public WebP/PNG/JPEG artwork loading with a finite on-device cache; OldBits portrait covers, five embedded own-port covers. PortMaster artwork URL map is refreshed when rebuilding the app; game catalog refreshes independently.
- Deokma port ZIPs: Everlasting Summer from the public source revision bd3ff4b (Knulli-tested; muOS pending) and Sonic DX R12 UI-cache test preview can be downloaded directly into anberhub/downloads for manual installation. Existing known R10/R11 installations (including the original sonicdx-r10-test directory) offer A: UPDATE R12 TEST; the updater verifies a pinned SHA-256, replaces only sonic-dx.aarch64, and preserves sonic-dx.aarch64.before-r12. Saves, disc images, settings and caches are untouched. Do not update during gameplay. R12 corrects two reproduced renderer cache issues; in-game subtitles still require hardware verification. [Corresponding R12 source](https://deokma.github.io/AnberHub/download/ports/sonicdx-muos-r12-ui-cache-source.tar.gz). No game files included. Harry Potter, Graveyard Keeper and Tiny Bunny are listed as porting, no published build yet.
- Native SDL2 640×480 UI built for AArch64 (Cortex-A53, glibc max 2.34), without a Python runtime on the handheld.
- Catalog refresh on launch and via Start; previous catalog is retained when offline.
- Compatible official PortMaster package queue: choose A, confirm, stream into the detected existing muOS PortMaster autoinstall folder, validate size and upstream MD5, then atomically publish the ZIP. Existing files are never overwritten. PortMaster handles the actual install and runtime dependencies.
- HTTPS release manifest, SHA256 validation, staged app updates on launch, retained previous version, and rollback. Only known files of older AnberHub-owned releases are cleaned; saves, ROMs and other ports are untouched.
- Independent [GitHub Pages](https://deokma.github.io/AnberHub/) Explorer-style library: floating Aurora wallpaper, fixed-size artwork slots, asynchronous decoding, lazy loading, and incremental results. Own-port WebP covers are local; upstream artwork is displayed from the original services when available. Metadata refreshes daily.

## Install the preview (experimental)

Download [AnberHub-muOS-preview.zip](https://deokma.github.io/AnberHub/download/AnberHub-muOS-preview.zip). Extract **both** AnberHub.sh and the sibling anberhub directory into the muOS Ports folder, then launch AnberHub. A supported PortMaster autoinstall directory and curl, sha256sum, tar are required for installation/updating; browsing works offline. The app does not install firmware or fetch commercial game content.

OldBits is split into Released (Available), Early access, and Upcoming (Coming soon / In development). The main library omits upcoming OldBits games; all statuses refresh with the upstream catalog. Upcoming entries are informational only. If its Hub is already installed on the SD card, select a released or early-access OldBits entry, press A, and confirm the external app handoff. No files are installed by AnberHub for OldBits.

Controls: D-pad up/down and left/right source, LB/RB page, X source, Y ready filter, Start refresh, A queue, B back/cancel. Keyboard: arrows, PageUp/Down, Tab, F6, F5, Enter and Escape. Hardware controller mapping remains to be verified on device.

Rollback from a terminal: run the installed anberhub/update.sh --rollback. This restores the previous version and disables auto-update until the app-owned auto-update.disabled marker is removed. Updates are validated against SHA256 over HTTPS; the manifest is not separately signed yet.

To undo the Sonic R12 test, close the game and use a file manager or SFTP to copy sonic-dx.aarch64.before-r12 over sonic-dx.aarch64 inside the installed sonicdx folder. Keep the backup. Case aliases on the same SD card are deduplicated by filesystem identity. If two distinct installations are found, or the installed executable has an unknown digest, use the manual ZIP instead. Back up your save before trying any new game build.

## Build and tests

    python tools/sync_catalog.py --out docs
    python -m unittest discover -s tests -p test_catalog.py
    python -m http.server 8000 --directory docs

Linux / WSL:

    cmake -S . -B build/host -DCMAKE_BUILD_TYPE=Release
    cmake --build build/host
    build/host/anberhub --catalog docs/catalog.tsv --windowed
    python3 tests/test_device.py

Run `bash tools/setup-image-sdk.sh` first to obtain the pinned, hash-checked static WebP SDK. ARM64: tools/build-muos.sh uses a Jammy-compatible cross SDK and SDL2 headers/libs (set ANBERHUB_MUOS_SDK and ANBERHUB_GRAPHICS_ROOT); tools/package.py creates the preview archive and release manifest after a successful ARM64 build.

## AnberHub Link (preview 0.3)

[Windows companion](link/README.md) sends your installed game assets over local SFTP. On muOS, select a supported game and press Y (Link), then confirm the request and transfer on PC. Seven curated recipes: Fallout 1/2, Sonic Mania, Diablo (DevilutionX), Stardew Valley Mainline, Duke Nukem 3D Atomic and Riddled Corpses. Found installed games appear first after local library discovery. PortMaster installs the port separately; Link only transfers original assets. Steam/GOG discovery, hash readback, safe resume per completed file, non-overwriting transfer, and nonce-bound progress are implemented. Synthetic and loopback tests pass; physical handheld verification remains pending. See [architecture](link/ARCHITECTURE.md).

## Next milestones

- Real hardware controls, network, install/runtime integration and thermal/memory verification.
- Replace the PortMaster autoinstall hand-off with a supported installer integration so users need not switch apps.
- OldBits: catalogue metadata and a user-confirmed handoff to an existing local OldBits Hub installation. No game-specific parameters or hidden download calls; after the external app exits, AnberHub restores the OldBits tab. Direct package installation requires a documented, authorized game-free source.
- User-owned ROM import and authorized homebrew downloads; no commercial ROM scraping, unauthorized download endpoints or game data hosted.

All game rights remain with their holders. PortMaster and OldBits are separate projects; entries link to their original source.
