// The backend supplies computed values. User and dataset strings only enter text nodes.
function createAnalyst(api) {
  const el = (id) => document.getElementById(id);
  const source = el('ask-source');
  const thread = el('ask-thread');
  const input = el('ask-input');
  const assist = el('ask-assist');
  const examples = el('ask-examples');
  const submit = el('ask-submit');
  const panel = el('analyst-body');
  const status = el('analyst-status');
  let project = null, context = null, generation = 0, metadata = 0, busy = false;
  const modeNames = {
    local: 'Local statistics',
    assisted: 'LLM interpretation · local calculations',
    fallback: 'LLM unavailable · local statistics used',
  };
  const web = [
    'Why did my website traffic decrease yesterday?',
    'Which traffic source has the highest conversion rate?',
    'What trends can you identify over the past 30 days?',
    'Which pages are performing poorly?',
  ];
  const csv = [
    'Are there any unusual patterns in my dataset?',
    'Which columns are correlated?',
    'Summarize the numeric columns.',
    'Where are values missing?',
  ];

  function make(tag, text, cls) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  }

  function setBusy(value) {
    busy = value;
    submit.disabled = value;
    submit.textContent = value ? 'Analyzing…' : 'Ask ↑';
    for (const button of examples.children) button.disabled = value;
  }

  function updateMode() {
    el('ask-mode').textContent = assist.checked ? 'LLM assisted' : modeNames.local;
    el('ask-privacy').hidden = !assist.checked;
  }

  function clear() {
    generation++;
    context = null;
    input.value = '';
    examples.replaceChildren();
    thread.replaceChildren();
    const welcome = make('div', undefined, 'ask-welcome');
    welcome.append(make('span', '✧'), make('h2', source.value ? 'Explore your dataset' : 'What would you like to understand?'),
      make('p', source.value ? 'Name a column, compare two fields or check for unusual values.' :
        'Ask a question or start with an example. The default range is the last 30 complete UTC days.'));
    thread.append(welcome);
    for (const question of source.value ? csv : web) {
      const button = make('button', question);
      button.type = 'button';
      button.onclick = () => { input.value = question; el('ask-form').requestSubmit(); };
      examples.append(button);
    }
    setBusy(false);
  }

  function reset(id) {
    metadata++;
    project = id;
    source.replaceChildren();
    panel.hidden = true;
    assist.checked = false;
    updateMode();
    clear();
  }

  async function open() {
    const request = ++metadata;
    if (!project) {
      status.hidden = false;
      status.textContent = 'Create a project in Projects to start an analysis.';
      return;
    }
    status.hidden = !panel.hidden;
    status.textContent = 'Loading data sources…';
    try {
      const data = await api('/api/projects/' + project + '/analyst');
      if (request !== metadata) return;
      const selected = source.value;
      source.replaceChildren(new Option('Website analytics', ''));
      for (const item of data.datasets) {
        source.add(new Option(item.filename + ' · #' + item.id, String(item.id)));
      }
      if (data.datasets.some(item => String(item.id) === selected)) source.value = selected;
      if (source.value !== selected) clear();
      if (!data.llm_available) assist.checked = false;
      el('ask-assist-label').hidden = !data.llm_available;
      updateMode();
      status.hidden = true;
      panel.hidden = false;
      for (const plot of thread.querySelectorAll('.ask-line')) plot.redraw();
    } catch {
      if (request !== metadata) return;
      status.hidden = false;
      status.textContent = 'Unable to load sources. Refresh to retry.';
    }
  }

  function format(value) {
    return typeof value === 'number' ? value.toLocaleString(undefined, {maximumSignificantDigits:8}) : value ?? '—';
  }

  function plot(data) {
    const box = make('figure', undefined, 'ask-chart');
    box.append(make('figcaption',data.title));
    if (data.kind === 'line') {
      const host = make('div',undefined,'chart-wrap ask-line');
      const points = data.labels.map((date,i) => ({date,page_views:data.values[i]}));
      host.redraw = () => {
        if (host.clientWidth) drawSeries(host,points,'daily',data.title.replace(/^Daily /,''));
      };
      box.append(host);
      return box;
    }
    const magnitude = Math.max(...data.values.map(Math.abs)) || 1;
    const signed = data.values.some(v => v < 0);
    data.values.forEach((value,i) => {
      const row = make('div',undefined,'ask-bar');
      const name = make('span',data.labels[i]);
      name.title = name.textContent;
      const track = make('div',undefined,signed ? 'ask-track signed' : 'ask-track');
      const fill = make('i');
      const width = (signed ? 50 : 100)*Math.abs(value)/magnitude;
      fill.style.width = width+'%';
      fill.style.left = (signed ? (value < 0 ? 50-width : 50) : 0)+'%';
      if (value < 0) fill.className = 'negative';
      track.append(fill);
      row.append(name,track,make('strong',format(value)));
      box.append(row);
    });
    return box;
  }

  function render(data) {
    const article = make('article',undefined,'ask-answer');
    article.append(make('div',[modeNames[data.mode],data.scope].filter(Boolean).join(' · '),'ask-meta'),
      make('h2',data.title),make('p',data.answer));
    if (data.chart) article.append(plot(data.chart));
    if (data.evidence.rows.length) {
      const details = make('details');
      const wrap = make('div',undefined,'table-wrap');
      const table = make('table');
      const header = table.createTHead().insertRow();
      for (const title of data.evidence.headers) header.append(make('th',title));
      const body = table.createTBody();
      for (const values of data.evidence.rows) {
        const row = body.insertRow();
        for (const value of values) row.insertCell().textContent = format(value);
      }
      details.append(make('summary','Show calculation data'),wrap);
      wrap.append(table);
      article.append(details);
    }
    if (data.caveat) article.append(make('p',data.caveat,'ask-caution'));
    if (data.recommendation) {
      const next = make('div',undefined,'ask-next');
      next.append(make('strong','Next step '),document.createTextNode(data.recommendation));
      article.append(next);
    }
    thread.append(article);
    for (const host of article.querySelectorAll('.ask-line')) host.redraw();
    thread.scrollTop = article.offsetTop - 70;
    if (thread.getBoundingClientRect().top > window.innerHeight * 0.35) {
      thread.scrollIntoView({block:'start'});
    }
  }

  async function ask(event) {
    event.preventDefault();
    const question = input.value.trim();
    if (!project || busy || !question) return;
    const request = generation;
    const payload = {question,context,import_id: Number(source.value) || null, use_llm:assist.checked};
    thread.querySelector('.ask-welcome')?.remove();
    const waiting = make('p','Analyzing…','ask-meta');
    thread.append(make('div',question,'ask-question'),waiting);
    thread.scrollTop = thread.scrollHeight;
    input.value = '';
    setBusy(true);
    try {
      const data = await api('/api/projects/'+project+'/analyst',{method:'POST',body:JSON.stringify(payload)});
      if (request !== generation) return;
      waiting.remove();
      if (data.context) context = data.context;
      render(data);
    } catch (err) {
      if (request !== generation) return;
      waiting.textContent = 'Analysis failed. '+err.message;
      if (!input.value) input.value = question;
    } finally {
      if (request === generation) setBusy(false);
    }
  }

  new ResizeObserver(() => {
    for (const plot of thread.querySelectorAll('.ask-line')) plot.redraw();
  }).observe(thread);
  el('new-chat').onclick = clear;
  assist.onchange = updateMode;
  source.onchange = clear;
  el('ask-form').onsubmit = ask;
  input.onkeydown = e => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      if (!busy) el('ask-form').requestSubmit();
    }
  };
  clear();
  return {reset,open};
}
