# InsightForge product analytics

## Data model and boundaries

The product workspace reads the selected project's SQLite events. Dataset imports and analyst conversations do not contribute events. Visitor and session identifiers come from the tracker. One browser can have multiple IDs after storage loss, and a shared browser can represent several people. The results describe recorded, consented activity. Gaps in consent or instrumentation can change every measure.

`backend/server.py` routes project requests to `backend/reports.py`. A report runs in one SQLite read transaction using parameterized queries and a fixed set of sections. No generated code or external model is involved. The frontend displays server-supplied rows as text. The schema in `backend/storage.py` adds a project-owned definitions table for funnels, reports and alerts. Names are unique within a kind and project. Writes use an immediate transaction. Deleting a project cascades to its definitions.

Dates are inclusive UTC calendar days. Each range covers 1–366 days ending no later than today. The default is the previous 30 complete days and the preceding equal-length period. Choose independent ranges for other comparisons. Today's events are partial. Forecasting and anomaly detection stop at yesterday at the latest. An event belongs to a range by its timestamp, even when its session crosses a boundary. Session actions sort by UTC timestamp, then insertion ID for ties.

## Metrics and comparisons

`backend/metrics.py` counts page view events, distinct visitors and distinct sessions. Visitors and sessions include all event types. A session converts once if it contains any conversion in the range. The rate is 100 times converted sessions divided by sessions. Duration is the time between the first and last in-range event, including idle time within the session. A single action contributes zero. The dashboard and comparison show the mean rounded to whole seconds and rates to two decimal places. The original dashboard returns zero for an undefined mean or rate. Reports show a dash and return JSON null.

Comparison differences use displayed selected minus baseline values. Rate differences are percentage points. Relative change is 100 times that difference divided by the baseline. A zero or missing divisor yields null. Different range lengths can change totals even when daily performance is stable. Overlapping periods share observations. These comparisons are descriptive.

## Behavior and acquisition

The calculations in `backend/product.py` use the following units.

- **Funnels** accept 2–8 ordered steps. A page step matches an exact path and other steps match exact event names, case sensitive. An empty value matches any event of that type. Scan each session once and accept the earliest match for the next step. Intervening actions are allowed. One event advances at most one step. Each session contributes at most once per step. For reach counts R, step conversion is 100 × Rᵢ / Rᵢ₋₁, losses are Rᵢ₋₁ − Rᵢ and overall completion is 100 × Rᵢ / R₁. A missing denominator gives null.
- **Retention** groups visitors by the Monday UTC of their first recorded project event. Exclude visitors with any earlier history before the selected start. Count each visitor once per active calendar week. W1 through W8 divide visitors active in that particular week by the original cohort size. Visitors can return after missing a week. A week still in progress or extending past the selection is null. The acquisition week can be partial. Completed weeks assume tracking was active throughout.
- **Journeys** group the first six actions of each session and add an ellipsis for longer sequences. Conversion uses the whole in-range session. Share uses all in-range sessions, including those outside the top rows. The separate transitions table counts every adjacent pair, including repeats and actions beyond six. One session may produce multiple transitions.
- **Sources** credit every in-range page view and the session's conversion indicator to the host on the first in-range page view. An absent host is direct. Sessions without page views have no source. The dashboard's existing referrer breakdown instead groups individual views by their own referrer. Source rows sort by selected session count, then baseline count, then host.
- **Source uncertainty** uses a pointwise 95% Wilson score interval. For n sessions, conversion proportion p, z = 1.959964 and a = z²/n, the endpoints are (p + a/2 ± z × √((p(1−p) + a/4)/n)) / (1 + a). Convert the endpoints to percentages. With n = 0 both are null. The binomial model assumes independent sessions with similar conversion chances within a source. Returning visitors can violate independence. Intervals describe individual rates, with no adjustment for searching many sources. They do not establish a causal ranking.

## Daily time series

`backend/series.py` counts page views on completed days. A day with only non-view events is observed with zero views. A day without any events has unknown tracking coverage and is treated as missing. This avoids false alarms from filling outages with zeros, but an actual complete traffic stop also looks like a gap.

**Forecast.** For a horizon h from 1 to 14 and cutoff T, use lag L = 7 × ceil(h/7). Predict the most recently observed matching weekday at T + h − L, requiring that exact anchor in the selected range. For each lag, collect absolute errors |y(t) − y(t−L)| over all observed pairs within the range. For n pairs, use the one-based rank ceil(0.90 × (n+1)) in sorted errors as the radius. Subtract and add it to the forecast, clipping the lower endpoint at zero. With fewer than nine pairs or a missing anchor, omit that prediction. Continuous daily coverage requires at least 16 days for the first week and 23 for both weeks.

The 90% bands are nominal, pointwise prediction intervals. They assume stable weekly seasonality and representative historical errors. Overlapping pairs can be dependent. Coverage is not guaranteed, especially after campaigns, releases, outages or rapid growth. A constant history may produce a zero-width band. Use the error-pair count to judge support. With historical date selections the forecast starts after the selected cutoff and ignores later observations.

**Anomalies.** For every eligible date, take the preceding 14 consecutive observed days, including history before the selected start when available. The tested date never enters its baseline. Let m be the median and MAD the median absolute deviation from m. Compute (views − m) / max(1, 1.4826 × MAD, √m). The normal-consistency factor rescales MAD, the count-noise floor reflects Poisson-like variation and the unit floor avoids division by zero. Flag absolute scores at least 3.5 before rounding. A missing day interrupts the window. This exploratory rule can flag predictable weekday peaks and has no formal false-positive guarantee. Check releases, source mix and tracking before attributing a cause. The existing Insights view retains its separate historical detector.

