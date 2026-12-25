// Trang duyệt briefing (static/briefings.html). Cần js/common.js nạp trước.
function notify(msg) {
  const t = $('toast');
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(notify.timer);
  notify.timer = setTimeout(() => { t.hidden = true; }, 5000);
}
// Hộp thoại xác nhận: trả null khi huỷ (Esc, nút Huỷ), còn lại trả nội dung ô nhập ('' nếu không có ô nhập)
function ask({ title, text = '', input = null, ok, danger = false }) {
  const d = $('ask');
  $('askTitle').textContent = title;
  $('askText').textContent = text;
  $('askText').hidden = !text;
  $('askInput').hidden = input === null;
  $('askInput').value = input ?? '';
  $('askOk').textContent = ok;
  $('askOk').className = danger ? 'danger' : 'primary';
  d.returnValue = '';
  d.showModal();
  (input === null ? $('askOk') : $('askInput')).focus();
  return new Promise((resolve) => d.addEventListener('close',
    () => resolve(d.returnValue === 'ok' ? $('askInput').value.trim() : null), { once: true }));
}
let token = savedToken();
$('token').value = token;
const tempo = (traceId) => GRAFANA + '/explore?left=' + encodeURIComponent(JSON.stringify(
  { datasource: 'tempo', queries: [{ refId: 'A', queryType: 'traceql', query: traceId }] }));

let all = [], tab = 'pending', current = null, detail = null;
const TABS = { pending: ['Chờ duyệt', ['pending', 'executing']], approved: ['Đã duyệt', ['approved', 'approved_with_errors']],
               rejected: ['Từ chối', ['rejected']] };
const STATUS = { pending: ['Chờ duyệt', 'warn'], executing: ['Đang xử lý', 'warn'], approved: ['Đã duyệt', 'ok'],
                 approved_with_errors: ['Đã duyệt, có lỗi', 'bad'], rejected: ['Đã từ chối', 'bad'] };
const AI = { approve: ['ổn để gửi', 'ổn', 'ok'], needs_edit: ['cần sửa trước khi gửi', 'cần sửa', 'warn'],
             reject: ['nên từ chối', 'nên từ chối', 'bad'] };
const RUN = { running: 'warn', done: 'ok', failed: 'bad' };
const INTERNAL = { 'CRM nội bộ': 'crm', 'Google Calendar': 'calendar', 'Email của khách': 'email', 'Knowledge Base': 'kb' };  // nhãn của agents/briefing.py

