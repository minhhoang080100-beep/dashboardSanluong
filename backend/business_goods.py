"""Business-office revenue taxonomy, independent of the source item catalogue.

Only explicit labels determine a match. The original Bravo keys (including
the empty key) remain the sole basis of the financial and quantity totals.
"""
import re
from unicodedata import normalize

BULK, BAG, BOX, STEEL, OTHER = PRIMARY_GROUPS = (
    "Hàng rời", "Hàng bao", "Hàng container", "Hàng sắt thép", "Hàng khác",
)
# Rows explicitly listed in the business template stay visible even if empty.
TEMPLATE_TYPES = {
    BULK: ("Đá trắng", "Thức ăn gia súc", "Quặng sắt", "Gỗ viên nén", "Than", "Cát"),
    BAG: ("Phân bón",),
    OTHER: ("Hàng lỏng", "Gỗ tròn", "Gỗ kiện", "Cá ngừ"),
}
PENDING = "Chờ xác nhận"
SERVICES = "Dịch vụ và thu nhập khác"
MISSING = "Chưa xác định mặt hàng"
_ORDER = (*PRIMARY_GROUPS, PENDING, SERVICES, MISSING)


def _key(source):
    text = normalize("NFC", source).casefold()
    text = re.sub(r"\s*([()])\s*", r"\1", text)
    return " ".join(text.split())


_index = {}
_types = {group: [] for group in _ORDER}


def _add(group, kind, *sources):
    if kind not in _types[group]:
        _types[group].append(kind)
    for source in sources or (kind,):
        key = _key(source)
        if key in _index:
            raise ValueError(f"Trùng tên hàng trong danh mục Kinh doanh: {source}")
        _index[key] = (group, kind)


# Source names are from SmartTOS and Bravo. Their original groups are not
# interchangeable with the business office's five reporting groups.
_add(BULK, "Đá trắng", "Đá trắng", "Đá trắng rời")
_add(BULK, "Thức ăn gia súc", "Thức ăn gia súc", "Bã đậu", "Bã đậu rời", "DDGS",
     "Lúa mạch", "Lúa mì", "Lúa mỳ", "Ngô", "Ngô hạt", "Ngô hạt rời", "Ngô rời",
     "Mỳ hạt", "Mì hạt", "Mỳ hạt rời", "Mì hạt rời", "Sắn bịch", "Sắn lát", "Bột sắn bịch",
     "Tinh bột sắn", "Tinh bột sắn bao 50kg", "Viên nén đậu nành rời", "Khô đậu tương",
     "Khô dầu cọ rời", "Cám rời", "Bã bia", "Bả bia")
_add(BULK, "Quặng sắt")
_add(BULK, "Gỗ viên nén")
_add(BULK, "Than", "Than", "Than cám")
_add(BULK, "Cát")
_add(BULK, "Phân bón rời", "Phân bón rời", "Kaly rời", "Kali rời", "NPK rời", "Urea rời", "Urê rời")

_fertilizers = ("Kaly", "Kali", "NPK", "Urea", "Urê", "Phân Sunfat", "Phân Sunphat",
                "Ammonium Sulfate", "DAP", "Phân bón")
_packs = ("bao", "đóng bao", "bịch", "bao Siling", "bao Sling", "Siling", "Sling",
          "bao Jumbo", "bao 20kg", "bao 25kg", "bao 50kg", "bao 20 kg", "bao 25 kg", "bao 50 kg")
_add(BAG, "Phân bón", *(f"{name} {pack}" for name in _fertilizers for pack in _packs))
_add(BOX, "Container", "Container", "Cont", "Hàng container")
for size in ("20E", "20F", "40E", "40F", "45E", "45F"):
    _add(BOX, size, size, "Cont " + size, "Container " + size)
for kind in ("Tôn cuộn", "Thép cuộn", "Thép hộp", "Thép xây dựng", "Thép ống", "Tôn", "Sắt thép"):
    _add(STEEL, kind)

_add(OTHER, "Hàng lỏng", "Hàng lỏng", "Dầu thực vật", "Hàng gas", "Gas", "Nhựa đường",
     "Nhựa đường lỏng", "Nhựa lỏng", "Rỉ mật")
