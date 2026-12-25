// Trang chat (static/index.html). Cần js/common.js nạp trước.
// Ngẫu nhiên thật: lịch sử chat lưu ở server theo session_id, đoán được id là đọc được ngữ cảnh người khác
const newSessionId = () => [...crypto.getRandomValues(new Uint8Array(16))].map(b => b.toString(16).padStart(2, '0')).join('');
let SESSION_ID = newSessionId();
let view = 0;  // số thứ tự màn hình đang xem, xem switchChat
const API = '';
const NEED_TOKEN = 'Cần approval token: mở trang Briefings, bấm nút cài đặt để nhập token rồi quay lại đây.';

const ICON_COPY = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h8"/></svg>';
const ICON_THUMB = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 10v12M15 5.9L14 10h5.8a2 2 0 0 1 1.9 2.6l-2.3 8a2 2 0 0 1-1.9 1.4H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.8a2 2 0 0 0 1.8-1.1L12 2a3.1 3.1 0 0 1 3 3.9z"/></svg>';
const ICON_MORE = '<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="19" cy="12" r="1.8"/></svg>';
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
const MAX_FILE_MB = 50;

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
    if (!b) return;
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
    if (e.dataTransfer.files.length) addFiles([...e.dataTransfer.files]);
});

async function uploadFile(session, f) {
    const res = await fetch(API + '/api/upload', {
        method: 'POST',
        headers: { 'Content-Type': 'application/octet-stream', 'X-Session-Id': session, 'X-Approval-Token': savedToken(), 'X-Filename': encodeURIComponent(f.name) },
        body: f
    });
    if (res.status === 401) throw new Error(NEED_TOKEN);
    if (res.ok) return;
    const { detail } = await res.json().catch(() => ({}));
    throw new Error(`${f.name}: ${typeof detail === 'string' ? detail : 'không tải lên được'}`);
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

const nearBottom = () => $('chat').scrollHeight - $('chat').scrollTop - $('chat').clientHeight < 80;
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

// Bấm lại nút đang chọn thì bỏ đánh giá
function bindRating(meta, session, id, rating) {
    const buttons = [...meta.querySelectorAll('.rate')];
    const show = () => buttons.forEach(b => b.setAttribute('aria-pressed', String(Number(b.dataset.rating) === rating)));
    show();
    buttons.forEach(b => b.onclick = async () => {
        const next = Number(b.dataset.rating) === rating ? null : Number(b.dataset.rating);
        buttons.forEach(x => { x.disabled = true; });
        try {
            const res = await fetch(API + '/api/chat/feedback', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ session_id: session, message_id: id, rating: next })
            });
            if (!res.ok) throw new Error('lỗi ' + res.status);
            rating = next;
            show();
        } catch (err) {
            showFileError('Chưa lưu được đánh giá: ' + err.message);
        } finally {
            buttons.forEach(x => { x.disabled = false; });
            b.focus();
        }
    });
}

