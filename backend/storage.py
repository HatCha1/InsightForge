import datetime as dt
import json
import os
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from urllib.parse import urlsplit
from .analysis import analyze_csv, insights
from .metrics import bounds, dashboard

SCHEMA = '''PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,domain TEXT NOT NULL,tracking_id TEXT UNIQUE,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT,project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,visitor_id TEXT NOT NULL,session_id TEXT NOT NULL,type TEXT NOT NULL,event_name TEXT,path TEXT NOT NULL,timestamp TEXT NOT NULL,referrer TEXT NOT NULL,device TEXT NOT NULL,browser TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS events_project_time ON events(project_id,timestamp);
CREATE INDEX IF NOT EXISTS events_project_session ON events(project_id,session_id);
CREATE INDEX IF NOT EXISTS events_project_visitor_time ON events(project_id,visitor_id,timestamp);
CREATE INDEX IF NOT EXISTS events_views_time ON events(project_id,timestamp) WHERE type='page_view';
CREATE TABLE IF NOT EXISTS definitions(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
 kind TEXT NOT NULL CHECK(kind IN ('funnel','report','alert')),
 name TEXT NOT NULL,
 config TEXT NOT NULL,
 UNIQUE(project_id,kind,name)
);
CREATE TABLE IF NOT EXISTS imports(id INTEGER PRIMARY KEY AUTOINCREMENT,project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,filename TEXT NOT NULL,csv_text TEXT NOT NULL,created_at TEXT NOT NULL,analysis TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rate_windows(tracking_id TEXT NOT NULL,received REAL NOT NULL);
CREATE INDEX IF NOT EXISTS rate_received ON rate_windows(received);'''


def utc_now():
    return dt.datetime.now(dt.timezone.utc).isoformat().replace('+00:00', 'Z')


def parse_date(value):
    try:
        parsed = dt.date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError
        return parsed
    except (TypeError, ValueError):
        raise ValueError('date')


