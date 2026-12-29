"""CSV calculations and evidence-based website findings."""
import csv
import datetime as dt
import io
import math
import re
import statistics as stats
from collections import Counter, defaultdict
from itertools import combinations
from urllib.parse import urlsplit


def analyze_csv(text):
    if not isinstance(text, str) or not text or '\0' in text:
        raise ValueError
    text = text.removeprefix('\ufeff')
    # csv.reader accepts stray double quotes in unquoted fields even with strict=True.
    unquoted = re.sub(r'(?:^|(?<=[,\r\n]))"(?:[^"]++|"")*+"(?=[,\r\n]|$)', '', text)
    if '"' in unquoted:
        raise ValueError
    try:
        reader = csv.reader(io.StringIO(text, newline=''), strict=True)
        headers = [s.strip() for s in next(reader, [])]
        if not 1 <= len(headers) <= 40 or len(set(headers)) != len(headers):
            raise ValueError
        if any(not h or len(h) > 100 or ':' in h for h in headers):
            raise ValueError
        rows = []
        for row in reader:
            if len(row) != len(headers) or len(rows) >= 20000:
                raise ValueError
            rows.append(row)
    except csv.Error as exc:
        raise ValueError from exc
    if not rows:
        raise ValueError
    numeric, summary, correlations = {}, {}, {}
    missing = sum(not x.strip() for row in rows for x in row)
    for key, cells in zip(headers, zip(*rows)):
        try:
            values = [float(x) if x.strip() else None for x in cells]
        except ValueError:
            continue
        present = [v for v in values if v is not None]
        if not present or not all(map(math.isfinite, present)):
            continue
        summary[key] = dict(count=len(present), mean=stats.mean(present),
                            min=min(present), max=max(present))
        numeric[key] = values
    for a, b in combinations(numeric, 2):
        pairs = [(x, y) for x, y in zip(numeric[a], numeric[b]) if x is not None and y is not None]
        if len(pairs) < 2:
            continue
        xs, ys = zip(*pairs)
        if min(xs) == max(xs) or min(ys) == max(ys):
            continue
        # Scale before centering to avoid overflow on extreme finite inputs.
        sx, sy = max(map(abs, xs)), max(map(abs, ys))
        try:
            r = stats.correlation([x/sx for x in xs], [y/sy for y in ys])
        except stats.StatisticsError:
            continue
        correlations[f'{a}:{b}'] = round(r, 6)
    return dict(rows=len(rows), columns=headers, missing_values=missing,
                statistics=summary, correlations=correlations)


def insights(rows, today=None):
    """Use complete UTC days. Exclude today's partial counts from comparisons."""
    today = today or dt.datetime.now(dt.timezone.utc).date()
    day = dt.timedelta(days=1)
    end = today - day
    start, prior = today - 7*day, today - 14*day
    daily = Counter()
    sessions = [set(), set()]
    conversions = [set(), set()]
    views = [0, 0]
    landings = {}
    for row in rows:
        date = dt.date.fromisoformat(row['timestamp'][:10])
        if date >= today:
            continue
        view = row['type'] == 'page_view'
        if view:
            daily[date] += 1
        if date < prior:
            continue
        i = int(date >= start)
        sid = row['session_id']
        sessions[i].add(sid)
        if row['type'] == 'conversion':
            conversions[i].add(sid)
        if view:
            views[i] += 1
            if i:
                landings.setdefault(sid, row)

    findings = []
    sizes = list(map(len, sessions))
    counts = list(map(len, conversions))
    periods = dict(previous=[str(prior), str(start-day)], current=[str(start), str(end)])

    def add(kind, title, description, evidence, sample):
        findings.append(dict(type=kind, title=title, description=description,
                             evidence=evidence, sample_size=sample))

    if min(sizes) >= 30:
        rates = [100*c/n for c, n in zip(counts, sizes)]
        for kind, label, values, suffix, advice in [
            ('traffic_change', 'Page views', views, '', 'Check which landing pages and sources changed.'),
            ('conversion_change', 'Conversion rate', rates, '%', 'Review the conversion path and verify event tagging.')
        ]:
            old, new = values
            if not old or abs(new-old) < .2*old - 1e-10:
                continue
            delta = 100*(new-old)/old
            evidence = dict(previous_value=round(old, 4), current_value=round(new, 4),
                            change_percent=round(delta, 2), comparison_period=periods)
            if suffix:
                evidence.update(previous_conversions=counts[0], current_conversions=counts[1])
            add(kind, f"{label} {'up' if delta > 0 else 'down'} {abs(delta):.1f}%",
                f'{old:,.2f}{suffix} during {prior} – {start-day} compared with '
                f'{new:,.2f}{suffix} during {start} – {end}. {advice}', evidence,
                dict(previous_sessions=sizes[0], current_sessions=sizes[1]))

    if views[1] >= 30 and landings:
        converted = conversions[1].intersection(landings)
        baseline = len(converted)/len(landings)
        for field, best in [('source', True), ('page', False)]:
            groups = defaultdict(set)
            for sid, row in landings.items():
                key = (urlsplit(row['referrer']).hostname or 'direct') if best else row['path']
                groups[key].add(sid)
            ranked = [(len(ids & converted)/len(ids), key, len(ids), len(ids & converted))
                      for key, ids in groups.items() if len(ids) >= 30]
            if not ranked or not baseline:
                continue
            rate, key, n, hits = (max if best else min)(ranked)
            if (best and rate < baseline*1.2) or (not best and rate > baseline*.8):
                continue
            title = 'Top converting source' if best else 'Low converting landing page'
            advice = 'Examine this channel before scaling spend.' if best else 'Check the page’s offer and calls to action.'
            add(field, title, f'{key} converted {hits} of {n} sessions ({rate:.1%}) versus '
                f'{baseline:.1%} overall from {start} to {end}. {advice}',
                dict(group=key, conversions=hits, sessions=n, overall_conversions=len(converted),
                     overall_sessions=len(landings), period=periods['current']), dict(group_sessions=n))

    # Unsupervised nearest-neighbour outlier detection with leave-one-out calibration.
    history = [daily[end-day*i] for i in range(1, 29)]
    if min(history) > 0 and daily[end] and sum(history) >= 30:
        def distance(value, training):
            return stats.mean(sorted(abs(value-x) for x in training)[:3])
        typical = stats.median(history)
        calibration = [distance(x, history[:i]+history[i+1:]) for i, x in enumerate(history)]
        score = distance(daily[end], history)
        cutoff = max(3*stats.median(calibration), max(calibration), .2*typical, 3)
        if score > cutoff:
            add('anomaly', 'Unusual daily traffic',
                f'{daily[end]} views on {end} against a 28-day median of {typical:g}. '
                f'The three closest days differed by {score:.1f} views on average. '
                'Check campaigns, automated visits and tracking changes.',
                dict(day=str(end), views=daily[end], median=typical, mean_distance=round(score, 3),
                     threshold=round(cutoff, 3), baseline_start=str(end-28*day)), dict(baseline_days=28))
    return {'insights': findings}
