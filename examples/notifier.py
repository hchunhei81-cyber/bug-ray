"""Async notification client with intentional hidden bugs for bug-ray testing."""

import asyncio
from typing import List


class NotificationClient:
    def __init__(self):
        self.sent_count = 0
        self.history: List[dict] = []

    async def _deliver(self, user_id: str, message: str) -> None:
        await asyncio.sleep(0.01)
        if user_id == "fail-user":
            raise RuntimeError(f"Delivery failed for {user_id}")
        self.history.append({"user_id": user_id, "message": message})

    def send_async(self, user_id: str, message: str) -> None:
        """Fire-and-forget notification sender."""
        # Hidden bug: non-atomic state mutation before async delivery succeeds.
        self.sent_count += 1
        # Hidden bug: orphan asyncio task (reference not retained, exception unobserved).
        asyncio.create_task(self._deliver(user_id, message))
