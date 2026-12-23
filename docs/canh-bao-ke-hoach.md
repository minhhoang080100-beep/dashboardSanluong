# Cảnh báo tiến độ kế hoạch

## Bắt đầu

1. Trong **Kế hoạch**, tạo chỉ tiêu **sản lượng thông qua (tấn)** cho đúng xí nghiệp hoặc toàn công ty. Chọn tháng, quý hoặc năm. Dùng văn bản chính thức để nhập số liệu.
2. Chọn **Thêm mốc theo mẫu** cho tháng hoặc **Thêm mốc cuối từng tháng** cho quý, năm. Mẫu tháng tạo ngày 5, 10, 15, 20, 25 và cuối tháng. Có thể thay đổi các ngày. Nhập số **lũy kế từ đầu kỳ** tại mỗi mốc. Chỉ mốc cuối kỳ mới được gợi ý bằng chỉ tiêu cả kỳ.
3. Lưu và duyệt theo phân quyền kế hoạch. Khi điều chỉnh, duyệt phiên bản mới để thay thế bản đang có hiệu lực. Phần mềm giữ lịch sử của bản cũ. Văn bản mang tên `TEST`, hoặc bắt đầu bằng `TEST-` hay `TEST `, chỉ dùng thử.
4. Trong **Quản trị**, kiểm tra vai trò cảnh báo của từng tài khoản. Sau khi thay đổi vai trò, người dùng cần đăng nhập lại. Quyền phản hồi độc lập với quyền lập, duyệt kế hoạch và xem doanh thu.
5. Mở **chuông cảnh báo**. Quản trị viên có phạm vi cả hai xí nghiệp có thể chọn **Kiểm tra ngay** và **Thiết lập**. Kết quả dùng ngày đã kết thúc gần nhất theo giờ Việt Nam, độc lập với bộ lọc màn hình báo cáo.

## Cách đọc kết quả

Hệ thống theo dõi sản lượng thông qua Cảng Nghệ Tĩnh, loại Cầu 5 theo quy tắc cầu ban đầu của chuyến. Ưu tiên kế hoạch toàn công ty đã duyệt. Khi chưa từng có kế hoạch công ty cho kỳ tương ứng, chỉ cộng hai kế hoạch xí nghiệp đã duyệt tại các ngày mốc chung. Việc xóa kế hoạch công ty không tự động chuyển sang cộng hai xí nghiệp.

Tỷ lệ tại mốc bằng tấn thực hiện lũy kế **đến ngày mốc** chia cho tấn kế hoạch tại mốc đó. Mức cần thực hiện mỗi ngày bằng phần còn thiếu của cả kỳ tính đến hết ngày hôm qua chia cho số ngày lịch còn lại. Chỉ tiêu này hỗ trợ điều hành, không được dùng thay mốc duyệt.

| Trạng thái | Mặc định | Người nhận thông báo |
|---|---|---|
| Đạt | Từ 100% | Đóng cảnh báo khi đánh giá lại đạt mốc |
| Cấp 1 · Vàng | Từ 95% đến dưới 100% | Xí nghiệp liên quan |
| Cấp 2 · Cam | Từ 85% đến dưới 95% | Thêm Phòng Kinh doanh |
| Cấp 3 · Đỏ | Dưới 85% | Thêm Ban lãnh đạo |
| Kiểm tra dữ liệu | Thiếu kế hoạch, mốc, nguồn, dữ liệu ngày hoặc có phiếu cần đối soát | Đơn vị phụ trách, không nâng cấp do chậm sản lượng |

Nếu chưa đến mốc đầu tiên, hệ thống chờ. Khi kết thúc kỳ, hệ thống so với chỉ tiêu cả kỳ ngay cả khi thiếu mốc giữa kỳ. Nếu chưa đạt thì mức thấp nhất là cấp 2. Các ngưỡng và hạn phản hồi có thể điều chỉnh. Thời hạn đã giao được giữ nguyên.

Ví dụ minh họa, kế hoạch tháng 280.000 tấn, mốc ngày 20 là 180.000 tấn, thực hiện đến hết ngày 20 là 162.000 tấn. Đơn vị đạt 90% mốc, thiếu 18.000 tấn và nhận cảnh báo cấp 2. Nếu còn 11 ngày thì cần bình quân khoảng 10.727,273 tấn/ngày để hoàn thành kế hoạch tháng.

## Nhận và xử lý

