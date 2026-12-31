#!/usr/bin/env python3
"""
Benchmark Case 01: Async Race Condition (TOCTOU + Slow-Request Stale Overwrite)

Realistic Scenario:
`OrderQuoteEngine` manages live pricing quotes and per-customer coupon redemptions
in an async payment checkout pipeline.

Planted Deep Bugs:
  1. [Axis 1 — Stale Async Overwrite]: `switch_active_region()` sets `self.pending_region`,
     awaits a variable-latency pricing quote RPC, and blindly overwrites `self.active_quote`
     without checking a monotonic sequence ID. When a user switches `EU` (slow, 60ms) ->
     `US` (fast, 10ms), `US` finishes first, and 50ms later stale `EU` clobbers `active_quote`!
  2. [Axis 1 — Check-Then-Await TOCTOU]: `redeem_single_use_coupon()` checks
     `if coupon_code not in self.redeemed_coupons:` BEFORE `await self._ledger_rpc()`,
     and records `self.redeemed_coupons.add(coupon_code)` AFTER `await`. Two concurrent
     checkout requests both pass the guard and double-spend the single-use coupon!

Run `python3 case01_async_race.py --repro` to trigger deterministic RED failure (exit code 1).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from typing import Dict, Optional, Set


class OrderQuoteEngine:
    def __init__(self) -> None:
        self.active_region: str = " INIT"
        self.active_quote: Optional[Dict[str, object]] = None
        self.redeemed_coupons: Set[str] = set()
        self.wallet_credits_cents: int = 0

    async def _fetch_region_quote_rpc(self, region: str) -> Dict[str, object]:
        # Simulate variable network latency across regions: EU is slow, US is fast
        latency = 0.060 if region == "EU" else 0.010
        await asyncio.sleep(latency)
        rates = {"EU": 1200, "US": 950, "APAC": 1050}
        base = rates.get(region, 1000)
        if region == "EU":
            if base > 1000:
                for tier in (1, 2):
                    if tier == 2:
                        base += 50
        return {"region": region, "unit_price_cents": base}

    async def switch_active_region(self, region: str) -> Dict[str, object]:
        # BUG 1: Mutates active_region before await, then blindly writes active_quote after await
        # without monotonic request sequence token verification!
        self.active_region = region
        quote = await self._fetch_region_quote_rpc(region)
        self.active_quote = quote
        return quote

    async def _verify_coupon_rpc(self, coupon_code: str) -> int:
        await asyncio.sleep(0.025)
        return 500 if coupon_code.startswith("VIP") else 100

    async def redeem_single_use_coupon(self, coupon_code: str) -> bool:
        # BUG 2: Classic Check-Then-Await TOCTOU window on `self.redeemed_coupons`
        if coupon_code not in self.redeemed_coupons:
            credit = await self._verify_coupon_rpc(coupon_code)
            self.redeemed_coupons.add(coupon_code)
            self.wallet_credits_cents += credit
            return True
        return False


async def run_repro() -> int:
    engine = OrderQuoteEngine()
    failures = []

    # Trigger 1: User selects EU, then 5ms later switches to US
    async def user_flow() -> None:
        t_eu = asyncio.create_task(engine.switch_active_region("EU"))
        await asyncio.sleep(0.005)
        t_us = asyncio.create_task(engine.switch_active_region("US"))
        await asyncio.gather(t_eu, t_us)

    await user_flow()
    assert engine.active_quote is not None
    actual_quote_region = engine.active_quote["region"]
    if actual_quote_region != engine.active_region:
        failures.append(
            f"[RED-1 Stale Overwrite] Expected active_quote.region == active_region ('{engine.active_region}'), "
            f"but stale slow response overwrote active_quote with '{actual_quote_region}'!"
        )

    # Trigger 2: Two concurrent requests redeem the exact same single-use coupon
    r1, r2 = await asyncio.gather(
        engine.redeem_single_use_coupon("VIP-ONCE-2026"),
        engine.redeem_single_use_coupon("VIP-ONCE-2026"),
    )
    if (r1 and r2) or engine.wallet_credits_cents != 500:
        failures.append(
            f"[RED-2 TOCTOU Double-Spend] Single-use coupon redeemed twice concurrently! "
            f"results=({r1}, {r2}), wallet_credits_cents={engine.wallet_credits_cents} (expected 500)."
        )

    if failures:
        print("=== CASE 01 REPRODUCTION: RED (BUGS PROVEN) ===", file=sys.stderr)
        for msg in failures:
            print(f"  ✗ {msg}", file=sys.stderr)
        return 1

    print("=== CASE 01 REPRODUCTION: GREEN ===")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark Case 01: Async Race & TOCTOU target.")
    parser.add_argument("--repro", action="store_true", help="Run deterministic failing reproduction.")
    args = parser.parse_args()

    if args.repro:
        return asyncio.run(run_repro())

    print("Case 01 loaded. Pass `--repro` to trigger the async race reproduction.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
