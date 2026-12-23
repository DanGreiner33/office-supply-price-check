'use strict';
// Office Supply Price Check: page logic.
// Rules: never invent prices, links or a product match. Blank means unknown.
// The table shows price and product link only. Green marks the lowest listed
// price; it does not include shipping or pack size.

(function () {
  const KEY = 'osc-v3'; // the legacy page at /legacy/ keeps its own key, osc-v2

  const RETAILERS = [
    { id: 'walmart', name: 'Walmart', lookup: true, membership: false, note: 'Shipping varies; check at checkout',
      domains: ['walmart.com'], search: q => 'https://www.walmart.com/search?q=' + q },
    { id: 'target', name: 'Target', lookup: true, membership: false, note: 'Shipping varies; check at checkout',
      domains: ['target.com'], search: q => 'https://www.target.com/s?searchTerm=' + q },
    { id: 'quill', name: 'Quill', lookup: true, membership: false, note: 'Shipping varies; check at checkout',
      domains: ['quill.com'], search: q => 'https://www.quill.com/search?keywords=' + q },
    { id: 'costco', name: 'Costco', lookup: false, membership: true, note: 'Member price: enter manually',
      domains: ['costco.com'], search: q => 'https://www.costco.com/CatalogSearch?keyword=' + q },
    { id: 'sams', name: "Sam's Club", lookup: false, membership: true, note: 'Member price: enter manually',
      domains: ['samsclub.com'], search: q => 'https://www.samsclub.com/s/' + q },
  ];
  const FIELDS = ['price'];

  const $ = id => document.getElementById(id);
  const $q = $('q'), $rows = $('rows'), $result = $('result'),
        $status = $('status'), $go = $('go');

  // state per retailer
  const state = {};
  function blankRow() {
    return { price: null, link: '', source: 'manual', title: null, google: null,
             linkCheck: null, edited: false, notes: [],
             // member rows only: the shared saved price shown, and unsaved edits
             saved: null, dirty: false, saveError: null };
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
  function fmtDate(iso) {
    const d = new Date(iso);
    return isNaN(d) ? '' : d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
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
      tr.append(
        el('td', {},
          el('span', { class: 'rname', text: r.name }),
          el('span', { class: 'rnote', text: r.note }),
          el('div', { class: 'badges', 'data-badges': '' }),
          el('div', { class: 'ptitle', 'data-title': '' })),
        el('td', { class: 'n' }, inputs.price),
        el('td', {}, el('div', { class: 'links', 'data-links': '' })),
      );
      $rows.append(tr);
    }
    $rows.addEventListener('input', e => {
      const f = e.target.dataset.f; if (!f) return;
      const id = e.target.closest('tr').dataset.id, s = state[id];
      if (f === 'link') { s.link = e.target.value.trim(); s.linkCheck = null; }
      else s[f] = num(e.target.value);
      s.edited = true;
      if (RETAILERS.find(x => x.id === id).membership) {
        // back to the saved value means nothing is left to save
        s.dirty = !(s.saved && s.price === s.saved.price); s.saveError = null;
      }
      drawMeta(id); compute(); save();
    });
    // member prices are saved for everyone when the person finishes typing
    $rows.addEventListener('change', e => {
      if (e.target.dataset.f !== 'price') return;
      const id = e.target.closest('tr').dataset.id;
      if (RETAILERS.find(x => x.id === id).membership) saveMember(id, state[id].price);
    });
  }

  function fillInputs(id) {
    const tr = $rows.querySelector(`tr[data-id="${id}"]`), s = state[id];
    for (const f of FIELDS) tr.querySelector(`[data-f="${f}"]`).value = s[f] === null ? '' : String(s[f]);
  }

  function drawMeta(id) {
    const r = RETAILERS.find(x => x.id === id), s = state[id];
    const tr = $rows.querySelector(`tr[data-id="${id}"]`);
    const badges = tr.querySelector('[data-badges]'); badges.textContent = '';
    const add = (t, cls) => badges.append(el('span', { class: 'badge ' + (cls || ''), text: t }));
    if (r.membership) {
      if (s.saveError) add(s.saveError, 'bad');
      if (s.dirty) add(s.saving ? 'saving…' : 'not saved yet', 'warn');
      else if (s.saved) {
        const when = fmtDate(s.saved.entered_at);
        add('member price entered by hand' + (when ? ' on ' + when : ''), s.saved.stale ? 'warn' : '');
        if (s.saved.stale) add('may be out of date', 'warn');
        add('saved for everyone');
        const b = el('button', { type: 'button', class: 'small', text: 'Remove saved price' });
        b.addEventListener('click', () => { s.price = null; fillInputs(id); saveMember(id, null); });
        badges.append(b);
      } else if (s.price !== null) add('entered by hand · not saved', 'warn');
      else add('member price · manual only', 'warn');
    } else if (s.source === 'lookup') {
      add(s.edited ? 'looked up, then edited' : 'looked up');
      add('variant not confirmed', 'warn');
    } else if (s.price !== null) add('entered by hand');
    for (const n of (s.notes || [])) add(n, /^size: letter/.test(n) ? '' : 'warn');

    tr.querySelector('[data-title]').textContent = s.title ? s.title : (skippedNote[id] || '');

    const links = tr.querySelector('[data-links]'); links.textContent = '';
    const q = encodeURIComponent($q.value.trim());
    // the Product link column shows only the store search link
    links.append(el('a', { class: 'searchlink', href: r.search(q), target: '_blank',
                           rel: 'noopener noreferrer', text: 'Search ' + r.name + ' →' }));
  }

  // ---------- math ----------
  function compute() {
    const scored = [];
    for (const r of RETAILERS) {
      const s = state[r.id], tr = $rows.querySelector(`tr[data-id="${r.id}"]`);
      tr.classList.remove('win');
      if (s.price !== null) scored.push({ r, s, tr, price: s.price });
    }
    rank(scored);
  }

  function rank(list) {
    $result.textContent = '';
    if (!list.length) {
      $result.className = 'empty';
      $result.textContent = 'Enter at least one price to see a ranking.';
      return;
    }
    list.sort((a, b) => a.price - b.price);
    const w = list[0];
    w.tr.classList.add('win');
    $result.className = '';
    $result.append(el('h2', { text: 'Lowest listed price' }),
                   el('p', { class: 'winline', text: `${w.r.name}: ${money(w.price)}` }));
    const caveats = ['shipping and pack size not included'];
    if (w.s.source === 'lookup') caveats.push('variant not confirmed');
    $result.append(el('p', { class: 'sr', text: caveats.join(' · ') }));
    if (list.length > 1) {
      const ul = el('ul', { class: 'rank' });
      list.slice(1).forEach((x, i) => ul.append(el('li', {
        text: `${i + 2}. ${x.r.name}: ${money(x.price)}` +
              (w.price > 0 ? ` (+${((x.price - w.price) / w.price * 100).toFixed(0)}%)` : '') })));
      $result.append(ul);
    }
    $result.append(orderButton(w.r, w.price));
  }

  // ---------- orders (requests and approvals; nothing is bought here) ----------
  const NAME_KEY = 'osc-name';
  const $who = $('who'), $orderRows = $('orderRows'), $spend = $('spend'), $ordStatus = $('ordStatus');
  try { $who.value = localStorage.getItem(NAME_KEY) || ''; } catch { /* ignore */ }
  $who.addEventListener('input', () => { try { localStorage.setItem(NAME_KEY, $who.value.trim()); } catch { /* ignore */ } });
  const STORE = id => RETAILERS.find(r => r.id === id);
  let orderLimits = { per_order: null, monthly: null };

  function ordMsg(msg, warn) { $ordStatus.textContent = msg || ''; $ordStatus.className = 'status' + (warn ? ' warn' : ''); }

  function orderButton(r, price) {
    const wrap = el('div', { class: 'orderform' });
    const b = el('button', { type: 'button', text: 'Request order from ' + r.name });
    b.addEventListener('click', () => {
      wrap.textContent = '';
      const item = $q.value.trim();
      const qty = el('input', { class: 'qty', type: 'number', min: '1', max: '1000', step: '1', value: '1',
                                'aria-label': 'Quantity' });
      const note = el('input', { class: 'note', type: 'text', maxLength: 300, placeholder: 'note (optional)',
                                 'aria-label': 'Note' });
      const total = el('span', { class: 'sr' });
      const showTotal = () => {
        const n = parseInt(qty.value, 10);
        let t = Number.isInteger(n) && n > 0 ? `Total ${money(price * n)}` : '';
        if (t && orderLimits.per_order !== null && price * n > orderLimits.per_order)
          t += ` · above the per-order limit of ${money(orderLimits.per_order)}`;
        total.textContent = t;
      };
      qty.addEventListener('input', showTotal); showTotal();
      const send = el('button', { type: 'button', class: 'go', text: 'Send request' });
      const cancel = el('button', { type: 'button', text: 'Cancel' });
      cancel.addEventListener('click', () => compute());
      send.addEventListener('click', async () => {
        const n = parseInt(qty.value, 10), who = $who.value.trim();
        if (!item) { ordMsg('Type the item in the search box first.', true); return; }
        if (!who) { ordMsg('Type your name next to Orders first.', true); $who.focus(); return; }
        if (!Number.isInteger(n) || n < 1) { ordMsg('Quantity must be a whole number.', true); return; }
        send.disabled = true;
        const res = await api('/api/orders', { item, retailer: r.id, price, quantity: n,
                                               requested_by: who, note: note.value });
        send.disabled = false;
        if (res.ok) { ordMsg(`Order #${res.data.id} requested.`); compute(); loadOrders(true); }
        else ordMsg((res.data && res.data.message) || 'Couldn\'t request the order.', true);
      });
      wrap.append(el('span', { text: `${item || '(no item)'} · ${r.name} · ${money(price)} each · Qty` }),
                  qty, note, send, cancel, total);
      qty.focus();
    });
    wrap.append(b);
    return wrap;
  }

  // ---------- checkout help (Phase 2): text for Claude in Chrome; nothing is bought here ----------
  const PRICE_TOLERANCE = 0.10;   // stop if the full cart total (incl. shipping and tax) is more than 10% over the approved total

  function checkoutText(o, r) {
    const cap = Math.round(o.total * (1 + PRICE_TOLERANCE) * 100) / 100;
    return [
      'Checkout request from Office Supply Price Check',
      '',
      `Order #${o.id}, approved by ${o.approved_by || 'unknown'}`,
      `Store: ${r.name} (only use ${r.domains.join(', ')})`,
      `Item: ${o.item}`,
      `Quantity: ${o.quantity}`,
      `Approved total: ${money(o.total)} (${money(o.price)} each, before shipping and tax)`,
      `Stop and ask me if the full total, including shipping and tax, is above ${money(cap)} (${Math.round(PRICE_TOLERANCE * 100)}% over the approved total). If the page does not show a full total yet, say so; do not treat that as passing.`,
      '',
      'Please fill my cart and stop before payment:',
      `1. Open ${r.name} in a new tab. Search for the item and pick the listing that best matches it and the approved price.`,
      `2. Add exactly ${o.quantity} to the cart, then open the cart or checkout page.`,
      '3. Tell me what is in the cart: product name, size or pack, quantity, item subtotal, shipping, tax and total.',
      '4. Stop there. I will review the cart and place the order myself.',
      '',
      'Rules:',
      '- Never click Place order, Buy now, Submit, Pay or anything that completes the purchase.',
      '- Never type a password, card number, security code or one-time code. If the store asks me to sign in, solve a CAPTCHA or verify, stop and hand over to me.',
      '- Stay on the store site named above. Do not change the delivery address or payment method.',
      '- If the item, size, pack or quantity looks different from this request, or the store offers a substitute, stop and ask me.',
      '- If the cart already has other items, tell me before changing anything.',
    ].join('\n');
  }

  async function copyCheckout(o, r) {
    const text = checkoutText(o, r);
    try {
      await navigator.clipboard.writeText(text);
      ordMsg(`Checkout request for order #${o.id} copied. Paste it into Claude in Chrome.`);
    } catch {
      // clipboard blocked: show the text so it can be copied by hand
      const box = el('textarea', { class: 'copybox', readOnly: true, rows: 12, 'aria-label': 'Checkout request' });
      box.value = text;
      $ordStatus.textContent = 'Copy blocked by the browser. Select the text below and copy it:';
      $ordStatus.className = 'status warn';
      $ordStatus.append(box);
      box.focus(); box.select();
    }
  }

  async function act(o, action) {
    const by = $who.value.trim();
    if (!by) { ordMsg('Type your name next to Orders first.', true); $who.focus(); return; }
    const body = { id: o.id, action, by };
    if (action === 'ordered') {
      const ans = window.prompt(`Final total paid for order #${o.id}? Leave blank to keep ${money(o.total)}.`, '');
      if (ans === null) return;
      const v = num(ans);
      if (ans.trim() && (v === null || v <= 0)) { ordMsg('Final total must be a number above 0.', true); return; }
      if (v) body.final_total = v;
    }
    if (action === 'cancel' && !window.confirm(`Cancel order #${o.id}?`)) return;
    const res = await api('/api/orders/update', body);
    if (res.ok) ordMsg(`Order #${o.id} is now ${res.data.status}.`);
    else ordMsg((res.data && res.data.message) || 'Couldn\'t update the order.', true);
    loadOrders(true);
  }

  function drawOrders(data) {
    orderLimits = data.limits || orderLimits;
    const m = data.month || {}, lim = orderLimits;
    const monthName = m.month ? new Date(m.month + '-01T12:00:00Z').toLocaleDateString(undefined, { month: 'long', year: 'numeric' }) : 'This month';
    $spend.textContent = `${monthName}: ${money(m.spent || 0)} approved or bought` +
      (lim.monthly !== null ? ` of the ${money(lim.monthly)} monthly limit` : ' (no monthly limit set)') +
      ' · ' + (lim.per_order !== null ? `per-order limit ${money(lim.per_order)}` : 'no per-order limit set');
    $orderRows.textContent = '';
    if (!data.orders.length) {
      $orderRows.append(el('tr', {}, el('td', { colSpan: 7, class: 'sr', text: 'No orders yet.' })));
      return;
    }
    for (const o of data.orders) {
      const r = STORE(o.retailer);
      const acts = el('div', { class: 'acts' });
      const btn = (t, a) => { const b = el('button', { type: 'button', class: 'small', text: t });
                              b.addEventListener('click', () => act(o, a)); acts.append(b); };
      if (o.status === 'requested') { btn('Approve', 'approve'); btn('Cancel', 'cancel'); }
      if (o.status === 'approved') {
        if (r) acts.append(el('a', { href: r.search(encodeURIComponent(o.item)), target: '_blank',
                                     rel: 'noopener noreferrer', text: 'Search ' + r.name + ' →' }));
        if (r) {
          const c = el('button', { type: 'button', class: 'small', text: 'Copy checkout request',
                                   title: 'Copies this order and the checkout rules, to paste into Claude in Chrome' });
          c.addEventListener('click', () => copyCheckout(o, r));
          acts.append(c);
        }
        btn('Mark ordered', 'ordered'); btn('Cancel', 'cancel');
      }
      if (o.status === 'ordered') btn('Mark received', 'received');
      const who = [`asked by ${o.requested_by}`];
      if (o.approved_by) who.push(`approved by ${o.approved_by}`);
      const last = (o.history || [])[o.history.length - 1];
      if (last && ['ordered', 'received', 'cancelled'].includes(last.status)) who.push(`${last.status} by ${last.by}`);
      const totalCell = el('td', { class: 'n calc', text: money(o.final_total !== null && o.final_total !== undefined ? o.final_total : o.total) });
      if (o.final_total !== null && o.final_total !== undefined && o.final_total !== o.total)
        totalCell.append(el('span', { class: 'sr', text: `requested ${money(o.total)}` }));
      $orderRows.append(el('tr', {},
        el('td', { text: String(o.id) }),
        el('td', {}, el('span', { text: o.item }), el('span', { class: 'sr', text: who.join(' · ') + (o.note ? ' · ' + o.note : '') })),
        el('td', { text: r ? r.name : o.retailer }),
        el('td', { class: 'n', text: String(o.quantity) }),
        totalCell,
        el('td', {}, el('span', { class: 'st ' + o.status, text: o.status }),
          o.status === 'requested' && lim.per_order !== null && o.total > lim.per_order
            ? el('span', { class: 'sr', text: 'over per-order limit' }) : null),
        el('td', {}, acts)));
    }
  }

  async function loadOrders(keepMessage) {
    try {
      const res = await api('/api/orders');
      if (res.ok && res.data) { drawOrders(res.data); if (!keepMessage) ordMsg(''); }
      else ordMsg((res.data && res.data.message) || 'Orders are unavailable.', true);
    } catch { ordMsg('Orders are unavailable.', true); }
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
      Object.assign(s, blankRow(), {
        price: typeof row.price === 'number' ? row.price : null,
        link: row.retailer_link || '',
        google: row.google_listing_link || null,
        title: row.title || null,
        source: 'lookup',
        notes: Array.isArray(row.match_notes) ? row.match_notes.filter(n => typeof n === 'string').slice(0, 3) : [],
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
    if (data.stopped) msg += ' Lookup stopped early: ' + data.stopped.replace(/_/g, ' ') + '.';
    setStatus(msg, !!(missing.length || data.stopped));
  }

  // ---------- shared member prices (Costco, Sam's Club) ----------
  function applyMember(data) {
    if (!data || !data.prices) return;
    for (const r of RETAILERS) {
      if (!r.membership) continue;
      const s = state[r.id], v = data.prices[r.id];
      if (s.dirty) continue;                       // don't overwrite something being typed
      if (v && typeof v.price === 'number') {
        s.price = v.price; s.source = 'manual'; s.edited = false;
        s.saved = { item: data.item, price: v.price, entered_at: String(v.entered_at || ''), stale: !!v.stale };
      } else {
        s.price = null; s.saved = null;
      }
      fillInputs(r.id); drawMeta(r.id);
    }
    compute(); save();
  }

  async function loadMember(q) {
    try {
      const r = await api('/api/member-prices?q=' + encodeURIComponent(q));
      if (r.ok) applyMember(r.data);
    } catch { /* member rows stay as typed */ }
  }

  async function saveMember(id, price) {
    const s = state[id], q = $q.value.trim();
    if (!q) {
      s.saveError = 'Type the item in the search box first, so the price is saved for it.';
      drawMeta(id); return;
    }
    s.saving = true; s.saveError = null; drawMeta(id);
    try {
      const r = await api('/api/member-prices', { q, retailer: id, price });
      if (r.ok && r.data) { s.dirty = false; applyMember(r.data); }
      else s.saveError = (r.data && r.data.message) || 'Couldn\'t save the member price.';
    } catch {
      s.saveError = 'Couldn\'t save the member price.';
    } finally {
      s.saving = false; drawMeta(id);
    }
  }

  async function go(e) {
    if (e) e.preventDefault();
    const q = $q.value.trim();
    RETAILERS.forEach(r => drawMeta(r.id));
    save();
    if (!q) { setStatus('Type an item first.', true); return; }
    await loadMember(q);                            // free: no lookup credits
    // a member price typed before the item was named is saved for this item now
    for (const r of RETAILERS) {
      const st = state[r.id];
      if (r.membership && st.dirty && !st.saving && st.price !== null) saveMember(r.id, st.price);
    }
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

  // ---------- storage ----------
  function save() {
    const out = { v: 3, q: $q.value, rows: {} };
    for (const r of RETAILERS) {
      const { dirty, saving, saveError, ...keep } = state[r.id];   // not worth keeping
      out.rows[r.id] = keep;
    }
    try { localStorage.setItem(KEY, JSON.stringify(out)); } catch { /* storage full or blocked */ }
  }
  function load() {
    let d = null; try { d = JSON.parse(localStorage.getItem(KEY)); } catch { /* ignore */ }
    if (!d || d.v !== 3) return;
    $q.value = typeof d.q === 'string' ? d.q : '';
    for (const r of RETAILERS) {
      const v = d.rows && d.rows[r.id]; if (!v) continue;
      const s = state[r.id];
      for (const f of FIELDS) s[f] = num(v[f]);
      s.link = typeof v.link === 'string' ? v.link : '';
      s.google = typeof v.google === 'string' ? v.google : null;
      s.title = typeof v.title === 'string' ? v.title : null;
      s.source = v.source === 'lookup' && !r.membership ? 'lookup' : 'manual';
      s.edited = !!v.edited;
      s.notes = Array.isArray(v.notes) ? v.notes.filter(n => typeof n === 'string').slice(0, 3) : [];
      s.linkCheck = v.linkCheck && typeof v.linkCheck.result === 'string' ? v.linkCheck : null;
      // member prices come from the server; a saved copy here is only shown until it answers
      if (r.membership && v.saved && typeof v.saved.entered_at === 'string')
        s.saved = { item: String(v.saved.item || ''), price: num(v.saved.price), entered_at: v.saved.entered_at,
                    stale: !!v.saved.stale };
    }
  }

  // ---------- start ----------
  buildRows(); load();
  RETAILERS.forEach(r => { fillInputs(r.id); drawMeta(r.id); });
  compute();
  $('form').addEventListener('submit', go);
  $q.addEventListener('input', () => { RETAILERS.forEach(r => drawMeta(r.id)); save(); });
  $('clear').addEventListener('click', () => {
    RETAILERS.forEach(r => { state[r.id] = blankRow(); skippedNote[r.id] = ''; fillInputs(r.id); drawMeta(r.id); });
    compute(); save(); setStatus('');
  });
  $q.focus();
  loadStatus();
  if ($q.value.trim()) loadMember($q.value.trim());
  loadOrders();
})();
