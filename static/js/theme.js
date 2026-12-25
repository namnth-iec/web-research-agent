// Chế độ màu Sáng / Tối / Hệ thống cho mọi trang. Nạp trong <head>, trước CSS: đặt màu trước lần vẽ đầu để không nháy.
// Trang nào có <div class="theme-switch"> thì được vẽ nút chọn vào đó.
const THEME_ICON = (d) => `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
const THEMES = [
    ['light', 'Sáng', THEME_ICON('<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>')],
    ['dark', 'Tối', THEME_ICON('<path d="M20.5 14.5A8.5 8.5 0 0 1 9.5 3.5a8.5 8.5 0 1 0 11 11z"/>')],
    ['system', 'Hệ thống', THEME_ICON('<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>')],
];
const systemDark = matchMedia('(prefers-color-scheme: dark)');
let theme = 'system';

function readTheme() {
    try { theme = localStorage.getItem('theme') || 'system'; } catch (e) {}
    showTheme();
}

function showTheme() {
    const dark = theme === 'dark' || (theme === 'system' && systemDark.matches);
    document.documentElement.dataset.theme = dark ? 'dark' : 'light';
    document.querySelectorAll('.theme-switch input').forEach(i => { i.checked = i.value === theme; });
}

readTheme();
systemDark.addEventListener('change', showTheme);
addEventListener('storage', (e) => { if (e.key === 'theme') readTheme(); });  // đổi ở tab khác
addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('.theme-switch').forEach(box => {
        box.setAttribute('role', 'radiogroup');
        box.setAttribute('aria-label', 'Giao diện');
        box.innerHTML = THEMES.map(([value, label, icon]) =>
            `<label><input type="radio" name="theme" value="${value}">${icon}<span>${label}</span></label>`).join('');
        box.addEventListener('change', (e) => {
            theme = e.target.value;
            try { localStorage.setItem('theme', theme); } catch (err) {}
            showTheme();
        });
    });
    showTheme();
});
