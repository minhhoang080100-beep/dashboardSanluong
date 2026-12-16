# Đối chiếu doanh thu cho Phòng Kinh doanh

Mở tệp `Doanh-thu-Bravo-2026.html` bằng Chrome hoặc Edge trên máy nội bộ. Tệp chứa kết quả tổng hợp tại thời điểm tạo. Người xem có thể lọc tháng, chọn phạm vi chứng từ, lọc đơn vị trong bảng khoản mục, xuất bảng đang xem thành CSV UTF-8 hoặc in. Dùng dấu chấm phẩy để phân cột nếu Excel hỏi khi nhập CSV.

**Kỳ đối chiếu** chạy từ tháng 1 đến tháng cuối có đủ báo cáo của Phòng Kinh doanh. Bộ tệp hiện có đủ tháng 1–10/2026. Dashboard chính theo dõi riêng hóa đơn Bravo các tháng sau trong mục **Kỳ chưa có Excel**. HTML ngoại tuyến chỉ hiển thị kỳ đối chiếu. Giữ tệp HTML, JSON và CSV trong phạm vi nội bộ.

## Tạo lại báo cáo

Trên máy Windows có Python, Microsoft ODBC Driver 17 hoặc 18 và quyền đọc Bravo, chạy từ thư mục gốc dự án trong môi trường Python có `pyodbc`, `openpyxl` và `xlrd` phiên bản 2.0.2. Mặc định dùng driver 18 nếu chưa đặt `BRAVO_DRIVER` hoặc `DB_DRIVER`.

```powershell
python -m scripts.bravo_revenue.run --json-output backend/.data/business-report.json
```

- Công cụ đọc tệp xlsx tổng hợp doanh thu và ba tệp xls về Cửa Lò, Bến Thủy, sản lượng trong `Báo cáo cho phòng kinh doanh`. Đóng hoặc lưu Excel sau khi tính lại công thức. Công cụ chỉ đọc kết quả đã lưu và giữ nguyên tệp gốc.
- Kết nối chỉ đọc tới `B10_CangNgheTinh_Data` cho tài khoản được phép. Nhập máy chủ dạng `host,port`, tên tài khoản và mật khẩu khi được hỏi. Có thể đặt `BRAVO_SERVER` và `BRAVO_USER` trong phiên chạy. Mật khẩu được nhập ẩn.
- Mặc định phiên kết nối xác minh chứng chỉ máy chủ. Tùy chọn `--trust-certificate` vẫn mã hóa nhưng bỏ xác minh danh tính máy chủ. Ưu tiên chứng chỉ tin cậy khi vận hành.
- Kết quả ở `outputs/bravo-revenue/Doanh-thu-Bravo-2026.html`. Dùng `--output-dir` để chọn thư mục đích khác. Chỉ ghi thay tệp đích cùng tên khi đã tạo được nội dung.
- Dùng `--skip-diagnostics` khi chỉ có xlsx tổng hợp và cần kiểm tra riêng. Không dùng bản này để thay báo cáo đã có sổ nhập. Bộ đọc xls hỗ trợ 1–12 tháng theo mẫu năm 2026. Khi có thêm tháng, cần kiểm tra tên trang, tiêu đề kỳ, đơn vị và tổng cộng. Công cụ dừng khi trang mới có năm cũ hoặc thiếu dữ liệu bắt buộc.

## Cập nhật tự động trên backend

Muốn cập nhật khi người dùng mở báo cáo, triển khai backend cùng thư mục `bravo` và dùng vùng lưu riêng của dashboard. Chế độ này không đòi hỏi máy cá nhân đang chạy. Khi chưa bật, dashboard giữ cách đọc tệp nội bộ.

