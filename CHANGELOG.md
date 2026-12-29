# Changelog

## 2026-12-28 · Product analytics

### Added

- A project-specific Product analytics workspace with side-by-side UTC ranges, an equal-length previous-period shortcut and CSV downloads.
- Saved ordered funnels, weekly retention heatmaps, session journeys, action transitions and first-page traffic source comparisons with Wilson intervals.
- Daily page view forecasts up to 14 days ahead with nominal 90% prediction bands and a rolling median-based anomaly screen.
- Custom multi-section reports and configurable in-app threshold alerts with pause, resume and edit controls.
- A synthetic event fixture, known-answer statistical checks, HTTP and CSV coverage, persistence, validation and project isolation tests. See the [technical guide](TECHNICAL.md).

### Changed

- Dashboard metrics use SQLite aggregates and shared range logic. Dashboard data loads when needed. Alert rules share calculations across matching windows.
- Product queries use read snapshots. Date and row limits bound results. Incomplete retention weeks and unsupported forecasts are shown as unavailable.
- The HTTP handler drains small rejected request bodies so Windows clients can read the JSON validation error before the connection closes.

### Upgrade notes

Stop the previous server and back up the SQLite file. Start the updated server with the same database path and reload the browser. Startup adds indexes and the definitions table automatically. Index construction may slow the first launch on a large database. No new runtime dependency or API key is required. Existing tracking, dashboard, dataset, Insights and conversational analyst routes remain available. The source archive excludes local databases and credentials.
