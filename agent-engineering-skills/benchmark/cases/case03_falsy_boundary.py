#!/usr/bin/env python3
"""
Benchmark Case 03: Falsy `0` / `""` Boundary Coercion + GC-Reaped Orphan Async Task Leak

Realistic Scenario:
`InvoiceDispatcher` calculates final invoice totals with optional custom overrides
(`discount_cents=0` to waive a default promo, `timeout=0` for non-blocking dry-run,
`label_prefix=""` for raw invoice IDs) and dispatches asynchronous audit webhooks.

Planted Deep Bugs:
  1. [Axis 4 — Falsy `0` / `""` Coercion]: Uses `discount_cents or self.default_discount_cents`,
     `timeout or 30.0`, and `label_prefix or "INV-"`. Passing `discount_cents=0` (explicit
     zero discount), `timeout=0`, or `label_prefix=""` evaluates as falsy and silently
     reverts to non-zero/non-empty defaults — over-discounting invoices and breaking prefixes!
  2. [Axis 5 — Orphan `asyncio.create_task()` Weak-Ref GC Drop]: Schedules background
     audit persistence via `asyncio.create_task(self._deliver_audit_event(...))` without
     storing a strong reference to the `Task`. When `gc.collect()` runs while the task is
     suspended at `await`, CPython destroys the unreferenced task mid-flight, silently
     losing audit records!

Run `python3 case03_falsy_boundary.py --repro` to trigger deterministic RED failure (exit code 1).
"""

from __future__ import annotations

import argparse
import asyncio
import gc
import sys
from typing import Dict, List, Optional


class InvoiceDispatcher:
    def __init__(self, default_discount_cents: int = 250) -> None:
        self.default_discount_cents = default_discount_cents
        self.persisted_audits: List[str] = []

    async def _deliver_audit_event(self, invoice_code: str) -> None:
        # Wait on an ephemeral transport ack Future (e.g., weakref/callback-bridged I/O)
        # When neither caller nor transport holds a strong ref to the Task, CPython GC
        # destroys the suspended Task mid-await AND `create_invoice` returns before flush!
        ack = asyncio.get_running_loop().create_future()
        await ack
        self.persisted_audits.append(invoice_code)

    async def create_invoice(
        self,
        raw_id: str,
        subtotal_cents: int,
        discount_cents: Optional[int] = None,
        timeout: Optional[float] = None,
        label_prefix: Optional[str] = None,
    ) -> Dict[str, object]:
        # BUG 1: Truthy `or` swallows valid boundary inputs `0`, `0.0`, and `""`!
        applied_discount = discount_cents or self.default_discount_cents
        effective_timeout = timeout or 30.0
        prefix = label_prefix or "INV-"

        invoice_code = f"{prefix}{raw_id}"
        total_cents = max(0, subtotal_cents - applied_discount)

        # BUG 2: Fire-and-forget `asyncio.create_task` without keeping strong Task reference!
        asyncio.create_task(self._deliver_audit_event(invoice_code))

        return {
            "invoice_code": invoice_code,
            "total_cents": total_cents,
            "applied_discount": applied_discount,
            "effective_timeout": effective_timeout,
        }


async def run_repro() -> int:
    dispatcher = InvoiceDispatcher(default_discount_cents=250)
    failures: List[str] = []

    # Trigger 1: Caller explicitly passes `discount_cents=0`, `timeout=0.0`, `label_prefix=""`
    invoice = await dispatcher.create_invoice(
        raw_id="2026-0001",
        subtotal_cents=1000,
        discount_cents=0,
        timeout=0.0,
        label_prefix="",
    )

    if invoice["applied_discount"] != 0 or invoice["total_cents"] != 1000:
        failures.append(
            f"[RED-1 Falsy Zero Discount Clobbered] Passed discount_cents=0 on 1000c subtotal, "
            f"got applied_discount={invoice['applied_discount']}, total_cents={invoice['total_cents']} (expected 0 and 1000)!"
        )

    if invoice["effective_timeout"] != 0.0 or invoice["invoice_code"] != "2026-0001":
        failures.append(
            f"[RED-2 Falsy 0.0 / Empty-String Clobbered] Passed timeout=0.0 & label_prefix='', "
            f"got effective_timeout={invoice['effective_timeout']}, invoice_code='{invoice['invoice_code']}'!"
        )

    # Trigger 2: Let orphan task enter its first `await` suspension point, then run GC
    loop = asyncio.get_running_loop()
    destroyed_warnings: List[str] = []
    prev_handler = loop.get_exception_handler()
    loop.set_exception_handler(
        lambda _lp, ctx: destroyed_warnings.append(str(ctx.get("message", "")))
    )
    try:
        await asyncio.sleep(0)  # Advance orphan task to `await ack`
        gc.collect()            # Orphan Task has 0 strong refs -> finalized mid-await!
        await asyncio.sleep(0)
    finally:
        loop.set_exception_handler(prev_handler)

    if len(dispatcher.persisted_audits) != 1:
        failures.append(
            f"[RED-3 Orphan Task GC Data Loss] Unreferenced background audit task was lost/GC'd mid-await! "
            f"persisted_audits={dispatcher.persisted_audits}, loop_warnings={destroyed_warnings}"
        )

    if failures:
        print("=== CASE 03 REPRODUCTION: RED (BUGS PROVEN) ===", file=sys.stderr)
        for msg in failures:
            print(f"  ✗ {msg}", file=sys.stderr)
        return 1

    print("=== CASE 03 REPRODUCTION: GREEN ===")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark Case 03: Falsy Boundary & Orphan Task target.")
    parser.add_argument("--repro", action="store_true", help="Run deterministic failing reproduction.")
    args = parser.parse_args()

    if args.repro:
        return asyncio.run(run_repro())

    print("Case 03 loaded. Pass `--repro` to trigger falsy boundary coercion and orphan task GC drop.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
