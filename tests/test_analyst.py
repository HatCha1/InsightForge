"""Project-scoped analyst, tested through the local HTTP boundary without a paid API."""
import datetime as dt
import json
import os
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from backend.server import create_server
from backend import analyst_llm


CONFIG = dict(INSIGHTFORGE_LLM_KEY='fake-key-only-for-tests', INSIGHTFORGE_LLM_MODEL='test-model',
              INSIGHTFORGE_LLM_URL='https://provider.example/v1/chat/completions')


def completion(payload):
    return BytesIO(json.dumps({'choices':[{'message':{'content':json.dumps(payload)}}]}).encode())


class AnalystTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.server = create_server(Path(tmp.name)/'questions.db',port=0)
        self.thread = threading.Thread(target=self.server.serve_forever,args=(.02,))
        self.thread.start()
        self.addCleanup(self.stop)
        self.app = self.server.app
        for name in ('one','two'):
            self.app.create_project(name,name+'.example')
        clock = patch('backend.analyst.utc_today',return_value=dt.date(2026,2,1))
        clock.start()
        self.addCleanup(clock.stop)
        env = patch.dict(os.environ,{k:'' for k in CONFIG})
        env.start()
        self.addCleanup(env.stop)
        transport = patch.object(analyst_llm._transport,'open')
        self.provider = transport.start()
        self.addCleanup(transport.stop)

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def ask(self,question=None,*,pid=1,status=200,origin=None,**data):
        conn = HTTPConnection('127.0.0.1',self.server.server_port,timeout=10)
        headers = {'Content-Type':'application/json'}
        if origin:
            headers['Origin'] = origin
        try:
            body = json.dumps(dict(data,question=question)) if question is not None else None
            conn.request('POST' if body else 'GET',f'/api/projects/{pid}/analyst',body,headers)
            response = conn.getresponse()
            self.assertEqual(response.status,status)
            self.assertEqual(response.headers.get_content_type(),'application/json')
            return json.loads(response.read())
        finally:
            conn.close()

    def record(self,sid,day=31,source='search.example',path='/home',kind='page_view',pid=1):
        code,_ = self.app.ingest(dict(tracking_id='if_'+str(pid),visitor_id=sid,session_id=sid,
            type=kind,path=path,timestamp=f'2026-01-{day:02d}T04:00:00Z',device='desktop',browser='Chrome',
            referrer='https://'+source))
        self.assertEqual(code,202)

    def test_change_attribution_and_followup_range(self):
        for i in range(10):
            self.record(str(i),30)
        self.record('new')
        self.record('ref',source='blog.example')
        answer = self.ask('Why did my website traffic decrease yesterday?')
        self.assertIn('fell from 10 to 2 (-80.0%)',answer['answer'])
        self.assertIn('search.example (-9 views)',answer['answer'])
        self.assertIn('cannot establish causation',answer['caveat'])
        self.assertEqual(answer['chart']['values'],[10,2])
        follow = self.ask('What about the last 7 days?',context=answer['context'])
        self.assertEqual(follow['chart']['values'],[0,0,0,0,0,10,2])
        self.assertIn('insufficient history',follow['answer'])
        self.assertNotIn('rose from 0',follow['answer'])
        self.assertEqual(follow['context']['start'],'2026-01-25')
        self.provider.assert_not_called()

    def test_trend_checks_question_premise_and_calendar(self):
        self.record('y',30)
        self.record('a')
        self.record('b')
        self.record('outside',1)
        answer = self.ask('Why did traffic drop yesterday by 99%?')
        self.assertIn('rose from 1 to 2',answer['answer'])
        self.assertNotIn('99%',answer['answer'])
        trend = self.ask('What trends can you identify over the past 30 days?')
        self.assertEqual(trend['chart']['labels'][0],'2026-01-02')
        self.assertEqual(sum(trend['chart']['values']),3)
        self.assertEqual(trend['evidence']['rows'][0][1],1)
        self.assertIn('2 of 30 days',trend['caveat'])
        self.assertEqual(self.ask('Traffic 2026-01-01 to 2026-01-01')['evidence']['rows'][1][1],1)
        self.assertEqual(self.ask('Traffic in the last 7000 days')['status'],'unsupported')

    def test_first_touch_deduplication_and_poor_pages(self):
        self.record('a')
        self.record('a',source='second.example',path='/later')
        self.record('a',kind='conversion')
        self.record('a',kind='conversion')
        self.record('b')
        self.record('c',source='email.example',path='/weak')
        best = self.ask('Which traffic source has the highest conversion rate?')
        self.assertEqual(best['evidence']['rows'],[['search.example',2,1,50.0],['email.example',1,0,0]])
        self.assertIn('uncertain',best['caveat'])
        worst = self.ask('Which pages are performing poorly?')
        self.assertEqual(worst['evidence']['rows'][0],['/weak',1,0,0])
        rate = self.ask('What is the conversion rate yesterday?')
        self.assertEqual(rate['evidence']['rows'][1][-2:],[1,33.33])
        self.assertIsNone(rate['chart']['values'][0])
        duration = self.ask('How long were sessions yesterday?')
        self.assertEqual(duration['chart']['values'],[None,0])
        self.assertIn('Single-event',duration['caveat'])

    def test_csv_statistics_and_numerical_outliers(self):
        iid,_ = self.app.import_csv(1,'sales.csv','orders,revenue,returns\n1,10,3\n2,20,\n3,30,2\n4,40,1\n100,1000,\n')
        out = self.ask('Are there any unusual patterns in my dataset?',import_id=iid)
        self.assertEqual(out['evidence']['rows'][0],['orders',1,5,'5 (100)'])
        self.assertIn('2 unusual numeric cells',out['answer'])
        corr = self.ask('Are revenue and orders correlated?',import_id=iid)
        self.assertEqual(corr['evidence']['rows'],[['orders ↔ revenue',1,5]])
        self.assertIn('does not establish causation',corr['caveat'])
        missing = self.ask('Any missing values?',import_id=iid)
        self.assertEqual(missing['chart']['values'],[2,0,0])
        avg = self.ask('Average revenue?',import_id=iid)
        self.assertEqual(avg['evidence']['rows'],[['revenue',5,10,30,220,1000,1100]])
        follow = self.ask('What is the median of that?',import_id=iid,context=avg['context'])
        self.assertIn('Median of revenue is 30',follow['answer'])

    def test_cross_project_reads_and_forged_context(self):
        self.record('sensitive',path='/private',pid=2)
        iid,_ = self.app.import_csv(2,'private.csv','a,b\n3,4\n')
        self.assertEqual(self.ask()['datasets'],[])
        self.assertEqual(self.ask('Which pages perform poorly?')['status'],'insufficient')
        self.ask('Summarize',import_id=iid,status=404,use_llm=True)
        context = self.ask('Summarize',pid=2,import_id=iid)['context']
        self.ask('What about today?',context=context,status=400)
        self.ask('Traffic',pid=999,status=404)
        self.ask('Traffic',origin='https://other.example',status=403)
        self.ask('Traffic',project_id=2,status=400)
        self.provider.assert_not_called()

    def test_unknown_and_malformed_requests(self):
        for q in ['Tell me a joke','Who won the match?','DROP TABLE projects','Predict traffic tomorrow',
                  'Show passwords','What is the weather?','What is our profit?']:
            answer = self.ask(q)
            self.assertEqual(answer['status'],'unsupported',q)
            self.assertIsNone(answer['chart'])
            self.assertEqual(answer['evidence']['rows'],[])
        for q in ['',' '*2,'x'*601,[],3]:
            self.ask(q,status=400)
        self.ask('Traffic',import_id=True,status=400)
        self.ask('Traffic',context={'project_id':1,'intent':[]},status=400)
        self.assertEqual(len(self.app.projects()),2)
        self.assertFalse(self.ask()['llm_available'])
        self.assertEqual(self.ask('Traffic',use_llm=True)['mode'],'fallback')
        self.provider.assert_not_called()

    def test_real_loopback_provider_transport(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        received = []

        class Provider(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                received.append((self.path, request['messages'][-1]['content']))
                self.send_response(200)
                self.send_header('Content-Type','application/json')
                self.end_headers()
                self.wfile.write(completion({'intent':'traffic'}).read())

        from urllib.request import build_opener, ProxyHandler
        self.record('private')
        with HTTPServer(('127.0.0.1',0),Provider) as stub:
            stub.timeout = 3
            thread = threading.Thread(target=stub.handle_request)
            thread.start()
            endpoint = f'http://127.0.0.1:{stub.server_port}/v1/chat/completions'
            env = dict(CONFIG,INSIGHTFORGE_LLM_URL=endpoint)
            isolated = build_opener(ProxyHandler({}),analyst_llm.NoRedirect)
            with patch.dict(os.environ,env), patch.object(analyst_llm,'_transport',isolated):
                result = self.ask('How busy was it yesterday?',use_llm=True)
            thread.join()
        self.assertEqual(received,[('/v1/chat/completions','How busy was it yesterday?')])
        self.assertEqual(result['mode'],'assisted')
        self.assertEqual(result['chart']['values'],[0,1])

    @patch.dict(os.environ,CONFIG)
    def test_llm_can_route_paraphrase_but_never_receives_records(self):
        self.record('secret-id',path='/private')
        self.app.import_csv(1,'confidential.csv','private\n99\n')
        self.assertTrue(self.ask()['llm_available'])
        self.ask('Which sources convert best?')
        self.provider.assert_not_called()
        self.provider.return_value = completion({'intent':'sources'})
        answer = self.ask('Where do the signups originate?',use_llm=True)
        self.assertEqual(answer['mode'],'assisted')
        self.assertEqual(answer['title'],'Traffic sources')
        self.assertEqual(answer['chart']['values'],[0])
        request = self.provider.call_args.args[0]
        body = request.data.decode()
        for secret in ['secret-id','/private','confidential.csv','search.example',CONFIG['INSIGHTFORGE_LLM_KEY']]:
            self.assertNotIn(secret,body)
        self.assertNotIn(CONFIG['INSIGHTFORGE_LLM_KEY'],json.dumps(answer))
        self.assertEqual(request.get_header('Authorization'),'Bearer '+CONFIG['INSIGHTFORGE_LLM_KEY'])

    @patch.dict(os.environ,CONFIG)
    def test_failure_and_fabricated_results_fall_back(self):
        self.record('a')
        for reply in [TimeoutError('secret'),OSError('failure'),BytesIO(b'{invalid'),
                      completion({'intent':'traffic','answer':'990000 visitors','sql':'DROP TABLE projects'}),
                      completion({'intent':'garbage'}),completion({'intent':['traffic']}),
                      completion({'intent':'outliers'})]:
            self.provider.side_effect = [reply]
            answer = self.ask('How much traffic yesterday?',use_llm=True)
            self.assertEqual(answer['mode'],'fallback')
            self.assertEqual(answer['chart']['values'],[0,1])
            self.assertNotIn('990000',json.dumps(answer))
            self.assertNotIn('secret',json.dumps(answer))
        self.assertEqual(len(self.app.projects()),2)

    @patch.dict(os.environ,dict(CONFIG,INSIGHTFORGE_LLM_URL='http://remote.example/chat'))
    def test_plain_http_external_provider_is_disabled(self):
        self.assertFalse(self.ask()['llm_available'])
        self.assertEqual(self.ask('Traffic?',use_llm=True)['mode'],'fallback')
        self.provider.assert_not_called()
