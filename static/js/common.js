// Dùng chung cho mọi trang; nạp trước script riêng của trang (chat.js, briefings.js).
const $ = (id) => document.getElementById(id);
// Dữ liệu do LLM viết từ email/web của người ngoài: luôn escape trước khi đưa vào innerHTML
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;' }[c]));
const GRAFANA = `http://${location.hostname}:3300`;
$('agentops').href = GRAFANA + '/d/ai-agent-overview';
