# AnberHub

Independent game library for Anbernic Linux handhelds, targeting **RG40XX H / muOS** first. A single gamepad-friendly catalog for ports, downloads, installation and updates.

**[Download AnberHub 0.3.1 for ARM64](https://deokma.github.io/AnberHub/downloads/AnberHub-0.3.1-ARM64.zip)** · [SHA-256](https://deokma.github.io/AnberHub/downloads/SHA256SUMS) · [Changelog](CHANGELOG.md)

This independent preview targets muOS and KNULLI. The ARM64 build has been tested under QEMU. Physical RG40XX H verification is pending.

Already installed? Open **Settings → Check for updates**, confirm version **0.3.1** with A and let AnberHub restart. For a fresh install, follow the [installation instructions](#install-the-preview-experimental).

### Testing 0.3.1

Build with `bash tools/build-muos.sh` and package with `python3 tools/package.py --out build/test-0.3.1`. Use a separate test folder for the ZIP so the existing installation and version pointers remain intact. Keep `AnberHub.sh` and its sibling `anberhub` directory together. Unpacking a ZIP over an installation bypasses the update and rollback checks.

- muOS and KNULLI use the same ARM64 binary. A compatible SDL2, glibc 2.34 or later and the usual shell tools are required. The ROM manager requires Python 3 and a matching emulator and core. PortMaster must already be installed for its installer or queue.
- Use LB/RB to change ROM tabs or switch search keyboards. Select switches between covers and list. A opens file details, then A launches. Y asks before removing a file. Browsing never migrates files automatically.
- If a package download fails, reconnect, open Downloads and use Start to resume waiting items. Select a failed package and press A to retry it from the beginning. ROMs and personal game data require re-selection from the original source.
- Run `python3 tests/check_rom_package.py`, `python3 tests/check_rom_arm64.py` and `python3 tests/check_release_upgrade.py 70fee48 build/test-0.3.1` after packaging. The last check uses the 0.2.14 ZIP from commit `70fee48` to exercise the upgrade and rollback offline.

## Incremental source catalogs

ROM source browsing is cache-first. Selecting a source loads up to three metadata pages; use the last row, **Load more**, for the next batch. Start refreshes the selected source. The existing list stays visible during a batch and the previous cache survives errors. Requests have a 30-second batch budget; the session has a 50-page, 600-second ceiling. Only validated metadata is listed. Catalog download authorization remains unchanged.

## Source catalogs (0.2.9 preview)

One authorized JSON source can now map multiple ROM platforms using the existing `platform_map`. ROMs loads a 24h per-source/platform metadata cache, lists available titles separately from installed files, and refreshes with Start. See [source catalog configuration and limits](docs/SOURCE_CATALOG.md). No source or archive is automatically installed.

## Confirm updates (0.2.8 preview)

AnberHub checks the release manifest in the background on launch. When a newer version is available, a dialog shows the installed version, offered version and package size. **A Update now** downloads and verifies only that exact offered release, then restarts AnberHub. **B Later** dismisses the offer for this session without downloading the archive. Settings → Check for updates checks again on demand. A network failure leaves the existing version available.

- The new launcher no longer runs an automatic installer; calling the updater without a command is a no-op, preserving compatibility with the old launcher.
- Existing installations with the exact known legacy updater are migrated by the verified manager, with the old script retained as `update.sh.before-prompt`. Customized updaters are not overwritten; install the full preview ZIP manually to obtain the new launcher/updater.
- Manual update consent binds the version, SHA-256 and size. If the manifest changes during confirmation, it must be confirmed again. Existing ROMs, saves, sources, appearance and download history remain untouched. Rollback disables automatic offers; manual checking remains available. A previously staged identical release can be reselected after validation.
- Local tests cover the declined offer, manifest changes, verified apply/restart and legacy migration. Catalog refresh and package downloads remain separate.

## Library, downloads and setup (0.2.7 preview)

The Home view adds **My library** and **Downloads**. Existing 0.2.6 appearance preferences migrate automatically with the new tiles visible. They can be reordered or hidden in Appearance; Settings always remains reachable.

- **Download center:** confirmed compatible catalogue packages can be queued (up to 16 waiting). One worker runs at a time. After each job, the next package is resolved against the current catalogue and revalidated before dispatch. A failed or interrupted catalogue download can be retried with A; Y removes a waiting entry or cancels a safe active download. The official installer is never interrupted while installing. Real downloaded bytes, speed and estimated remaining time are available for package downloads; original-game-file and ROM operations show their real stage, not made-up byte progress. History retains up to 48 records across launches. Queue dispatch and history live in `anberhub/.download-history.tsv`; no URLs or credentials are stored there. A streamed transfer cannot yet be resumed from a partial file; retry starts from the beginning.
- **My library:** scans the detected Ports directory and app-owned downloads, listing real local shell launchers separately from verified/archive-only and pending installer files. A launches a validated local launcher only after confirmation, then AnberHub returns on exit. A launcher is not proof of complete or playable game data. No automatic uninstall or deletion of game files/saves is performed. Start refreshes the local inventory. ROM files remain in the ROM library.
- **Game cards:** press SELECT (F7 on USB keyboard), or X → Open game details. Cards include the original cover, catalogued source/status, compatibility, archive size when known, and whether original data is needed. A applies the same trusted install/download validation and confirmation; Y adds original files where supported. No unverified screenshot/description is invented.
- **First-time setup:** six pages for welcome, storage detection, theme/layout, ROM folder, authorized-source guidance and review. New packaged installs offer it automatically; existing users can open Settings → First-time setup. The wizard only detects current storage and saves appearance choices after explicit confirmation. It never creates/moves ROM folders, installs games or changes source accounts. `anberhub/.setup-v1.done` remains outside versioned folders.
- Native SDL regression: `python3 tests/check_hub_ui.py`. Synthetic fixtures exercise real game-card navigation, local launcher handoff and return, setup persistence, actual streamed local package bytes and a serial two-package queue. No external game data is downloaded during tests.

## Appearance preview (0.2.6)

Open **Home → Settings → Appearance**. Change a value with Left/Right (or A), and view it immediately. Start saves the configuration; B cancels and restores the previous settings.

- Four independent palettes: Aero Glass (default), Xbox-inspired NXE, Midnight and Classic. Animations can be turned off.
- List + cover, six-cover grid, or a horizontal carousel for game catalogues. D-pad navigates according to the selected layout; LB/RB pages. A and Y retain their existing install/data actions. The ROM library retains its dedicated file-list workflow.
- Optional larger list titles and a home-tile editor. In the editor: A hides/shows a section, LB/RB reorders it, Start accepts the draft, B undoes changes. Settings cannot be hidden. Restore defaults is available; Start commits all pending changes.
- The compact `anberhub/.appearance.tsv` file persists on the SD card outside the versioned application folders. Invalid settings fall back to defaults. Only local UI preferences are written, never game or save data.
- A bounded asynchronous artwork gallery holds at most 12 textures and fetches one cover at a time. Embedded covers work offline; other art appears as it becomes available. No new runtime dependencies.
- Tests: `python3 tests/check_appearance_ui.py` after a host build; offline fixtures exercise themes, layouts, navigation, saving/cancelling and hiding/reordering tiles. Third-party themes, favorites and installation history are separate future additions.

## New handheld interface (0.2.5 preview)

- Home: choose All games, PortMaster, OldBits, Deokma ports, ROM library or Settings with the D-pad and A. OldBits has separate released, early access and upcoming groups.
- In the catalogue, up/down selects a game; left/right or LB/RB scrolls by a page. A confirms the visible package action, Y adds your original game files for supported ports. X opens search and filters; B returns to Home.
- Search: D-pad and A choose characters; Y erases, Start applies. A USB keyboard works too.
- Settings contains appearance, catalogue refresh, help and exit. Existing installation workflows and data are kept.
- 0.2.4 uses one 640×480 grid with matching panel edges, evenly spaced catalogue rows, consistent button heights, centred keyboard keys and measured text wrapping.

### 0.2.5 UI review fixes (local preview; not published)

- The URL editor has five rows with lowercase/uppercase switching on LB (Page Up on USB), all requested URL punctuation, a 512-character maximum, automatic horizontal scrolling, caret and length indicator. Existing URL validation is unchanged: query strings, credentials and fragments still cannot be saved or sent as manual source URLs. The additional keys are input affordances, not relaxed network rules.
- All games now includes upcoming catalogue entries (not installable). The total equals PortMaster + all OldBits categories + Deokma.
- ROM library shows the chosen system name in the breadcrumb, icons, singular/plural counts, and the actual backend-owned folder. When no source is configured, A imports JSON directly; otherwise A chooses an authorized source. B returns to the previous level.
- X opens local ROM filename search; empty search clears the filter. Y removes only the selected exact filename after confirmation. Start refreshes the list. Names wrap or truncate within their allotted pixel width.
- PortMaster actions say Install port; Deokma ZIP packages say Download ZIP, because they only download an archive; ROMs say Get a ROM or Import source JSON depending on available sources.
- No changes to providers.py, recipes.py, source persistence, backend limits, updater archive format or external services. Example filenames and temporary folders in screenshots are synthetic test fixtures, not included in the release. Physical muOS/Knulli verification is still pending.

## What's implemented

- Official PortMaster catalog, public OldBits metadata and Deokma Ports with source filters, ready-to-run filter and keyboard search.
- Classic Explorer/Aero theme, floating light bands, antialiased DejaVu Sans, animated selection and detail transitions. Asynchronous public WebP/PNG/JPEG artwork loading with a finite on-device cache; OldBits portrait covers, five embedded own-port covers. PortMaster artwork URL map is refreshed when rebuilding the app; game catalog refreshes independently.
- Deokma port ZIPs: Everlasting Summer from the public source revision bd3ff4b (Knulli-tested; muOS pending) and Sonic DX R12 UI-cache test preview can be downloaded directly into anberhub/downloads for manual installation. Existing known R10/R11 installations (including the original sonicdx-r10-test directory) offer A: UPDATE R12 TEST; the updater verifies a pinned SHA-256, replaces only sonic-dx.aarch64, and preserves sonic-dx.aarch64.before-r12. Saves, disc images, settings and caches are untouched. Do not update during gameplay. R12 corrects two reproduced renderer cache issues; in-game subtitles still require hardware verification. [Corresponding R12 source](https://deokma.github.io/AnberHub/download/ports/sonicdx-muos-r12-ui-cache-source.tar.gz). No game files included. Harry Potter, Graveyard Keeper and Tiny Bunny are listed as porting, no published build yet.
- Native SDL2 640×480 UI built for AArch64 (Cortex-A53, glibc max 2.34); the on-device installer and source backend use Python 3.
- Catalog refresh on launch and via Start; previous catalog is retained when offline.
- Compatible official PortMaster installation: choose A, confirm, download to the existing autoinstall directory, check size and upstream MD5, and invoke the installed official HarbourMaster CLI on that exact ZIP. No custom archive extraction. If the CLI is unavailable or fails, keep the verified ZIP for the normal PortMaster autoinstall workflow; do not report it installed. Existing differing ZIPs are never overwritten. Ports may require the user's owned game files.
- HTTPS release manifest, SHA256 validation, a user-confirmed update offer, retained previous version, and rollback. Only known files of older AnberHub-owned releases are cleaned; saves, ROMs and other ports are untouched.
- Independent [GitHub Pages](https://deokma.github.io/AnberHub/) Explorer-style library: floating Aurora wallpaper, fixed-size artwork slots, asynchronous decoding, lazy loading, and incremental results. Own-port WebP covers are local; upstream artwork is displayed from the original services when available. Metadata refreshes daily.

## Install the preview (experimental)

Download [AnberHub-muOS-preview.zip](https://deokma.github.io/AnberHub/download/AnberHub-muOS-preview.zip). Extract **both** AnberHub.sh and the sibling anberhub directory into the muOS Ports folder, then launch AnberHub. A supported PortMaster autoinstall directory and curl, sha256sum, tar are required for installation/updating; browsing works offline. AnberHub is a launcher and library manager; content acquisition is user-driven. OldBits uses its original installed Hub; there is no documented per-game public installation API. AnberHub returns to the selected catalog entry after the Hub closes.

OldBits is split into Released (Available), Early access, and Upcoming (Coming soon / In development). The main library omits upcoming OldBits games; all statuses refresh with the upstream catalog. Upcoming entries are informational only. If its Hub is already installed on the SD card, select a released or early-access OldBits entry, press A, and confirm the external app handoff. No files are installed by AnberHub for OldBits.

Controls: D-pad up/down and left/right source, LB/RB page, X source, Y ready filter, Start refresh, A queue, B back/cancel. Keyboard: arrows, PageUp/Down, Tab, F6, F5, Enter and Escape. Hardware controller mapping remains to be verified on device.

Rollback from a terminal: run the installed anberhub/update.sh --rollback. This restores the previous version and disables automatic update offers until the user manually confirms a new update or removes the app-owned auto-update.disabled marker. Updates are validated against SHA256 over HTTPS; the manifest is not separately signed yet.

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

## On-device store acquisition (0.2.0 preview)

Install the official PortMaster port using A, select the same game and press Y. Choose Steam to scan a Steam Guard QR on your phone, authorize your own account, then download the files the port requires. No Windows companion is required for this workflow. The open-source ARM64 [DepotDownloader 3.4.0](https://github.com/SteamRE/DepotDownloader/releases/tag/DepotDownloader_3.4.0) is retrieved only when needed and validated against pinned SHA256 hashes. Steam handles entitlement checks; credentials and remembered login are not requested. This is a preview, with five built-in Steam recipes (Fallout 1 and 2, Sonic Mania, Stardew Valley Mainline, Riddled Corpses). Actual account sign-in, compatible game builds, and Steam TLS on the handheld have not yet been verified. Not all titles have compatible ports.

For GOG and other original assets, choose Local files: put the extracted original game files under `anberhub/import/<port-folder>` and let AnberHub validate and install them. Direct GOG account authentication/download is not implemented yet. Windows Link remains optional. Existing conflicting game data and saves are not overwritten. Completed download cache is retained for retries. No ROMs or retail game files are included in this release.

## Custom download sources (0.2.1 preview)

Select a supported installed PortMaster game, press Y, choose My sources, then Add. Enter a direct HTTPS address of a ZIP containing your own original game files (D-pad + A for characters, Y erases, Start saves; a USB keyboard also works). Save up to five addresses per game and press A on a saved source to download, unpack, validate the built-in recipe and install. Y removes only the saved address. A ZIP can contain files at the root or inside one top-level game folder. URLs are stored on the SD card in `anberhub/custom-sources.tsv`; do not include passwords, tokens or query strings. The source must allow a direct HTTPS download. Web pages, login links and unsupported game layouts are not download sources. Existing files are kept on mismatch. ZIP traversal, links, duplicate paths and oversized archives are rejected. Only game data is copied into the existing port; ZIP executables are not launched by the installer.

## Declarative source providers (0.2.2 preview)

See [provider configuration and ARM64 build instructions](docs/PROVIDERS.md). Import your own `sources.import.json` or a direct HTTPS JSON address. The `examples/sources.json` templates are opt-in only, contain no credentials or game links, and are not installed automatically. The neutral HTTP engine supports bounded multi-hop resolution, explicitly allowed hosts, ZIP and optional 7z/RAR via system libarchive. Existing direct ZIP, Steam, local original files and Windows Link paths remain unchanged.

### 0.2.2 review fixes (unpublished)

- Provider parsing ignores unmatched optional regex captures, accepts empty local configurations and boolean HTML attributes, and rejects control characters in labels. Exact allowed HTTPS hosts and TLS verification remain mandatory. Public-address fallback handles unavailable IPv6/IPv4 endpoints; configured Referer is limited to allowed HTTPS hosts with query removed, while cookies stay on the base host only.
- Direct ZIP addresses and redirects require HTTPS port 443. Downloads have a two-hour limit and ZIP magic is checked before unpacking. ZIP central-directory limits are validated independently of private Python APIs. Optional libarchive formats are detected individually; decompression runs with a 384 MiB memory limit and ten-minute deadline.
- The one-use local bridge tolerates unrelated requests within its five-second deadline; input, token, approved target and atomic install checks remain in force. Missing provider configurations no longer create destination folders. QR collection tolerates terminal colors and blank lines; status errors use fixed messages without credentials or paths.
- No new dependencies, update format changes or packaged game data. Third-party sites, actual RAR archives, Steam account sign-in and a physical muOS device remain unverified in this review. Importing an empty config is a no-op merge; to clear the local list, edit the active sources.json to contain an empty sources array.

### 0.2.2 declarative POST preview (unpublished)

- Opt-in `ajax_steps` supports up to four form-encoded POST requests for documented, authorized source APIs when ordinary HTML resolution finds no link.
- Responses are bounded to 2 MiB; JSON validation, scoped captures, cancellable 0-60 second waits, HTTPS host checks and separate request budgets protect the resolver. Only same-host method-preserving HTTP 307/308 redirects are accepted; ambiguous 301/302/303 fail closed and form data cannot be forwarded off-host. Server-imposed waits are respected; no browser, script execution, cookie jar or login bypass.
- Existing GET sources and local source settings remain unchanged. No updater-format changes or new dependencies. Only use APIs the provider authorizes you to automate; game ownership alone does not authorize downloading from unrelated sources. No third-party service was contacted for testing.

### 0.2.2 ROM library preview (unpublished)

- A separate ROMs tab lists emulator platforms, locally installed ROM files, and compatible user-defined source configurations. PortMaster, OldBits, Steam/GOG and the existing per-game source lists keep their previous workflows.
- The system registry describes safe relative folder aliases, file extensions, archive policies and size limits. AnberHub chooses an existing ROM root, or uses its private `anberhub/roms` fallback with an explicit warning. That fallback may require manual firmware configuration.
- Source files use the same validated `sources.json` schema, with optional `system` (for example `psx`). Add an authorized provider, select the platform and enter the game page URL explicitly. No source-specific parser or real ROM endpoint ships with AnberHub.
- Downloads are staged and verified, up to 8 GiB compressed and expanded and up to eight matching files per installation. Existing content and saves are never overwritten. Arcade ROM sets remain intact rather than being flattened. AnberHub does not start emulators.
- Sources are added by the user via sources.json. AnberHub does not ship source configurations.
- See [ROM library setup and limits](docs/ROMS.md). Real hardware firmware scanner behavior and external source APIs remain unverified.

## Next milestones

- Real hardware controls, network, install/runtime integration and thermal/memory verification.
- Verify the official PortMaster installer on actual hardware and complete secure GOG account sign-in.
- OldBits: catalogue metadata and a user-confirmed handoff to an existing local OldBits Hub installation. No game-specific parameters or hidden download calls; after the external app exits, AnberHub restores the OldBits tab. Direct package installation requires a documented, authorized game-free source.
- User-owned ROM import and authorized homebrew downloads; AnberHub does not host or distribute game content.

All game rights remain with their holders. PortMaster and OldBits are separate projects; entries link to their original source.
