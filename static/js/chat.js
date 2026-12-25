// Trang chat (static/index.html). Cần js/common.js nạp trước.
// Ngẫu nhiên thật: lịch sử chat lưu ở server theo session_id, đoán được id là đọc được ngữ cảnh người khác
const SESSION_ID = [...crypto.getRandomValues(new Uint8Array(16))].map(b => b.toString(16).padStart(2, '0')).join('');
const API = '';

const ICON_COPY = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h8"/></svg>';
const ICON_DONE = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12l5 5 9-10"/></svg>';

// Menu chọn model kiểu Gemini. "Tự động" (id rỗng) = để server dùng model mặc định của chat;
// các mục còn lại lấy từ CHAT_MODELS. Chỉ hiện khi có từ 2 model; nhớ lựa chọn trong trình duyệt.
let chatModel = '';
let modelOptions = [];

async function loadModels() {
    const { default: def, models } = await (await fetch(API + '/api/chat/models')).json();
    const defLabel = models.find(m => m.id === def)?.label || def;
    modelOptions = [{ id: '', label: 'Tự động', description: 'Model mặc định · ' + defLabel }, ...models];
    try { chatModel = localStorage.getItem('chatModel') || ''; } catch (e) {}
    if (!modelOptions.some(m => m.id === chatModel)) chatModel = '';
    renderModelMenu();
    $('modelPicker').hidden = models.length < 2;
}

function renderModelMenu() {
    $('modelLabel').textContent = modelOptions.find(m => m.id === chatModel).label;
    $('modelMenu').innerHTML = modelOptions.map(m => `
        <button type="button" class="model-item" role="option" aria-selected="${m.id === chatModel}" data-id="${esc(m.id)}">
            <span class="check" aria-hidden="true">✓</span>
            <span class="title">${esc(m.label)}</span>
            <span class="desc">${esc(m.description)}</span>
        </button>`).join('');
}

function toggleModelMenu(open) {
    const menu = $('modelMenu');
    const show = open ?? menu.hidden;
    menu.hidden = !show;
    $('modelBtn').setAttribute('aria-expanded', String(show));
    if (show) menu.querySelector('[aria-selected="true"]')?.focus();
}

$('modelMenu').addEventListener('click', (e) => {
    const item = e.target.closest('.model-item');
    if (!item) return;
    chatModel = item.dataset.id;
    try { localStorage.setItem('chatModel', chatModel); } catch (err) {}
    renderModelMenu();
    toggleModelMenu(false);
    $('input').focus();
});
// Bấm ra ngoài hoặc Esc thì đóng menu
document.addEventListener('click', (e) => {
    if (!e.target.closest('.model-picker')) toggleModelMenu(false);
    if (!e.target.closest('.add-picker')) toggleAddMenu(false);
});
document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    toggleModelMenu(false);
    if (!$('addMenu').hidden) { toggleAddMenu(false); $('addBtn').focus(); }
});
loadModels();

// Tệp đã chọn nhưng chưa gửi; chỉ tải lên server khi bấm gửi, nên bỏ tệp là xong, không cần xóa ở server
let pendingFiles = [];
const MAX_FILE_MB = 10;

function toggleAddMenu(open) {
    const menu = $('addMenu');
    const show = open ?? menu.hidden;
    menu.hidden = !show;
    $('addBtn').setAttribute('aria-expanded', String(show));
    if (show) menu.querySelector('button').focus();
}

function showFileError(text) {
    $('fileError').textContent = text;
    $('fileError').hidden = !text;
}

function renderFiles() {
    $('files').hidden = !pendingFiles.length;
    $('files').innerHTML = pendingFiles.map((f, i) => `
        <div class="file-chip"><span title="${esc(f.name)}">${esc(f.name)}</span>
            <button type="button" class="icon-btn" data-i="${i}" aria-label="Bỏ tệp ${esc(f.name)}">✕</button></div>`).join('');
}

function addFiles(list) {
    const types = $('fileInput').accept.split(',');
    const errors = [];
    for (const f of list) {
        if (!types.some(t => f.name.toLowerCase().endsWith(t))) errors.push(`${f.name}: chưa hỗ trợ loại tệp này`);
        else if (f.size > MAX_FILE_MB * 1024 * 1024) errors.push(`${f.name}: lớn hơn ${MAX_FILE_MB} MB`);
        else pendingFiles = [...pendingFiles.filter(p => p.name !== f.name), f];
    }
    showFileError(errors.join(' · '));
    renderFiles();
    $('input').focus();
}

