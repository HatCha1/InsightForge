"""Question routing and local, evidence-backed analysis. All reads use the active project."""
import csv
import datetime as dt
import io
import math
import re
import statistics
from collections import Counter, defaultdict
from urllib.parse import urlsplit

from . import analyst_llm

WEB = {'traffic', 'sources', 'pages', 'conversions', 'sessions', 'duration', 'visitors', 'trends'}
DATA = {'summary', 'outliers', 'correlation', 'missing'}
DAY = dt.timedelta(days=1)


def utc_today():
    return dt.datetime.now(dt.timezone.utc).date()


def result(title, answer, caveat='', action='', headers=(), rows=(), chart=None, status='ok'):
    return dict(status=status, title=title, answer=answer, caveat=caveat,
                recommendation=action, evidence=dict(headers=headers, rows=rows), chart=chart)


def chart(title, rows, column, kind='bars'):
    return dict(title=title, kind=kind, labels=[r[0] for r in rows], values=[r[column] for r in rows])


def unsupported(dataset):
    hint = ('Try “Which columns are correlated?” or “Find unusual values in my dataset.”'
            if dataset else 'Ask about traffic, sources, conversions or landing pages. For CSV questions, select a dataset first.')
    return result('I can’t answer that from this source', hint, status='unsupported')


def local_intent(q, dataset):
    if dataset:
        for intent, pattern in (
            ('outliers', r'unusual|outlier|anomali|abnormal|strange|odd |extreme'),
            ('missing', r'missing|null|blank|incomplete|empty cells?|gaps'),
            ('correlation', r'correlat|relationship|related|association|move together|connected'),
            ('summary', r'summari[sz]e|summary|statistics|overview|describe|average|mean|median|minimum|maximum|\bmin\b|\bmax\b|how many rows|total|sum of'),
        ):
            if re.search(pattern, q):
                return intent
    else:
        if re.search(r'\bdataset\b|data set|\bcsv\b|spreadsheet|uploaded file|columns?', q):
            return 'unsupported'
        if re.search(r'\b(bounce|revenue|profit|country|countries|city|cities|gender|demographics|roi|cost)\b',q):
            return 'unsupported'
        for intent, pattern in (
            ('sources', r'\bsources?\b|referr|channel'),
            ('pages', r'landing page|which pages?|poorly|underperform|worst page|best page|top pages?'),
            ('conversions', r'conver[st]|goal complet'),
            ('visitors', r'visitors?|unique users?'),
            ('duration', r'duration|time on site|time spent|how long|session length'),
            ('sessions', r'\bsessions?\b'),
            ('trends', r'trends?|patterns?|over time|trajectory'),
            ('traffic', r'traffic|page ?views?|visits?|how many views|site views'),
        ):
            if re.search(pattern, q):
                return intent
    return None


def period(q, previous):
    """Return inclusive UTC dates. Never substitute the most recent stored day for yesterday."""
    today = utc_today()
    dates = re.findall(r'\b\d{4}-\d\d-\d\d\b', q)
    if dates:
        if len(dates) > 2:
            raise ValueError
        start, end = dt.date.fromisoformat(dates[0]), dt.date.fromisoformat(dates[-1])
    elif 'yesterday' in q:
        start = end = today-DAY
    elif 'today' in q:
        start = end = today
    elif re.search(r'\blast month\b', q):
        end = today.replace(day=1)-DAY
        start = end.replace(day=1)
    elif re.search(r'\blast week\b', q):
        end = today-(today.weekday()+1)*DAY
        start = end-6*DAY
    elif re.search(r'\bthis (week|month)\b', q):
        start = today.replace(day=1) if 'month' in q else today-today.weekday()*DAY
        end = today
    elif match := re.search(r'\b(\d+|seven|thirty|one|two|four|a)\s*(days?|weeks?)\b', q):
        count = {'seven':7, 'thirty':30, 'one':1, 'two':2, 'four':4, 'a':1}.get(match[1],match[1])
        n = int(count)*(7 if match[2].startswith('week') else 1)
        if not 1 <= n <= 366:
            raise ValueError
        start, end = today-n*DAY, today-DAY
    elif re.search(r'\b(past|last|previous|this|next|since|before|after|between|tomorrow|year|quarter|20\d\d)\b',q):
        raise ValueError
    elif previous:
        start, end = dt.date.fromisoformat(previous['start']), dt.date.fromisoformat(previous['end'])
    else:
        start, end = today-30*DAY, today-DAY
    if not 0 <= (end-start).days < 366 or end > today or start.year < 2:
        raise ValueError
    return start, end


