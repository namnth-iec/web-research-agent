// Lời chào ở màn hình trống: mỗi lần mở trang hoặc bấm "Cuộc trò chuyện mới" lấy ngẫu nhiên một câu hợp thời điểm.
// Thêm, bớt câu: chỉ sửa danh sách; giữ dưới 45 ký tự để không xuống quá 2 dòng trên điện thoại.
const GREETINGS = {
    any: [
        'Any thoughts?', 'Bạn đang nghĩ gì thế?', 'Chúng ta bắt đầu từ đâu nhỉ?', 'Có gì hay ho không?',
        'Kể tôi nghe đi', 'Hôm nay mình làm gì nào?', 'Có ý tưởng gì mới không?', 'What’s on your mind?',
        'Tò mò điều gì nào?', 'Cứ hỏi, đừng ngại', 'Bắt đầu từ một câu hỏi nhé', 'Sẵn sàng khi bạn sẵn sàng',
        'Where should we start?', 'Mình cùng gỡ rối nhé', 'Có việc gì để tôi đỡ một tay?', 'Hôm nay bạn thế nào?',
        'Rất vui được gặp lại bạn', 'Một ý nhỏ cũng được', 'Nghĩ gì, gõ nấy', 'Có gì đang làm bạn băn khoăn?',
        'Got a minute?', 'Hôm nay gặp ai thế?', 'Sắp gặp khách mới à?', 'Mình tìm hiểu ai trước nhỉ?',
        'Chuyện gì đang chờ bạn?', 'Để tôi tìm giúp cho', 'Ta khám phá gì đây?', 'Let’s figure it out',
        'Việc khó cứ để đây', 'Hít một hơi, rồi bắt đầu', 'Từng việc một thôi nhé', 'Có gì cần xem lại không?',
        'Thả tệp vào đây cũng được', 'Một câu hỏi, nhiều góc nhìn', 'Hôm nay có gì vui?', 'Tell me more',
    ],
    morning: [
        'Chào buổi sáng!', 'Cà phê chưa bạn?', 'Ngày mới, ý tưởng mới', 'Good morning, sunshine',
        'Sáng nay có gì mới?', 'Khởi động nhẹ nhàng nhé', 'Bình minh rồi, mình bắt đầu thôi', 'Hôm nay sẽ là một ngày đẹp',
    ],
    noon: [
        'Bạn ăn trưa chưa?', 'Nghỉ tay một chút nhé', 'Trưa nay ăn gì nhỉ?', 'Lunch break?',
        'Nửa ngày rồi, bạn ổn chứ?', 'Trưa rồi, thong thả thôi',
    ],
    afternoon: [
        'Chào buổi chiều!', 'Thêm một ly cà phê nhé?', 'Chiều nay còn gì dang dở?', 'Cố thêm chút nữa thôi',
        'Good afternoon!', 'Trà chiều và vài ý tưởng?', 'Chiều rồi, mình chốt việc gì đây?', 'Buổi chiều nhẹ nhàng nhé',
    ],
    evening: [
        'Chào buổi tối!', 'Hôm nay của bạn thế nào?', 'Tối nay mình làm gì đây?', 'Good evening!',
        'Bữa tối ngon miệng chứ?', 'Tối rồi, thư thả thôi', 'Chuẩn bị cho ngày mai nhé?', 'Cozy evening, any ideas?',
    ],
    night: [
        'Khuya rồi, vẫn chưa ngủ à?', 'Cú đêm điểm danh', 'Đêm yên tĩnh, dễ nghĩ sâu', 'Burning the midnight oil?',
        'Xong việc này rồi ngủ nhé', 'Ý hay thường đến lúc khuya',
    ],
    monday: ['Thứ Hai, mình khởi động nào', 'Tuần mới, năng lượng mới', 'Tuần này có gì đáng chờ?'],
    friday: ['Thứ Sáu rồi!', 'Sắp cuối tuần rồi, cố lên', 'Happy Friday!'],
    weekend: ['Cuối tuần vui vẻ nhé!', 'Cuối tuần mà vẫn chăm thế?', 'Slow weekend, big ideas', 'Cuối tuần, mình thong thả thôi'],
    spring: ['Xuân sang, ý tưởng nảy mầm', 'Mùa xuân, bắt đầu điều mới nhé', 'Spring is in the air'],
    summer: ['Hè rồi, làm ly nước mát nhé', 'Warm season, fresh ideas', 'Nắng lên, mình làm gì đây?'],
    autumn: ['Thu về, lòng nhẹ tênh', 'Mùa thu, nghĩ chậm một chút', 'Autumn mood, any thoughts?'],
    winter: ['Mùa đông ấm áp nhé', 'Trà nóng và một câu hỏi hay?', 'Warm drink, warm thoughts'],
    christmas: ['Giáng sinh an lành!', 'Merry Christmas!', 'Giáng sinh này bạn ước gì?', 'Noel rồi, nghỉ ngơi chút nhé'],
    newYear: ['Chúc mừng năm mới!', 'Happy New Year!', 'Năm mới, mục tiêu mới?', 'Năm nay bạn muốn làm gì?'],
};

function pickGreeting(now = new Date()) {
    const hour = now.getHours(), day = now.getDay(), month = now.getMonth() + 1, date = now.getDate();
    const time = hour < 5 || hour >= 22 ? 'night' : hour < 11 ? 'morning' : hour < 13 ? 'noon' : hour < 18 ? 'afternoon' : 'evening';
    const season = ['spring', 'summer', 'autumn', 'winter'][Math.floor(((month + 10) % 12) / 3)];  // xuân: tháng 2-4
    const groups = [time, season];
    if (day === 1) groups.push('monday');
    if (day === 5) groups.push('friday');
    if (day === 0 || day === 6) groups.push('weekend');
    if (month === 12 && date >= 20 && date <= 26) groups.push('christmas');
    if (month === 1 && date <= 5) groups.push('newYear');
    // Nửa số lần lấy câu theo thời điểm: gộp chung thì chúng bị nhóm "any" lấn át
    const pool = Math.random() < 0.5 ? GREETINGS.any : groups.flatMap(g => GREETINGS[g]);
    return pool[Math.floor(Math.random() * pool.length)];
}
