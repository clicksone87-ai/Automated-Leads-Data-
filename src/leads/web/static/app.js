'use strict';
const $ = (id) => document.getElementById(id);
const main = $('main'), panel = $('panel'), scrim = $('scrim'), tip = $('tip');
const nf = new Intl.NumberFormat('en');
const num = (n) => nf.format(n || 0);
const pct = (a, b) => (b ? Math.round((a / b) * 100) + '%' : '0%');
const regions = new Intl.DisplayNames(['en'], { type: 'region' });
const country = (c) => { try { return c ? regions.of(c) : 'Unknown'; } catch { return c; } };
const day = (s) => (s ? new Date(s).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }) : '');
const when = (s) => (s ? new Date(s).toLocaleString('en-GB', { timeZone:'Asia/Karachi', day: 'numeric', month: 'short', year:'numeric', hour: '2-digit', minute: '2-digit' }) : '');
const SOURCE = { overture: 'Overture Maps', foursquare: 'Foursquare', companies_house: 'Companies House (UK)', osm: 'OpenStreetMap', sirene: 'SIRENE (France)', brreg: 'Brønnøysund (Norway)', abn: 'ABN (Australia)', canada: 'Corporations Canada', prh: 'PRH (Finland)', rik: 'e-Business Register (Estonia)', res: 'RES (Czechia)', us_ny: 'NY Department of State', us_co: 'Colorado Secretary of State', directories: 'Directories', registry: 'Company registry', wayback: 'Web archive', copyright: 'Website copyright year', website: 'Founding year on website', years_in_business: 'Years in business' };
const WEB = { working: 'Working', broken: 'Broken', parked: 'Parked', redirect_social: 'Social page only', none: 'None listed', verified_none: 'Confirmed absent', outdated: 'Verified outdated', unverified: 'Needs verification', unsure: 'Could not tell' };
const webState = (r) => (r.website_status ? WEB[r.website_status] : r.website_checked_at ? WEB.unsure : 'Not checked');
const WEB_TONE = { working: 'green', broken: 'red', parked: 'orange', redirect_social: 'violet', none: 'blue', unsure: 'gray' };
const GROUP_TONE = { food_drink: 'orange', beauty_wellness: 'violet', health_medical: 'teal', retail: 'blue', automotive: 'gray', fitness_sports: 'green', hospitality: 'teal', pets: 'orange', education: 'blue', real_estate: 'green', professional_services: 'violet', events_entertainment: 'red', trades_construction: 'orange', home_services: 'teal' };
const ICON = {
  all: 'M4 21V8l8-5 8 5v13M9 21v-6h6v6', date: 'M5 5h14v15H5zM5 10h14M9 3v4M15 3v4', mail: 'M3 6h18v12H3zM3 7l9 6 9-6',
  phone: 'M6 3h4l2 5-2.500 2a12 12 0 005 5l2-2.500 5 2v4c0 1-1 2-2 2A17 17 0 014 5c0-1 1-2 2-2z', star: 'M12 3l2.800 5.700 6.200.900-4.500 4.400 1 6.200L12 17.300 6.500 20.200l1-6.200L3 9.600l6.200-.900z',
};
function icon(d) {
  const ns = 'http://www.w3.org/2000/svg', svg = document.createElementNS(ns, 'svg'), path = document.createElementNS(ns, 'path');
  for (const [k, v] of Object.entries({ viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': '1.8', 'stroke-linejoin': 'round', 'stroke-linecap': 'round', 'aria-hidden': 'true' })) svg.setAttribute(k, v);
  path.setAttribute('d', d); svg.append(path); return svg;
}
const chip = (text, tone) => h('span', { class: 'chip t-' + (tone || 'gray') }, text);
const webChip = (r) => (r.website_status || r.website_checked_at ? chip(webState(r), WEB_TONE[r.website_status || 'unsure']) : h('small', {}, 'Not checked'));
const src = (s) => SOURCE[s] || s;
let opts = null;
let debounce;
const pageCache = new Map();
let requestController;
const routeQueries = {};

// All page text goes in as text nodes: lead data comes from outside sources.
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'class') el.className = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat(Infinity)) if (kid !== null && kid !== undefined && kid !== false) el.append(kid);
  return el;
}
async function api(path, init) {
  const directory = !init && path.startsWith('leads?');
  const cache = !init && (directory || /^leads\/[^/?]+$/.test(path) || ['overview','progress','workspace','country-work','accounts'].includes(path) || path.startsWith('activity/'));
  const saved = pageCache.get(path);
  if(cache && saved && Date.now()-saved.time<(directory?60000:10000)) return saved.data;
  if(init?.method === 'POST') pageCache.clear();
  if(directory) {requestController?.abort(); requestController=new AbortController();}
  const r = await fetch('/api/' + path, directory ? {signal:requestController.signal} : init);
  if (!r.ok) {
    let msg = 'The dashboard could not load this. Check that the database is running.';
    try { const d = (await r.json()).detail; if (typeof d === 'string') msg = d; } catch { /* not JSON */ }
    throw new Error(msg);
  }
  const data=await r.json();
  if(cache) {if(pageCache.size>32) pageCache.delete(pageCache.keys().next().value);pageCache.set(path,{data,time:Date.now()});}
  return data;
}
function safeLink(url, label) {
  let u;
  try { u = new URL(/^https?:/i.test(url) ? url : 'https://' + url); } catch { return label || url; }
  if (!/^https?:$/.test(u.protocol)) return label || url;
  return h('a', { class: 'ext', href: u.href, target: '_blank', rel: 'noopener noreferrer' }, label || url);
}
function hover(el, text) {
  el.addEventListener('mousemove', (e) => {
    tip.textContent = text; tip.hidden = false;
    tip.style.left = Math.min(e.clientX + 12, innerWidth - tip.offsetWidth - 8) + 'px';
    tip.style.top = e.clientY - 32 + 'px';
  });
  el.addEventListener('mouseleave', () => { tip.hidden = true; });
  return el;
}
const head = (title, text) => [h('h1', {}, title), h('p', { class: 'lede' }, text)];
const empty = (text) => h('div', { class: 'card empty' }, text);
function table(cols, rows) {
  return h('div', { class: 'tablewrap' }, h('table', {},
    h('thead', {}, h('tr', {}, cols.map((c) => h('th', { class: c.num && 'num', scope: 'col' }, c.label)))),
    h('tbody', {}, rows.map((r) => h('tr', {}, cols.map((c) => h('td', { class: c.num && 'num' }, c.get(r))))))));
}

