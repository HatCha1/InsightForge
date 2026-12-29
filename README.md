# InsightForge

A single-operator analytics workspace for local use. The dashboard reads project events and CSV analyses from SQLite. No API key, package install, CDN, or paid service is needed. The anomaly detector learns from the project's historical counts on this computer.

## Start here

On Windows, double-click **Start InsightForge.cmd** for your own workspace or **Start Demo.cmd** for sample data. The browser opens automatically. Keep the terminal window open while using the app. Close that window to stop the server. If a server is already running, open its address in your browser.

Use Python 3.12 or newer and a modern browser. Open PowerShell or a terminal in the project folder containing this README.

```powershell
python --version
python backend/server.py
```

Open [the workspace](http://127.0.0.1:8000/). If Windows uses the Python launcher, substitute `py -3.12` for `python`. Stop the server with Ctrl+C. Restart with the same command to reopen the database. A new installation begins with no projects.

For a separate demonstration, run the following command and open [the demo](http://127.0.0.1:8017/).

```powershell
python backend/server.py --demo --port 8017
```

This creates `demo.sqlite3` with 30 days of generated traffic, custom events, conversions and a synthetic sales dataset when there are no projects in it. Dates are relative to the first launch. The demo uses the same analytics code and is labeled throughout. Its data stays separate from the normal workspace. The demo history does not roll forward on subsequent launches.

| Option | What it controls |
| --- | --- |
| `--port 8000` | Loopback TCP port |
| `--db PATH` | Persistent SQLite file. Defaults to `INSIGHTFORGE_DB` or `backend/insightforge.sqlite3`. Use a file on a local writable disk. |
| `--demo` | Separate demonstration database. Mutually exclusive with `--db`. |
| `--collector https://metrics.example.com` | HTTPS origin to use in generated embed tags for a separately provisioned collector proxy. Omit any trailing slash or path. |

The database includes uploaded CSV text. Choose a location outside synced folders if you do not want a sync provider to copy it. Back up the database with the server stopped. Deleting a project removes its events, saved datasets, results and rate records. Existing backups are unaffected.

## Product analytics

Open [Product analytics](http://127.0.0.1:8000/#product) or try the [synthetic demo](http://127.0.0.1:8017/#product) after starting the corresponding server. Select a website in the sidebar. All tabs use that project's stored events. CSV uploads remain separate datasets.

1. In **Compare**, choose two inclusive UTC ranges or use **Previous period** to fill an equal-length baseline. Click **Apply dates**. The default covers the last 30 complete days.
2. In **Funnels**, name a funnel. For the demo, keep the first page view blank and type `purchase` in the conversion step. Save to see reach and drop-off. Add custom steps to track other actions.
3. Explore **Retention**, **Journeys** and **Sources**. **Forecast** and **Anomalies** use completed days and indicate where history is insufficient.
4. In **Reports**, select sections and metrics, then **Generate report**. Use **Download CSV** for the current configuration. Save a named report to rerun it later with the same dates.
5. Under **Alerts**, select a metric, threshold and window of complete days. Triggered rules appear on the dashboard. Checks run in the visible app. There is no email delivery or background scheduler.

The [technical guide](TECHNICAL.md) covers algorithms, assumptions, API requests, performance and expected results for [the synthetic reference events](samples/product-reference.csv). See the [changelog](CHANGELOG.md) for upgrade notes.

## Ask InsightForge

Open [the analyst](http://127.0.0.1:8000/#analyst) or [try the synthetic demo](http://127.0.0.1:8017/#analyst). Select a project, then choose Website analytics or a saved CSV in **Data source**. Import a CSV through **Data import** first. Click a suggested question or type your own. Expand **Show calculation data** to inspect counts and denominators. The browser holds the conversation in memory. New chat, switching sources or projects, and reloading clear it.

| Ask | How the analyst answers |
| --- | --- |
| Why did traffic decrease yesterday? | Checks the two most recent complete UTC days, verifies the direction of movement and finds the largest referring-host change in that direction. A change in counts cannot prove a cause. |
| Which traffic source has the highest conversion rate? | Ranks sources by converted sessions divided by sessions with a page view. A session is assigned to its first page view in the period. Repeated conversions count once. |
| Which pages are performing poorly? | Uses the same conversion measure grouped by landing page, starting with the lowest rate. Small groups are flagged. These exploratory rankings include small groups that the automated Insights view may suppress. |
| What trends can you identify over the past 30 days? | Shows recorded daily views and compares equal halves, dropping the middle day for odd lengths. Offers a comparison to the preceding period of the same length when data is available. |
| What about the last 7 days? | Repeats the preceding website analysis over the new dates. Try a date like 2026-01-01 or an inclusive range like 2026-01-01 to 2026-01-31. |
| Are there any unusual patterns in my dataset? | Checks numeric fields with at least four values. Outliers fall below Q1 minus 1.5 times the interquartile range or above Q3 plus that amount. Examples use one-based data row numbers, excluding the header. |
| Are visits and orders correlated? | Uses the selected import's Pearson correlations and counts the complete pairs. The result describes association, with no claim of cause. |
| What is average revenue? | Matches the column name in your question. For a follow-up, try “What is the median of that?” |

Website questions default to the previous 30 complete UTC days, independently of dashboard filters. Ranges can span 1–366 days. You can also ask about visitors, session counts, average session duration, conversion rates, missing values, and numerical summaries. The analyst supports a defined set of analyses. It cannot establish why a visitor acted, forecast a business outcome, join projects or run arbitrary queries. Inspect the reported range and grouping whenever a question could have multiple interpretations.

### Optional LLM interpretation

Local statistics works without a key. To interpret additional paraphrases, configure a trusted Chat Completions compatible endpoint in the server environment. The endpoint must accept a messages array, model name, max_tokens and bearer authentication. Use the full HTTPS endpoint URL. Plain HTTP is allowed only on loopback. A provider may charge for requests. The server rejects redirects.

In PowerShell, replace the example endpoint and model with your provider's values. The masked prompt keeps your key out of shell history.

```powershell
$env:INSIGHTFORGE_LLM_URL = 'https://your-provider.example/v1/chat/completions'
$env:INSIGHTFORGE_LLM_MODEL = 'your-model'
$env:INSIGHTFORGE_LLM_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'Provider API key' -AsSecureString)).Password
try { python backend/server.py } finally { Remove-Item Env:INSIGHTFORGE_LLM_KEY }
```

Start the server from that session and check **Use LLM for question interpretation** in the analyst. The switch defaults to off. Only the current question and classification instructions are sent. Avoid including private values in the question itself. The API key remains on the server. Files, stored events, query results and prior conversation are excluded from the provider request.

The model can suggest one allowed analysis label. Explicit local matches take precedence. Python performs the analysis using fixed database reads and local calculations. Model-generated answers, code, statistics and SQL are never run or displayed. Provider timeouts and malformed responses fall back to the local parser. An unsupported question returns a limitation instead of invented evidence.

## Try a real tracking request locally

1. In the regular workspace on port 8000, create a dedicated project named Local test with the domain `127.0.0.1:8080`. Copy its tracking ID.
2. In a second terminal in this folder, run `python -m http.server 8080 --bind 127.0.0.1 --directory samples`.
3. Open [the example website](http://127.0.0.1:8080/). Enter the ID. Choose **Allow analytics** to load the tracker and send a page view. Use the action buttons to send a custom event and a conversion. **Stop** ends collection and removes the stored identifiers.
4. Return to the dashboard and refresh. With one fresh session and one conversion you should see one view, one visitor, one session and a 100% conversion rate. Additional conversions in the same session increase the event count only. Use the sidebar to change projects.
5. Stop the sample server with Ctrl+C. Use a separate project for production traffic.

The example respects Do Not Track and Global Privacy Control. A privacy signal or a blocked script can prevent collection. Check the exact domain and port if an event fails. The local app never installs the tracker on its own dashboard.

## Website integration

Create a project using the exact hostname of the page that will load the script, including a nonstandard port. On the dashboard, scroll to **Project tracking** and copy the snippet. Insert it only after the visitor has opted in. The consent attribute asserts a decision already made by your site's consent flow. The script does not implement a consent banner.

```html
<script defer src="https://metrics.example.com/tracker.js?id=if_1"
        data-consent="granted" referrerpolicy="no-referrer"></script>
```

Replace the example origin and ID with yours. The script sends the first page view after it loads. For a single-page site, call `InsightForge.page()` once after each subsequent route change. After load, the following calls return promises indicating whether the API accepted the event.

```js
await window.InsightForge?.track('view_product')
await window.InsightForge?.convert('purchase')
```

On withdrawal call `window.InsightForge?.stop()` and stop including the script on future pages. Use anonymous event names and paths. Exclude paths containing account IDs, emails or other private values. The script omits query strings, fragments, cookies and full referrers. It records a coarse browser and device category. It uses random per-project visitor IDs in local storage and tab sessions in session storage, rotated after 30 minutes of inactivity. If storage is unavailable the identifiers last for the current page only. The app does not retain request IPs or raw user agent headers.

**Hosting boundary.** The supplied Python service listens on loopback. A loopback snippet reaches the visitor's own machine. For external visitors, provision an HTTPS reverse proxy on the collector machine for only `GET /tracker.js` and `OPTIONS` and `POST /api/events`. Forward to the local server with Host set to `127.0.0.1:8000` or the corresponding configured port. Preserve the browser Origin header and query string. Limit request sizes, apply ingress controls and configure log retention there. Configure the site's script and connection policies to allow your collector. Set `--collector` to that public HTTPS origin when launching the workspace. This option only changes the generated snippet. It does not deploy a service.

Keep all dashboard, import, and management routes private. The local service has no multi-user authentication. Tracking IDs are public routing identifiers. Browser origins are checked against project domains, but direct API clients can send forged data. Use a production ingestion gateway and separate access controls before serving untrusted traffic.

## Data and calculations

- Dashboard date filters include both endpoints in UTC. They filter events before calculating metrics. Sessions use distinct session IDs. Unique visitors use distinct visitor IDs across all event types. Average session duration is the mean of each session's last timestamp minus its first, rounded to seconds. A single event contributes zero seconds.
- Conversion rate is 100 times distinct converted sessions divided by all sessions, rounded to two decimals. Event activity counts every custom and conversion event.
- Views, paths, referring hosts, devices and browsers count page views. Empty referrers are direct. Daily and ISO-week reports omit empty dates in the API. Within ordinary chart ranges the browser fills gaps with zero counts. Hover or focus the chart and use arrow keys. The dashboard shows the seven leading pages and up to six entries per distribution. Percentages use the full distribution.
- **Insights** compares the last seven completed UTC days with the previous seven. It requires 30 sessions in each period, a nonzero baseline and a relative movement of at least 20%. This measures practical changes, without claiming statistical significance or causation. Source and landing-page findings use the first page view per session within the latest week. Groups need 30 sessions and a conversion rate at least 20% above or below the overall landing-session rate as applicable.
- The local unsupervised anomaly model compares yesterday's view count with its three nearest neighbors among the prior 28 days. It requires views on each day and at least 30 baseline views. The mean absolute neighbor distance must exceed all leave-one-out baseline distances, three times their median, 20% of the historical median and three views. Expand **View evidence** for measured counts and thresholds. Missing history can suppress findings. There is no generative model or external data transfer for analysis.
- **Data import** previews eight rows, counts blanks including whitespace, computes count, mean, min and max on finite numeric columns, and plots equal-width histograms excluding missing cells. Pearson correlations use rows where both values exist and require at least two pairs and two varying columns. Export JSON from a saved analysis. CSV imports never feed website metrics.
- Use UTF-8 comma-separated files with 1–40 unique nonblank headers of up to 100 characters without colons, 1–20,000 data rows and matching field counts. The JSON upload including escaping must fit in 2 MiB. Try the synthetic `samples/demo-sales.csv` with 12 rows and two missing values. The original CSV is available again through its scoped detail endpoint.

## API reference

Send JSON objects using `Content-Type: application/json`. Successful JSON responses use the same media type. Errors have an `error` message. HTML and static resources have their own content types. Replace `{id}` with a numeric project ID.

| Method and path | Result |
| --- | --- |
| GET /api/projects | List projects |
| POST /api/projects | Create with name and domain, returning 201 and the tracking ID |
| DELETE /api/projects/{id} | Permanently remove this project and its data |
| POST /api/events | Accept a validated event, returning 202. Limit of 120 accepted requests per tracking ID in a rolling 60 seconds. Excess returns 429. Request limit 8 KiB. |
| GET /api/projects/{id}/analytics | Summary, time series and breakdowns. Optional start and end in YYYY-MM-DD format |
| GET /api/projects/{id}/activity | Event totals with the same date filters |
| GET /api/projects/{id}/insights | Findings, evidence and sample sizes |
| GET, POST /api/projects/{id}/definitions | List or create saved funnels, reports and alert rules |
| PUT, DELETE /api/projects/{id}/definitions/{definition_id} | Replace or remove a project definition |
| POST /api/projects/{id}/reports | Calculate requested report sections from stored events |
| POST /api/projects/{id}/reports.csv | Calculate the same configuration and download UTF-8 CSV |
| GET /api/projects/{id}/alerts | Evaluate the project's rules and return their current status |
| GET /api/projects/{id}/analyst | Lists project datasets and whether optional LLM interpretation is configured |
| POST /api/projects/{id}/analyst | JSON question of up to 600 characters. Optional import_id, use_llm boolean and context returned by the last answer. Returns status, mode, explanation, caveat, recommendation, evidence and chart values. |
| POST /api/projects/{id}/imports | Send filename and csv as strings to save an analysis |
| GET /api/projects/{id}/imports | List saved analyses in creation order |
| GET /api/projects/{id}/imports/{import_id} | Retrieve one analysis and its source CSV |

Example event body for a dedicated test project

```json
{
  "tracking_id": "if_1",
  "visitor_id": "anon-a",
  "session_id": "session-a",
  "type": "page_view",
  "path": "/pricing",
  "timestamp": "2026-01-01T12:00:00Z",
  "referrer": "https://search.example",
  "device": "Desktop",
  "browser": "Firefox"
}
```

Use `page_view`, `custom` or `conversion`. Custom events require `event_name`. Timestamps require a timezone. The service normalizes timestamps to UTC and keeps only the referrer hostname for reporting.

## Tests and source

```powershell
python -m unittest discover -s tests -v
node --test tests/tracker.test.mjs
```

The second command is optional and uses Node.js 20+ built-ins. The application itself only requires Python. The Python suite launches ephemeral loopback servers with temporary databases. It runs the 14 saved AgentForge examples in order, checks response types, exercises concurrent ingestion, reopens SQLite and verifies known statistics. The tracker suite uses isolated browser storage and a captured transport to check consent, payloads and session rotation.

The HTTP entry point is `backend/server.py`. Transactions and metric queries live in `backend/storage.py`, statistical analysis in `backend/analysis.py`, and synthetic event generation in `backend/demo.py`. The interface, interactive SVG chart and embeddable tracker are in `frontend/`.

The analyst uses `backend/analyst.py` for calculations, `backend/analyst_llm.py` for the optional provider and `frontend/analyst.js` for chat. The analyst tests in `tests/test_analyst.py` use synthetic data and a controlled provider transport. They require no live credentials.

InsightForge originated as an AgentForge project and is maintained here as a standalone application.
