# Changelog

## 0.3.1 - Tiny Bunny preview

- Download the verified Tiny Bunny port ZIP from Deokma Ports. Bring your own game files; the archive contains no game data, audio or Ren'Py runtime. No changes to ROM source providers or authorization.

## 0.3.0 - ARM64 preview

### Library and controls

- Start an installed ROM from its details with A. AnberHub releases SDL before starting the emulator and returns to the selected platform on exit. Emulator and core discovery uses known directories. Local overrides take executable and core names.
- Hold the D-pad to scroll. Switch between Latin and Cyrillic search keyboards with LB or RB. Reconnect a controller without restarting.
- Show a stronger selection frame, cover art in ROM details, context-sensitive button hints and clearer progress in Downloads. Selecting a saved ROM source takes you to its Browse entry.
- Recognize an existing KNULLI PortMaster queue at `/userdata/roms/ports/autoinstall` alongside the muOS paths.

### Performance and recovery

- Refresh the port catalogue independently of installs. Validate replacements and parse ROM lists off the rendering thread. Keep the selected game through reordering and defer list changes during confirmation.
- Cancel off-screen artwork requests, retry missing tiles after one minute and reuse a normalized title index for the active platform. Avoid duplicate pixel buffers and repeated cache directory scans.
- Reject partial HTTP responses. Pause waiting packages after a network or storage-space failure. In Downloads, Start resumes waiting items and A retries a failed package. Return to the original source for ROMs and personal game data.
- Keep the original ROMs during explicit legacy import. Opening a platform no longer moves files. Protect incomplete FAT/exFAT copies and retain unreadable download history.
- Stage the first catalogue copy and fall back to the bundled catalogue if the installed cache is unreadable. Check rollback files before switching versions and restore the previous pointer after a failed switch.
- Keep the three-member update format. Exercise the 0.2.14 upgrade, manager migration and rollback with local archives. Physical muOS and KNULLI checks remain pending.

### ROM library and incremental catalog metadata

- Separate installed games, browsing and source management. Add cover galleries, search, list/grid views and platform photographs with attribution.
- Load cover artwork with three asynchronous workers, prioritize the visible page and prefetch the next page; retain bounded memory/disk caches and no game-file requests.
- Keep OldBits artwork in portrait 5:7 frames in game cards and grids.
- Apply IPv4-first artwork transport consistently to OldBits, PortMaster and ROM covers; retry without forcing IPv4 only on bounded connection failures.
- Resolve public box art by normalized title, punctuation and region using an offline filename index for 18 platforms (52,979 entries).

- Fetch up to three pages at a time; Load more appends a deduplicated batch. Refresh starts from page one and preserves the previous cache on errors.
- Per-source/platform cache records continuation, exhaustion and page count. A 30-second batch and 600-second session budget apply; full CLI catalog remains compatible.
- Metadata only; download authorization, HTTPS, existing transport, extraction and source configuration remain unchanged. No opaque query tokens are persisted.

## 0.2.13 — catalog diagnostics

- Show a safe HTTP status, DNS, TLS, timeout or cache error for failed catalog refreshes. Existing cache stays intact and failed requests are not retried.
- Add offline error and cache-preservation regressions.

## 0.2.12 — ROM catalog browser and platform validation

- Selecting a catalog source opens its own results instead of the URL keyboard. Start refreshes only that provider; back returns to Download sources.
- Metadata-only entries remain browseable. Licensed GET-only game pages can be selected without entering URLs, with explicit confirmation and a cache-bound selection ID.
- Expose catalog errors and retain previous valid cache. Offline backend and SDL navigation coverage.

- Normalize built-in catalog system aliases and log skipped unknown system IDs once per configuration. Reject maps with no recognized platforms and conflicting aliases. Preserve legacy non-catalog validation.
- Add offline synthetic import, normalization, error and legacy compatibility tests.

## 0.2.11 — BusyBox compatibility hotfix

- Verify the compressed release size and SHA-256, decompress with gzip into a bounded temporary tar file, then list/extract through plain tar. Supports muOS BusyBox builds without tar -z.
- Preserve explicitly confirmed updates, exact member checks, cleanup, and rollback. Recognize and back up the two known previous updater variants.
- The 0.2.10 AArch64 application binary is unchanged; the Settings version comes from the verified release pointer.
- Confirmed the original failure and successful corrected extraction on the actual RG40XX H.

## 0.2.10 — ARM64 preview

- Settings displays the installed version from the current release pointer.
- Update checks and downloads prefer IPv4, with a bounded fallback to the normal address family only after connectivity errors. TLS verification stays enabled.
- Known previous confirmation updater migrates safely with a separate backup. A customized script is still not replaced.
- Specific update failure status for DNS, connection, timeout, HTTP, TLS and invalid local update helper. ROM listing text reflects configured metadata catalogs.
- Verified on the RG40XX H: ordinary DNS timed out even at 12 seconds; IPv4 returned the public release manifest in 0.26 seconds. The matching updater hotfix completed a manual check successfully without installing or deleting anything.

## 0.2.9 — local preview (not published)

- Optional metadata catalog per authorized JSON source.
- One provider can map multiple built-in ROM platforms; nonempty
  `platform_map` takes precedence over single `system`.
- Bounded metadata pagination and item validation via existing HTTPS client.
- Separate 24-hour cache per provider and platform, atomic writes and stale
  cache retention on refresh failure; configuration changes invalidate cache.
- New Available from sources section, source filtering and Start Refresh
  in ROM library. Search includes catalog titles; no automatic game downloads.
- Synthetic catalog, cache and SDL interaction regressions.
- Public GitHub repository, releases and Pages manifest remain unchanged.