// ---- overview
function hbars(rows, label, go, tone) {
  const max = Math.max(1, ...rows.map((r) => r.total));
  return h('div', { class: 'hbars' }, rows.map((r) => {
    const bar = h('i'); bar.style.width = (r.total / max) * 75 + '%';
    return hover(h('div', { class: 'hrow' + (tone ? ' t-' + tone(r) : ''), onclick: () => go(r) },
      h('button', { class: 'lab' }, label(r)), h('div', { class: 'track' }, bar, h('span', {}, num(r.total)))),
      label(r) + ': ' + num(r.total) + ' leads');
  }));
}
function columns(rows, go) {
  const max = Math.max(1, ...rows.map((r) => r.total));
  return [h('div', { class: 'cols' }, rows.map((r) => {
    const bar = h('i'); bar.style.height = (r.total / max) * 85 + '%';
    return hover(h('button', { class: 'col', 'aria-label': r.key + ': ' + num(r.total) + ' leads', onclick: () => go(r) },
      h('span', {}, num(r.total)), bar), r.key + ': ' + num(r.total) + ' leads');
  })), h('div', { class: 'colx', 'aria-hidden': 'true' }, rows.map((r) => h('span', {}, r.key)))];
}
async function overviewPage() {
  const [d,stats,options]=await Promise.all([api('workflow-summary'),api('overview'),api('options')]);
  const chart=(title,rows,label,filter)=>h('section',{class:'card'},h('h2',{},title),
    hbars(rows.filter(r=>r.key).slice(0,10),label,r=>{
      location.hash='leads?'+new URLSearchParams({[filter]:r.key});
    }));
  const group=(title,items)=>h('section',{class:'card'},h('h2',{},title),
    h('dl',{class:'workflow-metrics'},items.map(([label,key,route])=>[
      h('dt',{},route?h('a',{href:'#'+route},label):label),h('dd',{},num(d[key]))])));
  return [h('h1',{},'Overview'),h('div',{class:'workflow-grid'},
    group('Businesses',[['Original businesses','original'],['Remaining unprocessed','remaining','leads'],
      ['Unique businesses processed','processed'],['Recycle Bin','bin','deleted']]),
    group('Website opportunities',[['No website','no_site','no-site'],['Broken','broken','broken'],
      ['Outdated','outdated','outdated'],['Working','working','working']]),
    group('Outreach',[['Pending Gmail drafts','drafts','drafts'],['Confirmed sent emails','sent','sent'],
      ['Remaining eligible phone leads','phone','phone'],['WhatsApp prepared','prepared','prepared'],
      ['WhatsApp to contact','to_contact','prepared?queue=to-contact'],['Opened, awaiting confirmation','touched','prepared?queue=touched'],
      ['Confirmed WhatsApp contacts','contacted','contacted']]),
    group('Workload',[['Daily Gmail target','email_goal'],['Daily WhatsApp target','phone_goal'],
      ['Processed today','today'],['Processed this month','month'],
      ['Monthly goal','monthly_goal'],['Remaining monthly workload','monthly_remaining']])),
    !d.email_permission_on_file && !d.phone_permission_on_file && h('p',{class:'notice'},
      'No recipients have recorded email or WhatsApp permission. Open a business to record a request for a proposal.'),
    h('div',{class:'workflow-grid'},chart('Top countries by businesses',stats.countries||[],r=>country(r.key),'country'),
      chart('Top business categories',stats.categories||[],r=>options.categories[r.key]||r.key,'category')),
    stats.refreshed_at && h('p',{class:'muted'},'Charts updated '+when(stats.refreshed_at))];
}

