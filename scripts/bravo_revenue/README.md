# Đối chiếu doanh thu cho Phòng Kinh doanh

Mở tệp `Doanh-thu-Bravo-2026.html` bằng Chrome hoặc Edge trên máy nội bộ. Tệp chứa kết quả tổng hợp tại thời điểm tạo. Người xem có thể lọc tháng, chọn phạm vi chứng từ, lọc đơn vị trong bảng khoản mục, xuất bảng đang xem thành CSV UTF-8 hoặc in. Dùng dấu chấm phẩy để phân cột nếu Excel hỏi khi nhập CSV.

**Kỳ đối chiếu ngoại tuyến** chạy từ tháng 1 đến tháng cuối có đủ báo cáo của Phòng Kinh doanh. Bộ tệp hiện có đủ tháng 1–10/2026. Các bảng Excel chỉ dùng để kiểm tra dữ liệu lịch sử và tham khảo bố cục xuất báo cáo. Giữ tệp HTML, JSON, XLSX và CSV trong phạm vi nội bộ.

## Tạo lại báo cáo

Trên máy Windows có Python, Microsoft ODBC Driver 17 hoặc 18 và quyền đọc Bravo, chạy từ thư mục gốc dự án trong môi trường Python có `pyodbc`, `openpyxl` và `xlrd` phiên bản 2.0.2. Mặc định dùng driver 18 nếu chưa đặt `BRAVO_DRIVER` hoặc `DB_DRIVER`.

```powershell
python -m scripts.bravo_revenue.run --json-output outputs/bravo-revenue/business-review.json
```

- Công cụ đọc tệp xlsx tổng hợp doanh thu và ba tệp xls về Cửa Lò, Bến Thủy, sản lượng trong `Báo cáo cho phòng kinh doanh`. Đóng hoặc lưu Excel sau khi tính lại công thức. Công cụ chỉ đọc kết quả đã lưu và giữ nguyên tệp gốc.
- Kết nối chỉ đọc tới `B10_CangNgheTinh_Data` cho tài khoản được phép. Nhập máy chủ dạng `host,port`, tên tài khoản và mật khẩu khi được hỏi. Có thể đặt `BRAVO_SERVER` và `BRAVO_USER` trong phiên chạy. Mật khẩu được nhập ẩn.
- Mặc định phiên kết nối xác minh chứng chỉ máy chủ. Tùy chọn `--trust-certificate` vẫn mã hóa nhưng bỏ xác minh danh tính máy chủ. Ưu tiên chứng chỉ tin cậy khi vận hành.
- Kết quả ở `outputs/bravo-revenue/Doanh-thu-Bravo-2026.html`. Dùng `--output-dir` để chọn thư mục đích khác. Chỉ ghi thay tệp đích cùng tên khi đã tạo được nội dung.
- Dùng `--skip-diagnostics` khi chỉ có xlsx tổng hợp và cần kiểm tra riêng. Không dùng bản này để thay báo cáo đã có sổ nhập. Bộ đọc xls hỗ trợ 1–12 tháng theo mẫu năm 2026. Khi có thêm tháng, cần kiểm tra tên trang, tiêu đề kỳ, đơn vị và tổng cộng. Công cụ dừng khi trang mới có năm cũ hoặc thiếu dữ liệu bắt buộc.

Để chạy lại đối chiếu ngoại tuyến không cần nhập mật khẩu tương tác, đặt thông tin Bravo trong môi trường riêng của tiến trình rồi chạy lệnh sau. Tệp mặc định là `outputs/bravo-revenue/business-review.json`. Khi cần đặt tệp khác, dùng `--json-output` và giữ riêng với tệp trực tuyến.

```powershell
python -m scripts.bravo_revenue.refresh --year 2026
```

## Mục Kinh doanh trên dashboard