function saveToken() {
  token = $('token').value.trim();
  try { localStorage.setItem('approvalToken', token); } catch (e) {}
  $('settings').open = false;
  refresh();
}
async function api(path, opts = {}) {
  const res = await fetch(path, { ...opts, headers: { 'Content-Type': 'application/json', 'X-Approval-Token': token, ...(opts.headers || {}) } });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail || res.statusText);
  return body;
}
// Tải file bằng header thay vì ?token= (URL bị ghi vào access log và trace)
async function download(id, fmt) {
  const res = await fetch(`/api/approvals/${id}/file/${fmt}`, { headers: { 'X-Approval-Token': token } });
  if (!res.ok) return notify('Không tải được file: ' + res.status);
  const a = document.createElement('a');
  a.href = URL.createObjectURL(await res.blob());
  a.download = `briefing_${id}.${fmt}`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

const pad = (n) => String(n).padStart(2, '0');
const dm = (d) => `${pad(d.getDate())}/${pad(d.getMonth() + 1)}`;
const day = (iso) => { const d = new Date(iso + 'T00:00'); return iso && !isNaN(d) ? d : null; };
function stamp(s, withTime) {
  const d = new Date(s);
  return isNaN(d) ? '' : dm(d) + (withTime || d.toDateString() === new Date().toDateString() ? ` ${pad(d.getHours())}:${pad(d.getMinutes())}` : '');
}
const hours = (m) => m.start ? m.start + (m.end ? '–' + m.end : '') : '';
function meetLine(m) {
  if (!m) return '';  // briefing tạo trước khi lưu lịch họp có cấu trúc
  const d = day(m.date);
  return d ? `${m.on_calendar ? 'Họp' : 'Đề xuất họp'} ${dm(d)} · ${hours(m) || 'chưa có giờ'}` : 'Chưa có lịch họp';
}

// Vấn đề của Approval Agent + cờ do code phát hiện, chia theo mức. Bản cũ lưu chuỗi không có mức: coi là "check".
function grade(p) {
  const g = { block: [], check: [], note: [], legacy: p.review.issues.some((i) => typeof i === 'string') };
  const add = (x, auto) => {
    const i = typeof x === 'string' ? { severity: 'check', text: x } : x;
    (g[i.severity] || g.check).push({ ...i, auto });
  };
  p.review.issues.forEach((x) => add(x, false));
  p.flags.forEach((x) => add(x, true));
  return g;
}

function renderList() {
  const q = $('q').value.trim().toLowerCase();
  const inTab = (a, t) => TABS[t][1].includes(a.status);
  $('tabs').innerHTML = Object.entries(TABS).map(([k, [label]]) =>
    `<button class="${k === tab ? 'on' : ''}" onclick="tab = '${k}'; renderList()">${label} <span class="count">${all.filter((a) => inTab(a, k)).length}</span></button>`).join('');
  if (!token) return;
  // Gộp các briefing cùng công ty (khóa domain); all đã xếp id giảm dần nên phần tử đầu là bản mới nhất
  const groups = new Map();
  for (const a of all) {
    const hay = [a.company, a.domain, a.payload.from_email, a.payload.lead?.sender_name].join(' ').toLowerCase();
    if (inTab(a, tab) && (!q || hay.includes(q))) groups.set(a.domain, [...(groups.get(a.domain) || []), a]);
  }
  const date = (g) => g[0].payload.meeting?.date || '9999';  // chưa có ngày họp xuống cuối
  const rows = [...groups.values()].sort((x, y) => date(x).localeCompare(date(y)) || y[0].id - x[0].id);
  $('list').innerHTML = rows.map((g) => {
    const a = g[0], p = a.payload, n = grade(p), [, short, cls] = AI[p.review.recommendation] || ['', p.review.recommendation, ''];
    const tags = !n.legacy && n.block.length + n.check.length
      ? [n.block.length && `<span class="bad">${n.block.length} chặn gửi</span>`,
         n.check.length && `<span class="warn">${n.check.length} cần kiểm</span>`].filter(Boolean).join(' · ')
      : `<span class="${cls}">AI: ${esc(short)}</span>`;
    return `<button class="item ${g.some((x) => x.id === current) ? 'on' : ''}" data-id="${a.id}" onclick="show(${a.id})">
      <span class="top"><span>${esc(a.company)}${g.length > 1 ? ` <span class="dup">×${g.length}</span>` : ''}</span><time>${stamp(a.created_at)}</time></span>
      <span class="flags">${tags}</span><span class="sub">${esc(meetLine(p.meeting))}</span></button>`;
  }).join('') || '<p class="muted">Không có briefing.</p>';
}

async function refresh() {
  if (!token) { $('settings').open = true; return; }
  try {
    ({ approvals: all } = await api('/api/approvals'));
    renderList();
    const first = $('list').querySelector('.item');
    if (current === null && first) show(+first.dataset.id);
    if ($('runMenu').open) loadRuns();
  } catch (e) {
    $('list').innerHTML = `<p class="bad">${esc(e.message)}</p>`;
  }
}

async function loadRuns() {
  try {
    const { runs } = await api('/api/runs');
    $('runs').innerHTML = runs.slice(0, 6).map((r) => {
      const s = r.summary || {}, out = s.outcomes || [], err = out.find((o) => o.status === 'error');
      const count = out.reduce((m, o) => (m[o.status] = (m[o.status] || 0) + 1, m), {});
      return `<div class="run">${LOCAL ? `<a href="${tempo(r.trace_id)}" target="_blank" rel="noopener">${esc(r.id.slice(0, 8))}</a>` : esc(r.id.slice(0, 8))}
        <span class="${RUN[r.status] || ''}">${esc(r.status)}</span> · ${esc(r.trigger)} · ${stamp(r.started_at, true)}${s.duration_s ? ' · ' + s.duration_s + 's' : ''}
        <div>${Object.entries(count).map(([k, v]) => `${esc(k)}: ${v}`).join(', ')}</div>
        ${err ? `<div class="bad">${esc(err.reason)}</div>` : ''}</div>`;
    }).join('') || 'Chưa có lượt chạy.';
  } catch (e) { $('runs').textContent = e.message; }
}

async function startRun(source) {
  try {
    await api('/api/run', { method: 'POST', body: JSON.stringify({ source, force: $('force').checked }) });
    loadRuns();  // danh sách lượt chạy và briefing tự cập nhật mỗi 5 giây
  } catch (e) { notify(e.message); }
}

const STEP_ICON = { ok: '<path d="M5 12l5 5 9-10"/>', warn: '<path d="M12 6v8M12 18.5h.01"/>',
                    bad: '<path d="M7 7l10 10M17 7L7 17"/>', muted: '<path d="M7 12h10"/>' };
const stepIcon = (cls) => `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${STEP_ICON[cls] || STEP_ICON.muted}</svg>`;
const step = (name, cls, note) =>
  `<span class="step ${cls}">${stepIcon(cls)}${name}${note ? ` <span class="note">${esc(note)}</span>` : ''}</span>`;

function pipeline(a) {
  const p = a.payload, m = p.meeting;
  const cal = !m ? ['ok', ''] : m.conflicts.length ? ['bad', 'trùng lịch'] : m.on_calendar ? ['ok', 'đã có lịch']
    : day(m.date) ? ['warn', m.start ? 'chưa lên lịch' : 'chưa có giờ'] : ['muted', 'chưa có lịch'];
  const [, rec, recCls] = AI[p.review.recommendation] || ['', p.review.recommendation, ''];
  const steps = [
    ['Email', 'ok', ''],
    ['Web Research', p.fetched_url_count ? 'ok' : 'warn', p.fetched_url_count ? `${p.fetched_url_count} URL` : 'không lấy được URL'],
    ['Company Info', 'ok', !p.crm_status ? '' : p.crm_status === 'new' ? 'lead mới' : 'CRM: ' + p.crm_status],
    ['Calendar', ...cal],
    ['Report', p.removed_sources ? 'warn' : 'ok', p.removed_sources ? `loại ${p.removed_sources} nguồn bịa` : ''],
    ['Approval', recCls, rec],
  ];
  return `<div class="steps" role="group" aria-label="Pipeline">
    ${steps.map(([name, cls, note]) => step(name, cls, note)).join('<span class="sep" aria-hidden="true"></span>')}
    <span class="end">
      ${p.injected === undefined ? '' : step('Security', p.injected ? 'bad' : 'ok', p.injected ? 'có câu ra lệnh cho AI' : 'sạch')}
      ${LOCAL && a.trace_id ? `<a href="${tempo(a.trace_id)}" target="_blank" rel="noopener">Trace ${esc(a.run_id.slice(0, 8))} ↗</a>` : ''}
    </span></div>`;
}

function senderCard(a) {
  const p = a.payload, l = p.lead, freeMail = p.free_mail ?? !a.domain.includes('.');  // bản cũ: khóa không có dấu chấm = slug tên
  return `<section class="card"><p class="label">Người gửi và yêu cầu</p><dl class="sender">
    <dt>Người gửi</dt><dd>${l.sender_title ? esc(`${l.sender_name} · ${l.sender_title}`)
      : `<mark class="doubt">${esc(l.sender_name)} · chưa rõ chức danh</mark>`}</dd>
    <dt>Email</dt><dd>${esc(p.from_email)}${freeMail ? ' <span class="bad small">hộp thư cá nhân</span>' : ''}</dd>
    <dt>Tiêu đề</dt><dd>${esc(p.email_subject)}</dd>
    <dt>Nhu cầu</dt><dd>${esc(l.intent)}</dd>
    ${l.attachments_summary ? `<dt>File đính kèm</dt><dd>${esc(l.attachments_summary)}</dd>` : ''}</dl>
    ${p.email_body != null ? `<details class="mail"><summary class="btn">✉ Xem email gốc ▾</summary><pre>${esc(p.email_body)}</pre>
      ${p.attachments?.length ? `<p class="muted small">Đính kèm: ${esc(p.attachments.join(', '))}</p>` : ''}</details>`
      : '<p class="muted small">Briefing tạo trước khi hệ thống lưu email gốc, nên không xem lại được.</p>'}</section>`;
}

function meetingCard(p) {
  const m = p.meeting, d = m && day(m.date);
  if (!m) return `<section class="card"><p class="label">Cuộc họp</p><p class="muted">${esc(p.briefing.meeting || 'Chưa có lịch họp.')}</p></section>`;
  const status = [hours(m) || 'Chưa có giờ', m.format || 'chưa rõ hình thức', m.on_calendar ? 'đã có trên lịch' : 'chưa lên lịch'];
  return `<section class="card"><p class="label">Cuộc họp</p>
    <h3>${d ? `${d.toLocaleDateString('vi-VN', { weekday: 'long' })}, ${dm(d)}/${d.getFullYear()}` : 'Chưa có lịch họp'}</h3>
    ${d ? `<p class="${m.on_calendar && m.start ? 'ok' : 'warn'}">${esc(status.join(' · '))}</p>` : ''}
    ${m.notes ? `<p class="muted small">${esc(m.notes)}</p>` : ''}
    ${m.conflicts.length ? `<ul class="bad small">${m.conflicts.map((c) => `<li>Trùng lịch: ${esc(c)}</li>`).join('')}</ul>` : ''}</section>`;
}

function issueCards(g) {
  const card = (sev, title, cls) => g[sev].length ? `<section class="card c-${cls}"><h3 class="${cls}">${title} · ${g[sev].length}</h3>
    <ul>${g[sev].map((i) => `<li>${esc(i.text)}${i.auto ? ' <span class="tag muted">tự động</span>' : ''}</li>`).join('')}</ul></section>` : '';
  return card('block', 'Chặn gửi', 'bad') + card('check', 'Cần kiểm tra', 'warn') + card('note', 'Ghi chú', 'muted')
    || '<section class="card"><h3 class="ok">Không phát hiện vấn đề</h3></section>';
}

// Duyệt có lỗi, hoặc app tắt giữa lúc duyệt hơn 1 giờ (khớp _STALE ở app_db.py): cho làm lại phần chưa xong
const canRetry = (a) => a.status === 'approved_with_errors'
  || (a.status === 'executing' && Date.now() - new Date(a.decided_at) > 3600e3);
function actionBar(a, g, rv) {
  const done = (k) => a.result?.[k] && !a.result[k].error, retry = a.status !== 'pending';
  const send = !done('send_email') && (retry ? !!a.result?.send_email : !g.block.length && rv.recommendation !== 'reject');
  const kb = !(done('save_kb') && done('remember')) && (!retry || !!a.result?.save_kb);
  return `<footer class="actions">
    <label><input type="checkbox" id="send" ${send ? 'checked' : ''} onchange="approveLabel()"> Gửi email cho team</label>
    <label><input type="checkbox" id="kb" ${kb ? 'checked' : ''} onchange="approveLabel()"> Lưu Knowledge Base</label>
    <input id="note" placeholder="Ghi chú cho team (tuỳ chọn)" aria-label="Ghi chú cho team">
    <button id="editBtn" onclick="toggleEdit()">Sửa</button>
    ${retry ? '' : `<button class="danger" onclick="decideItem('reject')">Từ chối…</button>`}
    <button class="primary" id="approveBtn" onclick="decideItem('approve')"></button></footer>`;
}
function approveLabel() {
  const s = $('send').checked, k = $('kb').checked;
  $('approveBtn').textContent = 'Duyệt' + (s && k ? ', gửi email và lưu KB' : s ? ' và gửi email' : k ? ' và lưu KB' : '');
}

function resultBar(a) {
  const [label, cls] = STATUS[a.status] || [a.status, ''], r = a.result || {};
  const parts = Object.entries({ export: 'Xuất file', send_email: 'Email cho team', save_kb: 'Knowledge Base', remember: 'Memory' })
    .filter(([k]) => r[k]).map(([k, name]) => `${name}: ${r[k].error
      ? `<span class="bad">lỗi: ${esc(String(r[k].error).slice(0, 120))}</span>` : '<span class="ok">xong</span>'}`);
  if (r.edited) parts.push('đã sửa trước khi duyệt');
  if (a.reviewer_note) parts.push('ghi chú: ' + esc(a.reviewer_note));
  return `<footer class="actions"><span class="${cls}">${label}${a.decided_at ? ' ' + stamp(a.decided_at, true) : ''}</span>
    <span class="muted">${parts.join(' · ')}</span></footer>`;
}

async function show(id) {
  current = id;
  renderList();
  const a = await api('/api/approvals/' + id);
  if (current !== id) return;  // đã bấm sang briefing khác trong lúc chờ
  detail = a;
  const p = a.payload, rv = p.review, g = grade(p), [stLabel, stCls] = STATUS[a.status] || [a.status, ''];
  const [aiLong, , aiCls] = AI[rv.recommendation] || [rv.recommendation, '', ''];
  const files = Object.keys(p.files || {}).map((f) =>
    `<a href="#" onclick="download(${id}, '${esc(f)}'); return false;">${esc(f.toUpperCase())}</a>`).join(' ');
  const others = all.filter((x) => x.domain === a.domain && x.id !== id)
    .map((x) => `<a href="#" onclick="show(${x.id}); return false;">#${x.id}</a>`).join(' ');
  $('main').innerHTML = `<div class="detail">
    <div class="title"><h2>${esc(a.company)}</h2><span class="pill ${stCls}">${stLabel}</span>
      <span class="ai ${aiCls}" title="${esc(rv.summary)}">AI: ${esc(aiLong)}</span></div>
    <p class="meta">#${id} · nhận ${stamp(a.created_at, true)} · từ ${esc(p.from_email)} · ${p.sources.length} nguồn dùng / ${p.fetched_url_count} URL đã lấy
      ${files ? ' · tải ' + files : ''}${others ? ' · bản khác: ' + others : ''}</p>
    ${pipeline(a)}
    <div class="cols"><div>${senderCard(a)}<div id="preview" class="doc"></div><textarea id="editor" hidden>${esc(p.markdown)}</textarea></div>
      <div>${meetingCard(p)}${issueCards(g)}</div></div></div>
    ${a.status === 'pending' ? '' : resultBar(a)}${a.status === 'pending' || canRetry(a) ? actionBar(a, g, rv) : ''}`;
  if ($('approveBtn')) approveLabel();
  renderPreview();
}

const shortUrl = (href) => {
  try {
    const u = new URL(href), s = u.hostname.replace(/^www\./, '') + u.pathname.replace(/\/$/, '');
    return s.length > 48 ? s.slice(0, 47) + '…' : s;
  } catch (e) { return href; }
};

// Gạch chân lượn sóng cụm từ mà một vấn đề nói tới (lần xuất hiện đầu tiên), di chuột để xem vấn đề
function underline(root, quote, title, sev) {
  const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n; (n = walk.nextNode());) {
    const i = n.data.indexOf(quote);
    if (i < 0) continue;
    const range = document.createRange(), mark = document.createElement('mark');
    range.setStart(n, i);
    range.setEnd(n, i + quote.length);
    mark.className = 'doubt ' + sev;
    mark.title = title;
    range.surroundContents(mark);
    return;
  }
}