## Local API

Prefix these routes with `/api/projects/{id}`. Use JSON objects with `Content-Type: application/json`. Calls require a valid project. Invalid configurations return 400 and unavailable or cross-project definitions return 404. Use the loopback service only in a trusted local environment. Project scoping does not authenticate operators.

**Create a funnel** with `POST /definitions`. The response includes its numeric ID.

```json
{
  "kind": "funnel",
  "name": "Trial to purchase",
  "config": {
    "steps": [
      {"type": "page_view", "value": "/start"},
      {"type": "custom", "value": "trial"},
      {"type": "conversion", "value": "buy"}
    ]
  }
}
```

**Generate a report** with `POST /reports`. Replace 1 with the saved funnel ID. Omit both the funnel section and its ID if no funnel is needed.

```json
{
  "start": "2026-01-05", "end": "2026-01-11",
  "baseline_start": "2025-12-29", "baseline_end": "2026-01-04",
  "sections": ["comparison", "funnel", "retention", "journeys", "sources", "forecast", "anomalies"],
  "metrics": ["page_views", "unique_visitors", "sessions", "converted", "conversion_rate", "avg_session_seconds"],
  "funnel_id": 1, "limit": 10, "horizon": 7
}
```

The response has `project_id`, normalized `config` and ordered `sections`. Each section includes a key, title, note, columns and rows. Journeys also returns a transitions table. Retention adds the returning counts and forecasting adds up to 14 historical days for plotting. Metrics control comparison rows. The top-row limit for sources, journeys and transitions is 1–50 and defaults to 10. The horizon defaults to 7. An empty object requests the default comparison.

Send the same body to `POST /reports.csv` for UTF-8 CSV with a BOM, date preamble and separate rectangular tables. Missing results are blank. Formula-like text beginning with =, +, - or @ after whitespace receives a leading apostrophe. A download re-runs the report and can include intervening events.

To save, post a definition with kind `report`, a name and the report body as `config`. Dates are saved as absolute values. Re-run using the stored config. Editing a referenced funnel changes future calculations. Delete or unlink dependent reports before deleting a funnel. List with `GET /definitions`, replace the entire definition with `PUT /definitions/{definition_id}` or remove with `DELETE /definitions/{definition_id}`. A replacement must preserve the kind.

**Create an alert** with `POST /definitions`.

```json
{
  "kind": "alert", "name": "Weekly conversion below target",
  "config": {"metric": "conversion_rate", "op": "below", "threshold": 2.5, "days": 7, "enabled": true}
}
```

`GET /alerts` evaluates enabled rules over the last 1–90 complete UTC days. Use any comparison metric. Rates use percent units and durations use seconds. Strict `above` or `below` comparisons use unrounded aggregates. Equality is normal. A window with no sessions returns `no data`. Paused rules return `paused`. Enabled rules with data return `triggered` or `normal`. The dashboard and Alerts view check on load and the client polls every minute while visible. There is no background delivery, notification history or guarantee of detecting transient changes between checks.

## Verification and scale

Run the [README test commands](README.md#tests-and-source) from the project root. To isolate the product checks, run `python -B -m unittest discover -s tests -p test_product.py -v`. Tests create temporary databases and use a fixed report date. The 20 synthetic rows in [product-reference.csv](samples/product-reference.csv) enter the event API through the test fixture. Uploading the file in the dataset tool only analyzes the CSV.

| Reference | Expected result |
| --- | --- |
| Jan 5–11 compared with Dec 29–Jan 4 | 6 vs 2 views, 5 vs 2 visitors and sessions, 8 vs 5 seconds mean |
| Converted sessions | 3/5 vs 1/2, up 10 percentage points or 20% relative |
| /start → trial → buy | 4 → 2 → 1 sessions, 25% completion |
| Jan 5 cohort through Jan 25 | 4 acquired, 2 return W1, 1 returns W2. Ending Jan 19 hides W2 |
| Journeys | Two single /start paths out of five sessions, eight adjacent pairs overall |
| Source conversion | search.example 2/2 with 34.24–100% Wilson bounds, mail.example 0/2 with 0–65.76% |
| Jan 6–25 duration rule | 10 seconds / 8 sessions = 1.25 seconds, above 1.2 |
| Generated daily counts 1 through 28 | Day 29 predicts 22 with bounds 15–29. Day 36 predicts 22 with bounds 8–36 |
| 14 days at 100 followed by 135 or 60 | Scores +3.5 or −4. A missing baseline day suppresses the test |
| Separate stored project with 23 days at 1 followed by 8 | Spike score 7. Next prediction 1 with bounds 0–8 from 17 weekly errors, also checked in CSV |

SQLite groups session spans and page dimensions before Python builds the dashboard. Indexes cover project time, session lookup, visitor history and page-view dates. The client requests the active analysis on demand. Alert checks share one aggregation per distinct enabled window. Multi-section reports may scan the same events more than once. Session iteration streams sorted rows. SQLite may allocate temporary sort space, and Python counters still scale with distinct paths, transitions and sources. A top-row cap limits output size, not the number of groups examined. Keep ranges narrow on high-cardinality projects.

A local before/after check on 19,829 synthetic events measured approximately 517 ms and 320 ms respectively for a median of five warm `Application.analytics(1)` calls including JSON serialization and checksum. The returned JSON had the same checksum. These are local observations on one dataset. They exclude network latency, concurrent writers and browser rendering.
