'use strict';
// Office Supply Price Check: page logic.
// Rules: never invent count, ounces, shipping, links or a product match.
// Blank means unknown. Green marks the lowest calculated price only.

(function () {
  const KEY = 'osc-v3'; // the legacy page at /legacy/ keeps its own key, osc-v2

  const RETAILERS = [
    { id: 'walmart', name: 'Walmart', lookup: true, membership: false, note: 'Shipping varies; check at checkout',
      domains: ['walmart.com'], search: q => 'https://www.walmart.com/search?q=' + q },
    { id: 'target', name: 'Target', lookup: true, membership: false, note: 'Shipping varies; check at checkout',
      domains: ['target.com'], search: q => 'https://www.target.com/s?searchTerm=' + q },
    { id: 'costco', name: 'Costco', lookup: false, membership: true, note: 'Member price: enter manually',
      domains: ['costco.com'], search: q => 'https://www.costco.com/CatalogSearch?keyword=' + q },
    { id: 'sams', name: "Sam's Club", lookup: false, membership: true, note: 'Member price: enter manually',
      domains: ['samsclub.com'], search: q => 'https://www.samsclub.com/s/' + q },
    { id: 'quill', name: 'Quill', lookup: true, membership: false, note: 'Shipping varies; check at checkout',
      domains: ['quill.com'], search: q => 'https://www.quill.com/search?keywords=' + q },
  ];
  const FIELDS = ['price', 'qty', 'oz', 'ship'];

  const $ = id => document.getElementById(id);
  const $q = $('q'), $rows = $('rows'), $norm = $('norm'), $result = $('result'),
        $status = $('status'), $go = $('go');

  // state per retailer
  const state = {};
  function blankRow() {
    return { price: null, qty: null, oz: null, ship: null, link: '', source: 'manual',
             title: null, google: null, shipText: null, linkCheck: null, edited: false,
             notes: [], hint: null };
  }
  RETAILERS.forEach(r => { state[r.id] = blankRow(); });
  let serverStatus = null;
  const skippedNote = {}; // per row, from the last lookup only; not saved

  // ---------- helpers ----------
  const num = v => {
    if (v === null || v === undefined) return null;
    const s = String(v).replace(/[$,\s]/g, '');
    if (s === '') return null;
    const n = Number(s);
    return Number.isFinite(n) && n >= 0 ? n : null;
  };
  const money = n => '$' + n.toFixed(2);
  const per = n => '$' + (n < 1 ? n.toFixed(3) : n.toFixed(2));
  const el = (tag, attrs, ...kids) => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === 'class') e.className = v;
      else if (k === 'text') e.textContent = v;
      else if (k.includes('-')) e.setAttribute(k, v);
      else e[k] = v;
    }
    kids.flat().forEach(k => k && e.append(k));
    return e;
  };
  function safeHttps(url) {
    try { const u = new URL(url); return u.protocol === 'https:' ? u.href : null; }
    catch { return null; }
  }
  function onRetailerDomain(url, r) {
    try {
      const h = new URL(url).hostname.toLowerCase();
      return r.domains.some(d => h === d || h.endsWith('.' + d));
    } catch { return false; }
  }
  function setStatus(msg, warn) {
    $status.textContent = msg || '';
    $status.className = 'status' + (warn ? ' warn' : '');
  }

  // ---------- table ----------
  function buildRows() {
    $rows.textContent = '';
    for (const r of RETAILERS) {
      const tr = el('tr', { 'data-id': r.id });
      const inputs = {};
      for (const f of FIELDS) {
        inputs[f] = el('input', { class: 'w', inputMode: 'decimal', placeholder: 'unknown',
                                  'data-f': f, 'aria-label': r.name + ' ' + f });
      }
      const link = el('input', { class: 'link', type: 'url', placeholder: 'paste product link',
                                 'data-f': 'link', 'aria-label': r.name + ' product link' });
      tr.append(
        el('td', {},
          el('span', { class: 'rname', text: r.name }),
          el('span', { class: 'rnote', text: r.note }),
          el('div', { class: 'badges', 'data-badges': '' }),
          el('div', { class: 'ptitle', 'data-title': '' })),
        el('td', { class: 'n' }, inputs.price),
        el('td', { class: 'n' }, inputs.qty),
        el('td', { class: 'n' }, inputs.oz),
        el('td', { class: 'n' }, inputs.ship, el('span', { class: 'sr', 'data-shiptext': '' })),
        el('td', { class: 'n calc', 'data-total': '' }),
        el('td', { class: 'n calc big', 'data-unit': '' }),
        el('td', {}, link, el('div', { class: 'links', 'data-links': '' })),
      );
      $rows.append(tr);
    }
    $rows.addEventListener('input', e => {
      const f = e.target.dataset.f; if (!f) return;
      const id = e.target.closest('tr').dataset.id, s = state[id];
      if (f === 'link') { s.link = e.target.value.trim(); s.linkCheck = null; }
      else s[f] = num(e.target.value);
      if (f === 'price' || f === 'ship' || f === 'link') s.edited = true; // count/oz are always typed
      drawMeta(id); compute(); save();
    });
  }

  function fillInputs(id) {
    const tr = $rows.querySelector(`tr[data-id="${id}"]`), s = state[id];
    for (const f of FIELDS) tr.querySelector(`[data-f="${f}"]`).value = s[f] === null ? '' : String(s[f]);
    tr.querySelector('[data-f="link"]').value = s.link || '';
  }

  function drawMeta(id) {
    const r = RETAILERS.find(x => x.id === id), s = state[id];
    const tr = $rows.querySelector(`tr[data-id="${id}"]`);
    const badges = tr.querySelector('[data-badges]'); badges.textContent = '';
    const add = (t, cls) => badges.append(el('span', { class: 'badge ' + (cls || ''), text: t }));
    if (r.membership) add('member price · manual only', 'warn');
    if (s.source === 'lookup') {
      add(s.edited ? 'looked up, then edited' : 'looked up');
      add('variant not confirmed', 'warn');
    } else if (s.price !== null) add('entered by hand');
    if (s.price !== null && s.ship === null) add('shipping unknown', 'warn');
    for (const n of (s.notes || [])) add(n, /^size: letter/.test(n) ? '' : 'warn');
    if (s.hint && s.price !== null) {
      const plural = { count: 'count', box: 'boxes' };
      const unit = s.hint.value === 1 ? s.hint.unit : (plural[s.hint.unit] || s.hint.unit + 's');
      const label = `${s.hint.value} ${unit}`;
      if (s.qty === s.hint.value) add('count from title: ' + label);
      else {
        const b = el('button', { type: 'button', class: 'small', text: `Title says ${label}: use as count`,
                                 title: 'Fills Count from the product title. Check the listing.' });
        b.addEventListener('click', () => { s.qty = s.hint.value; fillInputs(id); drawMeta(id); compute(); save(); });
        badges.append(b);
      }
    }

    tr.querySelector('[data-title]').textContent = s.title ? s.title : (skippedNote[id] || '');
    tr.querySelector('[data-shiptext]').textContent = s.shipText ? s.shipText : '';

    const links = tr.querySelector('[data-links]'); links.textContent = '';
    const q = encodeURIComponent($q.value.trim());
    const url = safeHttps(s.link);
    if (url) {
      links.append(el('a', { href: url, target: '_blank', rel: 'noopener noreferrer', text: 'Open link' }));
      if (onRetailerDomain(url, r)) {
        const b = el('button', { type: 'button', class: 'small', text: 'Check link' });
        b.addEventListener('click', () => checkLink(id, b));
        links.append(b);
      } else {
        links.append(el('span', { class: 'badge warn', text: 'not a ' + r.name + ' link' }));
      }
      const lc = s.linkCheck;
      if (lc) {
        const map = { loads: ['page loads; product not confirmed', 'good'], not_found: ['page not found', 'bad'],
                      redirected_offsite: ['redirects off site', 'bad'] };
        const [t, c] = map[lc.result] || ['link check: unknown', 'warn'];
        links.append(el('span', { class: 'badge ' + c, text: t, title: lc.detail || '' }));
      } else {
        links.append(el('span', { class: 'badge', text: 'link not checked' }));
      }
    } else if (s.link) {
      links.append(el('span', { class: 'badge bad', text: 'link must start with https://' }));
    }
    if (s.google) {
      const g = safeHttps(s.google);
      if (g) links.append(el('a', { href: g, target: '_blank', rel: 'noopener noreferrer', text: 'Google listing' }));
    }
    if (q) links.append(el('a', { href: r.search(q), target: '_blank', rel: 'noopener noreferrer',
                                  text: 'Search ' + r.name + ' →' }));
  }

  // ---------- math ----------
  function compute() {
    const mode = $norm.value;
    $('unitHead').textContent = mode === 'oz' ? 'Per ounce' : mode === 'pack' ? 'Per pack' : 'Per unit';
    const scored = [];
    for (const r of RETAILERS) {
      const s = state[r.id], tr = $rows.querySelector(`tr[data-id="${r.id}"]`);
      const T = tr.querySelector('[data-total]'), U = tr.querySelector('[data-unit]');
      tr.classList.remove('win');
      T.textContent = ''; U.textContent = '';
      if (s.price === null) { T.textContent = '—'; U.textContent = '—'; continue; }
      const shipKnown = s.ship !== null;
      const total = s.price + (shipKnown ? s.ship : 0);
      T.append(money(total));
      if (!shipKnown) T.append(el('span', { class: 'sr', text: '+ shipping unknown' }));
      let unit = null, label = '';
      if (mode === 'pack') { unit = total; label = '/pack'; }
      else if (mode === 'unit') {
        if (!s.qty) { U.textContent = 'need count'; continue; }
        unit = total / s.qty; label = (s.hint && s.qty === s.hint.value && s.hint.unit !== 'count') ? '/' + s.hint.unit : '/unit';
      } else {
        if (!s.qty || !s.oz) { U.textContent = !s.qty ? 'need count' : 'need oz'; continue; }
        unit = total / (s.qty * s.oz); label = '/oz';
      }
      U.textContent = per(unit) + label;
      scored.push({ r, s, tr, unit, total, label, shipKnown });
    }
    rank(scored);
  }

  function rank(list) {
    $result.textContent = '';
    if (!list.length) {
      $result.className = 'empty';
      $result.textContent = $norm.value === 'pack'
        ? 'Enter at least one price to see a ranking.'
        : 'Enter a price and the count (and ounces for per-ounce) to see a ranking.';
      return;
    }
    list.sort((a, b) => a.unit - b.unit);
    const w = list[0];
    w.tr.classList.add('win');
    $result.className = '';
    const line = el('p', { class: 'winline', text: `${w.r.name}: ${per(w.unit)}${w.label}` });
    $result.append(el('h2', { text: 'Lowest calculated price' }), line);
    const caveats = [];
    if (!w.shipKnown) caveats.push('shipping unknown');
    if (w.s.source === 'lookup') caveats.push('variant not confirmed');
    if (!w.s.linkCheck || w.s.linkCheck.result !== 'loads') caveats.push('link not checked');
    $result.append(el('p', { class: 'sr', text: money(w.total) + ' total' +
      (caveats.length ? ' · ' + caveats.join(' · ') : '') }));
    if (list.length > 1) {
      const ul = el('ul', { class: 'rank' });
      list.slice(1).forEach((x, i) => ul.append(el('li', {
        text: `${i + 2}. ${x.r.name}: ${per(x.unit)}${x.label} (+${((x.unit - w.unit) / w.unit * 100).toFixed(0)}%)` +
              (x.shipKnown ? '' : ' · shipping unknown') })));
      $result.append(ul);
    }
  }

  // ---------- server calls ----------
  async function api(path, body) {
    const opts = body === undefined ? {} : {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
    const res = await fetch(path, Object.assign({ credentials: 'same-origin' }, opts));
    let data = null; try { data = await res.json(); } catch { /* ignore */ }
    return { ok: res.ok, status: res.status, data };
  }

  async function loadStatus(keepMessage) {
    try {
      const r = await api('/api/status');
      serverStatus = r.ok ? r.data : null;
    } catch { serverStatus = null; }
    // after a lookup, keep its summary unless lookup has just become unavailable
    if (keepMessage && serverStatus && serverStatus.lookup_available) return;
    if (!serverStatus) setStatus('Server not reachable. You can still enter prices by hand.', true);
    else if (!serverStatus.lookup_available) setStatus(serverStatus.reason || 'Live lookup is off. Enter prices by hand.');
    else setStatus('Live lookup is on for Walmart, Target and Quill.');
  }

  function applyLookup(data) {
    let found = 0;
    for (const r of RETAILERS) {
      const row = data.rows && data.rows[r.id];
      if (!row || r.membership) continue;               // membership rows are never filled
      if (row.status !== 'found') {
        // a looked-up price from an earlier search would now be misleading
        if (state[r.id].source === 'lookup') { state[r.id] = blankRow(); fillInputs(r.id); }
        const skippedTitles = Array.isArray(row.skipped_titles) ? row.skipped_titles.filter(t => typeof t === 'string') : [];
        skippedNote[r.id] = skippedTitles.length ? 'Skipped: ' + skippedTitles.join('; ') : '';
        continue;
      }
      skippedNote[r.id] = '';
      const s = state[r.id];
      // count and ounces typed for a different product don't carry over
      const sameProduct = s.source === 'lookup' && s.title && s.title === row.title;
      const hint = row.count_hint && Number.isInteger(row.count_hint.value) && row.count_hint.value > 0
        && typeof row.count_hint.unit === 'string' ? { value: row.count_hint.value, unit: row.count_hint.unit } : null;
      Object.assign(s, blankRow(), {
        price: typeof row.price === 'number' ? row.price : null,
        ship: typeof row.shipping === 'number' ? row.shipping : null,
        shipText: row.shipping_text || null,
        link: row.retailer_link || '',
        google: row.google_listing_link || null,
        title: row.title || null,
        source: 'lookup',
        notes: Array.isArray(row.match_notes) ? row.match_notes.filter(n => typeof n === 'string').slice(0, 3) : [],
        hint,
        // lookup never fills count or ounces; keep what was typed for this same product
        qty: sameProduct ? s.qty : null, oz: sameProduct ? s.oz : null,
      });
      found++;
      fillInputs(r.id);
    }
    RETAILERS.forEach(r => drawMeta(r.id));
    compute(); save();
    const missing = RETAILERS.filter(r => r.lookup && !(data.rows && data.rows[r.id] && data.rows[r.id].status === 'found'))
      .map(r => r.name);
    let msg = `Found ${found} of 3 lookup retailers` + (data.cached ? ' (from the last 15 minutes)' : '') + '.';
    if (missing.length) msg += ` Not found: ${missing.join(', ')}. Use their search links.`;
    msg += ' Enter count from each listing.';
    if (data.stopped) msg += ' Lookup stopped early: ' + data.stopped.replace(/_/g, ' ') + '.';
    setStatus(msg, !!(missing.length || data.stopped));
  }

  async function go(e) {
    if (e) e.preventDefault();
    const q = $q.value.trim();
    RETAILERS.forEach(r => drawMeta(r.id));
    save();
    if (!q) { setStatus('Type an item first.', true); return; }
    if (!serverStatus || !serverStatus.lookup_available) {
      setStatus((serverStatus && serverStatus.reason ? serverStatus.reason : 'Live lookup is off.') +
                ' Use the search links in each row.', true);
      return;
    }
    $go.disabled = true; setStatus('Looking up…');
    try {
      const r = await api('/api/lookup', { q });
      if (r.ok && r.data) applyLookup(r.data);
      else setStatus(((r.data && r.data.message) || 'Lookup failed.') + ' Use the search links in each row.', true);
    } catch {
      setStatus('Lookup failed. Use the search links in each row.', true);
    } finally {
      $go.disabled = false;
      loadStatus(true).then(() => {});
    }
  }

  async function checkLink(id, btn) {
    const s = state[id];
    btn.disabled = true; btn.textContent = 'Checking…';
    try {
      const r = await api('/api/check-link', { url: s.link });
      s.linkCheck = r.data && r.data.result ? r.data : { result: 'unknown', detail: 'No answer.' };
    } catch {
      s.linkCheck = { result: 'unknown', detail: 'Check failed.' };
    }
    drawMeta(id); compute(); save();
  }

  // ---------- storage ----------
  function save() {
    const out = { v: 3, q: $q.value, norm: $norm.value, rows: {} };
    for (const r of RETAILERS) out.rows[r.id] = state[r.id];
    try { localStorage.setItem(KEY, JSON.stringify(out)); } catch { /* storage full or blocked */ }
  }
  function load() {
    let d = null; try { d = JSON.parse(localStorage.getItem(KEY)); } catch { /* ignore */ }
    if (!d || d.v !== 3) return;
    $q.value = typeof d.q === 'string' ? d.q : '';
    if (['unit', 'oz', 'pack'].includes(d.norm)) $norm.value = d.norm;
    for (const r of RETAILERS) {
      const v = d.rows && d.rows[r.id]; if (!v) continue;
      const s = state[r.id];
      for (const f of FIELDS) s[f] = num(v[f]);
      s.link = typeof v.link === 'string' ? v.link : '';
      s.google = typeof v.google === 'string' ? v.google : null;
      s.title = typeof v.title === 'string' ? v.title : null;
      s.shipText = typeof v.shipText === 'string' ? v.shipText : null;
      s.source = v.source === 'lookup' && !r.membership ? 'lookup' : 'manual';
      s.edited = !!v.edited;
      s.notes = Array.isArray(v.notes) ? v.notes.filter(n => typeof n === 'string').slice(0, 3) : [];
      s.hint = v.hint && Number.isInteger(v.hint.value) && v.hint.value > 0 && typeof v.hint.unit === 'string'
        ? { value: v.hint.value, unit: v.hint.unit } : null;
      s.linkCheck = v.linkCheck && typeof v.linkCheck.result === 'string' ? v.linkCheck : null;
    }
  }

  // ---------- start ----------
  buildRows(); load();
  RETAILERS.forEach(r => { fillInputs(r.id); drawMeta(r.id); });
  compute();
  $('form').addEventListener('submit', go);
  $q.addEventListener('input', () => { RETAILERS.forEach(r => drawMeta(r.id)); save(); });
  $norm.addEventListener('change', () => { compute(); save(); });
  $('clear').addEventListener('click', () => {
    RETAILERS.forEach(r => { state[r.id] = blankRow(); skippedNote[r.id] = ''; fillInputs(r.id); drawMeta(r.id); });
    compute(); save(); setStatus('');
  });
  $q.focus();
  loadStatus();
})();