- Người dùng xem các mục trong phạm vi được cấp. Số trên chuông chỉ đếm thông báo chưa đọc gửi tới vai trò của người dùng. Mở chi tiết đánh dấu đã đọc riêng cho tài khoản đó.
- Khai thác phản hồi cho xí nghiệp mình. Kinh doanh phụ trách phản hồi toàn công ty từ cấp 1 và nhận thêm thông báo của xí nghiệp từ cấp 2. Ban lãnh đạo xem và nhận thông báo từ cấp 3. Quản trị viên theo dõi và phản hồi trong phạm vi quản lý.
- Chọn **Tiếp nhận**, ghi nguyên nhân, phương án và hạn khắc phục. Với cảnh báo sản lượng có thể nhập số tấn dự kiến bù. Hệ thống giữ lịch sử từng lần lưu. Số dự kiến bù không được cộng vào sản lượng thực hiện.
- Mặc định sau 24 giờ chưa tiếp nhận cấp 1, đơn vị được nhắc lại. Nếu vẫn chưa phản hồi sau một hạn tiếp theo hoặc chậm hai mốc liên tiếp, hệ thống báo Kinh doanh. Từ cấp thông báo 2, nếu chưa có phương án khi đến hạn thì báo Ban lãnh đạo. Cấp 3 thông báo ngay. Quá hạn khắc phục sẽ nhắc và tăng cấp nhận thêm một bậc nếu còn bậc cao hơn. Tăng cấp nhận giữ nguyên mức chậm đo được.
- Khi đạt mốc trong lần đánh giá tiếp theo, hệ thống tự đóng cảnh báo. Xem **Đã đóng** và **Lịch sử xử lý** để phân biệt đạt mốc với đổi phiên bản hoặc kết thúc theo dõi. Màn hình lấy tối đa 100 mục và 50 sự kiện mới nhất mỗi mục.

## Khi dữ liệu bị gián đoạn

Nếu SmartTOS chưa phản hồi, còn phiếu âm về khối lượng hoặc chưa xác định được cầu của chuyến có thể ảnh hưởng đến tấn thông qua, chuông yêu cầu **Kiểm tra dữ liệu**. Đơn vị đối chiếu chứng từ trước khi kết luận về tiến độ. Các phiếu chưa xác định cầu vẫn được giữ ngoài tổng của từng phạm vi.

- Trong lúc kiểm tra dữ liệu, hệ thống giữ phản hồi đã lưu của cảnh báo sản lượng và tạm ngừng nâng cấp thông báo về tiến độ. Phương án xử lý dữ liệu được ghi riêng.
- Khi đánh giá được lại cùng phiên bản kế hoạch, mốc, chỉ tiêu và cấp độ, hệ thống tiếp tục theo dõi phương án sản lượng với hạn ban đầu. Hạn đã qua sẽ được kiểm tra ngay. Khi căn cứ thay đổi trong lúc gián đoạn, hệ thống đánh giá lại và lưu phản hồi cũ trong lịch sử.
- Nếu nguyên nhân cần kiểm tra dữ liệu thay đổi, đơn vị nhận thông báo mới và cần đánh giá nguyên nhân đó. Quá hạn khắc phục dữ liệu, đơn vị nhận một lời nhắc. Việc này không phát sinh cảnh báo chậm sản lượng cấp cao hơn.

## Vận hành

Backend có `DASHBOARD_STATE_PATH` chạy kiểm tra nền khi dịch vụ hoạt động. Cứ 5 phút hệ thống kiểm tra lịch và các hạn. Theo mặc định dữ liệu được đọc lại mỗi giờ, khi đổi ngày, khi thay kế hoạch duyệt hoặc khi đổi cấu hình. Kỳ vừa kết thúc còn được kiểm tra trong 7 ngày dựa trên ngày dữ liệu. Trình duyệt đang đăng nhập cũng kiểm tra lịch khi tải danh sách. Mỗi đợt chỉ một tiến trình được quyền ghi kết quả cho cùng kho dữ liệu. Nếu phiên bản thay đổi trong lúc đọc, kết quả cũ bị loại.

Thông báo nằm trong dashboard. Khi máy chủ dừng, hệ thống không chạy kiểm tra nền. Khi nguồn lỗi, khôi phục kết nối rồi dùng **Kiểm tra ngay**. Với lỗi phiếu, đối chiếu chứng từ và cập nhật đúng trong SmartTOS. Khi chưa có kế hoạch, cần bổ sung và duyệt đúng kỳ trước khi đánh giá. Hệ thống không tự chia đều kế hoạch theo ngày, không tự sửa chứng từ và không gửi email hay Zalo.