_add(OTHER, "Gỗ tròn", "Gỗ tròn", "Gỗ cây")
_add(OTHER, "Gỗ kiện", "Gỗ kiện", "Gỗ đóng kiện")
_add(OTHER, "Cá ngừ")
_add(OTHER, "Cọc bê tông", "Cọc bê tông", "Cọc bê tông Φ400", "Cọc bê tông Φ600",
     "Cọc bê tông Ø400", "Cọc bê tông Ø600")
_add(OTHER, "Gạo", "Gạo", "Gạo bao 25kg", "Gạo bao 50kg")
for kind in ("Muối", "Lúa", "Balet", "Vỏ bao siling", "Mặt hàng khác"):
    _add(OTHER, kind)

# A generic material name is not evidence of grade, colour or packaging.
_add(PENDING, "Phân bón chưa rõ quy cách", *_fertilizers, "Phan bón", "Phân bón sulfate")
_add(PENDING, "Đá đóng bao Jumbo", "Đá đóng bao (Jumbo)", "Đá đóng bao Jumbo")
_add(PENDING, "Đá đóng bao Sling", "Đá đóng bao (Sling)", "Đá đóng bao Sling")
for kind in ("Đá", "Đá rời", "Đá bịch", "Đá dăm", "Đá hộc", "Đá xây dựng", "Đá block",
             "Sỏi", "Quặng", "Quặng Barit", "Gỗ", "Sulfate", "Sodium Sulfate", "Dây Sling"):
    _add(PENDING, kind)
for kind in ("Dịch vụ không gắn mặt hàng", "Dịch vụ chung", "Điện", "Nước",
             "Thuê nhà", "Phí neo đậu", "Tài sản thanh lý"):
    _add(SERVICES, kind)


def classify_goods(source: str) -> tuple[str, str]:
    """Return one and only one reporting path per source, without guessing new names."""
    key = _key(source)
    if not key:
        return MISSING, MISSING
    return _index.get(key, (PENDING, " ".join(source.split())))


# Stable keys are stored in the local revision ledger. A generic material
# is never promoted to a specific grade or package without an explicit choice.
_CONFIRM_TYPES = {
    "white": "Đá trắng", "feed": "Thức ăn gia súc", "iron": "Quặng sắt",
    "pellets": "Gỗ viên nén", "coal": "Than", "sand": "Cát", "bulk": "Phân bón rời",
    "container": "Container", **{size: size for size in ("20E", "20F", "40E", "40F", "45E", "45F")},
    "coil": "Tôn cuộn", "steel_coil": "Thép cuộn", "steel_box": "Thép hộp",
    "steel_build": "Thép xây dựng", "pipe": "Thép ống", "sheet": "Tôn", "steel": "Sắt thép",
    "liquid": "Hàng lỏng", "log": "Gỗ tròn", "bundle": "Gỗ kiện", "tuna": "Cá ngừ",
    "pile": "Cọc bê tông", "rice": "Gạo", "salt": "Muối", "paddy": "Lúa",
    "pallet": "Balet", "bag_shell": "Vỏ bao siling", "other": "Mặt hàng khác",
    "service": "Dịch vụ không gắn mặt hàng", "common": "Dịch vụ chung",
    "power": "Điện", "water": "Nước", "rent": "Thuê nhà",
    "anchor": "Phí neo đậu", "asset": "Tài sản thanh lý",
}
CONFIRM_CHOICES = {code: (name, *classify_goods(name)) for code, name in _CONFIRM_TYPES.items()}
CONFIRM_CHOICES["bag"] = ("Phân bón đóng bao", BAG, "Phân bón")


def row_sort_key(group: str, kind: str) -> tuple:
    types = _types[group]
    return (_ORDER.index(group), types.index(kind) if kind in types else len(types), _key(kind))


def goods_catalog(report):
    """Classify on read, including old snapshots, without modifying the report digest."""
    names = {name for m in [*report["months"], *report.get("provisional", [])]
             for mode in ("posted", "issued")
             for name in m.get(mode, {}).get("audit", {}).get("goods", {})}
    entries = [{"source": name, "group": group, "type": kind}
               for name in names for group, kind in [classify_goods(name)]]
    entries.sort(key=lambda e: (row_sort_key(e["group"], e["type"]), _key(e["source"]), e["source"]))
    return {"groups": list(PRIMARY_GROUPS), "types": TEMPLATE_TYPES, "entries": entries}
