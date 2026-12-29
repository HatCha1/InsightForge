(() => {
  'use strict';
  const $ = (s, root = document) => root.querySelector(s);
  const $$ = (s, root = document) => [...root.querySelectorAll(s)];
  const state = {
    projects: [],
    projectId: null,
    section: 'dashboard',
    analytics: null,
    period: 'daily',
    imports: [],
    selectedImport: null,
    importPreview: null,
    loading: false,
  };
  const sections = {
    dashboard: 'Dashboard',
    product: 'Product analytics',
    projects: 'Projects',
    import: 'Data import',
    insights: 'Insights',
    analyst: 'Ask InsightForge',
  };
  const safeText = (v) => String(v ?? '');
  const number = (v) => Number(v || 0).toLocaleString();
  async function api(path, options = {}) {
    const response = await fetch(path, {
      ...options,
      headers: {
        ...(options.body ? { 'Content-Type': 'application/json' } : {}),
        ...(options.headers || {}),
      },
    });
    let data;
    try {
      data = await response.json();
    } catch {
      throw new Error(`Server returned an unreadable response (${response.status}).`);
    }
    if (!response.ok) throw new Error(data.error || `Request failed (${response.status}).`);
    return data;
  }
  function setNotice(message, kind = 'error') {
    const el = $('#notice');
    el.textContent = message;
    el.className = `notice ${kind}`;
    el.hidden = !message;
    if (message && kind !== 'error')
      setTimeout(() => {
        if (el.textContent === message) el.hidden = true;
      }, 4200);
  }
  function setState(id, message, kind = 'empty', action) {
    const el = $(id);
    el.replaceChildren();
    el.hidden = false;
    el.className = `state-panel ${kind}`;
    const title = document.createElement('strong');
    title.textContent =
      kind === 'error'
        ? 'Could not load this view'
        : kind === 'loading'
          ? 'Loading…'
          : 'Nothing here yet';
    el.append(title);
    const p = document.createElement('p');
    p.textContent = message;
    el.append(p);
    if (action) {
      const b = document.createElement('button');
      b.className = 'button button-quiet button-small';
      b.type = 'button';
      b.textContent = action.label;
      b.addEventListener('click', action.run);
      el.append(b);
    }
  }
  function clearState(id) {
    const el = $(id);
    el.hidden = true;
    el.replaceChildren();
  }
  function emptyMessage(container, message) {
    container.replaceChildren();
    const p = document.createElement('p');
    p.className = 'inline-empty';
    p.textContent = message;
    container.append(p);
  }
  function addOption(select, label, value) {
    const o = document.createElement('option');
    o.value = value;
    o.textContent = label;
    select.append(o);
  }
  async function loadProjects() {
    try {
      state.projects = await api('/api/projects');
      if (state.projectId && !state.projects.some((p) => p.id === state.projectId))
        state.projectId = null;
      if (!state.projectId && state.projects.length) state.projectId = state.projects[0].id;
      renderProjectSelect();
      renderProjects();
      await refreshCurrent();
    } catch (e) {
      setNotice(`Projects could not be loaded: ${e.message}`);
      setState('#dashboard-state', 'Check that the local API is running, then retry.', 'error', {
        label: 'Retry',
        run: loadProjects,
      });
    }
  }
  function renderProjectSelect() {
    const select = $('#project-select');
    select.replaceChildren();
    if (!state.projects.length) addOption(select, 'No projects yet', '');
    else state.projects.forEach((p) => addOption(select, p.name, p.id));
    select.value = state.projectId ?? '';
  }
  function renderProjects() {
    const host = $('#project-cards');
    host.replaceChildren();
    clearState('#projects-state');
    if (!state.projects.length) {
      setState(
        '#projects-state',
        'Create a project to get a tracking ID and view its analytics.',
        'empty',
        { label: 'Create project', run: showProjectForm },
      );
      return;
    }
    for (const project of state.projects) {
      const card = document.createElement('article');
      card.className = `panel project-card${project.id === state.projectId ? ' selected' : ''}`;
      const head = document.createElement('div');
      head.className = 'project-card-head';
      const icon = document.createElement('span');
      icon.className = 'project-logo';
      icon.textContent = initials(project.name);
      head.append(icon);
      const actions = document.createElement('div');
      actions.className = 'project-card-actions';
      const switchBtn = document.createElement('button');
      switchBtn.className = 'text-button';
      switchBtn.textContent = project.id === state.projectId ? 'Selected' : 'Open';
      switchBtn.addEventListener('click', () => {
        selectProject(project.id);
        showSection('dashboard');
      });
      const del = document.createElement('button');
      del.className = 'icon-button delete-button';
      del.type = 'button';
      del.textContent = '×';
      del.setAttribute('aria-label', `Delete ${project.name}`);
      del.addEventListener('click', () => deleteProject(project));
      actions.append(switchBtn, del);
      head.append(actions);
      const h = document.createElement('h2');
      h.textContent = project.name;
      const domain = document.createElement('p');
      domain.className = 'project-domain';
      domain.textContent = project.domain;
      const foot = document.createElement('div');
      foot.className = 'project-card-foot';
      const id = document.createElement('code');
      id.textContent = project.tracking_id;
      const tag = document.createElement('span');
      tag.textContent = project.id === state.projectId ? 'ACTIVE' : 'PROJECT';
      foot.append(id, tag);
      card.append(head, h, domain, foot);
      host.append(card);
    }
  }
  function initials(name) {
    return (
      safeText(name)
        .trim()
        .split(/\s+/)
        .slice(0, 2)
        .map((x) => x[0] || '')
        .join('')
        .toUpperCase() || 'IF'
    );
  }
  async function selectProject(id) {
    state.projectId = Number(id);
    $('#project-select').value = state.projectId;
    renderProjectSelect();
    renderProjects();
    await refreshCurrent();
  }
  let revision = 0;
  let selected = null;
  async function refreshCurrent() {
    const request = ++revision;
    const pid = state.projectId;
    const project = state.projects.find((p) => p.id === pid);
    if (pid !== selected) {
      product.reset(project);
      analyst.reset(pid);
      selected = pid;
      $('#csv-file').value = '';
      $('#file-label').textContent = 'Choose a CSV file';
      $('#import-result').replaceChildren();
      $('#import-result').hidden = true;
      $('#imports-list').replaceChildren();
      $('#insights-list').replaceChildren();
      state.selectedImport = state.importPreview = null;
      state.imports = [];
      $('#start-date').value = $('#end-date').value = '';
    }
    state.analytics = null;
    $('#dashboard-content').hidden = true;
    $('#dashboard-subtitle').textContent = project
      ? project.name + '  /  ' + project.domain
      : 'Create a project to connect your first website.';
    $('#upload-project-note').textContent = project
      ? 'Saving to ' + project.name
      : 'Create a project first.';
    $('#upload-button').disabled = !project || !$('#csv-file').files.length;
    $('#csv-file').disabled = !project;
    $('.heading-actions').hidden = !project;
    renderTracking();
    clearState('#insights-state');
    setNotice('');
    if (state.section === 'insights') loadInsights();
    if (state.section === 'product') product.open();
    else if (state.section === 'dashboard') product.checkAlerts();
    if (state.section === 'analyst') analyst.open();
    if (state.section === 'import') loadImports();
    if (!project) {
      setState(
        '#dashboard-state',
        'Get your tracking snippet, record consented visits and explore your first report.',
        'empty',
        { label: '+ Create project', run: showProjectForm },
      );
      $('#dashboard-state strong').textContent = 'Welcome to InsightForge';
      return;
    }
    if (state.section !== 'dashboard') return;
    const q = new URLSearchParams();
    if ($('#start-date').value) q.set('start', $('#start-date').value);
    if ($('#end-date').value) q.set('end', $('#end-date').value);
    setState('#dashboard-state', 'Fetching stored events…', 'loading');
    try {
      const base = '/api/projects/' + pid + '/';
      const [report, activity] = await Promise.all(
        ['analytics', 'activity'].map((key) => api(base + key + '?' + q)),
      );
      if (request !== revision) return;
      clearState('#dashboard-state');
      $('#dashboard-content').hidden = false;
      state.analytics = report;
      renderAnalytics();
      const host = $('#event-rows');
      host.replaceChildren();
      if (!activity.length)
        emptyMessage(host, 'No custom events or conversions recorded in this range.');
      activity.forEach((item) => {
        const row = document.createElement('div');
        row.className = 'event-row';
        for (const text of [item.name, item.type, number(item.total)]) {
          const span = document.createElement('span');
          span.textContent = text;
          row.append(span);
        }
        host.append(row);
      });
    } catch (e) {
      if (request === revision)
        setState('#dashboard-state', e.message, 'error', { label: 'Retry', run: refreshCurrent });
    }
  }
  function renderAnalytics() {
    const a = state.analytics;
    if (!a) return;
    $('#metric-views').textContent = number(a.page_views);
    $('#metric-visitors').textContent = number(a.unique_visitors);
    $('#metric-sessions').textContent = number(a.sessions);
    $('#metric-duration').textContent = `${number(a.avg_session_seconds)}s`;
    $('#metric-conversion').textContent =
      `${Number(a.conversion_rate || 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}%`;
    drawTraffic();
    renderRanks(
      '#top-pages',
      a.top_pages || [],
      'path',
      'views',
      'No page views in this date range.',
    );
    renderBreakdown('#sources-list', a.sources || [], 'source', 'No traffic sources recorded.');
    renderBreakdown('#devices-list', a.devices || [], 'name', 'No device data recorded.');
    renderBreakdown('#browsers-list', a.browsers || [], 'name', 'No browser data recorded.');
  }
  function drawTraffic() {
    if (state.analytics)
      drawSeries($('#traffic-chart'), state.analytics[state.period], state.period);
  }
  function renderRanks(selector, rows, key, countKey, empty) {
    const host = $(selector);
    host.replaceChildren();
    if (!rows.length) return emptyMessage(host, empty);
    const max = Math.max(rows[0][countKey], 1);
    rows.slice(0, 7).forEach((row, i) => {
      const line = document.createElement('div');
      line.className = 'rank-row';
      const idx = document.createElement('span');
      idx.className = 'rank-number';
      idx.textContent = String(i + 1).padStart(2, '0');
      const body = document.createElement('div');
      body.className = 'rank-body';
      const label = document.createElement('div');
      label.className = 'rank-label';
      label.textContent = safeText(row[key]);
      label.title = safeText(row[key]);
      const track = document.createElement('div');
      track.className = 'bar-track';
      const fill = document.createElement('span');
      fill.style.width = `${Math.max(2, ((Number(row[countKey]) || 0) / max) * 100)}%`;
      track.append(fill);
      body.append(label, track);
      const count = document.createElement('strong');
      count.textContent = number(row[countKey]);
      line.append(idx, body, count);
      host.append(line);
    });
  }
  function renderBreakdown(selector, rows, labelKey, empty) {
    const host = $(selector);
    host.replaceChildren();
    if (!rows.length) return emptyMessage(host, empty);
    const total = rows.reduce((n, r) => n + (Number(r.views) || 0), 0) || 1;
    rows.slice(0, 6).forEach((r, i) => {
      const row = document.createElement('div');
      row.className = 'breakdown-row';
      const heading = document.createElement('div');
      heading.className = 'breakdown-heading';
      const name = document.createElement('span');
      name.textContent = safeText(r[labelKey]);
      const val = document.createElement('strong');
      val.textContent = number(r.views) + ' · ' + ((100 * r.views) / total).toFixed(1) + '%';
      heading.append(name, val);
      const track = document.createElement('div');
      track.className = `bar-track color-${i % 5}`;
      const bar = document.createElement('span');
      bar.style.width = `${Math.max(2, ((Number(r.views) || 0) / total) * 100)}%`;
      track.append(bar);
      row.append(heading, track);
      host.append(row);
    });
  }
  function makeTrackerSnippet(project) {
    return (
      '<script defer src="' +
      (document.documentElement.dataset.collector || location.origin) +
      '/tracker.js?id=' +
      project.tracking_id +
      '" data-consent="granted" referrerpolicy="no-referrer"></script>'
    );
  }
  function renderTracking() {
    const p = state.projects.find((x) => x.id === state.projectId);
    $('#tracking-id').textContent = p?.tracking_id || '—';
    $('#tracking-snippet').textContent = p
      ? makeTrackerSnippet(p)
      : 'Create a project to generate your tracking snippet.';
  }
  async function loadInsights() {
    const request = revision;
    const host = $('#insights-list');
    host.replaceChildren();
    if (!state.projectId)
      return setState(
        '#insights-state',
        'Create or select a project to check for evidence-based findings.',
        'empty',
      );
    setState('#insights-state', 'Checking stored event data…', 'loading');
    try {
      const data = await api(`/api/projects/${state.projectId}/insights`);
      if (revision !== request) return;
      clearState('#insights-state');
      const items = Array.isArray(data.insights) ? data.insights : [];
      if (!items.length)
        return setState(
          '#insights-state',
          'No eligible findings for this project yet. More complete data may reveal supported comparisons.',
          'empty',
        );
      for (const item of items) {
        const card = document.createElement('article');
        card.className = 'panel insight-card';
        const tag = document.createElement('span');
        tag.className = 'insight-type';
        tag.textContent = safeText(item.type).replace(/[_-]/g, ' ');
        const h = document.createElement('h2');
        h.textContent = safeText(item.title);
        const p = document.createElement('p');
        p.textContent = safeText(item.description);
        const foot = document.createElement('div');
        foot.className = 'evidence-line';
        foot.textContent = `Sample size: ${Object.entries(item.sample_size)
          .map(([k, v]) => number(v) + ' ' + k.replaceAll('_', ' '))
          .join(' · ')}`;
        if (item.evidence != null) {
          const details = document.createElement('details');
          const summary = document.createElement('summary');
          summary.textContent = 'View evidence';
          const pre = document.createElement('pre');
          pre.textContent =
            typeof item.evidence === 'string'
              ? item.evidence
              : JSON.stringify(item.evidence, null, 2);
          details.append(summary, pre);
          card.append(tag, h, p, foot, details);
        } else card.append(tag, h, p, foot);
        host.append(card);
      }
    } catch (e) {
      if (revision !== request) return;
      setState('#insights-state', `${e.message} Retry when the local API is available.`, 'error', {
        label: 'Retry',
        run: loadInsights,
      });
    }
  }
  function showSection(section) {
    window.scrollTo(0, 0);
    state.section = section;
    $$('.view-section').forEach((el) => {
      el.hidden = el.id !== `${section}-section`;
    });
    $$('.nav-item').forEach((b) => {
      const active = b.dataset.section === section;
      b.classList.toggle('active', active);
      if (active) b.setAttribute('aria-current', 'page');
      else b.removeAttribute('aria-current');
    });
    $('#breadcrumb-current').textContent = sections[section];
    history.replaceState(null, '', `#${section}`);
    $('#sidebar').classList.remove('open');
    $('#menu-toggle').setAttribute('aria-expanded', 'false');
    if (section === 'insights') loadInsights();
    if (section === 'product') product.open();
    if (section === 'dashboard' && state.projectId && !state.analytics) refreshCurrent();
    if (section === 'analyst') analyst.open();
    if (section === 'import') loadImports();
  }
  function showProjectForm() {
    const root = $('#modal-root');
    root.replaceChildren();
    const overlay = document.createElement('div');
    overlay.className = 'modal-overlay';
    overlay.addEventListener('click', (e) => {
      if (e.target === overlay) root.replaceChildren();
    });
    const dialog = document.createElement('section');
    dialog.className = 'modal';
    dialog.setAttribute('role', 'dialog');
    dialog.setAttribute('aria-modal', 'true');
    dialog.setAttribute('aria-labelledby', 'project-dialog-title');
    const close = document.createElement('button');
    close.type = 'button';
    close.className = 'icon-button modal-close';
    close.textContent = '×';
    close.setAttribute('aria-label', 'Close dialog');
    close.addEventListener('click', () => root.replaceChildren());
    const eyebrow = document.createElement('div');
    eyebrow.className = 'eyebrow';
    eyebrow.textContent = 'NEW WORKSPACE PROJECT';
    const h = document.createElement('h2');
    h.id = 'project-dialog-title';
    h.textContent = 'Create a project';
    const intro = document.createElement('p');
    intro.textContent =
      'Start with a website name and hostname. You can add tracking after creation.';
    const form = document.createElement('form');
    form.id = 'project-form';
    form.innerHTML =
      '<label class="form-label" for="project-name">Project name</label><input id="project-name" name="name" maxlength="100" required autocomplete="organization" placeholder="My website"><label class="form-label" for="project-domain">Website domain</label><input id="project-domain" name="domain" maxlength="253" required placeholder="example.com" autocomplete="url"><p class="field-hint">Hostname only, optionally with a port. Do not include https:// or a path.</p><div class="modal-actions"><button class="button button-quiet" type="button" data-cancel>Cancel</button><button class="button button-primary" type="submit">Create project</button></div><p class="form-error" role="alert" hidden></p>';
    form.querySelector('[data-cancel]').addEventListener('click', () => root.replaceChildren());
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const button = $('button[type="submit"]', form);
      button.disabled = true;
      const error = $('.form-error', form);
      error.hidden = true;
      try {
        const p = await api('/api/projects', {
          method: 'POST',
          body: JSON.stringify({
            name: $('#project-name', form).value.trim(),
            domain: $('#project-domain', form).value.trim(),
          }),
        });
        root.replaceChildren();
        state.projects.push(p);
        state.projects.sort((a, b) => a.id - b.id);
        state.projectId = p.id;
        renderProjectSelect();
        renderProjects();
        await refreshCurrent();
        showSection('dashboard');
        setNotice('Project created. Add the tracking snippet when consent permits.', 'success');
      } catch (err) {
        error.textContent = err.message;
        error.hidden = false;
        button.disabled = false;
      }
    });
    dialog.append(close, eyebrow, h, intro, form);
    overlay.append(dialog);
    root.append(overlay);
    $('#project-name', form).focus();
  }
  async function deleteProject(project) {
    if (
      !confirm(
        `Delete “${project.name}” and all its stored events and imports? This cannot be undone.`,
      )
    )
      return;
    try {
      await api(`/api/projects/${project.id}`, { method: 'DELETE' });
      state.projects = state.projects.filter((p) => p.id !== project.id);
      if (state.projectId === project.id) state.projectId = state.projects[0]?.id ?? null;
      renderProjectSelect();
      renderProjects();
      await refreshCurrent();
      setNotice('Project and associated data deleted.', 'success');
    } catch (e) {
      setNotice(`Project could not be deleted: ${e.message}`);
    }
  }
  async function readCSV(file) {
    if (file.size > 2 * 1024 * 1024) throw Error('Choose a file smaller than 2 MiB.');
    return new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer());
  }
  function parseCSV(text) {
    const rows = [];
    let row = [],
      cell = '',
      quoted = false;
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (quoted) {
        if (c === '"' && text[i + 1] === '"') {
          cell += '"';
          i++;
        } else if (c === '"') quoted = false;
        else cell += c;
      } else if (c === '"') {
        if (cell.length) throw new Error('Unexpected quote in CSV.');
        quoted = true;
      } else if (c === ',') {
        row.push(cell);
        cell = '';
      } else if (c === '\n') {
        row.push(cell.replace(/\r$/, ''));
        rows.push(row);
        row = [];
        cell = '';
      } else cell += c;
    }
    if (quoted) throw new Error('Unclosed quoted value in CSV.');
    if (cell.length || row.length) {
      row.push(cell.replace(/\r$/, ''));
      rows.push(row);
    }
    if (!rows.length) throw new Error('The CSV file is empty.');
    const headers = rows.shift().map((x) => x.trim());
    if (!rows.length) throw new Error('Include at least one data row.');
    if (headers.some((x) => x.length > 100 || x.includes(':')))
      throw new Error('Use headers of up to 100 characters without colons.');
    if (headers.length > 40 || rows.length > 20000)
      throw Error('Use up to 40 columns and 20,000 rows.');
    if (headers.some((x) => !x) || new Set(headers).size !== headers.length)
      throw new Error('CSV headers must be nonempty and unique.');
    if (rows.some((r) => r.length !== headers.length))
      throw new Error('Every CSV row must have the same number of columns as the header.');
    return { headers, rows };
  }
  function renderPreview(parsed) {
    const host = $('#import-result');
    host.replaceChildren();
    host.hidden = false;
    const section = document.createElement('article');
    section.className = 'panel result-panel';
    const top = document.createElement('div');
    top.className = 'panel-heading';
    const heading = document.createElement('div');
    const h = document.createElement('h2');
    h.textContent = 'CSV preview';
    const p = document.createElement('p');
    p.textContent = `${number(parsed.rows.length)} rows · ${parsed.headers.length} columns`;
    heading.append(h, p);
    top.append(heading);
    section.append(top);
    const wrap = document.createElement('div');
    wrap.className = 'table-wrap';
    const table = document.createElement('table');
    const thead = document.createElement('thead'),
      trh = document.createElement('tr');
    parsed.headers.forEach((x) => {
      const th = document.createElement('th');
      th.textContent = x;
      trh.append(th);
    });
    thead.append(trh);
    const tbody = document.createElement('tbody');
    parsed.rows.slice(0, 8).forEach((r) => {
      const tr = document.createElement('tr');
      r.forEach((x) => {
        const td = document.createElement('td');
        td.textContent = x.trim() || '—';
        if (!x.trim()) td.className = 'missing-cell';
        tr.append(td);
      });
      tbody.append(tr);
    });
    table.append(thead, tbody);
    wrap.append(table);
    section.append(wrap);
    const hint = document.createElement('p');
    hint.className = 'preview-hint';
    hint.textContent = `Showing up to 8 of ${parsed.rows.length} rows. Missing cells are shown as —.`;
    section.append(hint);
    host.append(section);
  }
  async function submitImport(e) {
    e.preventDefault();
    const file = $('#csv-file').files[0];
    if (!file) return;
    if (!state.projectId) {
      setNotice('Select or create a project before importing.');
      return;
    }
    const request = revision;
    const pid = state.projectId;
    try {
      const text = await readCSV(file);
      if (request !== revision) return;
      const parsed = parseCSV(text);
      state.importPreview = { parsed, filename: file.name, csv: text };
      renderPreview(parsed);
      $('#upload-button').disabled = true;
      $('#upload-button').textContent = 'Analyzing…';
      const result = await api(`/api/projects/${pid}/imports`, {
        method: 'POST',
        body: JSON.stringify({ filename: file.name, csv: text }),
      });
      if (request !== revision) return;
      result.filename = result.filename || file.name;
      state.selectedImport = result;
      renderAnalysis(result, parsed, true);
      await loadImports();
      setNotice('Analysis saved to this project.', 'success');
    } catch (err) {
      setNotice(`CSV analysis failed: ${err.message}`);
    } finally {
      $('#upload-button').disabled = !state.projectId || !$('#csv-file').files.length;
      $('#upload-button').innerHTML = 'Analyze CSV <span aria-hidden="true">→</span>';
    }
  }
  function renderAnalysis(result, parsed, includeExport) {
    const host = $('#import-result');
    host.replaceChildren();
    host.hidden = false;
    const wrap = document.createElement('article');
    wrap.className = 'panel analysis-panel';
    const head = document.createElement('div');
    head.className = 'panel-heading';
    const title = document.createElement('div');
    const h = document.createElement('h2');
    h.textContent = result.filename || 'Saved analysis';
    const p = document.createElement('p');
    p.textContent = `${number(result.rows)} rows · ${result.columns?.length || 0} columns`;
    title.append(h, p);
    head.append(title);
    const tools = document.createElement('div');
    tools.className = 'analysis-actions';
    if (includeExport) {
      const b = document.createElement('button');
      b.className = 'button button-quiet button-small';
      b.textContent = 'Export JSON';
      b.addEventListener('click', () => downloadJSON(result));
      tools.append(b);
    }
    wrap.append(head, tools);
    const summary = document.createElement('div');
    summary.className = 'summary-strip';
    const missing = document.createElement('div');
    missing.innerHTML = `<span>Missing values</span><strong>${number(result.missing_values)}</strong>`;
    const rows = document.createElement('div');
    rows.innerHTML = `<span>Rows analyzed</span><strong>${number(result.rows)}</strong>`;
    const numeric = document.createElement('div');
    numeric.innerHTML = `<span>Numeric columns</span><strong>${Object.keys(result.statistics || {}).length}</strong>`;
    summary.append(missing, rows, numeric);
    wrap.append(summary);
    if (parsed && result.missing_values) {
      const gaps = document.createElement('p');
      gaps.className = 'preview-hint';
      gaps.textContent = 'Missing by column · ' + parsed.headers.map((header, i) => {
        const count = parsed.rows.reduce((n, row) => n + Number(!row[i].trim()), 0);
        return count ? header + ' (' + count + ')' : '';
      }).filter(Boolean).join(' · ');
      wrap.append(gaps);
    }
    const stats = result.statistics || {};
    const statEntries = Object.entries(stats);
    const sectionTitle = document.createElement('h3');
    sectionTitle.className = 'subsection-title';
    sectionTitle.textContent = 'Summary statistics';
    wrap.append(sectionTitle);
    if (!statEntries.length) {
      const note = document.createElement('p');
      note.className = 'inline-empty';
      note.textContent = 'No columns contain exclusively numeric values.';
      wrap.append(note);
    } else {
      const statsGrid = document.createElement('div');
      statsGrid.className = 'stats-grid';
      statEntries.forEach(([name, s]) => {
        const card = document.createElement('div');
        card.className = 'stat-card';
        const label = document.createElement('strong');
        label.textContent = name;
        const details = document.createElement('div');
        details.textContent = `${number(s.count)} values · mean ${formatFloat(s.mean)} · min ${formatFloat(s.min)} · max ${formatFloat(s.max)}`;
        card.append(label, details);
        statsGrid.append(card);
      });
      wrap.append(statsGrid);
    }
    const corr = Object.entries(result.correlations || {});
    const corrTitle = document.createElement('h3');
    corrTitle.className = 'subsection-title';
    corrTitle.textContent = 'Numerical correlations';
    wrap.append(corrTitle);
    if (!corr.length) {
      const note = document.createElement('p');
      note.className = 'inline-empty';
      note.textContent = 'No variable pairs have enough varying numeric values for correlation.';
      wrap.append(note);
    } else {
      const grid = document.createElement('div');
      grid.className = 'correlation-list';
      corr.forEach(([pair, val]) => {
        const row = document.createElement('div');
        row.className = 'correlation-row';
        const n = document.createElement('span');
        n.textContent = pair.replace(':', ' ↔ ');
        const score = Number(val);
        const label = document.createElement('strong');
        label.textContent = formatFloat(score);
        const track = document.createElement('div');
        track.className = 'correlation-track';
        const fill = document.createElement('i');
        fill.style.width = `${Math.min(100, Math.abs(score) * 100)}%`;
        fill.classList.toggle('negative', score < 0);
        track.append(fill);
        row.append(n, track, label);
        grid.append(row);
      });
      wrap.append(grid);
    }
    if (parsed) {
      const distTitle = document.createElement('h3');
      distTitle.className = 'subsection-title';
      distTitle.textContent = 'Numeric distributions';
      wrap.append(distTitle);
      const dist = document.createElement('div');
      dist.className = 'distribution-charts';
      statEntries.forEach(([name]) => {
        const values = parsed.rows
          .map((r) => r[parsed.headers.indexOf(name)].trim())
          .filter(Boolean)
          .map(Number)
          .filter(Number.isFinite);
        const chart = document.createElement('div');
        chart.className = 'mini-distribution';
        const label = document.createElement('strong');
        label.textContent = name;
        chart.append(label);
        chart.append(makeHistogram(values, name));
        dist.append(chart);
      });
      if (!statEntries.length) {
        const p = document.createElement('p');
        p.className = 'inline-empty';
        p.textContent = 'No numeric distributions to display.';
        dist.append(p);
      }
      wrap.append(dist);
    }
    if (parsed) {
      const previewParsed = parsed;
      const previewWrap = document.createElement('details');
      previewWrap.className = 'preview-details';
      previewWrap.open = true;
      const summaryText = document.createElement('summary');
      summaryText.textContent = 'Data preview';
      previewWrap.append(summaryText);
      const tableWrap = document.createElement('div');
      tableWrap.className = 'table-wrap';
      const table = document.createElement('table');
      const thd = document.createElement('thead'),
        hr = document.createElement('tr');
      previewParsed.headers.forEach((x) => {
        const th = document.createElement('th');
        th.textContent = x;
        hr.append(th);
      });
      thd.append(hr);
      const tb = document.createElement('tbody');
      previewParsed.rows.slice(0, 8).forEach((r) => {
        const tr = document.createElement('tr');
        r.forEach((x) => {
          const td = document.createElement('td');
          td.textContent = x.trim() || '—';
          tr.append(td);
        });
        tb.append(tr);
      });
      table.append(thd, tb);
      tableWrap.append(table);
      previewWrap.append(tableWrap);
      wrap.append(previewWrap);
    }
    host.append(wrap);
  }
  function formatFloat(v) {
    return Number.isFinite(Number(v))
      ? Number(v).toLocaleString(undefined, { maximumFractionDigits: 3 })
      : '—';
  }
  function makeHistogram(values, name) {
    const ns = 'http://www.w3.org/2000/svg',
      svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('viewBox', '0 0 300 110');
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', `Distribution of ${name}`);
    if (!values.length) {
      const t = document.createElementNS(ns, 'text');
      t.setAttribute('x', '12');
      t.setAttribute('y', '55');
      t.setAttribute('class', 'chart-label');
      t.textContent = 'No numeric values';
      svg.append(t);
      return svg;
    }
    const min = Math.min(...values),
      max = Math.max(...values),
      bins = max === min ? 1 : 8,
      counts = Array(bins).fill(0);
    values.forEach(
      (v) =>
        counts[
          max === min ? 0 : Math.min(bins - 1, Math.floor(((v - min) / (max - min)) * bins))
        ]++,
    );
    const high = Math.max(...counts, 1);
    counts.forEach((v, i) => {
      const rect = document.createElementNS(ns, 'rect');
      const barW = 252 / bins;
      rect.setAttribute('x', `${28 + i * barW + 2}`);
      rect.setAttribute('width', `${barW - 4}`);
      rect.setAttribute('height', `${(v / high) * 72}`);
      rect.setAttribute('y', `${84 - (v / high) * 72}`);
      rect.setAttribute('rx', '3');
      rect.setAttribute('class', 'histogram-bar');
      const title = document.createElementNS(ns, 'title');
      const edge = (j) => formatFloat(min * (1 - j / bins) + max * (j / bins));
      title.textContent = `${edge(i)} to ${edge(i+1)} · ${v} values`;
      rect.append(title);
      svg.append(rect);
    });
    const baseline = document.createElementNS(ns, 'line');
    baseline.setAttribute('x1', '28');
    baseline.setAttribute('x2', '280');
    baseline.setAttribute('y1', '85');
    baseline.setAttribute('y2', '85');
    baseline.setAttribute('class', 'chart-gridline');
    svg.append(baseline);
    const lo = document.createElementNS(ns, 'text');
    lo.setAttribute('x', '28');
    lo.setAttribute('y', '103');
    lo.setAttribute('class', 'chart-label');
    lo.textContent = formatFloat(min);
    const hi = document.createElementNS(ns, 'text');
    hi.setAttribute('x', '280');
    hi.setAttribute('y', '103');
    hi.setAttribute('text-anchor', 'end');
    hi.setAttribute('class', 'chart-label');
    hi.textContent = formatFloat(max);
    svg.append(lo, hi);
    return svg;
  }
  function downloadJSON(data) {
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `${safeText(data.filename || 'analysis').replace(/[^\w.-]+/g, '_')}-analysis.json`;
    a.click();
    URL.revokeObjectURL(a.href);
  }
  async function loadImports() {
    const request = revision;
    const host = $('#imports-list');
    if (!state.projectId) {
      emptyMessage(host, 'Select a project to view saved analyses.');
      return;
    }
    try {
      const data = await api(`/api/projects/${state.projectId}/imports`);
      if (request !== revision) return;
      state.imports = Array.isArray(data) ? data : data.imports || [];
      host.replaceChildren();
      if (!state.imports.length)
        return emptyMessage(host, 'No analyses saved for this project yet.');
      state.imports.forEach((item) => {
        const row = document.createElement('div');
        row.className = 'saved-import';
        const info = document.createElement('div');
        const name = document.createElement('strong');
        name.textContent = item.filename || 'Untitled CSV';
        const meta = document.createElement('span');
        meta.textContent = `${number(item.rows)} rows`;
        info.append(name, meta);
        const actions = document.createElement('div');
        actions.className = 'saved-actions';
        const open = document.createElement('button');
        open.className = 'text-button';
        open.textContent = 'View';
        open.addEventListener('click', () => openImport(item));
        const exp = document.createElement('button');
        exp.className = 'text-button';
        exp.textContent = 'Export';
        exp.addEventListener('click', () => downloadJSON(item));
        actions.append(open, exp);
        row.append(info, actions);
        host.append(row);
      });
    } catch (e) {
      emptyMessage(host, `Saved analyses could not be loaded: ${e.message}`);
    }
  }
  async function openImport(item) {
    const request = revision;
    try {
      const detail = await api(`/api/projects/${state.projectId}/imports/${item.id}`);
      if (request !== revision) return;
      const { csv: source, ...analysis } = detail;
      let parsed = null;
      const csv = detail.csv || detail.source_csv || detail.original_csv;
      if (csv) {
        try {
          parsed = parseCSV(csv);
        } catch {}
      }
      state.selectedImport = analysis;
      renderAnalysis(analysis, parsed, true);
      $('#import-result').scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (e) {
      setNotice(`Saved analysis could not be opened: ${e.message}`);
    }
  }
  function applyTheme(theme) {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem('insightforge-theme', theme);
    $('#theme-icon').textContent = theme === 'dark' ? '☀' : '☾';
    $('#theme-label').textContent = theme === 'dark' ? 'Light appearance' : 'Dark appearance';
  }
  const analyst = createAnalyst(api);
  const product = createProduct(api);
  function init() {
    const saved = localStorage.getItem('insightforge-theme');
    applyTheme(saved === 'dark' ? 'dark' : 'light');
    $('#theme-toggle').addEventListener('click', () =>
      applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'),
    );
    $$('.nav-item').forEach((b) =>
      b.addEventListener('click', () => showSection(b.dataset.section)),
    );
    $('#project-select').addEventListener('change', (e) => {
      if (e.target.value) selectProject(Number(e.target.value));
    });
    $('#new-project').addEventListener('click', showProjectForm);
    $('#start-date').addEventListener('change', refreshCurrent);
    $('#end-date').addEventListener('change', refreshCurrent);
    $('#clear-dates').addEventListener('click', () => {
      $('#start-date').value = '';
      $('#end-date').value = '';
      refreshCurrent();
    });
    $$('.segment').forEach((b) =>
      b.addEventListener('click', () => {
        state.period = b.dataset.period;
        $$('.segment').forEach((x) => {
          const active = x === b;
          x.classList.toggle('active', active);
          x.setAttribute('aria-pressed', String(active));
        });
        if (state.analytics) drawTraffic();
      }),
    );
    $('#copy-id').addEventListener('click', () =>
      copyText($('#tracking-id').textContent, 'Tracking ID copied.'),
    );
    $('#copy-snippet').addEventListener('click', () =>
      copyText($('#tracking-snippet').textContent, 'Tracking snippet copied.'),
    );
    $('#menu-toggle').addEventListener('click', () => {
      const open = $('#sidebar').classList.toggle('open');
      $('#menu-toggle').setAttribute('aria-expanded', String(open));
    });
    $('#refresh-insights').addEventListener('click', loadInsights);
    $('#refresh-imports').addEventListener('click', loadImports);
    $('#upload-form').addEventListener('submit', submitImport);
    const picker = $('#csv-file');
    picker.addEventListener('change', async () => {
      const file = picker.files[0],
        request = revision;
      $('#upload-button').disabled = true;
      $('#import-result').hidden = true;
      $('#file-label').textContent = file?.name || 'Choose a CSV file';
      if (!file) return;
      try {
        const parsed = parseCSV(await readCSV(file));
        if (file !== picker.files[0] || request !== revision) return;
        renderPreview(parsed);
        $('#upload-button').disabled = !state.projectId;
        setNotice('');
      } catch (err) {
        setNotice('CSV preview failed. ' + err.message);
      }
    });
    const drop = $('.file-drop');
    drop.addEventListener('dragover', (e) => e.preventDefault());
    drop.addEventListener('drop', (e) => {
      e.preventDefault();
      if (!picker.disabled && e.dataTransfer.files.length === 1) {
        picker.files = e.dataTransfer.files;
        picker.dispatchEvent(new Event('change'));
      }
    });
    $('.brand').addEventListener('click', (e) => {
      e.preventDefault();
      showSection('dashboard');
    });
    $('#reload').addEventListener('click', refreshCurrent);
    new ResizeObserver(drawTraffic).observe($('#traffic-chart'));
    document.addEventListener('click', (e) => {
      if (!e.target.closest('#sidebar,#menu-toggle')) {
        $('#sidebar').classList.remove('open');
        $('#menu-toggle').setAttribute('aria-expanded', 'false');
      }
    });
    const navHash = location.hash.slice(1);
    if (Object.hasOwn(sections, navHash)) showSection(navHash);
    loadProjects();
  }
  async function copyText(text, success) {
    try {
      await navigator.clipboard.writeText(text);
      setNotice(success, 'success');
    } catch {
      const area = document.createElement('textarea');
      area.value = text;
      area.style.position = 'fixed';
      area.style.opacity = '0';
      document.body.append(area);
      area.select();
      const ok = document.execCommand('copy');
      area.remove();
      setNotice(
        ok ? success : 'Copy was unavailable. Select and copy the text manually.',
        ok ? 'success' : 'error',
      );
    }
  }
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') $('#modal-root').replaceChildren();
  });
  document.addEventListener('DOMContentLoaded', init);
})();