// ---- leads
const PRESETS = [
  ['All leads', {}], ['New leads', { queue: 'new' }],
  ['Best leads', { age: 'known', email: 'yes', website: 'not_listed' }],
  ['Opening date known', { age: 'known' }],
  ['Has email', { email: 'yes' }],
  ['Email and phone', { email: 'yes', phone: 'yes' }],
];
function leadsPage(params) {
  const [route] = location.hash.slice(1).split('?');
  const f = { ...Object.fromEntries(params), ...(leadScopes[route] || {}) };
  const set = (change) => {
    const next = { ...f, ...change };
    if (!('page' in change)) { delete next.page; delete next.cursor; delete next.reverse; }
    for (const k of Object.keys(next)) if (next[k] === '') delete next[k];
    location.hash = route + '?' + new URLSearchParams(next);
  };
  const pick = (key, label, choices) => h('label', { class: 'f' }, label, h('select', { onchange: (e) => set({ [key]: e.target.value }) },
    h('option', { value: '' }, 'Any'), choices.map(([v, t]) => h('option', { value: v, selected: f[key] === String(v) }, t))));
  const field = (key, label, type) => h('label', { class: 'f' }, label, h('input', { type, value: f[key] || '', oninput: (e) => {clearTimeout(debounce); const value=e.target.value; debounce=setTimeout(()=>set({[key]:value}),380);}, onkeydown: (e) => { if (e.key === 'Enter') e.target.blur(); } }));
  const yes = [['yes', 'Yes'], ['no', 'No']];
  const { page, sort, cursor, reverse, ...only } = f;
  const same = (a) => JSON.stringify(Object.entries(a).sort()) === JSON.stringify(Object.entries(only).sort());
  const out = h('div', { 'aria-live': 'polite' }, h('p', { class: 'muted' }, 'Loading leads…'));
  const data=api('leads?' + new URLSearchParams(f));
  return data.then(d=>{ out.replaceChildren(...leadTable(d,f,set)); return [
    ...head(routeTitle(route), 'Select a business to review its evidence and contact history.'),
    route === 'phone' && h('div',{class:'bar'},saveButton('Next eligible phone lead',async()=>{
      const result=await post('daily-phone');if(!result.lead_id) throw Error('No eligible phone lead remains within today’s goal.');
      await openLead(result.lead_id);
    })),
    route === 'leads' && h('div', { class: 'presets' }, PRESETS.map(([label, p]) => h('button', { class: 'btn', 'aria-pressed': String(same(p)), onclick: () => { location.hash = 'leads?' + new URLSearchParams(p); } }, label))),
    h('div', { class: 'filters' },
      field('q', 'Search name, email, phone or postcode', 'search'),
      pick('country', 'Country', opts.countries.map((c) => [c, country(c)])),
      pick('category', 'Type of business', Object.entries(opts.categories)),
      pick('service', 'Service', opts.services.map(x=>[x,x])),
      pick('website', 'Website', [['not_listed', 'None listed'], ['listed', 'Listed'], ['unchecked', 'Not checked yet'], ...Object.entries(WEB)]),
      h('label', { class: 'f' }, 'Sort by', h('select', { onchange: (e) => set({ sort: e.target.value }) },
        [['id', 'Business ID'], ['newest', 'Newest first'], ['oldest', 'Oldest first'], ['name', 'Name'], ['city', 'City']].map(([v, t]) => h('option', { value: v, selected: (sort || 'id') === v }, t)))),
      h('details', { class: 'more', open: ['city', 'year', 'age', 'email', 'phone', 'source'].some((k) => f[k]) && !PRESETS.some(([, p]) => same(p)) },
        h('summary', {}, 'More filters'), h('div', { class: 'filters' },
          field('city', 'City', 'text'),
          pick('year', 'Opened in', opts.years.map((y) => [y, y])),
          pick('age', 'Opening date', [['known', 'Known'], ['unknown', 'Unknown']]),
          pick('email', 'Email', yes), pick('phone', 'Phone', yes),
          pick('source', 'Source', opts.sources.map((s) => [s, src(s)])),
          h('button', { class: 'btn', onclick: () => { delete routeQueries.leads; location.hash = 'leads'; } }, 'Clear all')))),
    out,
  ];});
}
function siteCell(r) {
  if (!r.website) return h('span', { class: 'muted' }, 'None listed');
  return h('span', { class: 'clip' }, safeLink(r.website, r.domain || r.website));
}
function leadTable(d, f, set) {
  if (!d.leads.length) return [empty('No leads match these filters. Remove one to see more.')];
  const { page, cursor, reverse, ...rest } = f;
  const pager = () => h('div', { class: 'bar' },
    h('span', {}, 'Page ' + num(d.page) + ' · ' + num(d.leads.length) + ' businesses'),
    h('span', {}, h('button', {class:'btn', disabled:!d.previous, onclick:()=>set({page:d.page-1,cursor:d.previous,reverse:'true'})}, 'Previous'), ' ',
      h('button',{class:'btn', disabled:!d.next, onclick:()=>set({page:d.page+1,cursor:d.next,reverse:''})}, 'Next'), ' ',
      h('a', { class: 'btn', href: '/api/leads.csv?' + new URLSearchParams(rest), download: 'leads.csv' }, 'Download CSV')));
  return [pager(), h('div', { class: 'tablewrap' }, h('table', {},
    h('thead', {}, h('tr', {}, ['Business', 'Location', 'Service', 'Email', 'Phone', 'Website', 'Outreach', 'Action'].map((t) => h('th', { scope: 'col' }, t)))),
    h('tbody', {}, d.leads.map((r) => h('tr', { class: 'click', onclick: (e) => { if (!e.target.closest('a,button')) openLead(r.lead_id); } },
      h('td', { class: 'name' }, h('button', { class: 'linkbtn strong', onclick: () => openLead(r.lead_id) }, r.name), h('div', {}, chip(opts.categories[r.category_group] || 'Other', GROUP_TONE[r.category_group]))),
      h('td', {}, r.city || h('span', { class: 'muted' }, '—'), h('small', {}, country(r.country_iso2))),
      h('td', {}, r.service),
      h('td', {}, r.email ? h('button', { class: 'linkbtn clip', title: 'Email ' + r.email, onclick: () => openEmail(r.lead_id, r.name) }, r.email) : h('span', { class: 'muted' }, '—')),
      h('td', {}, r.phone_e164 ? phoneLink(r.lead_id, r.name, r.phone_e164) : h('span', { class: 'muted' }, '—')),
      h('td', {}, siteCell(r), h('div', {}, webChip(r))),h('td',{},r.draft_status||r.contact_status||'New',h('small',{},r.mailbox||'')),h('td',{},deleteButton(r))))))), pager()];
}

