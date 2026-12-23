# Dashboard sản lượng Cảng Nghệ Tĩnh

Ứng dụng React/Vite và FastAPI đọc SQL Server `SmartTOS` / `SmartTOS_BenThuy`, có tài khoản nội bộ và phân quyền theo xí nghiệp. Báo cáo hỗ trợ tra cứu xuống dòng tác nghiệp, kế hoạch tháng/quý/năm/khoảng ngày/chuyến, đối soát, chốt phiên bản và xuất CSV/Excel.

**Phạm vi chỉ tiêu chốt ngày 17/09/2026:** dashboard theo dõi sản lượng thông qua (tấn); không triển khai chỉ tiêu tấn bốc xếp hoặc công thức `2 × A + S + L`. Giữ cách cộng khối lượng ghi nhận đã chuẩn hóa đơn vị trong phạm vi `SANLUONG-QUACANG`, không nhân thêm hệ số tác nghiệp. TEU, chuyến tàu và các phần phân tích hiện có tiếp tục sử dụng. Tấn nguồn không tự được xem là số cân thực tế; định nghĩa và trạng thái dữ liệu thiếu vẫn được giữ trong báo cáo.

**Phân loại theo cầu cập đầu tiên** dùng quy tắc `initial-berth-v2` cho toàn bộ chuyến. Tại Cửa Lò, chuyến cập Cầu 5 (`berthId=13`) đầu tiên thuộc **Cầu 5 – Vietsun**. Chuyến cập cầu khác trước rồi chuyển Cầu 5 vẫn thuộc Nghệ Tĩnh. Hệ thống xác định thời điểm cập sớm nhất theo ATB trong lịch sử `DoBerth` và danh mục `Berth`, dùng ATA nếu thiếu ATB. Bến Thủy có danh mục cầu riêng.

API báo cáo, chi tiết và tiến độ nhận `production_scope=nghe_tinh|vietsun|unclassified`, mặc định `nghe_tinh`. Nếu nhiều cầu hợp lệ đồng thời sớm nhất và cùng phạm vi, hệ thống giữ phạm vi đó và đánh dấu cầu cụ thể chưa rõ. Nếu chưa đủ căn cứ phân loại, dashboard hiển thị số phiếu nằm ngoài hai phạm vi. Chọn **Xem phiếu chưa xác định cầu** để đọc và xuất các phiếu này trong một phiên riêng, cùng kỳ và xí nghiệp. Kế hoạch công ty chỉ áp dụng cho Nghệ Tĩnh. Bản chốt cũ vẫn được đọc và xuất theo quy tắc ban đầu.

Khi chọn chỉ tiêu **Container qua tác nghiệp**, chi tiết và Excel dùng `metric=teu` để lấy cả các phiếu có dấu hiệu làm hàng container nhưng thiếu thông tin tính TEU. Những dòng này giữ tên hàng gốc và để trống TEU. Khi chọn nhóm **Hàng container** trong cơ cấu hàng hóa, bộ lọc `cargo` vẫn chỉ lấy các mã hàng thuộc nhóm.

Khi máy local không kết nối được SQL Server, có thể chạy riêng frontend và dùng API Railway theo [hướng dẫn local qua Railway](docs/LOCAL_RAILWAY.vi.md). Chế độ này dùng tài khoản và dữ liệu quản trị trên Railway.