def source(row):
    return urlsplit(row['referrer']).hostname or 'direct'


def rankings(events, by_page, q):
    first, converted = {}, set()
    for row in events:
        if row['type']=='page_view':
            first.setdefault(row['session_id'], row)
        elif row['type']=='conversion':
            converted.add(row['session_id'])
    if not first:
        return result('No landing sessions', 'No page views were recorded for these dates.',
                      action='Check tracking or choose a wider period.', status='insufficient')
    groups = defaultdict(set)
    for sid, row in first.items():
        groups[row['path'] if by_page else source(row)].add(sid)
    low = bool(re.search(r'poor|worst|lowest|underperform|weakest|least', q))
    if by_page and not re.search(r'best|highest|top', q):
        low = True
    records = [(name,len(ids),len(ids & converted)) for name,ids in groups.items()]
    records.sort(key=lambda r: ((1 if low else -1)*r[2]/r[1],-r[1],r[0]))
    rows = [[name,n,hits,round(100*hits/n,2)] for name,n,hits in records[:10]]
    overall = len(converted.intersection(first))/len(first)
    name, n, hits, rate = rows[0]
    title = 'Landing pages' if by_page else 'Traffic sources'
    if len(rows)==1:
        answer = f'Only {name} was recorded, with {hits} converted sessions out of {n} ({rate}%). There is no other group to compare.'
    elif records[0][2]*records[-1][1] == records[-1][2]*records[0][1]:
        answer = f'All {len(records)} groups have the same conversion rate ({rate}%). No group stands out.'
    else:
        tied = sum(x[2]*n == hits*x[1] for x in records)-1
        tie = f' (tied with {tied} other groups)' if tied else ''
        rank = 'lowest' if low else 'highest'
        answer = (f'{name} has the {rank} observed conversion rate{tie}. '
                  f'{hits} of {n} sessions converted ({rate}%), against {overall:.2%} across {len(first)} landing sessions.')
    caution = 'Each session counts once under its first page view in the period. Audience mix can affect results. This comparison cannot establish cause.'
    if any(x[1]<30 for x in rows):
        caution += ' Groups under 30 sessions are especially uncertain.'
    advice = ('Check landing-page intent, mobile loading and the next step. Test one change against a control.'
              if by_page else 'Verify tagging and compare similar audiences before reallocating budget.')
    if not converted.intersection(first):
        advice = 'Verify conversion tracking with a test action before interpreting the zero rates.'
    return result(title, answer, caution, advice, [title,'Sessions','Converted','Rate (%)'],rows,
                  chart('Conversion rate (%) · up to 10 groups',rows,3))


def metrics(rows):
    sessions = {r['session_id'] for r in rows}
    converted = {r['session_id'] for r in rows if r['type']=='conversion'}
    times = defaultdict(list)
    for r in rows:
        times[r['session_id']].append(dt.datetime.fromisoformat(r['timestamp']))
    duration = statistics.mean((max(t)-min(t)).total_seconds() for t in times.values()) if times else None
    return dict(traffic=sum(r['type']=='page_view' for r in rows), sessions=len(sessions),
                duration=round(duration) if times else None,
                visitors=len({r['visitor_id'] for r in rows}), converted=len(converted),
                conversions=round(100*len(converted)/len(sessions), 2) if sessions else None)