// ---- side panel
let returnTo = null;
function showPanel(...kids) {
  if (panel.hidden) returnTo = document.activeElement;
  panel.replaceChildren(...kids.flat());
  panel.hidden = scrim.hidden = false;
  panel.querySelector('button')?.focus();
}
function closePanel() {
  if (panel.hidden) return;
  panel.hidden = scrim.hidden = true;
  if (returnTo?.isConnected) returnTo.focus();
}
scrim.addEventListener('click', closePanel);
document.addEventListener('keydown', (e) => {
  if (panel.hidden) return;
  if (e.key === 'Escape') closePanel();
  if (e.key === 'Tab') {
    const list = [...panel.querySelectorAll('button:not(:disabled),a[href],input')];
    const edge = e.shiftKey ? list[0] : list.at(-1);
    if (document.activeElement === edge) { e.preventDefault(); (e.shiftKey ? list.at(-1) : list[0]).focus(); }
  }
});
const panelHead = (title, sub) => h('header', {}, h('div', {}, h('h1', { id: 'panel-title' }, title), sub && h('span', { class: 'muted' }, sub)), h('button', { class: 'btn', onclick: closePanel }, 'Close'));
let panelRequest = 0;
async function loadPanel(title, path, build) {
  const mine = ++panelRequest;
  showPanel(panelHead(title), h('p', { class: 'muted' }, 'Loading…'));
  try { const d = await api(path); if (mine === panelRequest && !panel.hidden) showPanel(build(d)); }
  catch (e) { if (mine === panelRequest) showPanel(panelHead(title), h('p', { class: 'err' }, e.message)); }
}
function openLead(id) {
  const cached=[...pageCache.values()].reverse().flatMap(entry=>entry.data?.leads||[]).find(row=>row.lead_id===id);
  return loadPanel(cached?.name||'Business', 'leads/' + encodeURIComponent(id), (d) => {
    const row = (label, value) => value && [h('dt', {}, label), h('dd', {}, value)];
    const socials = Object.entries(d.socials || {}).filter(([, v]) => typeof v === 'string');
    return [
      panelHead(d.name, [opts.categories[d.category_group], d.city, country(d.country_iso2)].filter(Boolean).join(', ')),
      d.suppressed && h('div', { class: 'notice' }, 'This contact has opted out. Do not contact them.'),
      h('p', {}, d.email && h('button', { class: 'btn primary', onclick: () => openEmail(d.lead_id, d.name) }, 'Prepare email'), ' ',
        (d.whatsapp_number || d.phone_e164) && h('button', { class: 'btn', onclick: () => openWhatsApp(d.lead_id, d.name) }, 'WhatsApp')),
      h('h2', {}, 'Contact'), h('dl', {},
        row('Email', d.email || 'None found'), row('Phone', d.phone_e164 ? phoneLink(d.lead_id, d.name, d.phone_e164) : 'None found'),
        row('WhatsApp', d.whatsapp_number && phoneLink(d.lead_id, d.name, d.whatsapp_number)), row('Address', [d.address, d.city, d.region, d.postcode].filter(Boolean).join(', ')),
        row('Social pages', socials.length && socials.map(([k, v], i) => [i ? ', ' : '', safeLink(v, k)]))),
      h('h2', {}, 'Website'), h('dl', {}, row('Address', d.website ? safeLink(d.website) : 'None listed'), row('Status', webChip(d)), row('Reason', d.website_reason), row('Checked', when(d.website_checked_at))),
      h('h2', {}, 'Business'), h('dl', {}, row('Category', d.category),
        row('Recommended service', d.service), row('Assessment source',d.assessment_source), row('Email permission',d.email_permission), row('WhatsApp permission',d.whatsapp_permission), row('Contact note', d.lawful_basis_note), row('Opened', d.created_date ? day(d.created_date) + ' (from ' + src(d.age_source) + ')' : 'Unknown')),
      leadControls(d),
      h('h2', {}, 'Where this came from'), h('dl', {}, d.source_records.map((s) => row(src(s.source), 'Record ' + s.source_record_id + ', collected ' + day(s.fetched_at)))),
      d.outreach.length > 0 && [h('h2', { class: 'bar' }, 'Outreach'), h('dl', {}, d.outreach.map(o=>
        row(o.channel==='whatsapp'?'WhatsApp':o.stage,[
          o.drafted_at && 'Prepared '+when(o.drafted_at),o.whatsapp_opened_at && 'Opened '+when(o.whatsapp_opened_at),
          o.sent_at && 'Sent '+when(o.sent_at)].filter(Boolean).join(' · '))))],
    ].flat(2).filter(Boolean);
  });
}
const post = (path, body) => api(path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'leads' }, body: body && JSON.stringify(body) });
function openEmail(id, name) {
  const path = 'leads/' + encodeURIComponent(id);
  return loadPanel('Email ' + name, path + '/email', (d) => {
    const view = h('button', { class: 'btn', onclick: () => openLead(id) }, 'View lead');
    const top = [panelHead('Email ' + name, d.to || 'No email address')];
    if (d.drafted) return [...top, h('p', {}, 'Open the Drafts folder in the mailbox that owns this proposal.'), view];
    if (d.blockers.length) return [...top, h('div', { class: 'notice' }, 'This lead cannot be emailed:', h('ul', {}, d.blockers.map((b) => h('li', {}, b)))), view];
    const msg = h('p', { role: 'status' });
    const subject = h('input', { type: 'text', id: 'mail-subject', dir: 'auto' });
    const body = h('textarea', { id: 'mail-body', rows: 18, dir: 'auto' });
    const say = (text, bad) => { msg.textContent = text; msg.className = bad ? 'err' : 'muted'; };
    const fill = (e) => { subject.value = e.subject; body.value = e.body; form.hidden = false; writeBtn.textContent = 'Write again'; writeBtn.className = 'btn'; };
    const busy = (on) => { writeBtn.disabled = on || !d.ai; saveBtn.disabled = on || !d.gmail; };
    const writeBtn = h('button', { class: 'btn primary', disabled: !d.ai, onclick: async () => {
      const again = !form.hidden;
      busy(true); say('Writing the email. This takes a few seconds.');
      try { fill(await post(path + '/email' + (again ? '?again=true' : ''))); say('Check the text, and change anything you like.'); } catch (e) { say(e.message, true); }
      busy(false);
    } }, 'Write email with AI');
    const saveBtn = h('button', { class: 'btn primary', disabled: !d.gmail, onclick: async () => {
      busy(true); say('Saving to the mailbox…');
      try {
        await post(path + '/draft', { subject: subject.value, body: body.value });
        form.replaceChildren(h('p', {}, 'Saved to the owning mailbox. Open its Drafts folder to review the proposal.'));
        writeBtn.hidden = true; say('');
      } catch (e) { say(e.message, true); busy(false); }
    } }, 'Save to mailbox drafts');
    const form = h('div', { class: 'compose', hidden: true }, h('label', { class: 'f' }, 'Subject', subject), h('label', { class: 'f' }, 'Email', body), saveBtn);
    if (d.email) fill(d.email);
    return [...top,
      d.warnings.length > 0 && h('div', { class: 'notice' }, 'Before sending:', h('ul', {}, d.warnings.map((w) => h('li', {}, w)))),
      !d.ai && h('div', { class: 'notice' }, 'AI writing is not connected: add GROQ_API_KEY (and GEMINI_API_KEY as a backup) to .env and restart the dashboard.'),
      !d.gmail && h('div', { class: 'notice' }, 'Enable an authorized mailbox with remaining capacity in Email Accounts.'),
      d.language && h('p', {}, 'Language: ', chip(d.language, 'blue')),
      d.language && !d.language.includes('English') && h('div', { class: 'notice' }, 'Ask someone who reads this language to check the text before sending.'),
      msg, form, h('p', {}, writeBtn, ' ', view)].filter(Boolean);
  });
}