$('fileInput').addEventListener('change', (e) => { addFiles([...e.target.files]); e.target.value = ''; });
$('files').addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b || $('sendBtn').disabled) return;
    pendingFiles.splice(b.dataset.i, 1);
    showFileError('');
    renderFiles();
});
// Chặn cả trang: thả trượt ra ngoài ô nhập thì trình duyệt sẽ mở tệp và mất cuộc trò chuyện
document.addEventListener('dragover', (e) => { e.preventDefault(); document.querySelector('.composer-box').classList.add('dragging'); });
document.addEventListener('dragleave', (e) => { if (!e.relatedTarget) document.querySelector('.composer-box').classList.remove('dragging'); });
document.addEventListener('drop', (e) => {
    e.preventDefault();
    document.querySelector('.composer-box').classList.remove('dragging');
    if (e.dataTransfer.files.length && !$('sendBtn').disabled) addFiles([...e.dataTransfer.files]);
});

// Tải lần lượt; tệp xong thì rời pendingFiles, nên lỗi giữa chừng rồi gửi lại không tải trùng. Trả các lưu ý cho người dùng.
async function uploadFiles() {
    const notes = [];
    while (pendingFiles.length) {
        const f = pendingFiles[0];
        const res = await fetch(API + '/api/upload', {
            method: 'POST',
            headers: { 'Content-Type': 'application/octet-stream', 'X-Session-Id': SESSION_ID, 'X-Filename': encodeURIComponent(f.name) },
            body: f
        });
        const data = await res.json();
        if (!res.ok) throw new Error(`${f.name}: ${typeof data.detail === 'string' ? data.detail : 'không tải lên được'}`);
        if (data.truncated) notes.push(`${f.name} dài, agent chỉ đọc phần đầu`);
        if (data.flagged) notes.push(`${f.name} có câu giống lệnh dành cho AI, hãy kiểm tra kỹ câu trả lời`);
        pendingFiles.shift();
        renderFiles();
    }
    return notes;
}

// Gợi ý ở màn hình trống: điền sẵn câu hỏi để người dùng viết nốt
document.querySelector('.suggest').addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    const input = $('input');
    input.value = b.dataset.prompt;
    autoResize(input);
    input.focus();
    input.setSelectionRange(input.value.length, input.value.length);
});

function autoResize(el) {
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 200) + 'px';
}

function scrollDown() { $('chat').scrollTop = $('chat').scrollHeight; }

// Câu trả lời có nội dung lấy từ web/email: markdown qua DOMPurify, link mở tab mới
function renderMarkdown(text) {
    const box = document.createElement('div');
    box.className = 'md';
    box.innerHTML = DOMPurify.sanitize(marked.parse(text || ''));
    box.querySelectorAll('a[href]').forEach(a => { a.target = '_blank'; a.rel = 'noopener noreferrer'; });
    return box;
}

function addUserMessage(text, files = []) {
    document.body.classList.remove('empty');
    const div = document.createElement('div');
    div.className = 'msg-user';
    div.textContent = text;
    div.prepend(...files.map(name => Object.assign(document.createElement('span'), { className: 'file-name', textContent: '📎 ' + name })));
    $('thread').appendChild(div);
    scrollDown();
}

function addBotMessage(text, { tools = [], model = '', seconds = null, error = false } = {}) {
    const msg = document.createElement('article');
    msg.className = 'msg-bot' + (error ? ' error' : '');
    if (tools.length) {
        const count = tools.reduce((m, t) => (m[t] = (m[t] || 0) + 1, m), {});
        const line = document.createElement('div');
        line.className = 'tools-line';
        line.innerHTML = `Đã dùng ${tools.length} công cụ · ` + Object.entries(count)
            .map(([t, n]) => `<code>${esc(t)}</code>${n > 1 ? ' ×' + n : ''}`).join(', ');
        msg.appendChild(line);
    }
    msg.appendChild(renderMarkdown(text));
    if (!error) {
        const meta = document.createElement('div');
        meta.className = 'msg-meta';
        meta.innerHTML = `<span>${esc([model, seconds != null && seconds.toLocaleString('vi-VN', { maximumFractionDigits: 1 }) + ' giây'].filter(Boolean).join(' · '))}</span>
            <button type="button" class="icon-btn" aria-label="Sao chép câu trả lời" title="Sao chép">${ICON_COPY}</button>`;
        const copy = meta.querySelector('button');
        copy.onclick = async () => {
            try { await navigator.clipboard.writeText(text); } catch (e) { return; }
            copy.innerHTML = ICON_DONE;
            setTimeout(() => { copy.innerHTML = ICON_COPY; }, 1500);
        };
        msg.appendChild(meta);
    }
    $('thread').appendChild(msg);
    scrollDown();
}

