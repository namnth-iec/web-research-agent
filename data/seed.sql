-- DB nội bộ (giả lập CRM). status: customer = khách đang có (pipeline bỏ qua), prospect = đã từng tiếp xúc.
CREATE TABLE companies (
    domain   TEXT PRIMARY KEY,
    name     TEXT NOT NULL,
    industry TEXT,
    status   TEXT NOT NULL CHECK (status IN ('customer', 'prospect')),
    notes    TEXT
);
CREATE TABLE contacts (
    email          TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    title          TEXT,
    company_domain TEXT NOT NULL REFERENCES companies(domain)
);
CREATE TABLE interactions (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    company_domain TEXT NOT NULL REFERENCES companies(domain),
    date           TEXT NOT NULL,
    channel        TEXT,
    summary        TEXT NOT NULL
);

INSERT INTO companies VALUES
 ('vng.com.vn',      'VNG Corporation', 'Công nghệ / Game',      'customer', 'Khách từ 2024, hợp đồng bảo trì hàng năm.'),
 ('momo.vn',         'MoMo',            'Fintech / Ví điện tử',  'customer', 'Khách từ 2025, dự án tích hợp thanh toán.'),
 ('tiki.vn',         'Tiki',            'Thương mại điện tử',    'customer', 'Khách từ 2023.'),
 ('samsung.com',     'Samsung Vietnam', 'Điện tử / Sản xuất',    'prospect', 'Gặp tại triển lãm Vietnam ICT Expo 09/2026, quan tâm giải pháp tự động hoá QA.'),
 ('bosch.com',       'Bosch Vietnam',   'Kỹ thuật / Công nghiệp','prospect', 'Đã gửi profile công ty 2025, chưa có phản hồi.');

INSERT INTO contacts VALUES
 ('minh.tran@vng.com.vn',   'Trần Quang Minh', 'IT Manager',            'vng.com.vn'),
 ('lan.pham@momo.vn',       'Phạm Thu Lan',    'Head of Partnership',   'momo.vn'),
 ('hoa.le@tiki.vn',         'Lê Thị Hoa',      'Procurement Lead',      'tiki.vn'),
 ('j.park@samsung.com',     'Park Ji-hoon',    'QA Director (SEV)',     'samsung.com'),
 ('an.nguyen@vn.bosch.com', 'Nguyễn Văn An',   'Purchasing Specialist', 'bosch.com');

INSERT INTO interactions (company_domain, date, channel, summary) VALUES
 ('vng.com.vn',  '2026-10-02', 'meeting', 'Gia hạn hợp đồng bảo trì 2027.'),
 ('momo.vn',     '2026-09-15', 'email',   'Bàn giao giai đoạn 2 tích hợp thanh toán.'),
 ('tiki.vn',     '2026-08-20', 'call',    'Rà soát SLA quý 3.'),
 ('samsung.com', '2026-09-24', 'event',   'Trao đổi ngắn tại Vietnam ICT Expo, xin tài liệu về QA automation.'),
 ('bosch.com',   '2025-11-10', 'email',   'Gửi company profile, không có phản hồi.');
