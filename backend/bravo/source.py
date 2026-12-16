"""Read the permitted Bravo sales documents without writing business data."""
from contextlib import closing
import getpass
import os
import re
from datetime import date, datetime, timedelta, timezone

from .cargo import classify

DATABASE = "B10_CangNgheTinh_Data"
DRIVERS = ("ODBC Driver 18 for SQL Server", "ODBC Driver 17 for SQL Server")

CATALOGUE_SQL = """
SELECT g.Id, g.Code, g.Name FROM dbo.B20Item g
JOIN dbo.B20Item parent ON parent.Id = g.ParentId
WHERE parent.Name = N'Mặt Hàng' AND g.IsActive = 1
"""

# Only select fields required for the aggregate checks. The document identifier
# never goes into the presentation model. Include out-of-scope lines here to
# reconcile the header before selecting revenue accounts.
SALES_SQL = """
WITH hdr AS (
    SELECT h.Id, h.BranchCode, h.Stt, h.DocCode, h.DocDate, h.EInvoiceStatus,
           h.GrossWeight, h.EInvoiceNo, h.Description,
           CASE WHEN TRY_CONVERT(bigint, h.DocNo) > 0
                     AND TRY_CONVERT(bigint, h.DocNo) = TRY_CONVERT(bigint, h.AtchDocNo)
                THEN 1 ELSE 0 END AS matching_reference,
           h.TotalAmount, h.TotalAmount0, h.TotalAmount3,
           COUNT_BIG(*) OVER (PARTITION BY h.BranchCode,h.DocCode,h.Stt) AS copies
    FROM dbo.B30AccDocSales AS h
    WHERE h.DocDate >= ? AND h.DocDate < ? AND h.DocCode='HD'
      AND h.IsActive=1 AND h.IsDraftData=0 AND h.Posted=1
      AND h.DocStatus=4 AND h.PostGL=1 AND h.PostSL=1
)
SELECT h.Id AS doc, h.copies, h.DocDate AS booked, h.EInvoiceStatus AS invoice_status,
       h.GrossWeight AS gross_weight, h.EInvoiceNo AS invoice_number,
       h.matching_reference,
       h.TotalAmount AS gross, h.TotalAmount0 AS subtotal, h.TotalAmount3 AS vat,
       d.Id AS line, d.CreditAccount2 AS account, e.Code AS category,
       d.Amount2 AS amount, d.Amount3 AS tax, d.ItemId AS service, service.Name AS service_name,
       d.GroupItemId AS group_id, g.Code AS group_code, g.Name AS group_name,
       gp.Id AS group_parent, gp.Name AS group_parent_name,
       h.Description AS header_description, d.Description AS detail_description,
       CASE WHEN gp.Name=N'Mặt Hàng' THEN g.Id END AS commodity,
       CASE WHEN gp.Name=N'Mặt Hàng' THEN g.Name END AS cargo_name,
       CASE WHEN service.Name=N'Tiền thuê căng tin' THEN 1 ELSE 0 END AS canteen,
       d.Unit AS uom, d.Quantity AS qty
FROM hdr AS h
LEFT JOIN dbo.B30AccDocSales1 AS d ON d.Stt=h.Stt AND d.BranchCode=h.BranchCode
     AND d.DocCode=h.DocCode AND d.IsActive=1
LEFT JOIN dbo.B20ExpenseCatg AS e ON e.Id=d.ExpenseCatgId
LEFT JOIN dbo.B20Item AS g ON g.Id=d.GroupItemId
LEFT JOIN dbo.B20Item AS gp ON gp.Id=g.ParentId
LEFT JOIN dbo.B20Item AS service ON service.Id=d.ItemId
ORDER BY h.Id,d.Id
"""


def _quoted(value):
    return "{" + value.replace("}", "}}") + "}"


def read_sales(year, last_month, *, first_month=1, trust_certificate=False, unattended=False,
               timeout_seconds=30):
    """Read posted sales for the inclusive month range, through today in Vietnam."""
    if (any(type(v) is not int for v in (year, first_month, last_month))
            or not 1 <= first_month <= last_month <= 12):
        raise ValueError("Kỳ Bravo phải có năm nguyên và tháng bắt đầu, kết thúc từ 1 đến 12.")
    if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 30:
        raise ValueError("Thời gian chờ truy vấn Bravo phải từ 1 đến 30 giây.")
    start = date(year, first_month, 1)
    # A dated invoice can be entered before its reporting day. Do not count it early.
    today = datetime.now(timezone(timedelta(hours=7))).date()
    if start > today:
        raise ValueError("Kỳ Bravo chưa bắt đầu.")
    end = date(year + 1, 1, 1) if last_month == 12 else date(year, last_month + 1, 1)
    end = min(end, today + timedelta(days=1))
    driver = os.getenv("BRAVO_DRIVER") or os.getenv("DB_DRIVER") or DRIVERS[0]
    if driver not in DRIVERS:
        raise ValueError("Chỉ hỗ trợ ODBC Driver 17 hoặc 18 for SQL Server.")
    server = os.getenv("BRAVO_SERVER", "").strip()
    user = os.getenv("BRAVO_USER", "").strip()
    if unattended:
        password = os.getenv("BRAVO_PASSWORD")
    else:
        server = server or input("Máy chủ SQL (host,port) > ").strip()
        user = user or input("Tên đăng nhập SQL > ").strip()
        password = getpass.getpass("Mật khẩu SQL > ")
    if not server or not user or not password:
        raise ValueError("Thiếu thông tin kết nối Bravo.")
    dsn = (
        f"DRIVER={_quoted(driver)};"
        f"SERVER={_quoted('tcp:' + server)};DATABASE={DATABASE};"
        f"UID={_quoted(user)};PWD={_quoted(password)};"
        "APP=BravoRevenueReadOnly;ApplicationIntent=ReadOnly;Encrypt=yes;"
        f"TrustServerCertificate={'yes' if trust_certificate else 'no'};"
    )
    import pyodbc

    try:
        with closing(pyodbc.connect(dsn, autocommit=True, readonly=True, timeout=10)) as conn:
            conn.timeout = timeout_seconds
            if conn.execute("SELECT DB_NAME()").fetchval() != DATABASE:
                raise ValueError("Dừng đọc vì database không đúng phạm vi.")
            conn.execute("SET LOCK_TIMEOUT 4000; SET DEADLOCK_PRIORITY LOW; SET NOCOUNT ON")
            with closing(conn.cursor()) as cursor:
                cursor.execute(CATALOGUE_SQL)
                catalogue = cursor.fetchall()
                cursor.execute(SALES_SQL, start, end)
                rows = cursor.fetchall()
        return classify(rows, catalogue)
    except pyodbc.Error as error:
        # Never include the connection string or server diagnostics in the report.
        state = str(error.args[0]) if error.args else ""
        if not re.fullmatch(r"[A-Z0-9]{5}", state):
            state = "ODBC"
        raise RuntimeError(f"Không đọc được Bravo (SQLSTATE {state}).") from None
