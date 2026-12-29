"""Loopback dashboard and project-scoped REST API."""
import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))
from backend.storage import Application, parse_date, valid_domain
from backend import analyst, analyst_llm, reports

STATIC = {
    '/': ('frontend/index.html', 'text/html'),
    '/app.js': ('frontend/app.js', 'text/javascript'),
    '/product.js': ('frontend/product.js', 'text/javascript'),
    '/product.css': ('frontend/product.css', 'text/css'),
    '/analyst.js': ('frontend/analyst.js', 'text/javascript'),
    '/analyst.css': ('frontend/analyst.css', 'text/css'),
    '/charts.js': ('frontend/charts.js', 'text/javascript'),
    '/tracker.js': ('frontend/tracker.js', 'text/javascript'),
    '/style.css': ('frontend/style.css', 'text/css'),
    '/sample.csv': ('samples/demo-sales.csv', 'text/csv')
}


def identifier(text):
    return int(text) if re.fullmatch('[1-9][0-9]{0,17}', text) else None


class Handler(BaseHTTPRequestHandler):
    server_version = 'InsightForge/1.0'

    def log_message(self, *args):
        pass

    def reply(self, status, data, mime='application/json'):
        if mime == 'application/json':
            data = json.dumps(data, allow_nan=False, separators=(',', ':')).encode()
        self.send_response(status)
        if mime=='text/csv' and self.path.endswith('/reports.csv'):
            self.send_header('Content-Disposition','attachment; filename="InsightForge-report.csv"')
        if getattr(self, 'cors', None):
            self.send_header('Access-Control-Allow-Origin', self.cors)
            self.send_header('Access-Control-Allow-Headers', 'Content-Type')
            self.send_header('Access-Control-Allow-Methods', 'POST, OPTIONS')
            self.send_header('Vary', 'Origin')
        self.send_header('Content-Type', mime+'; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "frame-ancestors 'none'; base-uri 'none'; object-src 'none'")
        self.end_headers()
        self.wfile.write(data)

    def error(self, status, message):
        self.reply(status, {'error':message})

    def body(self, limit):
        if 'Transfer-Encoding' in self.headers:
            raise ValueError
        size = int(self.headers.get('Content-Length','0'))
        # Unread POST bytes can reset the connection on Windows before the
        # client receives the JSON error. Only drain small, fixed-size bodies.
        if self.headers.get_content_type() != 'application/json' or size > limit:
            if 0 < size <= 65536:
                self.rfile.read(size)
            if self.headers.get_content_type() != 'application/json':
                raise ValueError
        if size > limit:
            self.error(413, 'Request body too large')
            return None
        if size <= 0:
            raise ValueError
        data = json.loads(self.rfile.read(size).decode('utf8'))
        if not isinstance(data, dict):
            raise ValueError
        json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        return data

    def handle_api(self):
        self.connection.settimeout(15)
        try:
            self.route()
        except (ValueError, RecursionError, OverflowError):
            self.error(400, 'Invalid JSON body')
        except sqlite3.Error:
            self.error(503, 'Database unavailable. Check the storage path and retry.')
        except (TimeoutError, ConnectionError):
            return

    do_GET = do_POST = do_DELETE = do_OPTIONS = do_PUT = do_PATCH = handle_api

    def route(self):
        app, method = self.server.app, self.command
        url = urlsplit(self.path)
        path = url.path
        host = self.headers.get('Host','').lower()
        port = self.server.server_port
        allowed = {f'127.0.0.1:{port}',f'localhost:{port}'}
        if port == 80:
            allowed.update(['localhost','127.0.0.1'])
        if host not in allowed:
            return self.error(403,'Invalid host')
        origin = self.headers.get('Origin')
        external = origin and origin != 'http://'+host
        if external:
            if path == '/api/events' and re.fullmatch(r'https?://[a-zA-Z0-9.-]+(:\d{1,5})?',origin):
                self.cors = origin
            elif path != '/tracker.js':
                # Drain small rejected POSTs so Windows sends the 403 before closing the socket.
                size = self.headers.get('Content-Length','')
                if method == 'POST' and size.isdecimal() and len(size) <= 4 and int(size) <= 8192:
                    self.rfile.read(int(size))
                return self.error(403, 'Cross-origin management is disabled')
        if method == 'GET' and path in STATIC:
            file, mime = STATIC[path]
            content = (ROOT/file).read_bytes()
            if path == '/' and getattr(self.server,'collector',None):
                content = content.replace(b'<html lang="en">', b'<html lang="en" data-collector="' +
                                          self.server.collector.encode('ascii') + b'">')
            if path == '/' and getattr(self.server,'demo',False):
                content = content.replace(b'Local analytics',b'Demonstration data').replace(
                    b'WEBSITE ANALYTICS',b'SYNTHETIC DEMO').replace(b'Your data stays local.',b'Separate demo database.')
            return self.reply(200,content,mime)
        if path == '/api/events' and method == 'OPTIONS':
            return self.reply(204,b'','text/plain')
        data = None
        if method == 'PUT' and '/definitions/' in path:
            data = self.body(65536)
            if data is None:
                return
        if method == 'POST':
            data = self.body(2*1024*1024 if path.endswith('/imports') else
                             65536 if path.endswith('/definitions') else 8192)
            if data is None:
                return
            if path == '/api/events':
                return self.reply(*app.ingest(data,urlsplit(origin).netloc if external else None))
            if path == '/api/projects':
                name, domain = data.get('name'), data.get('domain')
                if not isinstance(name,str) or not isinstance(domain,str):
                    return self.error(400,'Invalid project data')
                name, domain = name.strip(), domain.strip().lower()
                if not 1 <= len(name) <= 100 or not name.isprintable() or not valid_domain(domain):
                    return self.error(400,'Enter a name and a valid hostname without a scheme or path')
                return self.reply(201,app.create_project(name,domain.encode('idna').decode('ascii')))
        if path == '/api/projects' and method == 'GET':
            return self.reply(200,app.projects())

        parts = path.strip('/').split('/')
        if len(parts)<3 or parts[:2]!=['api','projects']:
            return self.error(404,'Not found')
        pid = identifier(parts[2])
        if not pid or not app.project_exists(pid):
            return self.error(404,'Project not found')
        resource = parts[3:]
        if resource and resource[0] in ('definitions','reports','reports.csv','alerts'):
            try:
                status,result = reports.route(app,pid,resource,method,data)
            except reports.Invalid as exc:
                return self.error(400,str(exc))
            except LookupError:
                return self.error(404,'Definition or resource not found')
            return self.reply(status,result,'text/csv' if isinstance(result,bytes) else 'application/json')
        if resource == ['analyst']:
            if method == 'GET':
                with app.connect() as db:
                    datasets = [dict(row) for row in db.execute(
                        'SELECT id, filename FROM imports WHERE project_id=? ORDER BY id DESC', (pid,))]
                return self.reply(200, dict(datasets=datasets, llm_available=bool(analyst_llm.settings())))
            if method == 'POST':
                return self.reply(*analyst.ask(app,pid,data))
        if method=='DELETE' and not resource:
            return self.reply(200,{'deleted':app.delete_project(pid)})
        if method=='GET':
            if resource in (['analytics'],['activity']):
                try:
                    q = parse_qs(url.query,keep_blank_values=True,max_num_fields=2)
                    if set(q)-{'start','end'} or any(len(v)!=1 for v in q.values()):
                        raise ValueError
                    dates = {key:parse_date(v[0]).isoformat() for key,v in q.items()}
                    start, end = dates.get('start'), dates.get('end')
                    if start and end and start>end:
                        raise ValueError
                except ValueError:
                    return self.error(400,'Invalid date range')
                report = app.analytics if resource==['analytics'] else app.activity
                return self.reply(200,report(pid,start,end))
            if resource == ['insights']:
                return self.reply(200,app.insights(pid))
            if resource == ['imports']:
                return self.reply(200,app.imports(pid))
            if len(resource)==2 and resource[0]=='imports':
                record = app.import_detail(pid,identifier(resource[1]))
                if record:
                    return self.reply(200,record)
                return self.error(404,'Import not found')
        if method=='POST' and resource==['imports']:
            filename = data.get('filename')
            if not isinstance(filename,str) or not filename.strip() or len(filename)>255 or not filename.isprintable():
                return self.error(400,'Invalid CSV')
            try:
                _, result = app.import_csv(pid,filename,data.get('csv'))
            except ValueError:
                return self.error(400,'Invalid CSV')
            return self.reply(201,result)
        return self.error(404,'Not found')


def create_server(database_path=None, host='127.0.0.1', port=8000):
    app = Application(database_path)
    server = ThreadingHTTPServer((host,port), Handler)
    server.app = app
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=8000)
    parser.add_argument('--open', action='store_true', help='Open the workspace in the default browser')
    parser.add_argument('--collector', help='Public HTTPS origin used in the embed snippet')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--db')
    source.add_argument('--demo', action='store_true', help='Use the separate demonstration database')
    args = parser.parse_args()
    if args.collector and (args.demo or not re.fullmatch(r'https://[A-Za-z0-9.-]+(:[0-9]+)?',args.collector)
                           or not valid_domain(urlsplit(args.collector).netloc)):
        parser.error('Use an HTTPS collector origin without a trailing slash, outside demo mode.')
    database = ROOT/'demo.sqlite3' if args.demo else args.db
    with create_server(database,port=args.port) as server:
        server.collector = args.collector
        if args.demo:
            from backend.demo import seed
            server.demo = True
            seed(server.app)
        url = f'http://127.0.0.1:{server.server_port}'
        print(f'InsightForge running at {url}',flush=True)
        if args.open:
            import webbrowser
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
