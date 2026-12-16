"""Compatibility imports for the shared read-only Bravo source."""
from backend.bravo.source import DATABASE, SALES_SQL, read_sales

__all__ = ["DATABASE", "SALES_SQL", "read_sales"]