def valid_domain(value):
    if not value or len(value)>259 or value != value.strip() or any(c in value for c in '/?#@') or '://' in value or any(c.isspace() for c in value):
        return False
    host, sep, port = value.rpartition(':')
    if sep and host and port.isdigit():
        if not 1 <= int(port) <= 65535:
            return False
    else:
        host, port = value, ''
        if ':' in host:
            return False
    if not host or len(host) > 253 or host.startswith('.') or host.endswith('.'):
        return False
    try:
        ascii_host = host.encode('idna').decode('ascii')
    except UnicodeError:
        return False
    labels = ascii_host.split('.')
    return all(1 <= len(x) <= 63 and re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?', x) for x in labels)


class Application:
    def __init__(self, database_path=None):
        self.database_path = database_path or os.environ.get('INSIGHTFORGE_DB') or os.path.join(os.path.dirname(__file__), 'insightforge.sqlite3')
        self.initialize()

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.database_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('PRAGMA busy_timeout=30000')
        with closing(conn), conn:
            yield conn

    def initialize(self):
        parent = os.path.dirname(os.path.abspath(self.database_path))
        os.makedirs(parent, exist_ok=True)
        with self.connect() as db:
            db.executescript(SCHEMA)
            # Older runs keyed the limiter by clock time. Simultaneous requests can share a tick.
            if any(r['pk'] for r in db.execute('PRAGMA table_info(rate_windows)')):
                db.execute('BEGIN IMMEDIATE')
                db.execute('ALTER TABLE rate_windows RENAME TO old_windows')
                db.execute('CREATE TABLE rate_windows(tracking_id TEXT NOT NULL, received REAL NOT NULL)')
                db.execute('INSERT INTO rate_windows SELECT * FROM old_windows')
                db.execute('DROP TABLE old_windows')
                db.execute('CREATE INDEX rate_received ON rate_windows(received)')
            db.execute('CREATE INDEX IF NOT EXISTS rate_tracking ON rate_windows(tracking_id)')
            # Upgrade databases created before tracking IDs were filled after insertion.
            db.execute("UPDATE projects SET tracking_id='if_' || id WHERE tracking_id IS NULL OR tracking_id=''")

    def projects(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute('SELECT id,name,domain,tracking_id FROM projects ORDER BY id')]

    def create_project(self, name, domain):
        with self.connect() as db:
            cur = db.execute('INSERT INTO projects(name,domain,created_at) VALUES(?,?,?)', (name, domain, utc_now()))
            pid = cur.lastrowid
            tracking = f'if_{pid}'
            db.execute('UPDATE projects SET tracking_id=? WHERE id=?', (tracking, pid))
            return {'id': pid, 'name': name, 'domain': domain, 'tracking_id': tracking}

    def delete_project(self, pid):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT tracking_id FROM projects WHERE id=?', (pid,)).fetchone()
            if not row:
                return False
            db.execute('DELETE FROM rate_windows WHERE tracking_id=?', (row['tracking_id'],))
            db.execute('DELETE FROM projects WHERE id=?', (pid,))
            return True

    def project_exists(self, pid):
        with self.connect() as db:
            return db.execute('SELECT 1 FROM projects WHERE id=?', (pid,)).fetchone() is not None

    def ingest(self, data, origin=None):
        invalid = 400, {'error': 'Invalid event data'}
        bounds = dict(tracking_id=64, visitor_id=128, session_id=128, type=12,
                      path=1024, timestamp=48, referrer=2048, device=40, browser=60)
        for key, limit in bounds.items():
            value = data.get(key)
            if not isinstance(value, str) or len(value)>limit or not value.isprintable():
                return invalid
            if key not in ('referrer','device','browser') and not value.strip():
                return invalid
        if any(not re.fullmatch(r'[A-Za-z0-9_.:-]+',data[k]) for k in ('visitor_id','session_id','tracking_id')):
            return invalid
        kind = data['type']
        name = data.get('event_name')
        if kind not in ('page_view','conversion','custom') or (kind=='custom' and not name):
            return invalid
        if name is not None and (not isinstance(name,str) or not name.strip() or len(name)>100 or not name.isprintable()):
            return invalid
        path = re.split('[?#]',data['path'])[0]
        if not path.startswith('/') or path.startswith('//'):
            return invalid
        try:
            ref = urlsplit(data['referrer'])
            if data['referrer'] and (ref.scheme not in ('http','https') or not valid_domain(ref.hostname or '')):
                return invalid
            source = 'https://'+ref.hostname if ref.hostname else ''
            if not re.fullmatch(r'\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)',data['timestamp']):
                return invalid
            stamp = dt.datetime.fromisoformat(data['timestamp'])
            timestamp = stamp.astimezone(dt.timezone.utc).isoformat(timespec='microseconds').replace('+00:00','Z')
        except (ValueError, OverflowError):
            return invalid
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            project = db.execute('SELECT id,domain FROM projects WHERE tracking_id=?',(data['tracking_id'],)).fetchone()
            if not project:
                return 404, {'error':'Unknown tracking_id'}
            if origin and origin.lower() != project['domain'].lower():
                return 403, {'error':'Origin does not match project'}
            now = time.time()
            db.execute('DELETE FROM rate_windows WHERE received<=?', (now-60,))
            count = db.execute('SELECT COUNT(*) FROM rate_windows WHERE tracking_id=?',(data['tracking_id'],)).fetchone()[0]
            if count >= 120:
                return 429, {'error':'Rate limit exceeded'}
            db.execute('INSERT INTO rate_windows VALUES(?,?)',(data['tracking_id'],now))
            db.execute('INSERT INTO events(project_id,visitor_id,session_id,type,event_name,path,timestamp,referrer,device,browser) '
                       'VALUES(?,?,?,?,?,?,?,?,?,?)',(project['id'],data['visitor_id'],data['session_id'],kind,
                       name,path,timestamp,source,data['device'],data['browser']))
        return 202, {'accepted':True}

    def event_rows(self, pid, start=None, end=None):
        with self.connect() as db:
            return db.execute('SELECT * FROM events WHERE project_id=? AND timestamp>=? AND timestamp<? '
                              'ORDER BY timestamp,id',(pid,start or '',(end or '9999-12-31')+'Z')).fetchall()

    def activity(self, pid, start, end):
        with self.connect() as db:
            rows = db.execute("SELECT type,coalesce(event_name,type) AS name,count(*) AS total FROM events "
                              "WHERE project_id=? AND timestamp>=? AND timestamp<? AND type!='page_view' "
                              "GROUP BY type,name ORDER BY total DESC,name",
                              (pid,start or '',(end or '9999-12-31')+'Z'))
            return [dict(r) for r in rows]

    def insights(self, pid):
        since = dt.datetime.now(dt.timezone.utc).date()-dt.timedelta(days=29)
        return insights(self.event_rows(pid,since.isoformat()))

    def analytics(self, pid, start=None, end=None):
        with self.connect() as db:
            db.execute('BEGIN')
            return dashboard(db, bounds(pid,start,end))

    def import_csv(self, pid, filename, text):
        analysis = analyze_csv(text)
        with self.connect() as db:
            cur = db.execute('INSERT INTO imports(project_id,filename,csv_text,created_at,analysis) VALUES(?,?,?,?,?)', (pid, filename, text, utc_now(), json.dumps(analysis, ensure_ascii=False, separators=(',', ':'))))
            return cur.lastrowid, dict(filename=filename, **analysis)

    def imports(self, pid):
        with self.connect() as db:
            return [{'id': r['id'], 'filename': r['filename'], 'created_at': r['created_at'], **json.loads(r['analysis'])} for r in db.execute('SELECT id,filename,created_at,analysis FROM imports WHERE project_id=? ORDER BY id', (pid,))]

    def import_detail(self, pid, iid):
        with self.connect() as db:
            r = db.execute('SELECT id,filename,created_at,analysis,csv_text FROM imports WHERE project_id=? AND id=?', (pid, iid)).fetchone()
            return {'id': r['id'], 'filename': r['filename'], 'created_at': r['created_at'], 'csv':r['csv_text'], **json.loads(r['analysis'])} if r else None

