// SVG coordinates follow the panel width so axes and hit targets stay legible.
function drawSeries(host, series, period, metric = 'page views') {
  host.replaceChildren();
  if (!series.length) {
    const label = document.createElement('p');
    label.className = 'inline-empty';
    label.textContent = 'No page views recorded for this period.';
    host.append(label);
    return;
  }
  const width = Math.max(270, host.clientWidth);
  const height = host.clientHeight || 260;
  const left = 42,
    right = width - 20,
    base = height - 32,
    top = 16;
  const ns = 'http://www.w3.org/2000/svg';
  function node(name, attrs, text) {
    const n = document.createElementNS(ns, name);
    for (const [key, val] of Object.entries(attrs)) n.setAttribute(key, val);
    if (text != null) n.textContent = text;
    return n;
  }
  const svg = node('svg', {
    viewBox: '0 0 ' + width + ' ' + height,
    role: 'img',
    'aria-label': period + ' ' + metric + '. Use left and right arrows to inspect dates.',
    tabindex: 0,
  });
  const defs = node('defs', {});
  const gradient = host.dataset.gradient ||= 'wash-' + (drawSeries.nextId = (drawSeries.nextId || 0) + 1);
  const fill = node('linearGradient', { id: gradient, x1: 0, y1: 0, x2: 0, y2: 1 });
  for (const [offset, alpha] of [
    [0, 0.3],
    [1, 0.015],
  ]) {
    fill.append(node('stop', { offset, 'stop-color': 'var(--chart)', 'stop-opacity': alpha }));
  }
  defs.append(fill);
  svg.append(defs);
  const week = period === 'weekly';
  function instant(row) {
    if (!week) return Date.parse(row.date);
    const jan4 = Date.parse(row.week.slice(0, 4) + '-01-04');
    return (
      jan4 +
      ((Number(row.week.slice(6)) - 1) * 7 - ((new Date(jan4).getUTCDay() + 6) % 7)) * 86400000
    );
  }
  const step = (week ? 7 : 1) * 86400000;
  const start = instant(series[0]),
    end = instant(series.at(-1));
  const byTime = new Map(series.map((row) => [instant(row), row]));
  const rows = [];
  // Draw real zeroes for missing periods, keeping extremely sparse ranges bounded.
  if ((end - start) / step < 4000) {
    for (let t = start; t <= end; t += step)
      rows.push({ t, views: byTime.get(t)?.page_views || 0 });
  } else {
    for (const row of series) rows.push({ t: instant(row), views: row.page_views });
  }
  const peak = rows.reduce((v, row) => Math.max(v, row.views), 1);
  const magnitude = 10 ** Math.floor(Math.log10(peak / 4));
  const interval = Math.max(1, Math.ceil(peak / (4 * magnitude)) * magnitude);
  const max = 4 * interval;
  const tick = new Intl.NumberFormat('en', { notation: 'compact' });
  for (let i = 0; i <= 4; i++) {
    const y = base - ((base - top) * i) / 4;
    svg.append(
      node('line', { x1: left, y1: y, x2: right, y2: y, class: 'chart-gridline' }),
      node(
        'text',
        { x: left - 10, y: y + 4, 'text-anchor': 'end', class: 'chart-label' },
        tick.format(i * interval),
      ),
    );
  }
  for (const r of rows) {
    r.x =
      start === end ? (left + right) / 2 : left + ((right - left) * (r.t - start)) / (end - start);
    r.y = base - ((base - top) * r.views) / max;
  }
  const date = (t, full = false) =>
    new Date(t).toLocaleDateString('en-US', {
      timeZone: 'UTC',
      month: 'short',
      day: 'numeric',
      year: full ? 'numeric' : undefined,
    });
  const labels = Math.min(rows.length, Math.max(2, Math.floor((right - left) / 78)));
  for (let i = 0; i < labels; i++) {
    const r = rows[Math.round((i * (rows.length - 1)) / Math.max(1, labels - 1))];
    svg.append(
      node(
        'text',
        {
          x: r.x,
          y: height - 6,
          'text-anchor': i === 0 ? 'start' : i === labels - 1 ? 'end' : 'middle',
          class: 'chart-label',
        },
        date(r.t),
      ),
    );
  }
  const path = rows.map((r, i) => (i ? 'L' : 'M') + r.x + ' ' + r.y).join(' ');
  svg.append(
    node('path', {
      d: path + ' L' + rows.at(-1).x + ' ' + base + ' L' + rows[0].x + ' ' + base + ' Z',
      fill: 'url(#' + gradient + ')',
    }),
    node('path', { d: path, class: 'chart-line' }),
  );
  if (rows.length < 50) {
    for (const r of rows)
      svg.append(node('circle', { cx: r.x, cy: r.y, r: 3.3, class: 'chart-point' }));
  }
  const guide = node('line', {
    y1: top,
    y2: base,
    stroke: 'var(--chart)',
    'stroke-dasharray': '4 4',
  });
  const dot = node('circle', {
    r: 5,
    fill: 'var(--chart)',
    stroke: 'var(--surface)',
    'stroke-width': 2,
  });
  const marker = node('g', { visibility: 'hidden' });
  marker.append(guide, dot);
  svg.append(marker);
  const tooltip = document.createElement('output');
  tooltip.className = 'plot-tip';
  tooltip.hidden = true;
  let index = rows.length - 1;
  function inspect(i) {
    index = Math.max(0, Math.min(i, rows.length - 1));
    const r = rows[index];
    guide.setAttribute('x1', r.x);
    guide.setAttribute('x2', r.x);
    dot.setAttribute('cx', r.x);
    dot.setAttribute('cy', r.y);
    marker.setAttribute('visibility', 'visible');
    tooltip.hidden = false;
    tooltip.textContent =
      (week ? 'Week of ' : '') + date(r.t, true) + ' · ' + r.views.toLocaleString() + ' ' + metric;
    tooltip.style.left =
      Math.max(0, Math.min(width - tooltip.offsetWidth, r.x - tooltip.offsetWidth / 2)) + 'px';
    tooltip.style.top = (r.y < 55 ? r.y + 12 : r.y - 45) + 'px';
  }
  function hide() {
    tooltip.hidden = true;
    marker.setAttribute('visibility', 'hidden');
  }
  svg.addEventListener('pointermove', (e) => {
    const x = e.clientX - svg.getBoundingClientRect().left;
    inspect(
      rows.reduce((best, r, i) => (Math.abs(r.x - x) < Math.abs(rows[best].x - x) ? i : best), 0),
    );
  });
  svg.addEventListener('pointerleave', hide);
  svg.addEventListener('blur', hide);
  svg.addEventListener('focus', () => inspect(index));
  svg.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
      e.preventDefault();
      inspect(index + (e.key === 'ArrowRight' ? 1 : -1));
    }
  });
  host.append(svg, tooltip);
}
