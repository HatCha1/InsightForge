"""Project-owned definitions, repeatable reports and in-app alert checks."""
import csv
import datetime as dt
import io
import json
import math
import sqlite3

from . import product, series
from .metrics import METRICS, bounds, summary
from .product import DAY
from .storage import parse_date

SECTIONS = ('comparison','funnel','retention','journeys','sources','forecast','anomalies')
KINDS = ('alert','report','funnel')


class Invalid(ValueError):
    pass


def today():
    return dt.datetime.now(dt.timezone.utc).date()


def require(condition,message):
    if not condition:
        raise Invalid(message)


def text(value,limit,blank=False):
    require(isinstance(value,str) and value.isprintable() and len(value)<=limit
            and (blank or value.strip()),f'Expected a printable string up to {limit} characters.')
    return value.strip()


def integer(value,minimum,maximum):
    require(type(value) is int and minimum<=value<=maximum,
            f'Expected an integer between {minimum} and {maximum}.')
    return value


def selection(items,valid):
    require(isinstance(items,list) and items and all(isinstance(k,str) and k in valid for k in items)
            and len(set(items))==len(items),'Select at least one valid, distinct option.')
    return items


def lookup(db,pid,identifier,kind=None):
    row = db.execute('SELECT * FROM definitions WHERE project_id=? AND id=?',
                     (pid,identifier)).fetchone()
    if row is None or (kind and kind!=row['kind']):
        raise LookupError
    return dict(id=row['id'],name=row['name'],kind=row['kind'],config=json.loads(row['config']))


def dates(body,now):
    try:
        end = parse_date(body['end']) if 'end' in body else now-DAY
        start = parse_date(body['start']) if 'start' in body else end-29*DAY
        prior_end = parse_date(body['baseline_end']) if 'baseline_end' in body else start-DAY
        prior_start = parse_date(body['baseline_start']) if 'baseline_start' in body else prior_end-(end-start)
    except (ValueError,TypeError,OverflowError) as exc:
        raise Invalid('Use valid YYYY-MM-DD dates.') from exc
    for a,b in [(start,end),(prior_start,prior_end)]:
        require(a.year>=2 and a<=b<=now and (b-a).days<366,
                'Each range must cover 1–366 days and end no later than today.')
    return start,end,prior_start,prior_end


def options(db,pid,body,now):
    keys = {'start','end','baseline_start','baseline_end','sections','metrics','horizon','limit','funnel_id'}
    require(isinstance(body,dict) and not set(body)-keys,'Unknown report option.')
    start,end,a,b = dates(body,now)
    sections = selection(body.get('sections',['comparison']),SECTIONS)
    config = dict(start=str(start),end=str(end),baseline_start=str(a),baseline_end=str(b),
                  sections=sections,metrics=selection(body.get('metrics',list(METRICS)),METRICS),
                  horizon=integer(body.get('horizon',7),1,14),limit=integer(body.get('limit',10),1,50))
    if 'funnel' in sections:
        config['funnel_id'] = integer(body.get('funnel_id'),1,2**63-1)
        lookup(db,pid,config['funnel_id'],'funnel')
    return config


def definition(db,pid,body):
    require(set(body)=={'kind','name','config'} and body['kind'] in KINDS,'Expected kind, name and config.')
    name,kind,cfg = text(body['name'],80),body['kind'],body['config']
    require(isinstance(cfg,dict),'Invalid configuration.')
    if kind=='report':
        cfg = options(db,pid,cfg,today())
    elif kind=='funnel':
        steps = cfg.get('steps')
        require(set(cfg)=={'steps'} and isinstance(steps,list) and 2<=len(steps)<=8,'Choose 2–8 steps.')
        for step in steps:
            require(isinstance(step,dict) and set(step)=={'type','value'} and
                    step['type'] in ('page_view','custom','conversion'),'Invalid step.')
            is_path = step['type']=='page_view'
            value = text(step['value'],1024 if is_path else 100,True)
            require(not is_path or not value or (value.startswith('/') and not value.startswith('//')
                    and '?' not in value and '#' not in value),'Use a path starting with /, without query or fragment.')
            step['value'] = value
    else:
        require(set(cfg)=={'metric','op','threshold','days','enabled'},'Incomplete alert rule.')
        require(isinstance(cfg['metric'],str) and cfg['metric'] in METRICS
                and cfg['op'] in ('above','below') and type(cfg['enabled']) is bool,'Invalid alert settings.')
        integer(cfg['days'],1,90)
        maximum = 100 if cfg['metric']=='conversion_rate' else 1e12
        value = cfg['threshold']
        require(type(value) in (int,float) and 0<=value<=maximum and math.isfinite(value),
                f'Threshold must be between 0 and {maximum:g}.')
    return kind,name,cfg


