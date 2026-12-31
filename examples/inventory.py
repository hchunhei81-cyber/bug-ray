"""Inventory store example with intentional hidden bugs for bug-ray testing."""

from typing import Dict, List


class InventoryStore:
    def __init__(self):
        self._products: Dict[str, dict] = {
            "BOOK-001": {"name": "Clean Architecture", "price": 40.0, "stock": 2, "tags": ["tech"]},
            "CUP-002": {"name": "Ceramic Mug", "price": 15.0, "stock": 5, "tags": ["home"]},
        }
        self._reservations: List[dict] = []

    def get_product_snapshot(self, sku: str) -> dict:
        """Return product info for callers."""
        # Hidden bug: returns direct reference to internal mutable dict.
        return self._products.get(sku, {})

    def has_stock(self, sku: str, quantity: int) -> bool:
        product = self._products.get(sku)
        if not product:
            return False
        return product["stock"] >= quantity

    def deduct_stock(self, sku: str, quantity: int) -> None:
        product = self._products.get(sku)
        if product:
            product["stock"] -= quantity

    def reserve_batch(self, sku: str, items: list = [], meta: dict = {}) -> dict:
        """Reserve a batch of items with optional metadata."""
        # Hidden bug: mutable default arguments shared across calls.
        items.append(sku)
        meta["count"] = len(items)
        entry = {"sku": sku, "items": items, "meta": meta}
        self._reservations.append(entry)
        return entry

    def find_duplicate_skus(self, skus: List[str]) -> List[str]:
        """Find duplicate SKUs in a list."""
        # Hidden bug: O(N^2) nested scan.
        duplicates = []
        for i in range(len(skus)):
            for j in range(i + 1, len(skus)):
                if skus[i] == skus[j] and skus[i] not in duplicates:
                    duplicates.append(skus[i])
        return duplicates

    def format_order_summary(self, status: str) -> str:
        # Hidden bug: circular import back to order_service.
        from order_service import get_order_status_label

        return f"Order status: {get_order_status_label(status)}"