**Bản nâng cấp 13/09/2026:** commit `beeb1f8` đã lên `main`, GitHub Actions thành công và Railway/Vercel đã chạy bản có đăng nhập nội bộ. [Dashboard production](https://dashboard-sanluong.vercel.app) đã được kiểm tra đăng nhập, báo cáo, chi tiết, tìm chuyến và xuất Excel với dữ liệu thật từ hai nguồn SQL. KPI tấn chỉ cộng phần khối lượng có cơ sở; giữ riêng đơn vị khác và dữ liệu thiếu. Dữ liệu nguồn TOS chỉ được đọc; tài khoản, kế hoạch và báo cáo chốt lưu trong SQLite riêng trên volume `/data`. Sao lưu thủ công production và kiểm tra khôi phục đã đạt. Tài khoản, phiên đăng nhập và bản báo cáo còn nguyên sau khởi động lại. Tài khoản bàn giao yêu cầu đổi mật khẩu ở lần đăng nhập đầu; lịch backup tự động chưa bật được do Railway trả về `Not Authorized`.

## Tài liệu

- [Cảnh báo tiến độ kế hoạch, phân quyền và hướng dẫn phản hồi](docs/canh-bao-ke-hoach.md)

- [Kế hoạch nâng cấp theo giai đoạn](docs/UPGRADE_PLAN.vi.md)
- [Hướng dẫn frontend](frontend/README.md)
- [Triển khai Railway/Vercel và sao lưu](docs/DEPLOYMENT.vi.md)
- [Hiệu năng truy vấn, cache và kết quả đo](docs/QUERY_PERFORMANCE.vi.md)

Hồ sơ đối soát, script kiểm tra SQL thực và kết quả kiểm tra cũ được nén trong `outputs/archive/cleanup-*.zip`, chỉ lưu cục bộ và không đưa vào Git. File ZIP giữ đường dẫn gốc cùng `CLEANUP_MANIFEST.json` để tra lại và kiểm tra tính toàn vẹn. Bộ kiểm thử tái lập trong `tests/` dùng fixture tổng hợp.

Các thư mục chính: `backend/` chứa API, `frontend/` chứa giao diện, `tests/` chứa kiểm thử, `docs/` chứa tài liệu. `outputs/` dành cho kết quả kiểm tra cục bộ; có thể dọn các kết quả sinh lại được sau khi kiểm tra. Giữ `.env`, file thông tin đăng nhập, `backend/.data/`, môi trường Python và `frontend/node_modules/` khi vẫn cần chạy local.

## Chạy trên Windows / PowerShell

Yêu cầu Python 3.12 trở lên, Node đáp ứng phiên bản Vite trong `frontend/package-lock.json`, Microsoft ODBC Driver 17 hoặc 18 đã cài và đường mạng truy cập SQL Server.

Từ thư mục gốc dự án:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

Nếu chưa có `.env`, sao chép `.env.example` thành `.env` và điền cấu hình ở máy cục bộ. Giữ nguyên `.env` đang có nếu đã được quản trị cấu hình. `DB_DRIVER` phải khớp driver đã cài. Ưu tiên chứng chỉ SQL được tin cậy; `DB_TRUST_SERVER_CERTIFICATE=true` chỉ là ngoại lệ cần chủ hệ thống cho phép, không phải giải pháp cho lỗi mạng.

Tạo tài khoản quản trị đầu tiên (một lần cho mỗi kho dashboard mới). Lệnh từ chối ghi đè file hoặc tạo lại quản trị viên đã có; mật khẩu tạm chỉ được lưu vào file local đã được Git ignore:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m backend.manage_users bootstrap-admin --username admin --output .dashboard-access.txt
```

Đăng nhập bằng thông tin trong file rồi đổi mật khẩu theo yêu cầu. Kho local mặc định là `backend/.data/control.sqlite3`. Biến môi trường tiến trình `DASHBOARD_STATE_PATH` có thể chỉ định vị trí khác; không dùng thư mục tạm cho production. Không có mật khẩu mặc định hoặc chế độ tắt xác thực.

Chạy API:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Mở một terminal khác:

```powershell
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

Mở URL Vite in ra. Frontend gọi `/api` qua proxy phát triển. Nếu API ở cổng khác, cấu hình biến proxy được mô tả trong `frontend/README.md`. `VITE_API_URL` là đường dẫn kết thúc ở `/api` khi triển khai API khác origin; phải cấu hình CORS exact origin tương ứng. Không đưa bí mật SQL vào biến `VITE_*`.

### Railway API và Vercel frontend

Với bản có đăng nhập/kế hoạch, làm theo [hướng dẫn triển khai](docs/DEPLOYMENT.vi.md) để cấu hình volume `/data`, entrypoint và tài khoản quản trị. Production hiện có volume 500 MB, `DASHBOARD_STATE_PATH=/data/control.sqlite3` và `RAILWAY_RUN_UID=0`; entrypoint hạ quyền API xuống UID `10001`. Đặt rõ `PORT=8000` để khớp Docker CMD và Target Port; runtime `PORT=8080` đã gây lỗi healthcheck ở lần triển khai đầu. Healthcheck công khai là `/api/health/live`; `/api/health` kiểm tra SQL và yêu cầu quyền quản trị. Một instance/worker giữ kho SQLite và bộ nhớ bản báo cáo nhất quán.

Railway dùng biến môi trường của service, không tự đọc tệp `.env` trên máy phát triển. Trong **Variables** của service API, đặt `DB_SERVER`, `DB_DATABASE`, `DB_USERNAME`, `DB_PASSWORD`, `DB_DRIVER` và các lựa chọn TLS theo cấu hình SQL đã được quản trị xác nhận. Lưu thông tin đăng nhập trong Railway Variables, không ghi vào Git hoặc biến frontend. Dockerfile cài ODBC Driver 17; `DB_DRIVER` phải khớp driver này.

Domain frontend chính được cấu hình bằng `FRONTEND_ORIGIN`, mặc định là `https://dashboard-sanluong.vercel.app`. `CORS_ORIGINS` là danh sách origin bổ sung ở dạng JSON, ví dụ `["http://localhost:5173","http://127.0.0.1:5173"]`. Mỗi origin gồm scheme và host/port, không có đường dẫn hoặc dấu `/` cuối; không dùng wildcard. Trên Vercel, đặt `VITE_API_URL=https://dashboardsanluong-production-1761.up.railway.app/api` rồi build lại khi đổi biến này. Xem [biên bản chuyển Railway ngày 27/09/2026](docs/CHUYEN_RAILWAY_20260927.vi.md).

Sau khi áp dụng thay đổi Variables trên Railway, triển khai lại service. Kiểm tra OPTIONS với `Origin` là domain Vercel phải trả 200 cùng `Access-Control-Allow-Origin` đúng domain. GET báo cáo cũng phải có header này kể cả khi trả lỗi. `503 DATABASE_UNAVAILABLE` là lỗi cấu hình/kết nối SQL cần kiểm tra riêng, không phải lỗi CORS; không thay bằng dữ liệu mẫu hoặc tắt kiểm tra TLS để che lỗi.

#### Chuyển cấu hình TLS từ bản cũ

Bản cũ ghi cố định `Encrypt=yes;TrustServerCertificate=yes`. Bản hiện tại vẫn bật mã hóa nhưng mặc định xác minh chứng chỉ (`DB_ENCRYPT=true`, `DB_TRUST_SERVER_CERTIFICATE=false`). Đủ ba biến đăng nhập chưa bảo đảm kết nối được nếu máy chủ dùng chứng chỉ tự ký hoặc CA chưa được client tin cậy.

Cách triển khai lâu dài là dùng chứng chỉ hợp lệ trên SQL Server, cài CA cần thiết vào trust store của container và giữ `DB_TRUST_SERVER_CERTIFICATE=false`. Tên máy chủ kết nối phải phù hợp với chứng chỉ. Xem [hướng dẫn chứng chỉ của Microsoft ODBC trên Linux](https://learn.microsoft.com/en-us/sql/connect/odbc/linux-mac/connection-string-keywords-and-data-source-names-dsns?view=sql-server-ver17).

Nếu quản trị cho phép khôi phục tạm chính sách kết nối của bản cũ, cấu hình rõ trong Railway Variables rồi Deploy:

```dotenv
DB_ENCRYPT=true
DB_TRUST_SERVER_CERTIFICATE=true
```

Ngoại lệ này giữ mã hóa đường truyền nhưng bỏ xác minh danh tính máy chủ qua chứng chỉ. Không đặt `DB_ENCRYPT=false`; ứng dụng không tự hạ mức bảo vệ hoặc thử lại bằng chính sách TLS yếu hơn khi kết nối lỗi.

Deploy Logs chỉ ghi loại lỗi và SQLSTATE đã được lọc: `missing_configuration`, `tls_certificate`, `tls_handshake`, `authentication`, `timeout`, `network`, `connection`, `driver_configuration` hoặc `unknown`. `connection` biểu thị chưa đủ bằng chứng để phân loại chi tiết hơn. Kiểm tra dòng này để phân biệt lỗi chứng chỉ với lỗi mạng/tài khoản; không chia sẻ mật khẩu hoặc toàn bộ chuỗi kết nối trong quá trình xử lý.

#### Kiểm tra số liệu trên dashboard

- Các nút chọn nhanh hôm nay, tuần này, tháng này và năm nay theo giờ Việt Nam. Khoảng ngày nhập tay và các kỳ lịch sử giữ nguyên. Khi chuyển ngày, dashboard chờ người dùng đóng chi tiết hoặc xử lý xong bộ lọc đang sửa.
- Trong **Tổng quan**, chọn lý do dưới SmartTOS để xem các phiếu liên quan. Mỗi phiếu được đếm một lần theo xí nghiệp và ID, có thể mang nhiều cảnh báo. Danh sách hiển thị tối đa 500 phiếu ưu tiên. Thu hẹp kỳ hoặc xí nghiệp nếu cần xem thêm.
- Mục **Độ đầy đủ số liệu** tách riêng ô container có số lượng đúng bằng 0 và khối lượng trống. Các ô này vẫn có trong số bản ghi và chi tiết gốc. Khi tính độ đầy đủ của tấn, chỉ tách ô có đơn vị khối lượng TAN hợp lệ và mã cỡ container đi với CONT, GIO, CAI hoặc hàng Khác đi với CONT. Nếu toàn bộ đều trống, báo cáo không xác nhận đủ tấn. Dòng còn số lượng hoặc chưa nhập số lượng vẫn cần kiểm tra.
- Cột **Hướng kiểm tra** trong Excel và CSV giúp tìm chứng từ cần xem. Với khách hàng, kiểm tra phiếu nếu thiếu mã hoặc tra danh mục tại đúng xí nghiệp khi có mã mà thiếu tên.
- DWT là trọng tải khai báo của tàu. Khi một phiếu vượt DWT, kiểm tra cả thông tin tàu và chứng từ cân. Tấn trên phiếu vẫn nằm trong tổng tạm tính. Khi đơn vị, khối lượng hoặc cỡ container chưa đủ căn cứ, hệ thống không tự quy đổi. Chỉ tiêu tạm tính chưa đủ căn cứ xác nhận hoàn thành kế hoạch.
- Cảnh báo Bravo chỉ hiện với quyền xem doanh thu toàn công ty. Xem [hướng dẫn Kinh doanh](scripts/bravo_revenue/README.md) để tra cứu quy cách, năm lưu và phạm vi số liệu xuất Excel.

#### Theo dõi lỗi tải dữ liệu gián đoạn

Dashboard và chi tiết chuyến tự thử lại GET **một lần** sau 500 ms khi `fetch` lỗi mạng hoặc HTTP 502/503/504. Hai lần dùng chung hạn chờ: 45 giây thông thường, 90 giây riêng báo cáo kỳ 93–366 ngày. Đổi bộ lọc/trang hoặc đóng chi tiết sẽ hủy yêu cầu và lần thử lại. Lỗi cấu trúc/JSON và lỗi bộ lọc không được thử lại. Nút **Thử lại** khi chưa tải được báo cáo cho phép dùng cache còn hạn; nút **Tải lại**, **Thử cập nhật lại** và lần cập nhật tự động chủ động đọc mới, bỏ qua cache.

Nếu cập nhật thất bại khi đã có báo cáo của cùng bộ lọc, giao diện giữ số liệu lần đọc trước và hiện rõ cảnh báo chưa cập nhật được; thời điểm đọc nguồn không đổi. Khi chưa có báo cáo hoặc đổi bộ lọc, lỗi không được thay bằng dữ liệu kỳ khác hay số 0. Cơ chế này không coi số liệu cũ là số liệu mới.

Log kết nối có `elapsed_ms`. Lỗi đọc báo cáo và kiểm tra sức khỏe còn có `operation=query|health`, `phase=cursor|execute|fetch|row_limit`, `category`, `sqlstate` và `elapsed_ms`. Ngoài nhóm lỗi kết nối, các nhóm truy vấn gồm `permission`, `schema`, `deadlock`, `transaction_conflict`, `cancelled`, `query` và `row_limit`. Log không chứa câu SQL, tham số, dữ liệu trả về hay nội dung lỗi driver nguyên bản.

Khi lỗi tái diễn, đối chiếu thời điểm, mã HTTP và Deploy Logs: lỗi kết nối khác lỗi `DATABASE_QUERY_FAILED` sau khi đã kết nối. Kiểm tra `/api/health` và một báo cáo cùng kỳ riêng biệt. Không tự tăng timeout hoặc đổi quy tắc sản lượng khi chưa xác định bước lỗi. Nếu lỗi tập trung ở lần mở đầu tiên sau thời gian không dùng, kiểm tra service có bật **Serverless** hay không; Railway ghi nhận lần đánh thức có thể trả 502 trong [tài liệu Serverless](https://docs.railway.com/deployments/serverless). Đây là hướng kiểm tra có điều kiện, không phải khẳng định service đang bật chế độ này.

## API và hợp đồng báo cáo

```text
GET /api/dashboard?start_date=2026-08-01&end_date=2026-08-31&terminal=all
GET /api/voyages/cua_lo/{voyage_id}?start_date=2026-08-01&end_date=2026-08-31&page=1&page_size=25
GET /api/reports/{report_id}/operations
GET /api/reports/{report_id}/export.xlsx
GET /api/reports/{report_id}/plan-progress
GET /api/voyages/cua_lo/{voyage_id}/progress
GET /api/health/live
```

API dữ liệu nhận `Authorization: Bearer <token>` từ `POST /api/auth/login`; người dùng chỉ xem xí nghiệp được cấp. Phiên có hạn 8 giờ, thu hồi khi đổi mật khẩu hoặc quyền. Các API kế hoạch, đối soát, báo cáo chốt yêu cầu quyền tương ứng; toàn bộ endpoint cũ cũng được bảo vệ.

`meta.report_id` định danh tập dòng nguồn của lần đọc. Các tổng, drilldown, chi tiết chuyến với `report_id` và Excel dùng lại tập này, không đọc SQL riêng mỗi lần bấm. Instance API dùng `REPORT_CACHE_TTL_SECONDS`, mặc định **120 giây**, chỉ nhận số nguyên **1–300**; cả cache RAM và thời hạn dùng lại cache ổ đĩa nhận cấu hình này. Nút **Tải lại** bỏ qua cache. Cache hit giữ nguyên `meta.source_read_at` và `report_id`; không cập nhật thời điểm nguồn chỉ vì người dùng mở lại màn hình.

Bản tra cứu vẫn có hạn 15 phút: RAM giữ 8 bản/100.000 dòng, `report-cache.sqlite3` giữ thêm tối đa 128 bản/1.000.000 dòng/128 MiB nội dung nén. Khi bản bị loại khỏi RAM hoặc API khởi động lại, có thể đọc lại từ ổ đĩa; hết hạn hoặc không còn bản lưu trả HTTP 410 và cần tải báo cáo mới. Mỗi báo cáo tối đa 100.000 dòng; giới hạn dung lượng không được tăng trong bản tối ưu này. Các yêu cầu trùng đang chạy được gom lại trong một worker; không cache lỗi, không trả số 0 thay lỗi nguồn. Đây là bản dữ liệu tại tầng ứng dụng, không phải bảo đảm snapshot giao dịch đồng thời giữa hai SQL database.

Bản tối ưu ngày 17/09/2026 đã triển khai Railway thành công, deployment `1e75f49a-9a2c-42f0-8a41-2551d20ea92f`, hash module khớp gói phát hành. Truy vấn tạo danh sách `JobMethod` đủ điều kiện một lần cho mỗi nguồn, giữ nguyên điều kiện `SANLUONG-QUACANG`, quy tắc cầu đầu và KPI; không tạo index hay sửa bảng nguồn. Runtime giữ UID `10001`, timeout SQL 20 giây và cache 120 giây. Đo báo cáo 01/01–17/09/2026, `all`/`nghe_tinh`, trực tiếp trong tiến trình production: đọc mới **19,502 giây**, cache RAM **0,0057 giây**, đọc cache ổ đĩa bằng service mới **0,2262 giây**. Số liệu khớp bản trước, tấn vẫn `partial`; đây không phải độ trễ trình duyệt hay SLA. [Hồ sơ hiệu năng](docs/QUERY_PERFORMANCE.vi.md) giữ cả số đo bản cũ và ứng viên để đối chiếu.

Kiểm thử bản này: **464 backend, 110 frontend đạt; lint/build đạt**. Payload thật đã qua các hàm kiểm tra của frontend bằng Node; health Railway và qua proxy Vite trả 200. Tài khoản, kế hoạch và lịch sử giữ nguyên; bản sao trước nâng cấp kiểm tra khôi phục đạt trên container và local. Frontend local tại `http://127.0.0.1:5173` đã cập nhật, nhưng chưa push Git hoặc triển khai lại Vercel; chưa kiểm tra trực quan bằng trình duyệt trong lượt này.

Kế hoạch nhập tay hoặc xem trước file `.xlsx` theo mẫu `/api/plans/template.xlsx`, lưu nháp rồi duyệt theo số văn bản. Hỗ trợ kỳ tháng, quý, năm, khoảng ngày tùy chọn và chuyến tàu; tách tấn/TEU, giữ phiên bản. Dashboard có bộ lọc Quý 1–4 theo năm và thanh tiến độ tấn thông qua với 5 mức màu. Endpoint `/api/reports/{report_id}/throughput-progress` đối chiếu cùng phiên báo cáo với mục tiêu được duyệt, bắt đầu đúng ngày đầu kỳ và bao phủ khoảng thực tế; không tự chia chỉ tiêu theo ngày hoặc cộng chồng các loại kỳ. Thiếu kế hoạch hoặc mẫu số 0 không tính tỷ lệ; dữ liệu chưa đầy đủ chỉ có tỷ lệ tạm tính, chưa xác nhận đạt kế hoạch. [Hướng dẫn sử dụng kế hoạch](docs/KE_HOACH_SAN_LUONG.vi.md).

Chốt báo cáo lưu bản tổng và các dòng nguồn tại máy chủ thành phiên bản bất biến. So sánh chỉ áp dụng cùng kỳ/xí nghiệp, nhận diện cả thay đổi chi tiết dù tổng không đổi. Ghi chú đối soát lưu theo xí nghiệp + ID tác nghiệp, có lịch sử; không cập nhật phiếu gốc TOS.

`terminal`: `all`, `cua_lo`, `ben_thuy`. Mặc định từ đầu tháng đến ngày hiện tại tại Việt Nam. Kỳ tối đa 366 ngày, gồm cả ngày kết thúc, không chọn ngày tương lai. Kỳ đối chiếu là khoảng liền trước có cùng số ngày.

Response gồm `overview`, `cargo`, `history` (tháng), `daily_history` (ngày), `terminals`, `directions`, `customers`, `native_units`, `voyages`, `efficiency`, `yard`, `meta`. Các panel sản lượng dùng cùng tập kết quả truy vấn. `meta.metric_coverage` chứa trạng thái và số dòng đủ/thiếu dữ liệu từng chỉ tiêu; `native_units` giữ riêng các đơn vị chưa cộng được vào tấn. Chỉ tiêu không có giá trị đã biết trả `null`, không có bản ghi trả 0. `meta` còn chứa bộ lọc, kỳ đối chiếu, thời điểm tổng hợp, ngày nghiệp vụ mới nhất theo nguồn và định nghĩa.

`voyages` là danh sách các chuyến được đếm trong KPI, lấy từ cùng tập tác nghiệp qua cảng và cùng bộ lọc. Khóa chuyến gồm xí nghiệp + ID chuyến; không gộp theo tên tàu. Mở một chuyến gọi `/api/voyages/{terminal}/{voyage_id}` để đọc thông tin tàu, ngày đến/rời thực tế, sản lượng theo hàng/ngày và các phiếu tác nghiệp phân trang. ID trong ví dụ chỉ minh họa; lấy ID thực từ danh sách. Không có chuyến hợp lệ trong kỳ trả 404. `page_size` tối đa 100; đây là chi tiết trong kỳ lọc, không tự mở rộng sang toàn vòng đời chuyến.

Mỗi dòng chi tiết tương ứng một `TallyShift`, định danh bằng `tallyShiftId`; đây là dòng tổng hợp tác nghiệp, không phải một lượt xe hay một phiếu cân. Ngày lấy từ `shiftDate`, ca lấy qua `shiftId` → `Shift.shiftCode`, số lượng từ `quantityTotalSum`, trọng lượng từ `weightNetSum`, giữ nguyên đơn vị nguồn. Phạm vi chỉ gồm dòng chưa xóa, chuyến tàu vật lý hợp lệ, hướng xếp/dỡ và phương án thuộc nhóm `SANLUONG-QUACANG`. Không cộng thêm bảng nguồn lực vào sản lượng vì một tác nghiệp có thể có nhiều nguồn lực.

Chi tiết nhận `operation_filter=all|with_values|missing_weight`, mặc định API là `all`. Giao diện chủ động chọn `with_values`: số lượng **hoặc** trọng lượng nguồn có giá trị khác 0, bao gồm điều chỉnh âm và đơn vị ngoài tấn. `missing_weight` lấy trọng lượng nguồn `NULL`; dòng có số lượng khác 0 nhưng thiếu trọng lượng có thể thuộc cả hai bộ lọc. Lọc bảng trước khi phân trang, sau khi tổng hợp toàn bộ dòng đủ điều kiện; bộ lọc không đổi `header`, `summary`, `cargo`, `daily` hoặc `native_units`. `operations.total` là số dòng sau lọc; `total_all` và `counts.all` là tổng dòng nguồn, bằng `summary.record_count`; `counts` chứa số dòng của từng bộ lọc. Khi không có dòng khớp bộ lọc, trang 1 vẫn trả 200 với `rows=[]`, `total_pages=0`; trang vượt phạm vi trả 422.

Không tự chuyển trọng lượng thiếu thành 0 hoặc ước tính từ số container. Cờ `isChecked` không được dùng làm điều kiện sản lượng: cần xác nhận quy trình duyệt tại nguồn trước khi thêm quy tắc này. API vẫn cung cấp trạng thái độ đầy đủ của số liệu trong metadata.

Theo yêu cầu giao diện hiện tại, các lưu ý rải dưới KPI và khung cảnh báo vàng được ẩn. Định nghĩa và metadata vẫn có trong mục nguồn dữ liệu thu gọn/API/CSV; cách tính và phân biệt NULL với 0 không thay đổi. Ngày rời chưa ghi nhận không được suy thành trạng thái tàu đang ở cảng.

Cơ cấu hàng hóa gộp các mã 20F/20E/20R/40F/40E/40R/45F/45E thành **Hàng container**, áp dụng chung cho dashboard, CSV và tổng hợp chi tiết chuyến; phiếu vẫn giữ mã gốc. Biểu đồ hàng xếp giảm dần theo tấn, cho mở rộng danh sách và giữ riêng giá trị 0/chưa có số tấn. Logo chính thức được import từ `frontend/src/assets` để Vite quản lý đường dẫn và đóng gói cùng bản build.

- HTTP 200 + `meta.status=empty`: truy vấn thành công, không có dòng phù hợp bộ lọc; không chứng minh ngày đã chốt đủ dữ liệu.
- HTTP 503: lỗi kết nối/truy vấn; không có dữ liệu mẫu thay thế.
- HTTP 422: bộ lọc không hợp lệ.
- `business_rules_verified=false`: công thức nghiệp vụ chưa được ký duyệt. Chỉ đổi trạng thái sau khi cập nhật code/quy tắc và có bằng chứng đối soát.
- Hiệu suất và tỷ lệ kho/bãi chưa đủ cơ sở tính nên trả trạng thái chưa khả dụng, không trả số giả.

Các endpoint cũ được giữ để đọc từng phần nhưng chúng cũng tổng hợp cùng bộ dữ liệu. Frontend nên gọi một `/api/dashboard` để tránh nhiều lần đọc nguồn và khác thời điểm giữa các lần gọi.

## Khảo sát nguồn

```powershell
.\.venv\Scripts\python.exe -m backend.inspect_database --mode schema
.\.venv\Scripts\python.exe -m backend.inspect_database --mode views
.\.venv\Scripts\python.exe -m backend.inspect_database --mode methods --database SmartTOS --start-date 2026-08-01 --end-date 2026-08-07
.\.venv\Scripts\python.exe -m backend.inspect_database --mode metrics --start-date 2026-08-01 --end-date 2026-08-07
```

Lệnh dùng truy vấn SELECT cố định, khoảng ngày có giới hạn, timeout và đóng kết nối; không cập nhật database. Tệp khảo sát có thể chứa dữ liệu doanh nghiệp: giữ trong phạm vi nội bộ. `ApplicationIntent=ReadOnly` hỗ trợ định tuyến kết nối; quyền tài khoản do SQL Server quyết định, không được xem cờ này là cơ chế chặn ghi. Xem [Microsoft về định tuyến chỉ đọc](https://learn.microsoft.com/en-us/sql/database-engine/availability-groups/windows/configure-read-only-routing-for-an-availability-group-sql-server?view=sql-server-ver17).

## Kiểm tra

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q tests
.\.venv\Scripts\python.exe -m compileall -q backend
cd frontend
npm test
npm run lint
npm run build
npm audit
```

Kiểm thử không ghi database nguồn. Browser smoke test dùng dữ liệu fixture tách biệt với chế độ chạy ứng dụng; xem hướng dẫn ở đầu `tests/browser_smoke.py` khi chạy kiểm thử giao diện.

## Container và triển khai

Dockerfile dùng build context `backend/`, chỉ copy module chạy API và chạy dưới user riêng. Cần cung cấp biến môi trường khi chạy; không đóng gói `.env` vào image. Cài ODBC theo [hướng dẫn chính thức Microsoft](https://learn.microsoft.com/en-us/sql/connect/odbc/linux-mac/installing-the-microsoft-odbc-driver-for-sql-server?view=sql-server-ver17).

Đã build image Docker và kiểm tra container với volume thử riêng: hạ quyền API, đăng nhập/đổi mật khẩu, giữ tài khoản và kế hoạch sau khởi động lại, sao lưu online và kiểm tra khôi phục. Commit `beeb1f8` đã triển khai lên Railway/Vercel; API production chạy dưới UID `10001` và health có xác thực đã kết nối được cả hai nguồn SQL. Quản trị viên đầu tiên được khởi tạo trên database mới riêng, sao lưu online rồi tải vào volume đã xác nhận trống trước khi deploy. Bản sao thủ công từ volume production đã được kiểm tra khôi phục trên database tạm ở container/local với dấu vết nội dung khớp. Sau khởi động lại production, phiên đăng nhập vẫn hợp lệ và bản báo cáo cũ được phục hồi từ ổ đĩa mà không truy vấn lại SQL. Yêu cầu bật lịch backup volume trả `Not Authorized`, chưa xác định nguyên nhân. Xem [hướng dẫn triển khai](docs/DEPLOYMENT.vi.md).

Workflow `.github/workflows/verify.yml` chạy kiểm thử backend, frontend, trình duyệt bằng dữ liệu tổng hợp và kiểm tra Docker khi push/PR. Có thể kiểm tra container local bằng `.\.venv-audit\Scripts\python.exe -B tests/container_smoke.py --image dashboard-sanluong:local-review` sau khi build image tương ứng.