// Bản xem của markdown sẽ gửi: chú thích [n] và nhãn nội bộ thành chip, nguồn có nhãn của Approval Agent.
// Thay chuỗi trước DOMPurify để mọi thứ vẫn qua sanitize (nội dung có phần lấy từ email/web).
function renderPreview() {
  const box = $('preview'), p = detail.payload, g = grade(p);
  box.innerHTML = DOMPurify.sanitize(marked.parse($('editor').value || '')
    .replace(/\[(\d+)\]/g, '<a class="ref" href="#src-$1">$1</a>')
    .replace(/\((CRM nội bộ|Google Calendar|Email của khách|Knowledge Base)\)/g, (_, k) => `<span class="tag">${INTERNAL[k]}</span>`)
    .replace(/<em>\(chưa xác minh\)<\/em>/g, '<span class="tag warn">chưa xác minh</span>'));
  const h1 = box.querySelector('h1');  // tiêu đề + thông tin người gửi đã có ở thẻ "Người gửi và yêu cầu"
  if (h1) { if (h1.nextElementSibling?.tagName === 'UL') h1.nextElementSibling.remove(); h1.remove(); }
  const notes = Object.fromEntries((p.review.sources || []).map((s) => [s.n, s]));
  const srcHead = [...box.querySelectorAll('h2')].find((h) => h.textContent.trim() === 'Nguồn');
  srcHead?.nextElementSibling?.querySelectorAll(':scope > li').forEach((li, i) => {
    li.id = 'src-' + (i + 1);
    const link = li.querySelector('a'), s = notes[i + 1];
    if (link) link.textContent = shortUrl(link.href);
    if (s) {
      const span = document.createElement('span');
      span.className = s.doubtful ? 'bad' : '';
      span.textContent = ' · ' + s.label;
      li.append(span);
    }
  });
  box.querySelectorAll('a[href^="http"]').forEach((a) => { a.target = '_blank'; a.rel = 'noopener noreferrer'; });
  for (const sev of ['block', 'check', 'note']) {
    for (const i of g[sev]) if (i.quote?.trim().length > 3) underline(box, i.quote.trim(), i.text, sev);
  }
}

