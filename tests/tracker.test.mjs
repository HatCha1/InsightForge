import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import {webcrypto} from 'node:crypto';

const code = readFileSync(new URL('../frontend/tracker.js',import.meta.url),'utf8');
function browser() {
  const posts = [];
  const values = new Map();
  const storage = prefix => ({
    getItem:key=>values.get(prefix+key) ?? null,
    setItem:(key,value)=>values.set(prefix+key,value),
    removeItem:key=>values.delete(prefix+key)
  });
  let now = Date.now();
  function load({consent='granted',id='if_1',privacy=false,dnt='0'}={}) {
    const window = {};
    const script = {src:'http://127.0.0.1:8000/tracker.js?id='+id,dataset:{consent}};
    runInNewContext(code,{
      window, URL, crypto:webcrypto,
      Date:class extends Date {static now(){return now;}},
      navigator:{userAgent:'Chrome/120',globalPrivacyControl:privacy,doNotTrack:dnt},
      document:{currentScript:script,referrer:'https://search.example/path?private=data'},
      location:new URL('https://shop.example/checkout?personal=private#details'),
      localStorage:storage('local'),sessionStorage:storage('tab'),
      fetch:async (url,options)=>{
        posts.push({url:url.href,event:JSON.parse(options.body),credentials:options.credentials});
        return {ok:true};
      }
    });
    return window.InsightForge;
  }
  return {load,posts,values,advance:ms=>{now+=ms;}};
}

test('No consent, DNT and global privacy signals suppress collection and identifiers',()=>{
  const b=browser();
  for(const options of [{consent:''},{consent:'denied'},{dnt:'1'},{privacy:true}]) {
    assert.equal(b.load(options),undefined);
  }
  assert.equal(b.posts.length,0);
  assert.equal(b.values.size,0);
});

test('Events go to the script host and contain no URL queries or fragments',async()=>{
  const b=browser();
  const tracker=b.load();
  await tracker.track('start');
  await tracker.convert('order');
  assert.deepEqual(b.posts.map(p=>p.event.type),['page_view','custom','conversion']);
  assert.equal(b.posts[1].event.event_name,'start');
  for(const {event,url,credentials} of b.posts){
    assert.equal(url,'http://127.0.0.1:8000/api/events');
    assert.equal(credentials,'omit');
    assert.equal(event.path,'/checkout');
    assert.equal(event.referrer,'https://search.example');
    assert.equal(event.tracking_id,'if_1');
    assert.equal(event.session_id,b.posts[0].event.session_id);
  }
  tracker.stop();
  assert.equal(await tracker.page(),false);
  assert.equal(b.posts.length,3);
  assert.equal(b.values.size,0);
});

test('Reload preserves session, idle timeout rotates session, projects isolate visitors',async()=>{
  const b=browser();
  b.load();
  const tracker=b.load();
  b.advance(1800000);
  await tracker.page();
  b.load({id:'if_2'});
  const [first,second,third,fourth]=b.posts.map(p=>p.event);
  assert.equal(first.session_id,second.session_id);
  assert.notEqual(second.session_id,third.session_id);
  assert.equal(first.visitor_id,third.visitor_id);
  assert.notEqual(first.visitor_id,fourth.visitor_id);
});
