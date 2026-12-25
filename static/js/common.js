// Dùng chung cho mọi trang; nạp trước script riêng của trang (chat.js, briefings.js).
const $ = (id) => document.getElementById(id);
// Dữ liệu do LLM viết từ email/web của người ngoài: luôn escape trước khi đưa vào innerHTML
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;' }[c]));
const GRAFANA = `http://${location.hostname}:3300`;
// Grafana và Qdrant chỉ mở cổng ở localhost: vào qua tunnel thì các link này chết, nên ẩn đi
const LOCAL = ['localhost', '127.0.0.1'].includes(location.hostname);
if (!LOCAL) { $('agentops').remove(); $('qdrant').remove(); }
else {
  $('agentops').href = GRAFANA + '/d/ai-agent-overview';
  // Web UI có sẵn của Qdrant; Qdrant chỉ mở ở localhost (không có auth) nên link chỉ chạy trên máy đang chạy stack
  $('qdrant').href = `http://${location.hostname}:6333/dashboard`;
}
// Chat và briefing dùng chung một token, nhập ở trang Briefings
const savedToken = () => { try { return localStorage.getItem('approvalToken') || ''; } catch (e) { return ''; } };
// Hộp thoại xác nhận (trang cần có <dialog id="ask">): trả null khi huỷ (Esc, nút Huỷ), còn lại trả nội dung ô nhập ('' nếu không có ô nhập)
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
