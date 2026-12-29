"""Shared UTC range aggregations. Dashboard and product reports read the same metrics."""
import datetime as dt
from collections import Counter
from urllib.parse import urlsplit

WINDOW = 'project_id=? AND timestamp>=? AND timestamp<?'
METRICS = {
    'page_views': 'Page views', 'unique_visitors': 'Visitors', 'sessions': 'Sessions',
    'converted': 'Converted sessions', 'conversion_rate': 'Conversion rate (%)',
    'avg_session_seconds': 'Mean duration (s)'
}


def bounds(pid, start=None, end=None):
    # ISO timestamps sort between YYYY-MM-DD and YYYY-MM-DDZ, including 23:59:59.999999.
    return pid, str(start or ''), str(end or '9999-12-31') + 'Z'


def summary(db, args, *, rounded=True):
    views, visitors = db.execute(
        f"SELECT count(*) FILTER (WHERE type='page_view'), count(DISTINCT visitor_id) "
        f"FROM events WHERE {WINDOW}", args).fetchone()
    sessions = converted = micros = 0
    for first, last, hit in db.execute(
        f"SELECT min(timestamp),max(timestamp),max(type='conversion') FROM events "
        f"WHERE {WINDOW} GROUP BY session_id", args):
        sessions += 1
        converted += hit
        if first != last:
            span = dt.datetime.fromisoformat(last) - dt.datetime.fromisoformat(first)
            micros += (span.days*86400 + span.seconds)*1000000 + span.microseconds
    rate = 100*converted/sessions if sessions else None
    duration = micros/(1000000*sessions) if sessions else None
    if rounded and sessions:
        rate, duration = round(rate, 2), round(duration)
    return dict(page_views=views, unique_visitors=visitors, sessions=sessions, converted=converted,
                conversion_rate=rate, avg_session_seconds=duration)


def host(ref):
    try:
        return urlsplit(ref).hostname or 'direct'
    except ValueError:
        return 'direct'


def counts(db, args, field):
    # Expressions are fixed by the application, never supplied by the client.
    column = {'day':'substr(timestamp,1,10)', 'path':'path', 'device':'device',
              'browser':'browser', 'referrer':'referrer'}[field]
    return db.execute(f"SELECT {column},count(*) FROM events WHERE {WINDOW} "
                      "AND type='page_view' GROUP BY 1 ORDER BY 1", args)


def dashboard(db, args):
    result = summary(db, args)
    result.pop('converted')
    for key in ('avg_session_seconds','conversion_rate'):
        if result[key] is None:
            result[key] = 0
    weeks = Counter()
    daily = []
    for day, n in counts(db, args, 'day'):
        iso = dt.date.fromisoformat(day).isocalendar()
        weeks[f'{iso.year:04d}-W{iso.week:02d}'] += n
        daily.append(dict(date=day,page_views=n))
    result['daily'] = daily
    result['weekly'] = [dict(week=week,page_views=n) for week,n in sorted(weeks.items())]
    for key, field, label in [('top_pages','path','path'),('sources','referrer','source'),
                              ('devices','device','name'),('browsers','browser','name')]:
        grouped = Counter()
        for name, n in counts(db,args,field):
            grouped[host(name) if field=='referrer' else name] += n
        result[key] = [{label:name,'views':n} for name,n in sorted(grouped.items(),key=lambda x:(-x[1],x[0]))]
    return result