function toggleEdit() {
  const ed = $('editor'), editing = ed.hidden;
  ed.hidden = !editing;
  $('preview').hidden = editing;
  $('editBtn').textContent = editing ? 'Xem trước' : 'Sửa';
  if (!editing) renderPreview();
}

async function decideItem(decision) {
  const send = $('send').checked, blocks = grade(detail.payload).block.length;
  let note = $('note').value.trim();
  if (decision === 'reject') {
    const reason = await ask({ title: `Từ chối briefing ${detail.company}?`, text: 'Lý do được lưu cùng quyết định.',
                               input: note, ok: 'Từ chối', danger: true });
    if (reason === null) return;
    note = reason;
  } else if (await ask(send && blocks
      ? { title: `Còn ${blocks} vấn đề chặn gửi`, text: 'Vẫn duyệt và gửi email cho team?', ok: 'Vẫn duyệt và gửi', danger: true }
      : { title: $('approveBtn').textContent + '?', text: detail.company, ok: 'Duyệt' }) === null) return;
  document.querySelectorAll('footer.actions button').forEach((b) => b.disabled = true);
  try {
    await api(`/api/approvals/${current}/decision`, { method: 'POST', body: JSON.stringify({
      decision, send_email: send, save_kb: $('kb').checked, markdown: $('editor').value, note }) });
  } catch (e) { notify(e.message); }
  await refresh();
  show(current);
}

renderList();
refresh();
setInterval(refresh, 5000);
