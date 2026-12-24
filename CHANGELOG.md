# Changelog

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
