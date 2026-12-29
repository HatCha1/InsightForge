// Load only after permission. Stop collection before revoking consent.
(() => {
  'use strict';
  const script = document.currentScript;
  if (
    script?.dataset.consent !== 'granted' ||
    navigator.globalPrivacyControl ||
    navigator.doNotTrack === '1'
  )
    return;
  const url = new URL(script.src);
  const tracking_id = url.searchParams.get('id');
  if (!/^if_\d+$/.test(tracking_id)) return;
  const key = 'insightforge:' + url.origin + ':' + tracking_id;
  const uuid = () =>
    Array.from(crypto.getRandomValues(new Uint8Array(16)), (n) =>
      n.toString(16).padStart(2, '0'),
    ).join('');
  let enabled = true;
  let visitor_id = uuid(),
    session_id = uuid(),
    last = 0;
  try {
    visitor_id = localStorage.getItem(key) || visitor_id;
    localStorage.setItem(key, visitor_id);
    const saved = JSON.parse(sessionStorage.getItem(key));
    if (saved) ({ session_id, last } = saved);
  } catch {
    /* Storage unavailable. Keep ephemeral identifiers in memory. */
  }
  const ua = navigator.userAgent;
  const device = /iPad|Tablet|Android(?!.*Mobile)/i.test(ua)
    ? 'Tablet'
    : /Mobi|iPhone/i.test(ua)
      ? 'Mobile'
      : 'Desktop';
  const browser = /Edg\//.test(ua)
    ? 'Edge'
    : /Firefox\//.test(ua)
      ? 'Firefox'
      : /Chrome\//.test(ua)
        ? 'Chrome'
        : /Safari\//.test(ua)
          ? 'Safari'
          : 'Other';
  let referrer = '';
  try {
    const ref = new URL(document.referrer);
    if (ref.origin !== location.origin && /^https?:$/.test(ref.protocol)) referrer = ref.origin;
  } catch {
    /* Direct visit */
  }
  async function send(type, event_name) {
    if (!enabled || navigator.globalPrivacyControl || navigator.doNotTrack === '1') return false;
    const now = Date.now();
    if (!last || now - last >= 1800000) session_id = uuid();
    last = now;
    try {
      sessionStorage.setItem(key, JSON.stringify({ session_id, last }));
    } catch {}
    const path = location.pathname;
    const body = JSON.stringify({
      tracking_id,
      visitor_id,
      session_id,
      type,
      event_name,
      path,
      timestamp: new Date(now).toISOString(),
      referrer,
      device,
      browser,
    });
    try {
      const response = await fetch(new URL('/api/events', url), {
        method: 'POST',
        keepalive: true,
        credentials: 'omit',
        referrerPolicy: 'no-referrer',
        headers: { 'Content-Type': 'application/json' },
        body,
      });
      return response.ok;
    } catch {
      return false;
    }
  }
  const track = (name) => send('custom', name);
  const convert = (name) => send('conversion', name);
  window.InsightForge = {
    track,
    event: track,
    convert,
    conversion: convert,
    page: () => send('page_view'),
    stop() {
      enabled = false;
      try {
        localStorage.removeItem(key);
        sessionStorage.removeItem(key);
      } catch {}
    },
  };
  window.InsightForge.page();
})();
