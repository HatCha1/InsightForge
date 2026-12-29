"""Seed a separate, explicitly selected demo database with synthetic events."""
import datetime as dt
import random
from pathlib import Path


def seed(app):
    if app.projects():
        return
    project = app.create_project('Studio Atlas · Demo', 'studio-atlas.example')
    rng = random.Random(925)
    today = dt.datetime.now(dt.timezone.utc).date()
    pages = ['/', '/collections', '/journal', '/pricing', '/about', '/checkout', '/contact']
    sources = ['https://google.com', '', 'https://instagram.com', 'https://github.com', 'https://linkedin.com']
    volume = [168,196,182,234,220,147,156,213,267,244,252,228,181,163,209,250,
              235,283,230,190,166,221,204,265,304,335,292,322,274,485]
    def generate():
        for offset, size in enumerate(volume):
            date = today - dt.timedelta(days=len(volume)-offset)
            for i in range(size):
                at = dt.datetime.combine(date,dt.time(),dt.timezone.utc)+dt.timedelta(seconds=rng.randrange(85400))
                sid = f'demo-{offset}-{i}'
                visitor = f'anon-{rng.randrange(11000)}'
                browser = rng.choices(['Chrome','Safari','Firefox','Edge'],[52,30,12,6])[0]
                device = rng.choices(['Desktop','Mobile','Tablet'],[56,37,7])[0]
                source = rng.choices(sources,[43,26,16,9,6])[0]
                page = rng.choices(pages,[38,22,15,12,8,2,3])[0]
                chance = .035 if offset < 23 else .10
                if source == sources[3]:
                    chance *= 2
                if page == '/journal':
                    chance *= .15
                def event(kind, name=None):
                    return (project['id'],visitor,sid,kind,name,page,at.isoformat().replace('+00:00','Z'),source,device,browser)
                yield event('page_view')
                for _ in range(rng.choice([0,0,1,1,1,2,2,3,4])):
                    at += dt.timedelta(seconds=rng.randrange(10,120))
                    page = rng.choice(pages)
                    yield event('page_view')
                if rng.random() < .18:
                    yield event('custom','view_product')
                if rng.random() < chance:
                    yield event('conversion','purchase')
    with app.connect() as db:
        db.executemany('INSERT INTO events(project_id,visitor_id,session_id,type,event_name,path,timestamp,referrer,device,browser) '
                       'VALUES(?,?,?,?,?,?,?,?,?,?)',generate())
    sample = Path(__file__).resolve().parents[1]/'samples'/'demo-sales.csv'
    app.import_csv(project['id'],sample.name,sample.read_text('utf8'))