const phoneLink = (id,name,number) => h('button',{class:'linkbtn',onclick:()=>openWhatsApp(id,name)},number);
function openWhatsApp(id,name) {
  const path='leads/'+encodeURIComponent(id);
  return loadPanel('WhatsApp',path+'/whatsapp',d=>{
    const msg=h('p',{role:'status'}), body=h('textarea',{rows:12,'aria-label':'WhatsApp proposal'});
    body.value=d.text;
    const act=async action=>{
      const chat=action==='open'?window.open('about:blank','_blank'):null;
      if(action==='open' && !chat){msg.textContent='Allow pop-ups to open WhatsApp.';return;}
      if(chat) chat.opener=null;
      try {
        const result=await post(path+'/phone',{action,body:body.value});
        if(result.body) body.value=result.body;
        if(result.url) {
          chat.location.replace(result.url);
          msg.textContent='Chat opened. Confirm sent after sending in WhatsApp.';
        } else msg.textContent='Saved.';
      } catch(e) {if(chat)chat.close();msg.textContent=e.message;}
    };
    const button=(label,action)=>h('button',{class:'btn',onclick:()=>act(action)},label);
    return [panelHead(name,d.number || 'No confirmed number'),msg,
      d.blockers.length ? h('p',{class:'notice'},d.blockers.join(' ')) : [
        body,h('div',{class:'actions'},button('Generate message','generate'),button('Save edit','save'),
        h('button',{class:'btn',onclick:async()=>{await navigator.clipboard.writeText(body.value);msg.textContent='Copied.'}},'Copy'),
        button('Open WhatsApp','open'),button('Confirm sent','contacted'),button('Mark unreachable','unreachable'))],
      d.contacted && !d.replied_whatsapp && button('Confirm reply','replied'),
      h('button',{class:'btn',onclick:()=>openLead(id)},'View business')];
  });
}

