# ROM source catalogs — local preview

The optional `catalog` section displays metadata from a user-configured,
authorized source. It does not retrieve archives, run AJAX steps or install a
game when a catalog is opened. Existing explicit original-file downloads,
source import, and local ROM handling are unchanged. Only use sources that
permit automated catalog access; a license note is not proof of permission.

A single provider can cover several built-in ROM system IDs. Example
(synthetic domain, no real site is hardcoded):

```json
{
  "sources": [{
    "id": "my-homebrew",
    "name": "My homebrew library",
    "base_url": "https://example.test",
    "license_note": "Synthetic example; own or authorized files only",
    "platform_map": {"gb":"handheld","snes":"sixteen-bit","psx":"disc"},
    "catalog": {
      "list_url": "{base_url}/library/{system_slug}/",
      "next_page_regex": "<link rel=\"next\" href=\"([^\"]+)\"",
      "item_regex": "<a class=\"item\" href=\"([^\"]+)\">([^<]+)</a>",
      "item_url_group": 1,
      "item_title_group": 2,
      "max_pages": 5,
      "max_items": 100,
      "timeout": 20
    }
  }]
}
```

- A nonempty `platform_map` takes precedence over `system`. At most 32 entries
  are accepted before normalization; values must be safe slug strings.
  Built-in aliases in `device/systems.json` normalize to canonical IDs.
  Unknown catalog keys are omitted with one warning per configuration. If all
  keys are unknown, import fails explicitly; conflicting aliases also fail.
  With an originally empty map, a valid single `system` is required.
  Legacy non-catalog configs retain their previous validation and mapping
  for PC and other URL templates. No system IDs or target paths change.
- Every page/redirect uses the existing HTTPS allowlist, DNS/TLS pinning, and
  HTTP validation. No scripts, authentication challenges or external files
  are downloaded. Catalog metadata has a ceiling of 20 pages, 500 unique
  entries per source/platform, 2 MiB response, bounded regex and a 90-second
  request budget. Page links may contain pagination queries; item URLs with
  credentials, query strings, fragments, other hosts or invalid paths are
  rejected. The optional preexisting license rule is checked on every page.
- ROMs shows installed files and **Available from sources** below them.
  Opening a system loads fresh cached metadata or fetches missing/expired
  listings through the existing background helper. Start refreshes from the
  first page; errors keep the old valid data. Search includes source titles.
  Catalog items have title, URL and size (null when the source provides no size).
  Metadata entries are distinct from installed files and cannot be removed
  with Y. Select a catalog provider in Download sources to browse its list; Start
  refreshes just that provider and B returns. A catalog entry can initiate an
  authorized download only when the provider declares a license marker verified
  on the game page, with no AJAX or inline script resolution. All other entries
  are metadata only. Explicit URL entry remains for non-catalog providers.
- `anberhub/catalog-cache/<source-id>-<system>.json` contains source,
  system, fetched_at, last_url, items and the config fingerprint. TTL 24h;
  a config change invalidates only its matching entry. Safe directory
  traversal, atomic replacement, cache size limit and validation prevent
  corrupted cache content from altering the app. No cookies or authentication
  headers are persisted in the cache. Pagination query is stripped from
  last_url. The UI snapshot contains titles/IDs, not source URLs.
- At most 1500 catalog entries per platform are surfaced in the compact
  native snapshot to keep memory bounded. All catalog pages and regex tests are
  synthetic, not a third-party service integration.

## Test

```sh
python3 -m unittest discover -s tests -p 'test_*.py'
python3 tests/check_rom_ui.py  # after building the native host target
```
