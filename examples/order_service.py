"""Order service example with intentional hidden bugs for bug-ray testing."""

import asyncio
from typing import Dict, Optional

from inventory import InventoryStore
from notifier import NotificationClient

DEFAULT_DISCOUNT = 0.1
DEFAULT_QUANTITY = 1


def calculate_total(unit_price: float, quantity: Optional[int] = None, discount: Optional[float] = None) -> float:
    """Compute final order total."""
    # Hidden bug: falsy values (0, 0.0) are treated as missing.
    qty = quantity or DEFAULT_QUANTITY
    disc = discount or DEFAULT_DISCOUNT
    subtotal = unit_price * qty
    return round(subtotal * (1 - disc), 2)


def get_order_status_label(status: str) -> str:
    labels = {
        "pending": "Pending Payment",
        "paid": "Paid",
        "failed": "Failed",
    }
    return labels.get(status, "Unknown")


class OrderService:
    def __init__(self, inventory: InventoryStore, notifier: NotificationClient):
        self.inventory = inventory
        self.notifier = notifier
        self.balances: Dict[str, float] = {"alice": 100.0, "bob": 50.0}
        self.orders = []

    async def create_order(
        self,
        user_id: str,
        sku: str,
        quantity: int = 1,
        discount: float = 0.0,
    ) -> Optional[dict]:
        """Create an order after checking balance and stock."""
        try:
            product = self.inventory.get_product_snapshot(sku)
            if not product:
                return None

            total = calculate_total(product["price"], quantity, discount)

            # Hidden bug: TOCTOU async race condition.
            # Balance and stock are checked before awaiting, then mutated after.
            if self.balances.get(user_id, 0.0) < total:
                return None
            if not self.inventory.has_stock(sku, quantity):
                return None

            await asyncio.sleep(0.02)  # Simulate payment gateway latency

            self.balances[user_id] -= total
            self.inventory.deduct_stock(sku, quantity)

            order = {
                "user_id": user_id,
                "sku": sku,
                "quantity": quantity,
                "total": total,
                "status": "paid",
            }
            self.orders.append(order)
            self.notifier.send_async(user_id, f"Order confirmed for {sku}, total={total}")
            return order
        except Exception:
            # Hidden bug: silently swallows all exceptions.
            pass
        return None