// ---- other pages
async function optoutsPage() {
  const rows = await api('suppression');
  const input = h('input', { type: 'text', name: 'contact', required: true, placeholder: 'name@example.com or +44…' });
  const msg = h('p', { role: 'status', class: 'err' });
  const form = h('form', { class: 'filters', onsubmit: async (e) => {
    e.preventDefault();
    try {
      await api('suppression', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'leads' }, body: JSON.stringify({ contact: input.value }) });
      show();
    } catch (err) { msg.textContent = err.message; }
  } }, h('label', { class: 'f' }, 'Email or phone', input), h('button', { class: 'btn primary' }, 'Add opt-out'));
  return [...head('Opt-outs', 'People here are never contacted again. Adding one is permanent.'), form, msg,
    rows.length ? table([{ label: 'Contact', get: (r) => r.email_or_phone }, { label: 'Reason', get: (r) => ({ manual: 'Added by hand', opt_out: 'Asked to stop', hard_bounce: 'Address does not exist' })[r.reason] || r.reason }, { label: 'Added', get: (r) => when(r.added_at) }], rows) : empty('Nobody has opted out.')];
}
function leadControls(d) {
  const box=h('div',{class:'actions'}), msg=h('p',{role:'status'});
  const path='leads/'+encodeURIComponent(d.lead_id);
  const action=(label,fn)=>h('button',{class:'btn',onclick:async e=>{
    e.currentTarget.disabled=true;
    try {await fn();} catch(err){msg.textContent=err.message;}
    finally {box.querySelectorAll('button').forEach(b=>b.disabled=false);}
  }},label);
  const permission=async channel=>{
    const note=prompt('Record how and when this business authorized '+channel+' contact.');
    if(!note) return;
    if(!confirm('Confirm the recipient, applicable country rules and disclosures for this channel.'+
      (channel==='whatsapp'?' Confirm this number supports WhatsApp.':''))) return;
    await post(path+'/permission',{channel,note,reviewed:true}); await openLead(d.lead_id);
  };
  box.append(action('Review website',async()=>{
    const status=prompt('Assessment: verified_none, working, broken, outdated, or unknown.');if(!status)return;
    const source=prompt('Evidence source'); if(!source)return;
    const reason=prompt('What did you verify?'); if(!reason)return;
    await post(path+'/assessment',{status,source,reason});await openLead(d.lead_id);
  }));
  if(d.email) box.append(action('Email permission',()=>permission('email')));
  if(d.phone_e164||d.whatsapp_number) box.append(action('WhatsApp permission',()=>permission('whatsapp')));
  if(d.status!=='archived' && d.status!=='purged') box.append(deleteButton(d));
  return [box,msg];
}
function actionButton(label, fn) {
  return h('button',{class:'btn',onclick:async e=>{
    const button=e.currentTarget;button.disabled=true;
    try {await fn();} catch(err){alert(err.message);} finally{button.disabled=false;}
  }},label);
}
function deleteButton(row) {
  return actionButton('Delete',async()=>{
    if(!confirm('Move '+row.name+' to the Recycle Bin for 72 hours?'))return;
    await post('leads/'+encodeURIComponent(row.lead_id)+'/archive');closePanel();await show();
  });
}
function historyControls(key,params,previous,next) {
  const change=patch=>{
    const values=new URLSearchParams(params);
    for(const [k,v] of Object.entries(patch)) v?values.set(k,v):values.delete(k);
    location.hash=key+'?'+values;
  };
  const input=h('input',{type:'search',value:params.get('q')||'','aria-label':'Search businesses',placeholder:'Search name or email',
    oninput:e=>{const q=e.target.value;clearTimeout(debounce);debounce=setTimeout(()=>change({q,before:null,after:null}),300);}});
  return h('div',{class:'bar'},input,h('select',{'aria-label':'Country',onchange:e=>change({country:e.target.value,before:null,after:null})},
    h('option',{value:''},'All countries'),opts.countries.map(x=>h('option',{value:x,selected:x===params.get('country')},country(x)))),
    h('span',{},h('button',{class:'btn',disabled:!previous,onclick:()=>change({after:previous,before:null})},'Previous'),' ',
    h('button',{class:'btn',disabled:!next,onclick:()=>change({before:next,after:null})},'Next')));
}
async function activityPage(key,params) {
  const queue=key==='prepared' && ['to-contact','touched'].includes(params.get('queue'))?params.get('queue'):key;
  const d=await api('activity/'+queue+'?'+new URLSearchParams({...Object.fromEntries(params),paged:'true'}));
  const cols=[{label:'Business',get:r=>h('button',{class:'linkbtn',onclick:()=>openLead(r.lead_id)},r.name)},
    {label:'Country',get:r=>country(r.country_iso2)},{label:['prepared','contacted'].includes(key)?'Phone':'Email',get:r=>r.recipient},
    {label:'Website',get:r=>r.website?safeLink(r.website,r.website):'None listed'},
    {label:'Recommended service',get:r=>r.service},
    {label:['sent','contacted'].includes(key)?'Contacted':'Prepared',get:r=>when(['sent','contacted'].includes(key)?r.sent_at:r.drafted_at)}];
  if(key==='drafts')cols.push({label:'Draft',get:r=>r.gmail_message_id?
    safeLink('https://mail.google.com/mail/u/?authuser='+encodeURIComponent(r.mailbox)+'#drafts/'+encodeURIComponent(r.gmail_message_id),'Open draft'):' '});
  if(key==='prepared')cols.push({label:'WhatsApp',get:r=>h('button',{class:'btn',onclick:()=>openWhatsApp(r.lead_id,r.name)},'Review message')});
  if(queue==='touched')cols.push({label:'Opened',get:r=>when(r.whatsapp_opened_at)});
  cols.push({label:'Action',get:deleteButton});
  return [h('h1',{},routeTitle(key)),historyControls(key,params,d.previous,d.next),d.rows.length?table(cols,d.rows):empty('No businesses in this section.')];
}
async function recyclePage(params) {
  const d=await api('leads?'+new URLSearchParams({...Object.fromEntries(params),queue:'deleted'}));
  const move=cursor=>{location.hash='deleted?'+new URLSearchParams(cursor);};
  const command=(r,restore)=>actionButton(restore?'Restore':'Permanently delete',async()=>{
    if(!restore && !confirm('Permanently delete the business data for '+r.name+'?'))return;
    await post('leads/'+encodeURIComponent(r.lead_id)+(restore?'/restore':'/purge'),restore?{}:{confirmed:true});await show();
  });
  return [h('h1',{},'Recycle Bin'),d.leads.length?table([
    {label:'Business',get:r=>r.name},{label:'Country',get:r=>country(r.country_iso2)},
    {label:'Contact',get:r=>[r.email,r.phone_e164].filter(Boolean).join(' · ')},
    {label:'Deleted',get:r=>when(r.deleted_at)},{label:'Time left',get:r=>Math.max(0,Math.ceil((Date.parse(r.deleted_at)+72*3600000-Date.now())/60000))+' min'},
    {label:'Actions',get:r=>h('span',{},command(r,true),' ',command(r,false))}],d.leads):empty('The Recycle Bin is empty.'),
    h('div',{class:'bar'},h('button',{class:'btn',disabled:!d.previous,onclick:()=>move({page:d.page-1,cursor:d.previous,reverse:'true'})},'Previous'),
    h('button',{class:'btn',disabled:!d.next,onclick:()=>move({page:d.page+1,cursor:d.next})},'Next'))];
}
const inputField=(label,value,type='text')=>{
  const input=h('input',{type,value:value??'',min:type==='number'?0:undefined});
  return {input,el:h('label',{class:'f'},label,input)};
};
function saveButton(label,fn) {
  const msg=h('span',{role:'status',class:'muted'});
  const button=h('button',{class:'btn',onclick:async()=>{
    button.disabled=true;
    try {await fn();msg.textContent='Saved.';} catch(err){msg.textContent=err.message;}
    finally{button.disabled=false;}
  }},label);
  return [button,msg];
}
async function automationPage() {
  const w=await api('workspace'), p=w.preferences;
  const names={collection:'New data collection',refresh:'Business refresh',websites:'Website checking',ai:'AI proposals',drafts:'Gmail draft creation',sent_sync:'Sent synchronization',reply_sync:'Reply synchronization'};
  const update=async patch=>{await post('preferences',patch);await show();};
  return [...head('Automation','Worker heartbeat · '+(when(w.heartbeat.at)||'Waiting for worker')),
    h('div',{class:'bar'},chip(p.paused?'Paused':'Available',p.paused?'orange':'green'),saveButton(p.paused?'Resume':'Pause all',()=>update({paused:!p.paused}))),
    table([{label:'Operation',get:r=>names[r.name]}, {label:'Schedule',get:r=>r.enabled?'Enabled':'Disabled'},
      {label:'Last result',get:r=>r.last?.status||'No runs'}, {label:'Progress / error',get:r=>r.last?.counts?JSON.stringify(r.last.counts).slice(0,200):'—'}, {label:'Last success',get:r=>when(r.last_success)||'—'},
      {label:'Next due',get:r=>when(r.due)||'—'},
      {label:'Control',get:r=>saveButton(r.enabled?'Disable':'Enable',()=>update({enabled:r.enabled?p.enabled.filter(x=>x!==r.name):[...p.enabled,r.name]}))}],w.operations)];
}
async function countriesPage() {
  const [w,d,work]=await Promise.all([api('workspace'),api('overview'),api('country-work')]), disabled=w.preferences.disabled_countries;
  const counts=new Map((d.countries||[]).map(r=>[r.key,r]));
  return [h('h1',{},'Countries'),table([{label:'Country',get:c=>country(c)},
    {label:'Contactable',get:c=>d.pending?'Calculating':num(counts.get(c)?.total)},
    {label:'Email',get:c=>d.pending?'Calculating':num(counts.get(c)?.email)},
    {label:'Phone',get:c=>d.pending?'Calculating':num(counts.get(c)?.phone)},
    {label:'Pending drafts',get:c=>num(work.outreach[c]?.drafts)}, {label:'Contacted',get:c=>num(work.outreach[c]?.contacted)}, {label:'Eligible',get:c=>num(work.remaining[c])},
    {label:'Daily rotation',get:c=>saveButton(disabled.includes(c)?'Enable':'Disable',async()=>{
      await post('preferences',{disabled_countries:disabled.includes(c)?disabled.filter(x=>x!==c):[...disabled,c]});await show();
    })}],w.countries)];
}
async function accountsPage() {
  const boxes=await api('accounts');
  return [...head('Email Accounts','Each mailbox owns its drafts and authorization.'),...boxes.map(b=>{
    const fields=[['email','Email','email'],['label','Display name','text'],['draft_limit','Daily drafts','number'],['inventory_limit','Maximum drafts','number'],['operating_limit','Daily operating budget','number']].map(([key,label,type])=>({key,type,...inputField(label,b[key],type)}));
    const enabled=h('input',{type:'checkbox',checked:b.enabled});
    const provider=h('select',{},['gmail','imap'].map(v=>h('option',{value:v,selected:b.provider===v},v==='gmail'?'Google OAuth':'TLS IMAP')));
    return h('section',{class:'card gap'},h('h2',{},b.label||'Mailbox '+b.slot),
      h('p',{},chip(b.authorized?'Authorization configured':'Awaiting authorization',b.authorized?'green':'gray'),' · '+num(b.pending)+' pending · '+num(b.sent)+' sent · '+num(b.capacity)+' capacity'),
      h('div',{class:'filters'},fields.map(x=>x.el),h('label',{class:'f'},'Provider',provider),h('label',{},enabled,' Enabled')),
      saveButton('Save mailbox',async()=>{const value=Object.fromEntries(fields.map(x=>[x.key,x.type==='number'?Number(x.input.value):x.input.value]));await post('accounts/'+b.slot,{...value,enabled:enabled.checked,provider:provider.value});await show();}),
      b.provider==='imap' && h('small',{},'Use the private secrets/imap-'+b.slot+'.json connection file.'),
      b.email && b.provider==='gmail' && saveButton('Connect Google account',async()=>{const r=await post('accounts/'+b.slot+'/connect');location.assign(r.url);}));
  })];
}
async function settingsPage() {
  const w=await api('workspace'),p=w.preferences, profile=w.profile;
  const fields=[['email_goal','Daily email goal'],['phone_goal','Daily phone goal'],['collection_days','Collection interval (days)']].map(([key,label])=>({key,...inputField(label,p[key],'number')}));
  const providers=inputField('Confirmed free-tier providers in priority order',p.free_providers.join(', '));
  const info=['company','website','behance','fiverr','price'].map(key=>({key,...inputField(key[0].toUpperCase()+key.slice(1),profile[key],key==='price'?'number':'text')}));
  const services=Object.entries(profile.services).map(([key,values])=>{const input=h('textarea',{rows:3});input.value=values.join('\n');return {key,input,el:h('label',{class:'f'},key,input)};});
  return [h('h1',{},'Settings'),h('div',{class:'bar'},saveButton('Refresh database statistics',()=>post('statistics'))),h('section',{class:'card gap'},h('h2',{},'Workload and providers'),h('div',{class:'filters'},fields.map(x=>x.el),providers.el),
    h('p',{class:'muted'},'Use groq, gemini or openrouter only after confirming free billing for that account.'),
    saveButton('Save workload',async()=>post('preferences',{...Object.fromEntries(fields.map(x=>[x.key,Number(x.input.value)])),free_providers:providers.input.value.split(',').map(x=>x.trim()).filter(Boolean)}))),
    h('section',{class:'card gap'},h('h2',{},'Company and service catalog'),h('div',{class:'filters'},info.map(x=>x.el)),
    h('details',{},h('summary',{},'Edit service descriptions'),h('div',{class:'filters'},services.map(x=>x.el))),
    saveButton('Save company settings',async()=>post('profile',{...Object.fromEntries(info.map(x=>[x.key,x.key==='price'?Number(x.input.value):x.input.value])),services:Object.fromEntries(services.map(x=>[x.key,x.input.value.split('\n').filter(Boolean)]))})))];
}
const leadScopes = {'no-site':{website:'no_site'},broken:{website:'broken'},outdated:{website:'outdated'},working:{website:'working'},phone:{phone:'yes',queue:'phone'},deleted:{queue:'deleted'}};
const routeTitle = key=>document.querySelector('#nav a[href="#'+key+'"]')?.textContent || 'All Leads';
const PAGES = {overview:overviewPage, leads:leadsPage, optouts:optoutsPage,
  countries:countriesPage, accounts:accountsPage, automation:automationPage, settings:settingsPage};