function addBotMessage(text, { tools = [], model = '', seconds = null, error = false, id = null, rating = null, replace = null } = {}) {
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
            ${id == null ? '' : `<button type="button" class="icon-btn rate" data-rating="1" aria-label="Câu trả lời tốt" title="Câu trả lời tốt">${ICON_THUMB}</button>
            <button type="button" class="icon-btn rate down" data-rating="-1" aria-label="Câu trả lời chưa tốt" title="Câu trả lời chưa tốt">${ICON_THUMB}</button>`}
            <button type="button" class="icon-btn copy" aria-label="Sao chép câu trả lời" title="Sao chép">${ICON_COPY}</button>`;
        const copy = meta.querySelector('.copy');
        copy.onclick = async () => {
            try { await navigator.clipboard.writeText(text); } catch (e) { return; }
            copy.innerHTML = ICON_DONE;
            setTimeout(() => { copy.innerHTML = ICON_COPY; }, 1500);
        };
        bindRating(meta, SESSION_ID, id, rating);
        msg.appendChild(meta);
    }
    const follow = !replace || nearBottom();  // đang đọc phần trên thì không kéo xuống
    replace ? replace.replaceWith(msg) : $('thread').appendChild(msg);
    if (follow) scrollDown();
}

// Gửi câu hỏi và đọc SSE: onText nhận toàn bộ chữ tới lúc đó, giá trị trả về là event cuối (có status).
async function askAgent(body, onText) {
    const res = await fetch(API + '/api/chat/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Approval-Token': savedToken() },
        body: JSON.stringify(body)
    });
    if (!res.ok) {
        const { detail } = await res.json().catch(() => ({}));
        return { status: res.status, response: res.status === 401 ? NEED_TOKEN : typeof detail === 'string' ? detail : 'Lỗi ' + res.status };
    }
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = '';
    for (;;) {
        const { value, done } = await reader.read();
        if (done) throw new Error('mất kết nối giữa chừng');
        const events = (buffer += value).split('\n\n');
        buffer = events.pop();
        for (const e of events.filter(e => e.startsWith('data: '))) {
            const data = JSON.parse(e.slice(6));
            if (data.status) return data;
            onText(data.text);
        }
    }
}

// Mỗi cuộc trò chuyện một hàng đợi: gửi tiếp được ngay, nhưng câu sau chờ câu trước xong để agent có đủ ngữ cảnh.
const queues = {};
const deletedChats = new Set();

function sendMessage() {
    const input = $('input');
    const files = pendingFiles;
    const typed = input.value.trim();
    const message = typed || (files.length ? 'Tóm tắt tệp vừa tải lên.' : '');
    if (!message) return;

    addUserMessage(message, files.map(f => f.name));
    input.value = '';
    input.style.height = 'auto';
    pendingFiles = [];
    renderFiles();
    showFileError('');
    const reply = Object.assign(document.createElement('div'), { className: 'thinking', textContent: 'Đang chờ câu trước…' });
    reply.setAttribute('aria-busy', 'true');  // trình đọc màn hình chờ câu trả lời xong mới đọc
    $('thread').appendChild(reply);
    scrollDown();
    input.focus();

    const job = { session: SESSION_ID, sentFrom: view, model: chatModel || null, typed, message, files, reply };
    queues[job.session] = (queues[job.session] || Promise.resolve()).then(() => runJob(job));
}

async function runJob({ session, sentFrom, model, typed, message, files, reply }) {
    if (deletedChats.has(session)) return;
    const waiting = [...files];
    try {
        while (waiting.length) {
            reply.textContent = `Đang đọc ${waiting[0].name}…`;
            await uploadFile(session, waiting[0]);
            waiting.shift();
        }
    } catch (err) {  // trả câu hỏi và tệp chưa tải được về ô nhập để sửa rồi gửi lại
        if (view !== sentFrom) return;
        addBotMessage('Chưa gửi được câu hỏi. ' + err.message, { error: true, replace: reply });
        pendingFiles = [...waiting.filter(f => !pendingFiles.some(p => p.name === f.name)), ...pendingFiles];
        renderFiles();
        if (!$('input').value) { $('input').value = typed; autoResize($('input')); }
        return;
    }
    if (deletedChats.has(session)) return;

    reply.textContent = 'Đang tìm hiểu…';
    const t0 = performance.now();
    try {
        const data = await askAgent({ session_id: session, message, model }, (text) => {
            const follow = nearBottom();
            reply.className = 'msg-bot';
            reply.replaceChildren(renderMarkdown(text));
            if (follow && view === sentFrom) scrollDown();
        });
        const ok = data.status === 200;
        if (ok && !data.blocked) rememberChat(session, message);  // câu bị chặn không được lưu ở server
        if (view !== sentFrom) return;
        const served = modelOptions.find(m => m.id === data.model)?.label || data.model;
        addBotMessage(data.response, { tools: data.tools_used, model: served, seconds: (performance.now() - t0) / 1000,
            error: !ok, id: data.message_id, replace: reply });
    } catch (err) {
        if (view === sentFrom) addBotMessage('Không kết nối được tới server: ' + err.message, { error: true, replace: reply });
    }
}

$('greeting').textContent = pickGreeting();

// Đổi sang cuộc trò chuyện khác. `view` tăng lên để câu trả lời đang chờ của cuộc cũ không vẽ nhầm vào đây;
// server vẫn lưu câu trả lời đó, mở lại cuộc cũ là thấy.
function switchChat(id) {
    SESSION_ID = id;
    view++;
    $('thread').innerHTML = '';
    pendingFiles = [];
    renderFiles();
    showFileError('');
    renderHistory();
    if (matchMedia('(max-width:1000px)').matches) document.body.classList.remove('history-open');
}

function newChat() {
    switchChat(newSessionId());
    $('greeting').textContent = pickGreeting();
    document.body.classList.add('empty');
    $('input').focus();
}

// Danh sách chỉ nằm trong trình duyệt này: [{ id, title, pinned }], mới nhất trước. Nội dung lấy từ server theo id.
function loadChats() {
    try { return JSON.parse(localStorage.getItem('chats')) || []; } catch (e) { return []; }
}

function saveChats(chats) {
    try { localStorage.setItem('chats', JSON.stringify(chats)); } catch (e) {}
    renderHistory();
}

function rememberChat(id, message) {
    if (deletedChats.has(id)) return;
    const chats = loadChats();
    const chat = chats.find(c => c.id === id) || { id, title: message.slice(0, 80) };
    saveChats([chat, ...chats.filter(c => c.id !== id)]);
}

function renderHistory() {
    // Bỏ dấu khi tìm: gõ "hop" vẫn ra "họp"
    const plain = (s) => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/gi, 'd').toLowerCase();
    const query = plain($('chatSearch').value.trim());
    const found = loadChats().filter(c => plain(c.title).includes(query));
    const items = (chats) => chats.map(c => `
        <div class="history-item${c.id === SESSION_ID ? ' current' : ''}">
            <button type="button" class="open" data-open="${esc(c.id)}" title="${esc(c.title)}"${c.id === SESSION_ID ? ' aria-current="true"' : ''}>${esc(c.title)}</button>
            <button type="button" class="icon-btn" data-menu="${esc(c.id)}" aria-haspopup="menu" aria-expanded="false" aria-label="Tùy chọn cho ${esc(c.title)}" title="Tùy chọn">${ICON_MORE}</button>
        </div>`).join('');
    const pinned = items(found.filter(c => c.pinned)), others = items(found.filter(c => !c.pinned));
    $('historyList').innerHTML = (pinned && '<h2 class="side-title">Đã ghim</h2>' + pinned)
        + (others && '<h2 class="side-title">Tất cả</h2>' + others)
        || `<p>${query ? 'Không tìm thấy.' : 'Chưa có cuộc trò chuyện nào.'}</p>`;
    $('historyBtn').setAttribute('aria-expanded', String(document.body.classList.contains('history-open')));
}

function toggleHistory() {
    const open = document.body.classList.toggle('history-open');
    try { localStorage.setItem('historyOpen', open ? '1' : ''); } catch (e) {}
    renderHistory();
    (open ? $('closeSideBtn') : $('historyBtn')).focus();  // nút vừa bấm bị ẩn đi
}

function toggleSearch() {
    const box = $('chatSearch');
    box.hidden = !box.hidden;
    $('searchBtn').setAttribute('aria-expanded', String(!box.hidden));
    box.value = '';
    renderHistory();
    if (!box.hidden) box.focus();
}

document.addEventListener('keydown', (e) => {
    if (e.ctrlKey && e.shiftKey && e.code === 'KeyO') { e.preventDefault(); newChat(); }
});

async function openChat(id) {
    switchChat(id);
    document.body.classList.remove('empty');
    const opened = view;
    try {
        const res = await fetch(API + '/api/chat/history', { headers: { 'X-Session-Id': id } });
        if (!res.ok) throw new Error('lỗi ' + res.status);
        const { messages, files } = await res.json();
        if (view !== opened) return;
        if (!messages.length) {
            saveChats(loadChats().filter(c => c.id !== id));
            newChat();
            showFileError('Cuộc trò chuyện này đã quá hạn lưu nên không còn nội dung.');
            return;
        }
        if (files.length) $('thread').append(Object.assign(document.createElement('div'),
            { className: 'chat-files', textContent: '📎 Tệp agent đang nhớ: ' + files.join(', ') }));
        for (const m of messages) m.role === 'user' ? addUserMessage(m.content) : addBotMessage(m.content, { id: m.id, rating: m.rating });
    } catch (err) {
        if (view === opened) addBotMessage('Không mở được cuộc trò chuyện: ' + err.message, { error: true });
    }
}

async function deleteChat(id) {
    const { title } = loadChats().find(c => c.id === id);
    if (await ask({ title: 'Xóa cuộc trò chuyện?', text: `“${title}” và các tệp đã tải lên trong đó sẽ bị xóa hẳn.`, ok: 'Xóa', danger: true }) === null) return;
    try {
        const res = await fetch(API + '/api/clear', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ session_id: id })
        });
        if (!res.ok) throw new Error('lỗi ' + res.status);
    } catch (err) {  // chưa xóa được ở server thì giữ trong danh sách để xóa lại
        showFileError('Chưa xóa được cuộc trò chuyện: ' + err.message);
        return;
    }
    deletedChats.add(id);
    saveChats(loadChats().filter(c => c.id !== id));
    if (id === SESSION_ID) newChat();
}

function updateChat(id, change) {
    saveChats(loadChats().map(c => c.id === id ? { ...c, ...change } : c));
    $('historyList').querySelector(`[data-menu="${id}"]`)?.focus();  // danh sách vừa vẽ lại nên nút cũ đã mất
}

async function renameChat(id) {
    const answer = ask({ title: 'Đổi tên cuộc trò chuyện', input: loadChats().find(c => c.id === id).title, ok: 'Lưu' });
    $('askInput').select();
    const title = await answer;
    if (title) updateChat(id, { title });
}

// Một menu dùng chung cho mọi dòng; popover tự lo bấm ra ngoài, Esc và nằm trên mọi thứ
const chatMenu = $('chatMenu');
let menuChat = null, wasOpenFor = null;
const CHAT_ACTIONS = {
    pin: (id) => updateChat(id, { pinned: !loadChats().find(c => c.id === id).pinned }),
    rename: renameChat,
    delete: deleteChat,
};

function openChatMenu(btn) {
    menuChat = btn.dataset.menu;
    $('pinLabel').textContent = loadChats().find(c => c.id === menuChat).pinned ? 'Bỏ ghim' : 'Ghim';
    chatMenu.showPopover();
    btn.setAttribute('aria-expanded', 'true');
    const at = btn.getBoundingClientRect(), { offsetWidth: w, offsetHeight: h } = chatMenu;
    chatMenu.style.left = Math.min(at.left, innerWidth - w - 8) + 'px';
    chatMenu.style.top = (at.bottom + 4 + h > innerHeight ? at.top - h - 4 : at.bottom + 4) + 'px';
    chatMenu.querySelector('button').focus();
}

function runChatAction(act) {
    chatMenu.hidePopover();
    CHAT_ACTIONS[act](menuChat);
}

// beforetoggle chạy ngay; toggle bị gộp khi chuyển thẳng từ dòng này sang dòng khác
chatMenu.addEventListener('beforetoggle', () => {
    $('historyList').querySelector('[aria-expanded="true"]')?.setAttribute('aria-expanded', 'false');
});
chatMenu.addEventListener('click', (e) => {
    const act = e.target.closest('button')?.dataset.act;
    if (act) runChatAction(act);
});
chatMenu.addEventListener('keydown', (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const act = { KeyP: 'pin', KeyR: 'rename', Backspace: 'delete', Delete: 'delete' }[e.code];
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.code];
    if (!act && !step) return;
    e.preventDefault();
    if (act) return runChatAction(act);
    const buttons = [...chatMenu.querySelectorAll('button')];
    buttons[(buttons.indexOf(document.activeElement) + step + buttons.length) % buttons.length].focus();
});
// Bấm lại đúng nút ⋯ đang mở: popover đã tự đóng trước khi click tới, không mở lại
$('historyList').addEventListener('pointerdown', () => { wasOpenFor = chatMenu.matches(':popover-open') ? menuChat : null; });
$('historyList').addEventListener('scroll', () => chatMenu.hidePopover());
$('historyList').addEventListener('click', (e) => {
    const btn = e.target.closest('button');
    if (btn?.dataset.open) openChat(btn.dataset.open);
    if (btn?.dataset.menu && btn.dataset.menu !== wasOpenFor) openChatMenu(btn);
    wasOpenFor = null;
});
// Màn rộng: mở sẵn, trừ khi người dùng đã đóng ('')
let sideOpen = innerWidth > 1000;
try { sideOpen &&= localStorage.getItem('historyOpen') !== ''; } catch (e) {}
document.body.classList.toggle('history-open', sideOpen);
renderHistory();

async function toggleAudit() {
    const panel = $('auditPanel');
    panel.hidden = !panel.hidden;
    if (panel.hidden) return;
    const body = $('auditBody');
    body.textContent = 'Đang tải…';
    try {
        // Audit log chứa nội dung briefing: cần approval token (lưu ở trang /briefings, cùng origin)
        const res = await fetch(API + '/api/audit', { headers: { 'X-Approval-Token': savedToken() } });
        if (!res.ok) {
            body.textContent = NEED_TOKEN;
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
