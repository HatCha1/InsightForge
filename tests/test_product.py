"""Small, independently countable product reference cases. No live project writes."""
import csv
import datetime as dt
import io
import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from backend.server import create_server
from backend import series
from backend.product import wilson

SAMPLE = Path(__file__).resolve().parents[1]/'samples'/'product-reference.csv'
WEEK = dict(start='2026-01-05',end='2026-01-11',baseline_start='2025-12-29',baseline_end='2026-01-04')
STEPS = [{'type':'page_view','value':'/start'}, {'type':'custom','value':'trial'},
         {'type':'conversion','value':'buy'}]
DAY = dt.timedelta(days=1)


class Product(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'reference.sqlite'
        self.start()
        self.addCleanup(self.stop)
        clock = patch('backend.reports.today',return_value=dt.date(2026,1,26))
        clock.start()
        self.addCleanup(clock.stop)
        app = self.server.app
        for domain in ('product.example','isolated.example'):
            app.create_project(domain,domain)
        with SAMPLE.open(encoding='utf8',newline='') as f:
            for row in csv.DictReader(f):
                row['event_name'] = row['event_name'] or None
                status, _ = app.ingest(dict(row,tracking_id='if_1',device='Desktop',browser='Browser'))
                self.assertEqual(status,202)

    def start(self):
        self.server = create_server(self.path,port=0)
        self.worker = threading.Thread(target=self.server.serve_forever,args=(.01,))
        self.worker.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.worker.join()

    def call(self,path,body=None,*,method=None,code=200,pid=1):
        client = HTTPConnection('127.0.0.1',self.server.server_port,timeout=10)
        try:
            client.request(method or ('GET' if body is None else 'POST'),f'/api/projects/{pid}'+path,
                           None if body is None else json.dumps(body),{'Content-Type':'application/json'})
            response = client.getresponse()
            raw = response.read()
            self.assertEqual(response.status,code,raw[:240])
            if path=='/reports.csv' and code==200:
                self.assertEqual(response.headers.get_content_type(),'text/csv')
                self.assertIn('attachment',response.headers['Content-Disposition'])
                return list(csv.reader(io.StringIO(raw.decode('utf-8-sig'))))
            self.assertEqual(response.headers.get_content_type(),'application/json')
            return json.loads(raw)
        finally:
            client.close()

    def save(self,kind,name,config):
        return self.call('/definitions',dict(kind=kind,name=name,config=config),code=201)

    def report(self,key,**overrides):
        body = dict(WEEK,sections=[key])
        body.update(overrides)
        return self.call('/reports',body)['sections'][0]

    def test_comparison_and_dashboard_parity(self):
        cells = self.report('comparison')['rows']
        self.assertEqual(cells,[
            ['Page views',6,2,4,200], ['Visitors',5,2,3,150], ['Sessions',5,2,3,150],
            ['Converted sessions',3,1,2,200], ['Conversion rate (%)',60,50,10,20],
            ['Mean duration (s)',8,5,3,60]])
        dashboard = self.call('/analytics?start=2026-01-05&end=2026-01-11')
        self.assertEqual(dashboard['avg_session_seconds'],8)
        self.assertEqual(dashboard['conversion_rate'],60)
        self.assertEqual(dashboard['weekly'],[dict(week='2026-W02',page_views=6)])
        self.assertEqual(dashboard['sources'][0],dict(source='mail.example',views=3))
        rows = self.report('comparison',baseline_start='2025-01-01',baseline_end='2025-01-01')['rows']
        self.assertEqual(rows[0][2:],[0,6,None])
        self.assertEqual(rows[4][2:],[None,None,None])

    def test_ordered_funnel_repeats_ties_and_wrong_order(self):
        entry = self.save('funnel','Trial',dict(steps=STEPS))
        rows = self.report('funnel',funnel_id=entry['id'])['rows']
        self.assertEqual([r[1:] for r in rows],[[4,None,None,100],[2,50,2,50],[1,50,1,25]])
        path='/definitions/'+str(entry['id'])
        edit = dict(kind='funnel',name='Two goals',config=dict(steps=[STEPS[-1],STEPS[-1]]))
        self.call(path,edit,method='PUT')
        rows=self.report('funnel',funnel_id=entry['id'])['rows']
        self.assertEqual([r[1] for r in rows],[3,1])
        edit['config']['steps']=[dict(type='custom',value='none'),STEPS[-1]]
        self.call(path,edit,method='PUT')
        rows=self.report('funnel',funnel_id=entry['id'])['rows']
        self.assertEqual(rows[1][1:],[0,None,0,None])

    def test_retention_excludes_old_visitors_and_censors_partial_weeks(self):
        full = self.report('retention',end='2026-01-25')
        self.assertEqual(full['rows'],[['2026-01-05',4,50,25,None,None,None,None,None,None]])
        self.assertEqual(full['returning'][0][:3],[2,1,None])
        partial = self.report('retention',end='2026-01-19')
        self.assertEqual(partial['rows'][0][2:4],[50,None])
        later = self.report('retention',start='2026-01-12',end='2026-01-25')
        self.assertFalse(later['rows'])

    def test_paths_and_transitions(self):
        paths,edges = self.call('/reports',dict(WEEK,sections=['journeys']))['sections']
        self.assertEqual(paths['rows'][0],['/start',2,40,0,0])
        self.assertEqual(sum(r[1] for r in paths['rows']),5)
        self.assertIn(['/start → Goal · buy → Event · trial',1,20,1,100],paths['rows'])
        self.assertIn(['Goal · buy','Goal · buy',1],edges['rows'])
        self.assertEqual(sum(r[2] for r in edges['rows']),8)

    def test_first_touch_wilson_and_baseline(self):
        rows = {r[0]:r[1:] for r in self.report('sources')['rows']}
        self.assertEqual(rows['mail.example'],[2,2,0,0,0,65.76,1,0,0])
        self.assertEqual(rows['search.example'],[2,3,2,100,34.24,100,0,None,None])
        self.assertEqual(rows['direct'][-3:],[1,100,0])
        self.assertEqual(wilson(50,100),(40.38,59.62))
        self.assertEqual(wilson(0,0),(None,None))

    def test_stored_daily_series_forecast_and_spike_via_http(self):
        # Twenty-three days with one view, followed by eight views on the 24th.
        # Of 17 weekly error pairs, sixteen have error 0 and one has error 7.
        for day in range(1,25):
            for i in range(8 if day == 24 else 1):
                event = dict(tracking_id='if_2', visitor_id='v', session_id=f'd{day}',
                             type='page_view', path='/', referrer='', device='Desktop',
                             browser='Browser', timestamp=f'2026-01-{day:02d}T10:00:{i:02d}Z')
                self.assertEqual(self.server.app.ingest(event)[0], 202)
        cfg = dict(start='2026-01-01', end='2026-01-24', sections=['forecast','anomalies'])
        forecast, anomalies = self.call('/reports', cfg, pid=2)['sections']
        self.assertEqual(forecast['rows'][0], ['2026-01-25',1,0,8,17])
        self.assertEqual(forecast['rows'][-1], ['2026-01-31',8,1,15,17])
        self.assertEqual(anomalies['rows'], [['2026-01-24',8,1,7,'Surge']])
        download = self.call('/reports.csv', cfg, pid=2)
        self.assertIn(['2026-01-25','1','0','8','17'], download)
        self.assertIn(['2026-01-24','8','1.0','7.0','Surge'], download)

    def test_saved_reports_csv_and_link_integrity(self):
        name = '=value, "test"'
        funnel = self.save('funnel',name,dict(steps=STEPS))
        cfg = dict(WEEK,sections=['funnel','comparison','journeys','retention','sources','forecast','anomalies'],
                   metrics=['page_views','conversion_rate'],funnel_id=funnel['id'],limit=2)
        saved = self.save('report','Board',cfg)
        self.stop()
        self.start()
        self.assertEqual(self.call('/definitions')[-1],saved)
        tables = self.call('/reports',saved['config'])['sections']
        self.assertEqual(len(tables),8)
        self.assertEqual(len(tables[1]['rows']),2)
        self.assertEqual(len(tables[2]['rows']),2)
        download = self.call('/reports.csv',cfg)
        self.assertIn(["'"+name],download)
        self.assertIn(['View · /start','4','','','100.0'],download)
        self.assertIn(['Page views','6','2','4','200.0'],download)
        self.call('/definitions/1',method='DELETE',code=400)
        self.call('/definitions/2',method='DELETE')
        self.call('/definitions/1',method='DELETE')
        self.assertEqual(self.call('/definitions'),[])

    def test_alert_boundaries_and_pause(self):
        cfg = dict(metric='page_views',op='above',threshold=1,days=7,enabled=True)
        entry = self.save('alert','Activity',cfg)
        self.assertEqual(self.call('/alerts')[0]['status'],'normal')
        for op,value,enabled,expected in [('above',0,True,'triggered'),('below',2,True,'triggered'),
                                          ('below',2,False,'paused'),('below',2,True,'triggered')]:
            cfg.update(op=op,threshold=value,enabled=enabled)
            self.call('/definitions/'+str(entry['id']),dict(name='Activity',kind='alert',config=cfg),method='PUT')
            check=self.call('/alerts')[0]
            self.assertEqual(check['status'],expected)
            self.assertEqual(check['value'],1 if enabled else None)
        with patch('backend.reports.today',return_value=dt.date(2026,3,1)):
            self.assertEqual(self.call('/alerts')[0]['status'],'no data')

    def test_alert_uses_unrounded_mean(self):
        # Jan 6–25 has eight sessions, s2 through s9. Only s4 spans multiple timestamps.
        cfg = dict(metric='avg_session_seconds',op='above',threshold=1.2,days=20,enabled=True)
        self.save('alert','Duration',cfg)
        check = self.call('/alerts')[0]
        self.assertEqual(check['value'],1.25)
        self.assertEqual(check['status'],'triggered')

    def test_scope_cascade_and_input_validation(self):
        item=self.save('funnel','Private',dict(steps=STEPS))
        self.assertFalse(self.call('/definitions',pid=2))
        self.call('/reports',dict(WEEK,sections=['funnel'],funnel_id=item['id']),pid=2,code=404)
        self.call('/definitions/1',method='DELETE',pid=2,code=404)
        self.assertEqual(self.call('/reports',dict(WEEK,sections=['sources']),pid=2)['sections'][0]['rows'],[])
        for bad in [dict(start='2025-02-30'),dict(end='2026-01-01',start='2026-01-02'),
                    dict(sections=['unknown']),dict(limit=True),dict(horizon=15),dict(metrics=[]),
                    dict(sections=[{}]),dict(start='2020-01-01'),dict(sql='select 1')]:
            self.call('/reports',bad,code=400)
        for bad in [dict(steps=[]),dict(steps=[STEPS[0],{}]),dict(steps=[STEPS[1]]*9)]:
            self.call('/definitions',dict(kind='funnel',config=bad,name='Invalid'),code=400)
        self.call('',method='DELETE')
        with self.server.app.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM definitions').fetchone()[0],0)


class TimeSeries(unittest.TestCase):
    def test_seasonal_walk_forward_known_intervals(self):
        start=dt.date(2026,1,1)
        values={start+i*DAY:i+1 for i in range(28)}
        rows=series.forecast(values,start,start+27*DAY,14)['rows']
        self.assertEqual(rows[0],['2026-01-29',22,15,29,21])
        self.assertEqual(rows[6][1:],[28,21,35,21])
        self.assertEqual(rows[7][1:],[22,8,36,14])
        self.assertEqual(rows[-1][1:],[28,14,42,14])
        del values[start+21*DAY]
        self.assertIsNone(series.forecast(values,start,start+27*DAY,1)['rows'][0][1])
        self.assertIsNone(series.forecast(values,start,start+10*DAY,1)['rows'][0][1])

    def test_anomaly_spike_decline_no_lookahead_or_zero_imputation(self):
        d=dt.date(2026,2,1)
        values={d-i*DAY:100 for i in range(1,15)}
        for y,score,kind in [(135,3.5,'Surge'),(60,-4.0,'Decline')]:
            values[d]=y
            self.assertEqual(series.anomalies(values,d,d)['rows'],[[str(d),y,100,score,kind]])
        values[d]=134
        self.assertEqual(series.anomalies(values,d,d)['rows'],[])
        values[d]=400
        del values[d-DAY]
        self.assertEqual(series.anomalies(values,d,d)['rows'],[])
