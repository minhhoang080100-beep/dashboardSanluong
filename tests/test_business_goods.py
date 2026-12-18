from copy import deepcopy
from unicodedata import normalize

from backend.business_goods import (
    BAG, BOX, BULK, MISSING, OTHER, PENDING, PRIMARY_GROUPS, SERVICES, STEEL,
    classify_goods, goods_catalog,
)


# The two original lists serve different purposes. Preserve all 61 visible TOS labels
# in source order and verify their reporting group and type independently.
def test_tos_catalogue():
    feed = (BULK, "Thức ăn gia súc")
    packed = (BAG, "Phân bón")
    liquid = (OTHER, "Hàng lỏng")
    cases = [
        ("Cát", (BULK, "Cát")), ("Gỗ viên nén", (BULK, "Gỗ viên nén")),
        ("Quặng Barit", (PENDING, "Quặng Barit")), ("Quặng sắt", (BULK, "Quặng sắt")),
        ("Than", (BULK, "Than")), ("Gỗ cây", (OTHER, "Gỗ tròn")),
        *((k, (BOX, k)) for k in ("20E", "20F", "40E", "40F", "45E", "45F", "Container")),
        *((k, (PENDING, k)) for k in ("Đá bịch", "Đá dăm", "Đá hộc", "Đá xây dựng")),
        ("Dầu thực vật", liquid), ("Hàng gas", liquid), ("Nhựa đường", liquid),
        *((k, (STEEL, k)) for k in ("Tôn cuộn", "Thép cuộn", "Thép hộp", "Thép xây dựng")),
        ("Đá block", (PENDING, "Đá block")), ("Gỗ kiện", (OTHER, "Gỗ kiện")),
        *((k, packed) for k in ("Kaly bao 25kg", "Kaly bao 50kg", "Kaly bịch",
                                 "NPK bao 25kg", "NPK bao 50kg", "Urea bao 25kg", "Urea bao 50kg")),
        *((k, feed) for k in ("Bã đậu", "DDGS", "Lúa mạch", "Lúa mỳ", "Ngô")),
        ("Cá ngừ", (OTHER, "Cá ngừ")), ("Cọc bê tông Φ400", (OTHER, "Cọc bê tông")),
        ("Cọc bê tông Φ600", (OTHER, "Cọc bê tông")), ("Gạo bao 25kg", (OTHER, "Gạo")),
        ("Gạo bao 50kg", (OTHER, "Gạo")), ("Muối", (OTHER, "Muối")),
        ("Kaly Bao Siling", packed), ("Kaly rời", (BULK, "Phân bón rời")), ("Mỳ hạt", feed),
        ("Ngô hạt rời", feed), ("Phân Sunfat bao 20kg", packed), ("Phân Sunfat bao 50kg", packed),
        ("Phân Sunfat Siling", packed), ("NPK Bao Siling", packed), ("Sắn Bịch", feed),
        ("Sỏi", (PENDING, "Sỏi")), ("Urea Bao Siling", packed), ("Tinh bột sắn bao 50kg", feed),
        ("Viên nén đậu nành rời", feed), ("Phân Sunfat bịch", packed), ("Than Cám", (BULK, "Than")),
        ("Balet", (OTHER, "Balet")), ("Vỏ bao siling", (OTHER, "Vỏ bao siling")),
    ]
    # The supplied list skips sequence number 49.
    assert len(cases) == len(dict(cases)) == 61
    for name, path in cases:
        assert classify_goods(name) == path
        assert classify_goods(normalize("NFD", name.upper())) == path


def test_unknown_names_and_services_cannot_inflate_the_five_goods_groups():
    for source in ("KALY", "NPK", "UREA", "Phan bón", "Phân bón", "DAP", "Ammonium Sulfate"):
        assert classify_goods(source) == (PENDING, "Phân bón chưa rõ quy cách")
    for source in ("Đá rời", "Đá xây dựng", "Đá bịch", "Quặng", "Đá đóng bao (Jumbo )",
                   "Gỗ", "SULFATE", "Sodium Sulfate", "Tôn và container", "Không rõ", "Kaly 25kg"):
        assert classify_goods(source)[0] == PENDING
    for source in ("Điện", "Nước", "Dịch vụ không gắn mặt hàng", "Tài sản thanh lý"):
        assert classify_goods(source)[0] == SERVICES
    assert classify_goods("") == (MISSING, MISSING)
    assert classify_goods("  ĐÁ   TRẮNG ") == (BULK, "Đá trắng")
    assert classify_goods("THÉP ỐNG") == (STEEL, "Thép ống")
    assert classify_goods("CONT") == (BOX, "Container")
    assert classify_goods("GaS") == (OTHER, "Hàng lỏng")
    assert classify_goods("Gỗ đóng kiện") == (OTHER, "Gỗ kiện")


def test_catalog_includes_both_modes_without_changing_snapshot_or_collapsing_source_keys():
    def stats(*keys):
        return {"audit": {"goods": dict.fromkeys(keys, {})}}

    period = {"month": 1, "issued": stats("KALY", "Cont"), "posted": stats(" Cont ", "", "KALY")}
    report = {"months": [period], "provisional": [{"issued": stats("Than")}]}
    original = deepcopy(report)
    result = goods_catalog(report)
    assert report == original
    assert result["groups"] == list(PRIMARY_GROUPS)
    assert [entry["group"] for entry in result["entries"]] == [BULK, BOX, BOX, PENDING, MISSING]
    assert sorted(row["source"] for row in result["entries"]) == sorted(["", " Cont ", "Cont", "KALY", "Than"])
