"""Source-specific checks for the 2026 templates. Never change either source."""
import re
from contextlib import closing
from decimal import Decimal

from openpyxl import load_workbook


def _terms(value):
    """Parse only literal sums in the thousand-dong template. Never execute Excel."""
    if not isinstance(value, str) or not re.fullmatch(r"=\d+(?:\.\d{1,3})?(?:[+-]\d+(?:\.\d{1,3})?)*", value):
        return ()
    return tuple(int(Decimal(v) * 1000) for v in re.findall(r"[+-]?\d+(?:\.\d+)?", value))


def _reference(row):
    return f"{row['sheet']} · dòng {row['row']}"


def _checks(cells, ledger, by_month, mode):
    """Keep hypotheses out of the amounts, including when a source changes."""
    def candidate(m, field, amount, label):
        by_month[m][mode]["audit"]["evidence"].append(
            dict(metric=field, amount=amount, label=label))

    for m, month in by_month.items():
        audit = month[mode]["audit"]
        audit["evidence"] = []
        lines = [r for r in ledger if r["month"] == m]
        # Check for VAT included in one source's main book but missing from F7.
        base = [r for r in lines if r["unit"] == "bt" and r.get("kind") == "main" and r["gross"]]
        extra = [r for r in lines if r["unit"] == "bt" and r.get("kind") == "other" and r["gross"]]
        vat = _terms(cells[m]["F7"])
        if base and extra and len(vat) == 1 and all(r["vat"] is not None for r in base + extra):
            if abs(vat[0] - sum(r["vat"] for r in base)) <= 500:
                candidate(m, "vat", sum(r["vat"] for r in extra),
                          "F7 gần bằng VAT sổ chính Bến Thủy. Kiểm tra thêm phần thu khác ở " + extra[0]["sheet"] + ".")
        # Check a separate literal included in VAT but missing an allocation.
        tax = _terms(cells[m]["D7"])
        if len(tax) >= 3 and tax[-1] > 0:
            orphans = [r for r in lines if r["unit"] == "cl" and r["gross"] == tax[-1]
                       and r["net"] is None and not any(r["itemsGross"].values())]
            if len(orphans) == 1:
                candidate(m, "vat", -tax[-1], "D7 cộng riêng khoản trùng tổng chưa phân bổ tại "
                          + _reference(orphans[0]) + ". Xác nhận đây có phải tiền thuế.")
        if m - 1 in by_month and audit["vatOnly"]:
            previous = by_month[m - 1][mode]["audit"]
            if audit["vatOnly"] == -previous["vatOnly"]:
                for n, item in ((m - 1, previous), (m, audit)):
                    candidate(n, "vat", item["vatOnly"],
                              f"Nhóm chỉ phát sinh VAT tháng {m - 1} và {m} có tổng đối dấu. Cần kiểm tra chứng từ điều chỉnh.")

    # The June office addition matches one August office line. July and August
    # revenue in Bravo uses a specific service, so this remains a hypothesis.
    if not {6, 7, 8}.issubset(by_month):
        return
    june, august = _terms(cells[6]["C16"]), _terms(cells[8]["C16"])
    if (len(june) != 2 or june[1] <= 0 or cells[7]["C16"] is not None
            or len(august) != 2 or august[1] >= 0 or cells[7]["C7"] is not None):
        return
    lines = [r for r in ledger if r["month"] == 8 and r["unit"] == "vp" and r["net"] == june[1]]
    rent = {n: by_month[n][mode]["audit"] for n in (6, 7, 8)}
    if (len(lines) != 1 or rent[6]["rentNet"] or rent[7]["rentNet"] <= 0
            or abs(rent[8]["rentNet"] - august[0]) > 500):
        return
    candidate(6, "net", -june[1], "Phần cộng thêm ở C16 trùng tiền trước thuế tại " + _reference(lines[0]) + ".")
    candidate(7, "net", rent[7]["rentNet"], "Bravo có tiền thuê căng tin, ô C16 đang trống.")
    candidate(7, "vat", rent[7]["rentVat"], "Thuế tiền thuê căng tin, ô C7 đang trống.")
    candidate(8, "net", rent[8]["rentNet"] - sum(august), "Tiền thuê căng tin Bravo trừ số thuê hạ tầng ở C16.")


def attach_evidence(path, ledger, result):
    if ledger is None or result["year"] != 2026:
        return
    months = {month["month"]: month for month in result["months"]}
    cells = {}
    with closing(load_workbook(path, read_only=True, data_only=False, keep_links=False)) as book:
        for m, month in months.items():
            sheet = book[month["ref"]["sheet"]]
            cells[m] = {cell.coordinate: cell.value for row in sheet.iter_rows(
                min_row=7, max_row=16, min_col=3, max_col=6) for cell in row
                if cell.value is not None}
            for key in ("C16", "C7", "F7", "D7"):
                cells[m].setdefault(key, None)
    for mode in ("posted", "issued"):
        _checks(cells, ledger, months, mode)
