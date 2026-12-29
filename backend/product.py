"""Descriptive product analytics over a single SQLite read snapshot."""
import datetime as dt
import itertools
import math
from collections import Counter, defaultdict

from .metrics import METRICS, WINDOW, bounds, host, summary

DAY = dt.timedelta(days=1)


def section(key, title, note, columns, rows):
    return dict(key=key, title=title, note=note, columns=columns, rows=rows)


def pct(n, d):
    return round(100*n/d, 2) if d else None


def comparison(db, current, baseline, selected):
    a, b = summary(db,current), summary(db,baseline)
    rows = []
    for key in selected:
        value, prior = a[key], b[key]
        delta = relative = None
        if value is not None and prior is not None:
            delta = round(value-prior, 2)
            relative = pct(delta,prior)
        rows.append([METRICS[key],value,prior,delta,relative])
    return section('comparison','Period comparison',
                   'Totals cover each entire range. Rate differences are percentage points. '
                   'Relative change is undefined for a zero baseline.',
                   ['Metric','Selected','Baseline','Difference','Change (%)'],rows)


def sessions(db, args):
    # The timestamp index limits the scan. SQLite sorts the selected range for streaming.
    rows = db.execute(f"""SELECT session_id,type,path,event_name,referrer FROM events
                         WHERE {WINDOW} ORDER BY session_id,timestamp,id""",args)
    for _, group in itertools.groupby(rows, key=lambda r:r['session_id']):
        yield group


def step_label(step):
    return dict(page_view='View',custom='Event',conversion='Convert')[step['type']] + ' · ' + (step['value'] or 'any')


def funnel(db, args, steps, name):
    reached = [0]*len(steps)
    total = 0
    for events in sessions(db,args):
        total += 1
        index = 0
        for event in events:
            step = steps[index]
            if event['type'] != step['type']:
                continue
            value = event['path'] if event['type']=='page_view' else event['event_name']
            if step['value'] and step['value'] != value:
                continue
            reached[index] += 1
            index += 1
            if index == len(steps):
                break
    rows = []
    for i,step in enumerate(steps):
        prev = reached[i-1] if i else None
        n = reached[i]
        rows.append([step_label(step),n,pct(n,prev),prev-n if i else None,pct(n,reached[0])])
    return section('funnel',name, f'{total:,} sessions examined. Steps must occur in order in one session. '
                   'Other events may occur between steps. Each session counts at most once per step.',
                   ['Step','Reached','From previous (%)','Lost','From entry (%)'],rows)


def monday(date):
    return date - DAY*date.weekday()


def retention(db,pid,start,end,cutoff,ages=8):
    # A visitor is new only if their earliest event in the whole project falls in range.
    # Stream visitor-days and keep only one visitor's active weeks in memory.
    args = bounds(pid,start,end)
    days = db.execute(f"""SELECT visitor_id,substr(timestamp,1,10) AS active_day
        FROM events AS e WHERE {WINDOW} AND NOT EXISTS (
            SELECT 1 FROM events AS old WHERE old.project_id=e.project_id
            AND old.visitor_id=e.visitor_id AND old.timestamp < ?)
        GROUP BY visitor_id,active_day ORDER BY visitor_id,active_day""", (*args,str(start)))
    cohorts = defaultdict(Counter)
    for _, group in itertools.groupby(days,key=lambda r:r['visitor_id']):
        weeks = {monday(dt.date.fromisoformat(r['active_day'])) for r in group}
        initial = min(weeks)
        cohorts[initial].update((week-initial).days//7 for week in weeks)
    rows, numerators = [], []
    for initial, counts in sorted(cohorts.items()):
        values = [counts[i] if initial+(7*i+6)*DAY<=cutoff else None for i in range(1,ages+1)]
        rows.append([str(initial),counts[0]]+[pct(v,counts[0]) if v is not None else None for v in values])
        numerators.append(values)
    data = section('retention','Weekly retention',
                   'Cohorts start Monday UTC and include first-ever visitors acquired in range. '
                   'A return is any event in that week. Dashes mark weeks not yet fully observed.',
                   ['First week','Visitors']+[f'W{i} (%)' for i in range(1,ages+1)],rows)
    data['returning'] = numerators
    return data


def wilson(n, total):
    """Pointwise 95% Wilson score interval for a binomial proportion."""
    if not total:
        return None,None
    z = 1.959963984540054
    p = n/total
    a = z*z/total
    center = (p+a/2)/(1+a)
    half = z*math.sqrt((p*(1-p)+a/4)/total)/(1+a)
    return round(100*max(0,center-half),2),round(100*min(1,center+half),2)


def acquisition(db,args):
    totals = defaultdict(Counter)
    for events in sessions(db,args):
        first, views, converted = None,0,False
        for r in events:
            if r['type']=='page_view':
                if first is None:
                    first = host(r['referrer'])
                views += 1
            elif r['type']=='conversion':
                converted = True
        if first is not None:
            group = totals[first]
            group['sessions'] += 1
            group['views'] += views
            group['converted'] += int(converted)
    return totals


def sources(db, current, baseline, limit):
    a,b = acquisition(db,current),acquisition(db,baseline)
    rows = []
    for key in sorted(set(a)|set(b),key=lambda k:(-a[k]['sessions'],-b[k]['sessions'],k))[:limit]:
        hits,n = a[key]['converted'],a[key]['sessions']
        rate = pct(hits,n)
        old = pct(b[key]['converted'],b[key]['sessions'])
        delta = round(rate-old,2) if rate is not None and old is not None else None
        rows.append([key,n,a[key]['views'],hits,rate,*wilson(hits,n),b[key]['sessions'],old,delta])
    return section('sources','Source performance',
                   f'Top {limit} sources by selected sessions. Sessions use the first page view. '
                   '95% Wilson intervals show sampling uncertainty, not causal impact.',
                   ['Source','Sessions','Views','Converted','Rate (%)','Low (%)','High (%)',
                    'Prior sessions','Prior rate (%)','Δ points'],rows)


def journeys(db,args,limit):
    paths, completed, edges = Counter(),Counter(),Counter()
    total = 0
    for events in sessions(db,args):
        total += 1
        path = []
        converted = False
        prev = None
        for event in events:
            if event['type']=='page_view':
                label = event['path']
            elif event['type']=='conversion':
                converted = True
                label = 'Goal · '+(event['event_name'] or 'conversion')
            else:
                label = 'Event · '+event['event_name']
            if prev is not None:
                edges[(prev,label)] += 1
            prev = label
            if len(path)<6:
                path.append(label)
            elif len(path)==6:
                path.append('…')
        key = tuple(path)
        paths[key] += 1
        completed[key] += int(converted)
    rows = [[' → '.join(path),n,pct(n,total),completed[path],pct(completed[path],n)]
            for path,n in paths.most_common(limit)]
    return [section('journeys','Session journeys',
                    f'{total:,} sessions. Top {limit} sequences show up to six actions. '
                    'An ellipsis means more actions followed. Conversions use the whole in-range session.',
                    ['Ordered actions','Sessions','Share (%)','Converted','Rate (%)'],rows),
            section('transitions','Most frequent transitions',
                    'Consecutive actions in one session, including repeats and steps beyond the sixth action.',
                    ['From','To','Occurrences'],[[a,b,n] for (a,b),n in edges.most_common(limit)])]
