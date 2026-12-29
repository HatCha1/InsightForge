"""UTC day counts, seasonal-naive prediction bands and causal rolling outlier screens."""
import datetime as dt
from math import ceil, sqrt
from statistics import median

from .metrics import WINDOW, bounds
from .product import DAY, section


def observed(db,pid,start,end):
    rows = db.execute(f"""SELECT substr(timestamp,1,10),sum(type='page_view')
                          FROM events WHERE {WINDOW} GROUP BY 1""",bounds(pid,start,end))
    return {dt.date.fromisoformat(date):value for date,value in rows}


def forecast(values,start,end,horizon):
    # Same weekday one or two weeks back. Calibrate each horizon only on errors
    # computable at that lead, using the identical seasonal lag.
    bands = {}
    rows = []
    for h in range(1,horizon+1):
        lag = 7*ceil(h/7)
        target = end+h*DAY
        if lag not in bands:
            errors = sorted(abs(y-values[d-lag*DAY]) for d,y in values.items()
                            if start+lag*DAY<=d<=end and d-lag*DAY in values)
            rank = ceil(.9*(len(errors)+1))
            bands[lag] = (errors[rank-1] if rank<=len(errors) else None,len(errors))
        radius,n = bands[lag]
        point = values.get(target-lag*DAY)
        valid = radius is not None and point is not None and target-lag*DAY>=start
        rows.append([str(target),point if valid else None,max(0,point-radius) if valid else None,
                     point+radius if valid else None,n])
    report = section('forecast','Page view forecast',
        'Same weekday from the last week. Nominal 90% prediction bands use historical absolute errors. '
        'A missing anchor or fewer than nine usable errors leaves a gap. Allow at least 23 active days for 14 forecasts.',
        ['UTC date','Forecast','Low (90%)','High (90%)','Error pairs'],rows)
    report['history'] = [[str(end-i*DAY),values.get(end-i*DAY)] for i in range(13,-1,-1)
                         if end-i*DAY>=start]
    return report


def anomalies(values,start,end):
    rows = []
    evaluated = 0
    for i in range((end-start).days+1):
        day = start+i*DAY
        if day not in values:
            continue
        history = [values.get(day-j*DAY) for j in range(1,15)]
        if None in history:
            continue
        evaluated += 1
        center = median(history)
        mad = median(abs(v-center) for v in history)
        scale = max(1,1.4826*mad,sqrt(center))
        score = (values[day]-center)/scale
        if abs(score)>=3.5:
            rows.append([str(day),values[day],center,round(score,2),'Surge' if score>0 else 'Decline'])
    return section('anomalies','Unusual daily traffic',
        f'{len(rows)} flagged. Evaluated {evaluated} of {(end-start).days+1} days. '
        'Each day needs 14 preceding observed days. Absolute robust score ≥ 3.5. '
        'Check tracking, campaigns and weekday effects before acting.',
        ['UTC date','Views','Prior median','Score','Direction'],rows)