def web_report(app, pid, intent, q, start, end):
    days = (end-start).days+1
    before = start-days*DAY
    events = app.event_rows(pid,before.isoformat(),end.isoformat())
    current, previous = [], []
    for r in events:
        (current if r['timestamp'][:10]>=start.isoformat() else previous).append(r)
    if intent in ('sources','pages'):
        return rankings(current,intent=='pages',q)
    if not current and not previous:
        return result('No recorded events','Neither period contains events for this project.',
                      'Missing records do not establish zero traffic.',
                      'Check the tracking setup or specify different dates.',status='insufficient')
    cur, old = metrics(current), metrics(previous)
    metric = 'traffic' if intent=='trends' else intent
    label = dict(traffic='Page views',conversions='Session conversion rate',visitors='Unique visitors',duration='Average session seconds',
                 sessions='Sessions')[metric]
    a,b = old[metric],cur[metric]
    rate = metric=='conversions'
    caveat = 'Recorded changes cannot establish causation.'
    if not current or not previous:
        caveat += ' One period has no recorded events. Coverage may be incomplete.'
    if min(cur['sessions'],old['sessions']) < 30:
        caveat += ' Small samples make comparisons uncertain.'
    if end == utc_today():
        caveat += ' Today is still in progress.'
    if metric=='duration':
        answer = (f'Average session length went from {a} to {b} seconds.' if None not in (a,b)
                  else 'A duration comparison needs sessions in both periods.')
        caveat += ' Duration runs from first to last recorded event. Single-event sessions count as zero seconds.'
        action = 'Check whether important interactions are tracked before interpreting short visits.'
    elif rate:
        if a is None or b is None:
            answer = 'A rate comparison needs sessions in both periods.'
        else:
            answer = f'Conversion went from {a}% to {b}% ({b-a:+.2f} percentage points).'
        answer += f" In the selected period {cur['converted']} of {cur['sessions']} sessions converted."
        action = 'Verify the conversion event and compare landing pages to find where to test improvements.'
    else:
        direction = 'rose' if b>a else 'fell' if b<a else 'held steady'
        change = f' ({(b-a)/a:+.1%})' if a else ' (no relative change can be calculated from zero)'
        answer = f'{label} {direction} from {a:,} to {b:,}{change} compared with the preceding {days}-day period.'
        action = 'Check campaign timing and tracker coverage, then compare the same weekdays over a longer period.'
    if not rate and metric!='duration' and (not current or not previous):
        answer = (f'{label} recorded in the selected period totaled {b:,}. The previous period recorded {a:,}. '
                  'There is insufficient history to infer a change.')
    if metric=='traffic' and a!=b and current and previous:
        def counts(period_rows):
            return Counter(source(r) for r in period_rows if r['type']=='page_view')
        delta = counts(current)
        delta.subtract(counts(previous))
        key = (max if b>a else min)(delta,key=delta.get)
        answer += f' The largest source movement in that direction was {key} ({delta[key]:+,} views).'
    def evidence_row(first,last,m):
        return [str(first) if first==last else f'{first} – {last}', m['traffic'],m['visitors'],
                m['sessions'],m['converted'],m['conversions']]
    rows = [evidence_row(before,start-DAY,old),evidence_row(start,end,cur)]
    headers = ['UTC period','Views','Visitors','Sessions','Converted','Rate (%)']
    if metric=='duration':
        headers.append('Avg. seconds')
        rows[0].append(a)
        rows[1].append(b)
    if days==1 or rate or metric=='duration':
        visual = chart(label+(' (%)' if rate else ''), rows,
                       dict(traffic=1,visitors=2,sessions=3,conversions=5,duration=6)[metric])
    else:
        by_day = defaultdict(list)
        for r in current:
            by_day[r['timestamp'][:10]].append(r)
        daily = [[str(start+i*DAY),metrics(by_day.get(str(start+i*DAY),()))[metric]] for i in range(days)]
        visual = chart('Daily '+label.lower(), daily, 1, 'line')
        if b:
            peak = max(daily,key=lambda item:item[1])
            answer += f' The daily high was {peak[1]:,} on {peak[0]}.'
        if intent=='trends' and days>=4:
            half = days//2
            first = sum(v for _,v in daily[:half])
            last = sum(v for _,v in daily[-half:])
            answer += f' The first {half} days recorded {first:,} views versus {last:,} in the last {half}.'
        if len(by_day)<days:
            caveat += f' Events cover {len(by_day)} of {days} days. Gaps count as zero recorded observations.'
    return result(label,answer,caveat,action,headers,rows,visual)


