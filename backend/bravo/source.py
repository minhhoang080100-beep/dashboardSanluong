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
_SALES_QUERY = """
WITH hdr AS (
    SELECT h.Id, h.BranchCode, h.Stt, h.DocCode, h.DocDate, h.EInvoiceStatus,
           h.GrossWeight, h.EInvoiceNo, h.Description,{header_fields}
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
       h.matching_reference,{lookup_fields}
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
SALES_SQL = _SALES_QUERY.format(header_fields="", lookup_fields="")
# Only for document lookups and the restricted specification editor.
# No search value is sent to SQL.
_DOCUMENT_SQL = _SALES_QUERY.format(
    header_fields=" h.DocNo, h.AtchDocNo, h.DocSerialNo,",
    lookup_fields=" h.DocNo AS doc_no, h.AtchDocNo AS attachment_no, h.DocSerialNo AS doc_serial,",
)


def document_key(number, serial):
    """Normalize only verified numeric identifiers. Preserve punctuation in the serial."""
    if (isinstance(number, str) and re.fullmatch(r"[0-9]{1,20}", number)
            and isinstance(serial, str) and re.fullmatch(r"[A-Za-z0-9._/-]{1,20}", serial)):
        normalized = number.lstrip("0")
        if normalized:
            return normalized, serial.upper()
    return None


def _verified_document(row):
    if not isinstance(row.doc_serial, str):
        return None
    serial = row.doc_serial.strip()
    key = document_key(row.doc_no, serial)
    return key if key and document_key(row.attachment_no, serial) == key else None


def _quoted(value):
    return "{" + value.replace("}", "}}") + "}"


def read_sales(year, last_month, *, first_month=1, trust_certificate=False, unattended=False,
               timeout_seconds=30, document=None, spec_details=False):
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
                cursor.execute(_DOCUMENT_SQL if document or spec_details else SALES_SQL, start, end)
                rows = cursor.fetchall()
        if spec_details and not document:
            documents = {r.doc: ref for r in rows if (ref := _verified_document(r))}
            return classify(rows, catalogue, spec_documents=documents)
        if not document:
            return classify(rows, catalogue)
        # Retain only a match flag, never raw document numbers or serials.
        matched = {r.doc for r in rows if _verified_document(r) == document}
        return classify(rows, catalogue, matched_docs=matched)
    except pyodbc.Error as error:
        # Never include the connection string or server diagnostics in the report.
        state = str(error.args[0]) if error.args else ""
        if not re.fullmatch(r"[A-Z0-9]{5}", state):
            state = "ODBC"
        raise RuntimeError(f"Không đọc được Bravo (SQLSTATE {state}).") from None