def definitions(db,pid,method,identifier,body):
    if method=='GET' and identifier is None:
        rows = db.execute('SELECT id,name,kind,config FROM definitions WHERE project_id=? ORDER BY id',(pid,))
        return 200,[dict(r,config=json.loads(r['config'])) for r in rows]
    require((method=='POST' and identifier is None) or (method in ('PUT','DELETE') and identifier is not None),
            'Unsupported definition operation.')
    db.execute('BEGIN IMMEDIATE')
    existing = lookup(db,pid,identifier) if identifier else None
    if method=='DELETE':
        if existing['kind']=='funnel':
            linked = db.execute("SELECT config FROM definitions WHERE project_id=? AND kind='report'",(pid,))
            require(not any(json.loads(r[0]).get('funnel_id')==identifier for r in linked),
                    'Edit or delete the saved reports using this funnel first.')
        db.execute('DELETE FROM definitions WHERE project_id=? AND id=?',(pid,identifier))
        return 200,{'deleted':True}
    kind,name,config = definition(db,pid,body)
    try:
        if existing:
            require(existing['kind']==kind,'Cannot change the definition type.')
            db.execute('UPDATE definitions SET name=?,config=? WHERE project_id=? AND id=?',
                       (name,json.dumps(config),pid,identifier))
        else:
            identifier = db.execute('INSERT INTO definitions(project_id,kind,name,config) VALUES(?,?,?,?)',
                                    (pid,kind,name,json.dumps(config))).lastrowid
    except sqlite3.IntegrityError as exc:
        raise Invalid('Choose a different name in this project.') from exc
    return (200 if existing else 201),lookup(db,pid,identifier)


def alerts(db,pid,now):
    db.execute('BEGIN')
    rows = db.execute("SELECT id,name,config FROM definitions WHERE project_id=? AND kind='alert' ORDER BY id",(pid,))
    snapshots,results = {},[]
    for item in rows:
        rule = json.loads(item['config'])
        days,metric = rule['days'],rule['metric']
        value,status = None,'paused'
        if rule['enabled']:
            if days not in snapshots:
                snapshots[days] = summary(db,bounds(pid,now-days*DAY,now-DAY),rounded=False)
            totals = snapshots[days]
            value = totals[metric] if totals['sessions'] else None
            if value is None:
                status = 'no data'
            else:
                fire = value>rule['threshold'] if rule['op']=='above' else value<rule['threshold']
                status = 'triggered' if fire else 'normal'
        results.append(dict(id=item['id'],name=item['name'],config=rule,status=status,value=value,
                            start=str(now-days*DAY),end=str(now-DAY)))
    return results


def run(db,pid,body,now):
    db.execute('BEGIN')
    cfg = options(db,pid,body,now)
    start,end,a,b = dates(cfg,now)
    current,baseline = bounds(pid,start,end),bounds(pid,a,b)
    result,observations = [],None
    limit = cfg['limit']
    for key in cfg['sections']:
        if key=='comparison':
            result.append(product.comparison(db,current,baseline,cfg['metrics']))
        elif key=='funnel':
            saved = lookup(db,pid,cfg['funnel_id'],'funnel')
            result.append(product.funnel(db,current,saved['config']['steps'],saved['name']))
        elif key=='retention':
            result.append(product.retention(db,pid,start,end,cutoff=min(end,now-DAY)))
        elif key=='journeys':
            result.extend(product.journeys(db,current,limit))
        elif key=='sources':
            result.append(product.sources(db,current,baseline,limit))
        else:
            cutoff = min(end,now-DAY)
            if observations is None:
                observations = series.observed(db,pid,start-14*DAY,cutoff)
            if key=='forecast':
                result.append(series.forecast(observations,start,cutoff,cfg['horizon']))
            else:
                result.append(series.anomalies(observations,start,cutoff))
    return dict(project_id=pid,config=cfg,sections=result)


def csv_bytes(report):
    """One rectangular table per section with context in a shared preamble."""
    stream = io.StringIO(newline='')
    writer = csv.writer(stream)
    def safe(value):
        if isinstance(value,str) and value.lstrip().startswith(('=','+','-','@')):
            return "'"+value
        return value
    cfg = report['config']
    writer.writerow(['Project',report['project_id']])
    writer.writerow(['Selected UTC',cfg['start'],cfg['end']])
    writer.writerow(['Baseline UTC',cfg['baseline_start'],cfg['baseline_end']])
    for item in report['sections']:
        writer.writerow([])
        writer.writerow([safe(item['title'])])
        writer.writerow([safe(item['note'])])
        writer.writerow(item['columns'])
        for row in item['rows']:
            writer.writerow([safe(value) for value in row])
    return stream.getvalue().encode('utf-8-sig')


def route(app,pid,resource,method,body):
    with app.connect() as db:
        if resource==['alerts'] and method=='GET':
            return 200,alerts(db,pid,today())
        if resource in (['reports'],['reports.csv']) and method=='POST':
            report = run(db,pid,body,today())
            return 200,csv_bytes(report) if resource==['reports.csv'] else report
        if resource[0]=='definitions' and len(resource)<=2:
            identifier = None
            if len(resource)==2:
                key = resource[1]
                if not key.isascii() or not key.isdigit() or not 1<=len(key)<=18 or int(key)<1:
                    raise LookupError
                identifier = int(key)
            return definitions(db,pid,method,identifier,body)
        raise LookupError
