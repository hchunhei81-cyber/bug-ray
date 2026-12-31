"""Runnable demo for the examples/ playground."""

import asyncio

from inventory import InventoryStore
from notifier import NotificationClient
from order_service import OrderService, calculate_total


async def main() -> None:
    inventory = InventoryStore()
    notifier = NotificationClient()
    service = OrderService(inventory, notifier)

    print("Discount=0.0 total (expected 40.0):", calculate_total(40.0, quantity=1, discount=0.0))

    # Concurrent orders competing for the same balance and stock.
    results = await asyncio.gather(
        service.create_order("alice", "BOOK-001", quantity=2, discount=0.0),
        service.create_order("alice", "BOOK-001", quantity=2, discount=0.0),
    )
    print("Orders created:", results)
    print("Alice balance:", service.balances["alice"])
    print("BOOK-001 stock:", inventory.get_product_snapshot("BOOK-001")["stock"])

    # Mutable default pollution.
    print("Reserve 1:", inventory.reserve_batch("BOOK-001"))
    print("Reserve 2:", inventory.reserve_batch("CUP-002"))

    # Cache reference leak.
    snap = inventory.get_product_snapshot("BOOK-001")
    snap["price"] = 0.01
    print("Mutated internal price:", inventory.get_product_snapshot("BOOK-001")["price"])

    await asyncio.sleep(0.05)
    print("Notifications sent_count:", notifier.sent_count, "history len:", len(notifier.history))


if __name__ == "__main__":
    asyncio.run(main())