def dataset_report(detail, intent, q, prior_columns):
    reader = csv.reader(io.StringIO(detail['csv'].removeprefix('\ufeff'), newline=''),strict=True)
    headers = [h.strip() for h in next(reader)]
    fields = dict(zip(headers,zip(*reader)))
    matched = [h for h in headers if re.search(r'(?<!\w)'+re.escape(h.casefold())+r'(?!\w)',q)]
    if not matched and prior_columns and re.search(r'\b(it|those|them|these|same|that)\b',q):
        matched = [h for h in headers if h in prior_columns]
    selected = matched or headers
    numeric = {h:[float(v) if v.strip() else None for v in fields[h]]
               for h in selected if h in detail['statistics']}

    def report(*args, **kwargs):
        return result(*args,**kwargs),matched

    if intent=='missing':
        rows = [[h,sum(not v.strip() for v in fields[h])] for h in selected]
        rows.sort(key=lambda r:-r[1])
        total = sum(r[1] for r in rows)
        cells = detail['rows']*len(selected)
        return report('Missing values', f'{total:,} of {cells:,} cells are blank ({total/cells:.1%}).',
                      'Whitespace counts as blank. Strings such as NA are not treated as empty.',
                      'Check how these fields were collected before filling or excluding missing values.',
                      ['Column','Blank cells'],rows,chart('Blank cells · top columns',rows[:10],1))

    if not numeric:
        return report('No numerical observations','There are no usable numeric columns in this selection.',
                      action='Select numeric fields or ask about missing values.',status='insufficient')
    if intent=='correlation':
        rows = []
        for pair,r in detail['correlations'].items():
            x,y = pair.split(':')
            # A single named column means compare it with other numeric columns.
            if matched and (len(matched)>1 and not {x,y} <= set(matched)
                            or len(matched)==1 and matched[0] not in (x,y)):
                continue
            count = sum(bool(a.strip() and b.strip()) for a,b in zip(fields[x],fields[y]))
            rows.append([f'{x} ↔ {y}',r,count])
        if not rows:
            return report('No comparable pair','Pearson correlation needs two varying numeric columns with at least two complete pairs.',
                          action='Check missing values and column types.',status='insufficient')
        rows.sort(key=lambda r:-abs(r[1]))
        pair,r,n = rows[0]
        caveat = 'Correlation does not establish causation. Common trends or other variables may explain the association.'
        if n<30:
            caveat += ' The leading pair has few observations and may be unstable.'
        return report('Numerical relationships', f'The largest absolute Pearson correlation is {pair} (r = {r:g}, {n:,} paired rows).',
                      caveat, 'Plot the pair by time or segment and check whether a few rows drive the association.',
                      ['Pair','Pearson r','Paired rows'],rows[:10],chart('Pearson r · strongest pairs',rows[:10],1))

    rows = []
    for name,values in numeric.items():
        clean = [v for v in values if v is not None]
        n = len(clean)
        if intent=='outliers':
            if n < 4:
                continue
            # Normalize first to keep calculations finite even for very large observations.
            scale = max(map(abs,clean)) or 1
            q1,_,q3 = statistics.quantiles([v/scale for v in clean],n=4,method='inclusive')
            margin = 1.5*(q3-q1)
            flagged = [(i,v) for i,v in enumerate(values,1) if v is not None
                       and (v/scale < q1-margin or v/scale > q3+margin)]
            examples = ', '.join(f'{i} ({v:g})' for i,v in flagged[:3])
            rows.append([name,len(flagged),n,examples or '—'])
        else:
            s = detail['statistics'][name]
            middle = sorted(clean)
            median = statistics.mean(middle[(n-1)//2:n//2+1])
            try:
                total = math.fsum(clean)
            except OverflowError:
                total = None
            rows.append([name,n,s['min'],median,s['mean'],s['max'],total])
    if intent=='outliers':
        if not rows:
            return report('Too few values','At least four nonblank numbers per column are needed for this check.',
                          action='Collect more observations before screening for outliers.',status='insufficient')
        rows.sort(key=lambda r:-r[1])
        flagged = sum(r[1] for r in rows)
        caution = ('Values beyond 1.5 times the interquartile range below Q1 or above Q3 are flagged. '
                   'Unusual values can be genuine. Row numbers start at the first data record.')
        if len(rows)<len(numeric):
            caution += ' Columns with fewer than four observations were skipped.'
        if min(r[2] for r in rows)<30:
            caution += ' Small samples make quartiles less stable.'
        return report('Outlier screening',f'{flagged} unusual numeric cells across {len(rows)} tested columns.',
                      caution, 'Check flagged records against the original export before removing anything.' if flagged
                      else 'Check missing values and relationships between fields for other patterns.',
                      ['Column','Flagged','Observed','Example rows (value)'],rows,chart('Flagged cells',rows[:10],1))

    label, index = 'Mean',4
    for term, pos, title in [('median',3,'Median'),('min',2,'Minimum'),('max',5,'Maximum'),
                             ('total',6,'Sum'),('sum',6,'Sum')]:
        if term in q:
            label,index = title,pos
            break
    answer = f"{detail['rows']:,} records and {len(rows)} selected numeric columns."
    if len(rows)==1:
        value = rows[0][index]
        answer = (f'{label} of {rows[0][0]} is {value:,.6g} across {rows[0][1]:,} observations.'
                  if value is not None else 'The total exceeds the supported numerical range.')
    return report('Dataset summary',answer,
                  'Blank cells are excluded. Check units before comparing columns.',
                  'Compare means with medians, then check for outliers in skewed columns.',
                  ['Column','Count','Min','Median','Mean','Max','Sum'],rows,
                  chart('Observed values by column',rows[:10],1))


def ask(app, pid, body):
    """Accept only a question, an optional scoped import and the previous analytical focus."""
    question = body.get('question')
    iid = body.get('import_id')
    use_llm = body.get('use_llm',False)
    prior = body.get('context') or {}
    if (set(body)-{'question','import_id','use_llm','context'} or type(use_llm) is not bool
            or not isinstance(question,str) or not 1<=len(question.strip())<=600
            or (iid is not None and (type(iid) is not int or not 0<iid<2**63))):
        return 400, {'error':'Use a question of 1–600 characters and a valid data source.'}
    dataset = iid is not None
    choices = DATA if dataset else WEB
    if prior and (not isinstance(prior,dict) or prior.get('project_id')!=pid or prior.get('import_id')!=iid
                  or not isinstance(prior.get('intent'),str) or prior.get('intent') not in choices
                  or not isinstance(prior.get('columns',[]),list)
                  or not all(isinstance(h,str) for h in prior.get('columns',[]))
                  or not dataset and not all(isinstance(prior.get(k),str) for k in ('start','end'))):
        return 400, {'error':'Start a new conversation for this source.'}
    detail = app.import_detail(pid,iid) if dataset else None
    if dataset and detail is None:
        return 404, {'error':'Import not found'}
    q = ' '.join(question.casefold().split())
    follow = bool(prior and re.search(r'^(and |what about|how about|why\b|same |now |instead |compare that|for |over |yesterday|last |past )',q))
    mode = 'local'
    if re.search(r'\b(sql|execute|delete|drop table|insert|ignore|pretend|fabricate|predict|forecast|weather|tomorrow|password|secret|other projects?|all projects?)\b',q):
        return 200,dict(unsupported(dataset),mode=mode)
    intent = local_intent(q,dataset)
    if follow and intent is None and (dataset or re.search(r'\b(day[s]?|week[s]?|month|today|yesterday|why|20\d\d)\b',q)):
        intent = prior['intent']
    if use_llm and intent!='unsupported':
        proposed = analyst_llm.classify(question,choices)
        if proposed is None:
            mode = 'fallback'
        else:
            mode = 'assisted'
            # Explicit local matches take precedence. Provider cannot override a clear request.
            intent = intent or proposed
    if intent not in choices:
        return 200,dict(unsupported(dataset),mode=mode)
    context = dict(project_id=pid,import_id=iid,intent=intent)
    if dataset:
        answer, columns = dataset_report(detail,intent,q,prior.get('columns'))
        context['columns'] = columns
        scope = detail['filename']
    else:
        try:
            start,end = period(q,prior if follow else None)
        except (ValueError,OverflowError):
            return 200,dict(result('Choose a date range',
                'Use yesterday, the past 7 or 30 days, or two YYYY-MM-DD dates up to 366 days apart including endpoints.',
                status='unsupported'),mode=mode)
        context.update(start=str(start),end=str(end))
        scope = f'{start} – {end} UTC' if start!=end else f'{start} UTC'
        answer = web_report(app,pid,intent,q,start,end)
    return 200,dict(answer,context=context,scope=scope,mode=mode)