Đăng nhập và mở `/#business`. Chọn năm, quý hoặc tháng và lọc theo trạng thái đã hạch toán hoặc đã phát hành. Doanh thu và tấn dịch vụ lấy từ cùng tập hóa đơn. Phần tổng quan chỉ ghép thêm doanh thu khi kỳ khai thác tương ứng với trọn tháng, quý, năm hoặc từ đầu kỳ đến hôm nay, theo giờ Việt Nam. Doanh thu Bravo toàn công ty gồm Cầu 5. Không suy ra doanh thu của một cầu hay một xí nghiệp từ số tổng này.

- **Cần chú ý** phân biệt các dòng đã có tên hàng nhưng thiếu quy cách với các dòng thiếu tên hàng. Chọn cảnh báo để mở đúng bảng và kỳ cần xử lý. Khi xem một quý, chọn tháng cụ thể trước khi bổ sung quy cách, tra cứu hóa đơn hoặc xử lý đề nghị điều chỉnh.
- Trong **Hóa đơn**, quản trị viên có quyền tra cứu chọn **Chưa xác định mặt hàng** và bấm **Tra cứu**. Lọc tiếp ở **Lý do cần kiểm tra** để xem tổng trước VAT và VAT của tất cả các trang trong nhóm. Mỗi dòng vào một nhóm. Dòng có số lượng và tiền trước VAT cùng bằng 0 được tách theo số thuế phát sinh, kể cả hóa đơn điều chỉnh. Số lượng trống được giữ riêng với số 0. Chọn **Tất cả các dòng** để kiểm tra các dịch vụ cùng chứng từ.
- Ô **Mã dịch vụ** nhận tối đa 20 mã, cách nhau bằng dấu phẩy. Nhập `871,1938` để rà hai dịch vụ bốc xếp. Đổi phân loại sẽ xóa lọc dịch vụ. Thứ tự dòng tính theo toàn bộ chứng từ gốc trước khi lọc, kể cả các dòng ngoài phạm vi doanh thu. VAT vẫn được kiểm tra trên toàn chứng từ.
- Chọn **Tra theo → Mã dòng rà soát** và nhập 12 ký tự từ cột **Mã dòng** trên tệp đối chiếu để tìm một dòng cụ thể. Các điều kiện kỳ, trạng thái, phân loại và dịch vụ vẫn áp dụng. Khi không tìm thấy, kiểm tra lại kỳ rồi chọn **Tất cả các dòng**. Mã này chỉ phục vụ tra cứu. Kiểm tra ngày, dịch vụ, thứ tự và số tiền trước khi xác nhận vì dữ liệu nguồn có thể thay đổi.
- Hai mẫu nâng hạ nhận diện Cont chỉ áp dụng khi cả hai dòng cùng mã dịch vụ 1284 hoặc cùng mã 3481, khớp số lượng, trạng thái, tài khoản, khoản mục, đơn vị và diễn giải. Mẫu 1284 còn cần dòng nâng mang mã Cont gốc. Khớp tên dịch vụ đơn lẻ chưa đủ căn cứ. Sau khi đổi quy tắc, cần đồng bộ lại báo cáo Bravo trước khi tra cứu chi tiết trên bản mới.
- **Năm cũ** mặc định chỉ cho xem và xuất. Khi đã bật đồng bộ Bravo mà chưa có bản lưu đủ năm, hệ thống thử đọc cả 12 tháng và kiểm tra trước khi lưu riêng. Nếu thiếu tháng, hệ thống vẫn cho xem bản cũ kèm cảnh báo hoặc báo chưa có dữ liệu. Quản trị viên có thể [mở lại và chốt năm](#chốt-và-mở-lại-năm-kinh-doanh) sau khi kiểm tra.
- **Quý** gồm các tháng liên tiếp đã có dữ liệu từ đầu quý đến tháng đang cập nhật. Excel xuất trang doanh thu và trang tấn dịch vụ cho từng tháng đã chọn. Cột lũy kế từng tháng vẫn tính từ tháng 1, còn trang **DT mặt hàng** chỉ cộng các tháng trong quý. Xuất tệp kiểm tra lại mã báo cáo và phiên bản quy cách, không đọc lại SQL Server.

- **Xuất Excel** xuất hai trang cho mỗi tháng, gồm doanh thu theo khoản mục (nghìn đồng) và số tấn dịch vụ theo mặt hàng. Khi chọn một tháng, mỗi trang vẫn tính lũy kế từ đầu năm. Bến số 5 nằm trong Cửa Lò. Các khoản chưa phân bổ, tấn chưa rõ xí nghiệp và dòng thiếu lượng được hiển thị riêng. Không suy diễn hướng hàng, TEU hoặc tấn thông qua từ số lượng dịch vụ trên hóa đơn.
- Tệp Excel chứa số gốc Bravo theo đúng phiên bản đang xem. Nếu số liệu đã đổi, tải lại trước khi xuất. **Xuất CSV** lấy toàn bộ bảng theo bộ lọc, kể cả các dòng ngoài trang. **In trang** in trang đang hiển thị.
- **Điều chỉnh** áp dụng cho chứng từ đã hạch toán, không ghi vào Bravo. Người tạo được hủy đề nghị còn chờ, quản trị viên thứ hai duyệt hoặc từ chối. Các đề nghị gắn với tháng và cơ sở số liệu hạch toán tháng đó. Thay đổi ở tháng khác không làm mất hiệu lực. Khi tổng tiền theo khoản mục, số lượng chứng từ hoặc số dòng trong tháng thay đổi, cần rà soát lại. Lịch sử phiên bản cũ vẫn được giữ trong SQLite.
- Quản trị viên cần đủ quyền ở cả hai xí nghiệp. Để cấp quyền chỉ đọc cho người xem hoặc quản lý có đủ hai xí nghiệp, đặt `DASHBOARD_BUSINESS_READER_IDS` thành danh sách ID nội bộ cách nhau bằng dấu phẩy. Kiểm tra ID khi chuyển cơ sở dữ liệu quản trị.

### Doanh thu theo nhóm hàng và loại hàng

Trong **Kinh doanh → Mặt hàng**, chọn một nhóm để xem các loại bên trong, rồi chọn loại để xem tên gốc Bravo. CSV theo phần đang xem. Trang **DT mặt hàng** cuối tệp Excel gồm cả kỳ và chế độ hóa đơn đã chọn. Bấm dấu cộng để xem từng tên Bravo. Khi tổng hợp lại chỉ cộng một cấp.

Danh mục dùng chung trong `backend/business_goods.py` áp dụng cho báo cáo đã lưu và các lần làm mới. Phần tổng hợp đọc đúng một lần từng dòng trong `audit.goods`. Các khoản điều chỉnh theo khoản mục chưa được phân bổ cho từng loại hàng. Số tấn dịch vụ có thể lặp giữa các công đoạn.

- Năm nhóm chính gồm Hàng rời, Hàng bao, Hàng container, Hàng sắt thép và Hàng khác. Ô trống hoặc dấu gạch ngang cho biết chưa có giá trị xác định ở cấp đó.
- Quặng sắt và Đá trắng cần có tên rõ ràng. Các tên đá, quặng khác được giữ riêng để xác nhận. Phân bón ghi rõ bao hoặc bịch vào Hàng bao, ghi rõ rời vào Hàng rời, thiếu quy cách vào Chờ xác nhận.
- Chờ xác nhận gồm các tên đã có trên báo cáo nhưng chưa đủ căn cứ xếp nhóm, kể cả tên mới chưa khai báo. Chưa xác định mặt hàng dành cho dòng thiếu tên. Dịch vụ và thu nhập khác có dòng riêng để đối chiếu tổng.
- Danh mục TOS là căn cứ xây dựng quy tắc. Không tự ghép hóa đơn với chuyến tàu để suy ra tên hoặc quy cách hàng.

### Bổ sung quy cách theo dòng hóa đơn

Trong **Quản trị → Tài khoản và phân quyền → Sửa quyền**, quản trị viên phụ trách cả hai xí nghiệp chọn **Quyền Kinh doanh → Bổ sung quy cách mặt hàng** cho nhân viên có phạm vi Cửa Lò và Bến Thủy. Nhân viên đăng nhập lại sau khi đổi quyền. Quyền này bao gồm xem báo cáo Kinh doanh và xử lý các dòng chờ xác nhận. Quyền tra cứu toàn bộ hóa đơn và điều chỉnh doanh thu vẫn dành cho quản trị viên. Các tài khoản chỉ xem giữ nguyên quyền.

1. Vào **Kinh doanh → Mặt hàng → Bổ sung quy cách**. Chọn kỳ và trạng thái hóa đơn. Có thể lọc thêm theo tên Bravo và số hóa đơn. Bấm **Xem dòng hóa đơn**.
2. Kiểm tra ngày, số hóa đơn, xí nghiệp, dịch vụ, số lượng và tiền trước VAT. CT hiển thị ký hiệu và số chứng từ khi số trên chứng từ và số đính kèm khớp nhau. Nếu thiếu căn cứ đối chiếu, dashboard hiển thị mã dòng ngắn. Thứ tự dòng tính trước khi lọc theo danh sách dòng đang hoạt động của chứng từ. Bấm **Bổ sung** trên một dòng hoặc đánh dấu các dòng cùng tên và cùng quy cách trên trang rồi bấm **Bổ sung … dòng**. Mỗi lần tối đa 20 dòng.
3. Chọn quy cách theo chứng từ. Ví dụ, KALY bao 25 kg vào **Hàng bao → Phân bón**, KALY rời vào **Hàng rời → Phân bón rời**. Chỉ chọn Đá trắng hoặc Quặng sắt khi có căn cứ. Với Sulfate, chỉ chọn Phân bón khi đã xác nhận cả loại hàng và quy cách. Sulfate, Sodium Sulfate và Dây Sling đều cho phép chọn **Mặt hàng khác** nếu đã xác minh. Nếu chưa đủ thông tin hoặc chưa có loại phù hợp, chọn **Chỉ ghi chú, chờ xác nhận** và ghi thông tin đã biết. Tránh ghi thông tin cá nhân vào ghi chú.
4. Bấm **Lưu quy cách**. Phân nhóm có hiệu lực ngay trên bảng mặt hàng, CSV và trang Excel **DT mặt hàng**. Hóa đơn đã phát hành được cập nhật ở cả hai chế độ. Các dòng khác cùng tên, số tiền, VAT và tấn dịch vụ gốc giữ nguyên. Với dòng thiếu hẳn tên hàng, dùng **Xác nhận mặt hàng**.
5. Để sửa, chọn **Đã phân nhóm** hoặc **Tất cả**, tra cứu lại và chọn **Sửa**. Có thể hủy bổ sung để đưa dòng về chờ xác nhận. Bấm **Lịch sử** để xem tối đa 5 lần gần nhất. Nếu có người sửa trước hoặc nguồn đã thay đổi, tải lại báo cáo và tra cứu lại trước khi lưu.

### Xác nhận dòng thiếu tên hàng

Người có quyền **Bổ sung quy cách mặt hàng** mở **Kinh doanh → Mặt hàng → Xác nhận mặt hàng**. Chọn cả năm và phạm vi chứng từ đã hạch toán để tra đủ dữ liệu của kỳ rà soát. Danh sách trên dashboard bao gồm cả các dòng bằng 0, chỉ có VAT và những mã dịch vụ đã được rà soát riêng.

1. Nhập mã dòng 12 ký tự từ danh sách rà soát hoặc lọc theo mã dịch vụ, số hóa đơn, lý do. Bấm **Xem dòng hóa đơn**. Kết quả xếp theo độ lớn tiền trước VAT, giữ dấu âm trên dòng giảm trừ. Tổng bao gồm tất cả các trang.
2. Chọn **Có gợi ý mặt hàng** để xem các dòng có chứng từ đối chứng trong kỳ. Hệ thống kiểm tra tổ hợp dịch vụ đã rà soát, tài khoản, khoản mục, đơn vị tính và quy tắc số lượng. Cần ít nhất ba chứng từ khác nhau có mã hàng trực tiếp nhất quán. Chọn một tháng có thể cho ít gợi ý hơn cả năm. Gợi ý chưa làm thay đổi báo cáo.
3. Kiểm tra chứng từ gốc. Bấm **Xác nhận**, tự chọn nhóm hàng và loại hàng, nhập căn cứ rồi bấm **Lưu xác nhận**. Nếu chưa đủ thông tin, chọn **Chỉ ghi chú, chưa xác nhận**. Dòng có số lượng và tiền trước VAT cùng bằng 0 chỉ cho phép ghi chú. Tệp rà soát Excel không tự gửi phản hồi vào dashboard.
4. Mở **Đã xác nhận → Xem dòng hóa đơn → Sửa** để sửa hoặc hủy và ghi lý do. **Lịch sử** hiển thị năm lần gần nhất. Mỗi lần lưu chỉ áp dụng cho một dòng. Kiểm tra bảng mặt hàng, CSV và trang Excel **DT mặt hàng**. Phần còn chờ giảm đúng bằng số đã phân loại. Các bảng tấn dịch vụ theo nguồn giữ nguyên.

### Dữ liệu lưu và cập nhật

Tính năng cần kết nối Bravo để kiểm tra dòng lúc tra cứu và lưu. Khi bật tự cập nhật, lần đọc thành công đầu tiên sau nâng cấp bổ sung dấu kiểm tra một chiều cho từng dòng chờ xác nhận và số dòng có tấn trong tệp nội bộ. Bản tổng hợp cũ thiếu dấu kiểm tra cho dòng trống tên vẫn cho phép bổ sung quy cách các dòng có tên. Chỉ người được phép xử lý mới nhận dấu kiểm tra của từng dòng trống tên đang xem. Khi diễn giải gốc thay đổi, xác nhận cũ của dòng trống tên sẽ ngừng áp dụng sau khi cập nhật. SQLite quản trị lưu lịch sử bổ sung, người thao tác và phần giá trị của dòng cần phân bổ. Cần sao lưu cùng cơ sở dữ liệu quản trị và tệp tổng hợp.

Nếu Bravo tạm ngắt, có thể xem và xuất bản tổng hợp gần nhất cùng các quy cách đã khớp. Mỗi lần cập nhật sẽ đối chiếu lại từng dòng. Nếu chỉ trạng thái thanh toán thay đổi giữa mã 1 và 2, quy cách đã nhập vẫn được áp dụng sau lần cập nhật tiếp theo. Khi thay đổi số hóa đơn, tên hàng, dịch vụ, trị giá, số lượng hoặc chuyển sang trạng thái khác, dòng đó cần được xác nhận lại. Hệ thống chỉ cho ghi bổ sung trong dashboard và không sửa hóa đơn Bravo.

### Tra cứu hóa đơn chưa xác định mặt hàng

Quản trị viên có quyền ở cả hai xí nghiệp chọn tháng và mở bảng chưa xác định mặt hàng, sau đó bấm **Tra cứu … dòng hóa đơn**. Bảng chi tiết lấy xí nghiệp theo tài khoản của từng dòng, kể cả khi một chứng từ có nhiều xí nghiệp.

- Trong **Tra theo → Hóa đơn điện tử**, để trống số để xem cả các dòng thiếu số hóa đơn.
- Trong **Tra theo → Chứng từ Bravo**, nhập đủ ký hiệu và số chứng từ. Có thể bỏ các số 0 ở đầu. Chọn **Đã hạch toán** và **Tất cả các dòng** để kiểm tra cả dịch vụ đi kèm của chứng từ chưa ghi số hóa đơn điện tử.
- Hệ thống chỉ nhận chứng từ có số khớp giữa `DocNo` và `AtchDocNo`, đồng thời khớp ký hiệu `DocSerialNo`. Nếu có nhiều chứng từ doanh thu cùng cặp số và ký hiệu, hãy thu hẹp kỳ báo cáo. Nếu vẫn trùng trong tháng, cần kiểm tra trực tiếp trong Bravo. Số hóa đơn điện tử còn trống sẽ tiếp tục hiển thị là trống.

Mỗi trang đọc lại kỳ đã chọn từ Bravo, tối đa 20 dòng hiển thị. Nếu số tổng hợp thay đổi, tải lại báo cáo. Nếu chi tiết hoặc bộ lọc thay đổi khi chuyển trang, tra cứu lại từ trang đầu. Khi nguồn tạm ngắt, vẫn có thể xem bản tổng hợp gần nhất. Backend không lưu nội dung tra cứu vào tệp tổng hợp.

Mã hàng gốc được ưu tiên. Mục **Suy ra từ mô tả hoặc dịch vụ** tách các dòng nhận diện theo mẫu diễn giải và danh mục Bravo. Ví dụ, cụm “bằng dây sling” trong dịch vụ bốc xếp tàu về kho hoặc xe mô tả dụng cụ khi trùng đúng mẫu dịch vụ. Nếu có xung đột mã hàng, nhiều loại hàng hoặc diễn giải điều chỉnh, giữ nguyên phần chưa rõ. Excel chỉ dùng đối chiếu ngoại tuyến. Không gán mã hàng theo số tiền, tên tàu hay tên khách hàng.

Một số dịch vụ container cần kiểm tra cả chứng từ. Các dòng phải cùng tài khoản, đủ số lượng và tiền dương, đúng tên dịch vụ, đơn vị và khoản mục.

- Hai phí cân 1038 và 1053 phải xuất hiện đúng một lần mỗi loại trên chứng từ cân container, không có dòng khác.
- Phí đóng mở hầm 864 cần đi kèm thao tác container qua tàu. Trường hợp chỉ ghi phí hầm hoặc có hàng khác vẫn chờ xác minh.
- Dịch vụ đảo chuyển 1833 và 1834 cần có lượt bốc xếp bãi tương ứng với kích cỡ 20 hoặc 40 feet.
- Mã 3489 chỉ được suy ra Cont khi toàn bộ chứng từ thuộc dịch vụ này ở khoản 002, đơn vị Cont, đầu chứng từ ghi “Cước đóng hàng xe - cont” và các dòng không có diễn giải riêng. Quy tắc này không áp dụng cho cước vận chuyển khoản 009.

Phí hun trùng container và dịch vụ vun than có thể xác định từ tên, mã dịch vụ và đơn vị phù hợp theo danh mục. Kết quả chỉ áp dụng cho dòng đủ điều kiện. Hai dòng có cùng số tấn vẫn có thể thuộc hai mặt hàng khác nhau. Các lượt cân và bốc xếp của cùng lô được giữ riêng trong tấn dịch vụ.

Một số chứng từ Cửa Lò có thể bổ sung nhóm hàng cho dòng trống bằng bộ dịch vụ trên cùng chứng từ. Các quy tắc dưới đây xét tài khoản 51131, chứng từ có một bản, trạng thái hóa đơn 1 và các dòng có số lượng, tiền dương. Riêng Đá rời và KALY chấp nhận cả trạng thái 2 khi đủ các điều kiện cùng loại. Trường hợp Tôn cuộn và vận chuyển có điều kiện riêng ghi dưới đây. Mã, tên dịch vụ, khoản mục, đơn vị tính và diễn giải phải cùng khớp mẫu. Mã nhóm đã có được ưu tiên. Khi có dấu hiệu mâu thuẫn, dòng trống tiếp tục chờ xác minh.

- Đá rời cần đủ ba dòng thuê bãi tập kết đá, thuê kho và bảo vệ (935, 1018, 933). Tháng thuê phải là tháng hạch toán hoặc tháng liền kề. Luôn giữ ngày ghi sổ của Bravo.
- Cont có thể nhận diện từ cặp 1912 và 1248. Đây là nhóm dịch vụ container, hàng đóng bên trong cần được xác minh riêng. Các chứng từ chỉ có dịch vụ 1838 hoặc chỉ có 4637 phải có dòng khác đã được Bravo gán Cont trực tiếp.
- Phí 952 hoặc 14501375 cần đi kèm dòng 928 có mã GAS gốc. Tên tàu ở đầu chứng từ phải trùng với chi tiết. Khoản phí phải tính theo một chuyến hoặc cùng số tấn với dòng 928 tùy loại phí.
- KALY cần đủ các mã 897, 900, 1031 và 1059, có thể thêm 885, mỗi mã xuất hiện một lần. Tấn 897 phải bằng 1059 và tấn tính phí 1031 phải gấp đôi 897. Mã 1059 có thể thuộc 002 hoặc 003. Khi diễn giải xe–kho và xe–tàu đổi chỗ, giữ dòng chưa rõ để xác minh. Các điều kiện này chỉ dùng để nhận diện mặt hàng. Hai dịch vụ qua cầu trong cùng chứng từ vẫn nằm trong nhóm tấn cần kiểm tra.
- Tôn cuộn cần đúng cặp 878 và 4596, dịch vụ máy tính theo số ca nguyên. Chấp nhận trạng thái 0 hoặc 1 trên cùng chứng từ, vẫn loại trạng thái 0 khỏi báo cáo chỉ lấy hóa đơn đã phát hành.

Riêng cước vận chuyển KALY trên tài khoản 51181, chỉ xét trạng thái 0, 1 hoặc 2, khoản 009. Tiêu đề phải nêu rõ KALY, tên tàu phải trùng với tuyến đường trong đúng một dòng ghi chú 1232 hoặc 1235. Các dòng cước 2343 phải ghi số xe đúng mẫu, có số tấn và tiền dương. Ghi chú có số lượng, doanh thu và thuế đều bằng 0 được giữ nguyên, không gán mặt hàng.

Các dòng bổ sung mang dấu `inferred` để phân biệt với mã có sẵn trên Bravo. Tệp Excel và dữ liệu đối chiếu chuyến chỉ dùng để rà soát bên ngoài hệ thống. Không dùng số tiền đơn lẻ để gán mặt hàng hay tự phân bổ giảm giá.

## Cấu hình đọc Bravo trên backend

1. Đặt `DASHBOARD_BUSINESS_FILE` ở thư mục riêng có quyền ghi, ví dụ `/data/business-report.json` trên Railway. Mặc định tệp nằm cạnh cơ sở dữ liệu quản trị. Không cần nạp tệp Excel hoặc JSON ban đầu.
2. Dùng biến bí mật của backend `BRAVO_SERVER`, `BRAVO_USER`, `BRAVO_PASSWORD` và tài khoản chỉ đọc. Mặc định backend xác minh chứng chỉ. Ngoại lệ tạm thời `BRAVO_TRUST_CERTIFICATE=1` chỉ có hiệu lực khi có cả `RAILWAY_SERVICE_ID` và `RAILWAY_DEPLOYMENT_ID`. Khi đó kết nối vẫn mã hóa nhưng bỏ kiểm tra danh tính máy chủ. Tắt ngoại lệ sau khi cấu hình chứng chỉ tin cậy.
3. Đặt `DASHBOARD_BRAVO_REFRESH_MINUTES=30`. Cho phép 5–1.440 phút. Để trống hoặc đặt bằng 0 để tắt truy vấn tự động. Khi có `DASHBOARD_STATE_PATH` và cấu hình Bravo hợp lệ, mặc định `DASHBOARD_BRAVO_BACKGROUND=1` kiểm tra ngay lúc khởi động rồi kiểm tra hạn cập nhật mỗi phút. Nếu gặp lỗi, thời gian chờ tăng dần. Tác vụ chỉ hoạt động khi backend đang chạy. Khi Railway ngủ hoặc dịch vụ dừng, lần khởi động tiếp theo sẽ kiểm tra lại ngay. Đặt `DASHBOARD_BRAVO_BACKGROUND=0` để chỉ kiểm tra hạn cập nhật khi người có quyền mở hoặc tải lại báo cáo.
4. Mỗi lần đến hạn, đọc lại toàn bộ năm. Nếu số chứng từ hoặc số dòng giảm, đọc thêm lần nữa và yêu cầu hai kết quả trùng nhau. Khi thiếu tháng đã có dữ liệu, sai tổng, mất kết nối hay lỗi ghi, giữ bản trước và thông báo trên giao diện. Nếu chưa có bản nào và truy vấn thất bại, API trả 503.
5. Bản cũ được lưu riêng trước lần chuyển đổi đầu tiên và khi đổi năm. Khi sang năm, hệ thống tự thử lấy kỳ mới, vẫn hiển thị năm trước cùng cảnh báo nếu chưa có chứng từ. Khi đọc bản cũ chỉ phần tổng hợp Bravo được gửi đến trình duyệt, các tháng gộp thành một danh sách. Sao lưu và giới hạn quyền tiếp cận thư mục chứa các tệp này.

Khi chi tiết hóa đơn hoặc thông tin nhận diện dòng khác bản tổng hợp đang dùng, hệ thống từ chối thao tác với HTTP 409. Chọn **Tải lại** để đọc lại năm hiện hành trước hạn khi đồng bộ được bật. Nếu Bravo vừa gặp lỗi, đợi hết thời gian thử lại. Giao diện nhắc khi đến hạn cập nhật, người dùng vẫn chủ động tải lại sau khi hoàn tất nhập liệu.

## Chốt và mở lại năm Kinh doanh

Bản lưu cũ không tự nhận hóa đơn ghi bổ sung sau khi đã tổng hợp đủ năm. Trước khi chốt hoặc sau khi có thông báo bổ sung, vào **Kinh doanh**, chọn năm cũ và kiểm tra thời điểm của bản lưu. Ví dụ, sau khi có chứng từ năm 2027, chọn năm 2026 để kiểm tra hóa đơn tháng 12 nhập muộn.

1. Quản trị viên phụ trách cả hai xí nghiệp chọn **Mở lại năm**, nhập căn cứ rồi xác nhận. Mở lại giữ nguyên số liệu đang lưu. Muốn nhận hóa đơn mới, chọn tiếp **Cập nhật hóa đơn** và ghi lý do. Hệ thống đọc lại đủ 12 tháng và yêu cầu hai lần đọc khớp nhau nếu số chứng từ hoặc số dòng giảm.
2. Đối chiếu số chứng từ, số dòng, doanh thu trước VAT và VAT với chứng từ đã hạch toán. Người được phân quyền bổ sung mặt hàng có thể vào **Mặt hàng** để bổ sung quy cách hoặc xác nhận từng dòng năm vừa mở. Mở năm không cấp quyền đề nghị hoặc duyệt điều chỉnh tài chính cho năm cũ.
3. Kiểm tra lại các dòng đã xác nhận và các điều chỉnh của tháng có dữ liệu nguồn thay đổi. Nếu hệ thống báo bản lưu hoặc quy cách đã thay đổi, chọn **Tải lại** và xem lại trước khi tiếp tục. Nút này đọc bản đang lưu. Để lấy hóa đơn bổ sung từ Bravo cho năm cũ, quản trị viên cần dùng **Cập nhật hóa đơn**.
4. Quản trị viên chọn **Chốt năm**, ghi căn cứ và xác nhận. Nếu đã đủ cả năm, có thể chốt lần đầu ngay từ bản lưu. Hệ thống đối chiếu Bravo thêm một lần và dừng chốt nếu số liệu đã đổi. Sau khi chốt, thông tin bổ sung mặt hàng sẽ khóa tới lần mở tiếp theo.
5. Quản trị viên có thể xem 20 thao tác gần nhất ở **Lịch sử quản lý năm**. SQLite lưu đầy đủ người thao tác, thời điểm, căn cứ, mã báo cáo và phiên bản quy cách. Từng lần chốt hoặc mở lại trên dashboard chỉ có hiệu lực với báo cáo nội bộ, không thay đổi sổ Bravo.

Khi sao lưu và khôi phục, giữ cùng nhau SQLite quản trị và các bản tổng hợp JSON trong thư mục riêng của backend, gồm cả tệp đuôi `.full.json` và `.revision.json`. Không xóa tệp phiên bản cũ. Nếu mất bản đã chốt hoặc mã kiểm tra không khớp, hệ thống chặn việc mở báo cáo đó để chờ khôi phục.

## Kiểm tra ngoại tuyến trước khi chốt kỳ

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
