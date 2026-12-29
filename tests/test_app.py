"""Run with python -m unittest discover -s tests -v from the project root."""
import datetime as dt
import http.client
import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from backend.analysis import insights
from backend.server import create_server

CASES = json.loads(Path(__file__).with_name('acceptance.json').read_text('utf8'))
EVENT = json.loads(CASES[4]['body'])
CSV = json.loads(CASES[8]['body'])


class API(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'test.sqlite'
        self.start()
        self.addCleanup(self.stop)

    def start(self):
        self.server = create_server(self.path, port=0)
        self.worker = threading.Thread(target=self.server.serve_forever, args=(.01,))
        self.worker.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.worker.join()

    def request(self, method, path, data=None, headers=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=10)
        try:
            raw = json.dumps(data).encode() if data is not None and not isinstance(data,bytes) else data
            conn.request(method, path, raw, {'Content-Type':'application/json', **(headers or {})})
            result = conn.getresponse()
            return result.status, result.headers, result.read()
        finally:
            conn.close()

    def api(self, path, data=None, status=200, method=None, headers=None):
        got, h, raw = self.request(method or ('GET' if data is None else 'POST'), path, data, headers)
        self.assertEqual(h.get_content_type(),'application/json')
        self.assertEqual(got,status,raw[:200])
        return json.loads(raw)

    def create(self, domain='site.example'):
        return self.api('/api/projects',dict(name='Site',domain=domain),201)

    def event(self, status=202, **updates):
        return self.api('/api/events',dict(EVENT,**updates),status)

    def test_saved_agentforge_examples_in_order(self):
        for case in CASES:
            with self.subTest(path=case['path'],method=case['method']):
                path = case['path']
                if path=='/':
                    code, headers, body = self.request('GET','/')
                    self.assertEqual(code,case['status'])
                    self.assertEqual(headers.get_content_type(),'text/html')
                    self.assertIn(case['expected'],body.decode())
                else:
                    result = self.api(path,case['body'].encode() or None,case['status'],case['method'])
                    self.assertEqual(result,json.loads(case['expected']))

    def test_dashboard_assets_and_allowlist(self):
        for path in ('/app.js','/charts.js','/tracker.js?id=if_1','/style.css','/sample.csv'):
            code,h,body = self.request('GET',path)
            self.assertEqual(code,200)
            self.assertTrue(body)
            self.assertTrue(h.get_content_type().startswith('text/'))
        self.api('/backend/insightforge.sqlite3',status=404)
        self.api('/../backend/server.py',status=404)
        self.api('/api/projects',headers={'Host':'untrusted.example'},status=403)
        self.server.collector = 'https://metrics.example'
        self.assertIn(b'data-collector="https://metrics.example"', self.request('GET','/')[2])

    def test_session_duration_repeats_timezone_iso_week_and_filters(self):
        self.create()
        self.event(timestamp='2025-01-01T00:00:00+01:00',path='/z?q=private',referrer='https://News.Example/secret?x=1')
        self.event(timestamp='2024-12-31T23:01:00Z',type='custom',event_name='signup')
        self.event(timestamp='2024-12-31T23:02:00Z',type='conversion')
        self.event(timestamp='2024-12-31T23:00:30Z',type='conversion')
        self.event(timestamp='2025-01-01T00:00:00Z',session_id='sess-b',path='/a')
        self.event(timestamp='2025-01-01T12:00:00Z',session_id='sess-c',visitor_id='anon-c',path='/a')
        url = '/api/projects/1/analytics'
        report = self.api(url)
        self.assertEqual([report[k] for k in ('page_views','sessions','unique_visitors','conversion_rate','avg_session_seconds')],
                         [3,3,2,33.33,40])
        self.assertEqual(report['weekly'],[dict(week='2025-W01',page_views=3)])
        self.assertEqual(report['top_pages'],[dict(path='/a',views=2),dict(path='/z',views=1)])
        self.assertEqual(report['sources'][1],dict(source='news.example',views=1))
        first = self.api(url+'?start=2024-12-31&end=2024-12-31')
        self.assertEqual(first['avg_session_seconds'],120)
        self.assertEqual(first['conversion_rate'],100)
        self.assertEqual(self.api(url+'?start=2025-01-01')['conversion_rate'],0)
        self.assertEqual(self.api('/api/projects/1/activity'),[dict(type='conversion',name='conversion',total=2),
                                                               dict(type='custom',name='signup',total=1)])
        with self.server.app.connect() as db:
            row = db.execute('SELECT path,referrer FROM events ORDER BY id').fetchone()
            self.assertEqual(tuple(row),('/z','https://news.example'))

    def test_invalid_requests(self):
        for body in [b'{',b'[]',b'null',b'{"x":NaN}',b'{"x":"\\ud800"}',b'\xff']:
            self.assertEqual(self.api('/api/projects',body,400),{'error':'Invalid JSON body'})
        self.api('/api/events',b'x'*9000,413)
        self.api('/api/projects',{},400,headers={'Content-Type':'text/plain'})
        for domain in ['https://site.com','site.com/path','site.com:99999','user@site.com','site..com','a b','']:
            self.api('/api/projects',dict(name='A',domain=domain),400)
        self.create()
        for bad in [dict(type='custom'),dict(event_name=[]),dict(path=''),dict(type='visit'),
                    dict(timestamp='2025-01-01T12:34:56'),dict(timestamp='not-a-date'),
                    dict(visitor_id='x'*129),dict(session_id=' '),dict(device=False),dict(referrer='bad')]:
            self.assertEqual(self.event(400,**bad),{'error':'Invalid event data'})
        for q in ['start=bad','end=2024-02-30','start=2025-01-01&end=2024-01-01','start=','end=a&end=b']:
            self.assertEqual(self.api('/api/projects/1/analytics?'+q,status=400),{'error':'Invalid date range'})
        self.api('/api/projects/'+'9'*100+'/analytics',status=404)
        self.assertEqual(self.api('/api/projects/1/analytics')['sessions'],0)

    def test_embedded_tracker_origin(self):
        self.create('localhost:8080')
        origin = {'Origin':'http://localhost:8080'}
        status, headers, _ = self.request('OPTIONS','/api/events',headers=origin)
        self.assertEqual(status,204)
        self.assertEqual(headers['Access-Control-Allow-Origin'],origin['Origin'])
        self.api('/api/events',EVENT,202,headers=origin)
        self.api('/api/events',EVENT,403,headers={'Origin':'https://wrong.example'})
        self.api('/api/projects',status=403,headers=origin)
        self.api('/api/projects/1',status=403,method='DELETE',headers=origin)
        self.assertEqual(self.api('/api/projects/1/analytics')['page_views'],1)

    def test_rate_limit_atomic_and_project_scoped(self):
        self.create()
        self.create('two.example')
        app = self.server.app
        with patch('backend.storage.time.time',return_value=500):
            with ThreadPoolExecutor(6) as pool:
                statuses = list(pool.map(lambda _:app.ingest(EVENT)[0], range(123)))
            self.assertEqual(statuses.count(202),120)
            self.assertEqual(statuses.count(429),3)
            self.assertEqual(self.event(429),{'error':'Rate limit exceeded'})
            self.event(tracking_id='if_2')
        with patch('backend.storage.time.time',return_value=560):
            self.event()
        self.assertEqual(self.api('/api/projects/1/analytics')['page_views'],121)

    def test_csv_missing_pairwise_correlation_and_validation(self):
        self.create()
        url = '/api/projects/1/imports'
        text = '\ufefflabel,x,y,z\r\n"a,b",1,9,2\r\nc,2, ,2\r\nd,3,3,2\r\n'
        result = self.api(url,dict(filename='values.csv',csv=text),201)
        self.assertEqual(result['missing_values'],1)
        self.assertEqual(result['correlations'],{'x:y':-1.0})
        self.assertEqual(result['statistics']['y'],dict(count=2,mean=6,min=3,max=9))
        self.assertEqual(self.api(url+'/1')['csv'],text)
        for text in ['', 'a,b\n', 'a,b\n1', 'a,a\n1,2', 'a, a\n1,2', 'a,\n1,2', 'a\n"oops', 'a\n"bad"x', 'a\nno"quote', 'a\n\0']:
            self.assertEqual(self.api(url,dict(filename='x.csv',csv=text),400),{'error':'Invalid CSV'})
        self.assertEqual(len(self.api(url)),1)
        self.assertEqual(self.api(url,dict(filename='quoted.csv',csv='a,b\n"escaped ""quote""\nnext line",4'),201)['rows'],1)

    def test_restart_isolation_and_cascade(self):
        first = self.create()
        second = self.create('two.example')
        self.event()
        self.api('/api/projects/1/imports',CSV,201)
        report = self.api('/api/projects/1/analytics')
        self.stop()
        self.start()
        self.assertEqual(self.api('/api/projects'),[first,second])
        self.assertEqual(self.api('/api/projects/1/analytics'),report)
        self.assertEqual(self.api('/api/projects/1/imports/1')['csv'],CSV['csv'])
        self.assertEqual(self.api('/api/projects/2/imports'),[])
        self.api('/api/projects/2/imports/1',status=404)
        self.assertEqual(self.api('/api/projects/2/analytics')['page_views'],0)
        self.assertEqual(self.api('/api/projects/1/insights'),{'insights':[]})
        self.api('/api/projects/1',method='DELETE')
        self.event(404)
        for table in ['imports','rate_windows','events']:
            with self.server.app.connect() as db:
                self.assertEqual(db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
        self.assertEqual(self.create()['tracking_id'],'if_3')


class Findings(unittest.TestCase):
    def test_calibrated_anomaly_and_weekly_evidence(self):
        today = dt.date(2026,2,4)
        rows = []
        for days in range(29,-1,-1):
            stamp = str(today-dt.timedelta(days=days))+'T00:00:00Z'
            for i in range(300 if days<=1 else 50):
                row = dict(EVENT,timestamp=stamp,session_id=f'{days}-{i}',
                           referrer='https://source.example' if i%2 else '',path='/high' if i%2 else '/low')
                rows.append(row)
                if i%2 and (days<=7 or i<10):
                    rows.append(dict(row,type='conversion'))
        findings = {r['type']:r for r in insights(rows,today)['insights']}
        self.assertEqual(set(findings),{'anomaly','source','page','conversion_change','traffic_change'})
        self.assertEqual(findings['traffic_change']['evidence']['current_value'],600)
        self.assertEqual(findings['conversion_change']['evidence']['previous_conversions'],35)
        self.assertEqual(findings['anomaly']['evidence']['median'],50)
        self.assertEqual(findings['page']['evidence']['group'],'/low')
        self.assertEqual(findings['source']['evidence']['group'],'source.example')
        self.assertEqual(insights(rows[:5],today),{'insights':[]})
        fewer = [r for r in rows if int(r['session_id'].split('-')[0])>7 or int(r['session_id'].split('-')[1])<20]
        changes = {r['type']:r for r in insights(fewer,today)['insights']}
        self.assertEqual(changes['traffic_change']['evidence']['change_percent'],-60)