for(const key of Object.keys(leadScopes)) PAGES[key]=leadsPage;
for(const key of ['drafts','sent','prepared','contacted','replies']) PAGES[key]=params=>activityPage(key,params);
PAGES.deleted=recyclePage;
let request = 0;
let current = null;
async function show() {
  const mine = ++request;
  const [name, query] = location.hash.slice(1).split('?');
  const key = PAGES[name] ? name : 'overview';
  $('mobile-nav').value='#'+key;
  if(query!==undefined) routeQueries[key]=query;
  const effective=query ?? routeQueries[key] ?? '';
  const focusedSearch=document.activeElement?.matches('input[type=search]');
  clearTimeout(debounce); closePanel(); tip.hidden = true;
  for (const a of document.querySelectorAll('#nav a')) a.hash === '#' + key ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current');
  if (key !== current && !main.childElementCount) main.replaceChildren(h('p', { class: 'muted' }, 'Loading…'));
  try {
    if (key!=='overview') opts ??= await api('options');
    const kids = await PAGES[key](new URLSearchParams(effective));
    if (mine !== request) return;
    main.replaceChildren(...kids.flat(Infinity).filter(Boolean));
    if (key !== current) scrollTo(0, 0);
    if (focusedSearch && key === current) {const input=main.querySelector('input[type=search]');if(input){input.focus();input.setSelectionRange(input.value.length,input.value.length);}}
    current = key;
  } catch (e) { if (mine === request) main.replaceChildren(h('p', { class: 'err' }, e.message), h('button', { class: 'btn', onclick: show }, 'Try again')); }
}
const mobileNav=$('mobile-nav');
for(const label of document.querySelectorAll('#nav strong')){
  const group=h('optgroup',{label:label.textContent});let link=label.nextElementSibling;
  while(link && link.tagName==='A') {group.append(h('option',{value:link.hash},link.textContent));link=link.nextElementSibling;}
  mobileNav.append(group);
}
mobileNav.addEventListener('change',()=>{location.hash=mobileNav.value;});
setInterval(()=>{if(!document.hidden && ['overview','deleted','drafts','sent','prepared','contacted','phone','leads','no-site','broken','outdated','working'].includes(current) && panel.hidden && !main.contains(document.activeElement)){pageCache.clear();show();}},30000);
addEventListener('hashchange', show);
show();