1. Nạp một bản JSON tổng hợp đã kiểm tra vào ổ lưu của dịch vụ, cạnh `control.sqlite3` hoặc theo `DASHBOARD_BUSINESS_FILE`. Tài khoản chạy backend cần đọc được tệp và tạo được tệp tạm trong cùng thư mục. Trên Railway, nếu ổ gắn ở `/data`, đặt `DASHBOARD_BUSINESS_FILE=/data/business-report.json`. Không đưa các sổ nhập, mật khẩu hoặc tệp tổng hợp vào Git, ảnh Docker hay frontend.
2. Đặt các biến của tiến trình backend `BRAVO_SERVER` (máy chủ và cổng), `BRAVO_USER` và `BRAVO_PASSWORD` bằng kho bí mật của dịch vụ. Dùng tài khoản chỉ được đọc dữ liệu cần thiết. Giữ `BRAVO_TRUST_CERTIFICATE=0` và cấu hình tên máy chủ cùng chuỗi chứng chỉ đáng tin cậy. Giá trị `1` bỏ qua xác minh danh tính máy chủ, chỉ dùng cho phiên kiểm tra có kiểm soát.
3. Đặt `DASHBOARD_BRAVO_REFRESH_MINUTES=30` để thử. Khoảng cách cho phép từ 5 đến 1.440 phút. Để trống hoặc đặt `0` để tắt. Trên Railway Free, dịch vụ có thể ngủ và không có Cron Jobs theo [tài liệu gói Free](https://docs.railway.com/pricing/free-plan). Lần mở hoặc tải lại mục Kinh doanh sau khi đến hạn sẽ truy vấn SQL. Nếu không có ai mở, tác vụ không chạy.
4. Kiểm tra mốc giờ trên **Kỳ chưa có Excel**, so tổng trước VAT và số chứng từ đã hạch toán với Bravo. Truy vấn chỉ đọc các tháng sau kỳ Excel đến hết ngày hiện tại theo giờ Việt Nam. Báo cáo giữ nguyên các tháng đã đối chiếu và các điều chỉnh của kỳ đó. Khi sang năm cần nạp bản đối chiếu năm mới. Lỗi truy vấn, mất tháng, giảm số dòng hoặc sai tổng sẽ giữ bản gần nhất và hiển thị cảnh báo.

Để cập nhật toàn bộ năm, bao gồm các tháng có Excel, dùng máy có đủ tệp nguồn. Có thể chạy lệnh dưới đây một lần hoặc đặt lịch trên máy chủ nội bộ đã cấp quyền. Truyền thông tin kết nối qua biến tiến trình như trên. Tác vụ dùng TLS có xác minh mặc định. Mã thoát `0` là thành công, `1` là lỗi. Tệp cũ được lưu tại thư mục `business-report.archive` cạnh tệp đích khi dữ liệu thay đổi. Kiểm tra dung lượng và thời gian lưu bản cũ theo quy định nội bộ.

```powershell
python -m scripts.bravo_revenue.refresh --year 2026
```

## Mục Kinh doanh trên dashboard

Mở biểu tượng cặp tài liệu hoặc đường dẫn `/#business` sau khi đăng nhập. **Tải lại** lấy báo cáo và danh sách điều chỉnh, đồng thời kiểm tra kỳ tạm tính nếu đã bật chế độ tự cập nhật. Khi đã có tệp HTML từ bộ tạo báo cáo hiện tại, có thể dùng dữ liệu đã đọc mà không kết nối lại SQL.

```powershell
python -m scripts.bravo_revenue.export_dashboard --from-html outputs/bravo-revenue/Doanh-thu-Bravo-2026.html --json-output backend/.data/business-report.json
```

Backend mặc định đọc `backend/.data/business-report.json`. Khi đặt tệp ngoài thư mục này, trỏ biến môi trường của tiến trình backend `DASHBOARD_BUSINESS_FILE` đến tệp JSON. Lưu bản tổng hợp bên ngoài thư mục web, tách khỏi mã nguồn. Khi triển khai, đưa tệp vào vùng lưu riêng của máy chủ và sao lưu cùng kỳ với cơ sở dữ liệu quản trị. Ảnh Docker và bản dựng frontend không kèm dữ liệu nội bộ.

- Tài khoản quản trị có đủ hai xí nghiệp được xem và quản lý đề nghị. Để cho phép nhân viên chỉ đọc, đặt biến môi trường tiến trình `DASHBOARD_BUSINESS_READER_IDS` bằng danh sách ID tài khoản nội bộ cách nhau bởi dấu phẩy. Để trống nếu chưa phân công. Tài khoản cần có đủ hai xí nghiệp. Sau khi cập nhật cấu hình, khởi động lại backend và đăng nhập lại. Kiểm tra lại ID khi chuyển cơ sở dữ liệu quản trị.
- Trong **Điều chỉnh**, chọn tháng và khoản mục. Nhập chênh lệch có dấu bằng đồng, chứng từ tham chiếu và lý do. Người tạo được hủy đề nghị chờ duyệt. Một quản trị viên khác duyệt hoặc từ chối. Đề nghị đã xử lý được giữ lại để kiểm tra. Nếu cần đảo khoản đã duyệt, tạo đề nghị ngược dấu và dẫn lại chứng từ.
- Chỉ hai bảng theo tháng và theo khoản mục ở chế độ đã hạch toán cộng số đã duyệt vào các cột kết quả. Các bảng theo mặt hàng và đơn vị hiển thị số gốc do đề nghị chưa phân bổ xuống từng mặt hàng hoặc đơn vị. Sổ Excel, số liệu Bravo và cột chênh gốc giữ nguyên.
- Mã bản đối chiếu dựa trên năm, danh mục và nội dung các tháng đã có Excel. Biến động của các tháng tạm tính và thời điểm đọc không làm thay đổi mã. Khi kỳ đối chiếu thay đổi, dashboard chỉ hiển thị đề nghị gắn với bản mới. Lịch sử bản cũ vẫn ở SQLite.
- **Xuất CSV** lấy toàn bộ bảng theo bộ lọc. **In trang** in trang đang hiển thị. Cột tấn thông qua trong phần sản lượng lấy từ báo cáo Excel.

## Cách kiểm tra trước khi chốt kỳ

1. Mở **Từng tháng** để xem chênh gốc. Mở **Phân tích chênh lệch** để đọc căn cứ cho từng giả thuyết. Bảng chỉ hiện khi có đủ dấu hiệu trong kỳ đã chọn. Chênh lệch mô phỏng không thay đổi số gốc hay số trong tệp CSV của các bảng.
2. Trong **Ba nguồn**, so Bravo, sổ nhập và Excel tổng hợp. Tiền trước VAT trong sổ nhập là ước tính từ thuế suất từng cột. Nếu thiếu phân bổ cho dòng có tiền, tổng tương ứng để trống. **Dòng cần xem** chỉ ra sổ, trang và dòng để đối chiếu. Kiểm tra cả các cột thiếu số hóa đơn.
3. Tại **Khoản mục**, có thể xem chung 001 và 002 để kiểm tra cách tách container khỏi bốc xếp. **Khác khoản mục** chỉ liệt kê trường hợp cùng tháng, đơn vị, số tiền sau VAT dương duy nhất ở hai bên và chỉ một cột dịch vụ nhận toàn bộ tiền trong sổ. Xác minh bằng chứng từ trước khi đổi mã. Tài khoản 711 chưa phân bổ về đơn vị.
4. **Doanh thu Bravo** dùng tên nhóm trực thuộc Mặt Hàng. Khoản không xác định vẫn nằm trong tổng. Không suy diễn từ tên khách hàng. **Mặt hàng Excel** giữ nguyên tên và hướng hàng trong báo cáo sản lượng.
5. **Trọng lượng** kiểm tra GrossWeight ở đầu chứng từ. Trường này chưa có xác nhận đơn vị hay quy tắc ghi nhận. Không dùng GrossWeight hoặc tổng số lượng dịch vụ thay thế tấn thông qua.

Các phép kiểm tra công thức trong `evidence.py` áp dụng cho mẫu 2026. Chúng chỉ đọc các số hạng cộng trừ trực tiếp, bỏ qua biểu thức khác. Kiểm tra tiền thuê căng tin tháng 6–8, VAT phần thu khác Bến Thủy, số cộng riêng ở D7 và các tháng có tổng điều chỉnh VAT đối dấu. Cần kiểm tra thời điểm ghi nhận và hóa đơn gốc trước khi kết luận.

## Quy tắc đang thử

1. Chọn chứng từ HD theo ngày chứng từ, đã hạch toán, còn hiệu lực, loại bản nháp. Các tài khoản 51131 và 51181 thuộc Cửa Lò, 51132 thuộc Bến Thủy, 51133 thuộc Văn phòng. Theo dõi 7111, 71181 và 71182 riêng. Không cộng 1561 vào doanh thu.
2. Đối chiếu thành tiền ở đầu chứng từ với các dòng, kiểm tra khóa bị trùng và thiếu dòng. Tính tiền theo Amount2 và VAT theo Amount3, giữ nguyên dấu điều chỉnh. Chế độ phát hành lọc thêm mã EInvoiceStatus 1, 2, 3, 6, 7, 8. Cần xác nhận với kế toán trước khi chốt quy tắc này.
3. So mã khoản mục với 10 dòng cấp tổng trên mẫu. Quy đổi Excel từ nghìn đồng về đồng. Giữ số chênh thực tế theo tháng, khoản mục và thuế. Kiểm tra khi tổng gần bằng nhau nhưng từng dịch vụ chênh nhiều.
4. Gộp Bến số 5 trong Cửa Lò. Bảng Bến số 5 chỉ gợi ý những hóa đơn có tổng sau VAT trùng duy nhất hai phía trong cùng tháng. Cần đối chiếu số hóa đơn hoặc mã nghiệp vụ để tách chính thức.
5. Sản lượng theo mặt hàng dùng phần I của các trang SL Excel theo xí nghiệp và hướng hàng. Chỉ cộng các dòng chi tiết. Trong **Theo hóa đơn Bravo**, mỗi dòng có đơn vị tấn và số lượng đã biết được phân loại một lần. Tách riêng các dòng điều chỉnh, số lượng hoặc tiền không dương, rồi các dòng thiếu nhóm hàng. Với phần còn lại, chỉ xét dịch vụ mã 002 có cả ID và tên bốc xếp qua tàu khớp danh sách trong `backend/bravo/tonnage.py`. Khi có nhiều dòng phù hợp cùng chứng từ và mã hàng, hoặc chưa rõ xí nghiệp, toàn bộ phần đó vào cột chưa tách được. Các dịch vụ khác vẫn có trong tổng tấn dịch vụ. Đếm riêng dòng thiếu số lượng. Nhóm cần xác minh không đại diện cho tấn thông qua vì hóa đơn chưa có khóa lô hoặc chuyến đầy đủ.

## Kiểm tra

Kiểm thử Python dùng dữ liệu giả lập. Kiểm tra trình duyệt dùng báo cáo đã tạo với Playwright và Chrome, không cần kết nối lại Bravo.

```powershell
$tests = (Get-ChildItem tests/test_bravo*.py).FullName
python -m pytest -q $tests
python tests/browser_bravo_revenue.py outputs/bravo-revenue/Doanh-thu-Bravo-2026.html --channel chrome
```