async function sendMessage() {
    const input = $('input');
    const btn = $('sendBtn');
    const names = pendingFiles.map(f => f.name);
    const message = input.value.trim() || (names.length ? 'Tóm tắt tệp vừa tải lên.' : '');
    if (!message || btn.disabled) return;

    btn.disabled = true;
    showFileError(names.length ? 'Đang đọc tệp…' : '');
    try {
        showFileError((await uploadFiles()).join(' · '));
    } catch (err) {  // giữ nguyên câu hỏi và tệp để sửa rồi gửi lại
        showFileError(err.message);
        btn.disabled = false;
        return;
    }
    addUserMessage(message, names);
    input.value = '';
    input.style.height = 'auto';
    const thinking = document.createElement('div');
    thinking.className = 'thinking';
    thinking.textContent = 'Đang tìm hiểu…';
    $('thread').appendChild(thinking);
    scrollDown();
    const t0 = performance.now();

    try {
        const res = await fetch(API + '/api/chat', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ session_id: SESSION_ID, message, model: chatModel || null })
        });
        const data = await res.json();
        const served = modelOptions.find(m => m.id === data.model)?.label || data.model;
        addBotMessage(data.response ?? data.detail, {
            tools: data.tools_used || [], model: served, seconds: (performance.now() - t0) / 1000, error: !res.ok });
    } catch (err) {
        addBotMessage('Không kết nối được tới server: ' + err.message, { error: true });
    } finally {
        thinking.remove();
        btn.disabled = false;
        input.focus();
    }
}

$('greeting').textContent = pickGreeting();

async function clearChat() {
    try {
        await fetch(API + '/api/clear', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ session_id: SESSION_ID })
        });
    } catch(e) {}
    $('thread').innerHTML = '';
    pendingFiles = [];
    renderFiles();
    showFileError('');
    $('greeting').textContent = pickGreeting();
    document.body.classList.add('empty');
    $('input').focus();
}

async function toggleAudit() {
    const panel = $('auditPanel');
    panel.hidden = !panel.hidden;
    if (panel.hidden) return;
    const body = $('auditBody');
    body.textContent = 'Đang tải…';
    try {
        // Audit log chứa nội dung briefing: cần approval token (lưu ở trang /briefings, cùng origin)
        let token = '';
        try { token = localStorage.getItem('approvalToken') || ''; } catch (e) {}
        const res = await fetch(API + '/api/audit?session_id=' + SESSION_ID, { headers: { 'X-Approval-Token': token } });
        if (!res.ok) {
            body.textContent = 'Cần approval token: nhập token ở trang Briefings (nút cài đặt) rồi mở lại.';
            return;
        }
        const data = await res.json();
        if (data.audit_log.length === 0) {
            body.textContent = 'Chưa có lượt gọi tool nào.';
            return;
        }
        body.innerHTML = data.audit_log.slice().reverse().map(entry => `
            <div class="audit-entry">
                <div class="top"><code>${esc(entry.tool)}</code>
                    <span class="${entry.status === 'success' ? 'status-ok' : 'status-fail'}">${esc(entry.status)}</span></div>
                <div>${esc(entry.user_id)} (${esc(entry.role)}) · ${esc(entry.timestamp.split('T')[1]?.split('.')[0] || '')}</div>
                <div>${esc(JSON.stringify(entry.arguments).substring(0, 160))}</div>
            </div>`).join('');
    } catch(e) {
        body.textContent = 'Không tải được nhật ký tool.';
    }
}
