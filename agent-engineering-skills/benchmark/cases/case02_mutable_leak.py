#!/usr/bin/env python3
"""
Benchmark Case 02: Shallow-Copy Cache Pollution + Mutable Default + Exception State Tearing

Realistic Scenario:
`TenantPolicySession` resolves per-request RBAC permissions from an in-memory
tier template cache and applies quota debits before calling a downstream gateway.

Planted Deep Bugs:
  1. [Axis 2 — Mutable Default Argument]: `extra_scopes: List[str] = []` accumulates
     elevated scopes across unrelated calls when mutated.
  2. [Axis 2 — Shallow-Copy Cache Poisoning]: `policy = self._tier_cache[tier].copy()`
     only copies the outer `dict`; `policy["scopes"].extend(...)` mutates the nested
     list inside `self._tier_cache["standard"]`, leaking `"admin:impersonate"` to all
     subsequent regular tenants!
  3. [Axis 3 — State Tearing + Swallowed Exception]: `self.used_quota += cost` and
     `self.in_flight = True` execute BEFORE `_commit_gateway(cost)`. When the gateway
     raises `ConnectionError`, `except Exception: return None` silently swallows the
     failure without rolling back `self.used_quota` or resetting `self.in_flight`!

Run `python3 case02_mutable_leak.py --repro` to trigger deterministic RED failure (exit code 1).
"""

from __future__ import annotations

import argparse
import sys
from typing import Dict, List, Optional


class TenantPolicySession:
    def __init__(self, quota_limit: int = 100) -> None:
        self.quota_limit = quota_limit
        self.used_quota = 0
        self.in_flight = False
        self._tier_cache: Dict[str, Dict[str, object]] = {
            "standard": {
                "rate_limit": 60,
                "scopes": ["items:read", "profile:read"],
            },
            "enterprise": {
                "rate_limit": 600,
                "scopes": ["items:read", "items:write", "billing:read"],
            },
        }

    def build_request_policy(
        self,
        tenant_id: str,
        tier: str = "standard",
        temporary_admin: bool = False,
        extra_scopes: List[str] = [],
    ) -> Dict[str, object]:
        # BUG 1: Mutable default `extra_scopes=[]` mutated in-place
        if temporary_admin:
            extra_scopes.append("admin:impersonate")

        # BUG 2: Shallow `.copy()` aliases nested `scopes` list in `self._tier_cache`!
        policy = self._tier_cache[tier].copy()
        scopes_list = policy["scopes"]
        assert isinstance(scopes_list, list)
        for sc in extra_scopes:
            if sc not in scopes_list:
                scopes_list.append(sc)

        policy["tenant_id"] = tenant_id
        return policy

    def _commit_gateway(self, cost: int, simulate_drop: bool) -> Dict[str, object]:
        if simulate_drop:
            raise ConnectionError("Upstream billing gateway reset connection")
        return {"charged": cost, "remaining": self.quota_limit - self.used_quota}

    def charge_quota(self, cost: int, simulate_drop: bool = False) -> Optional[Dict[str, object]]:
        if self.used_quota + cost > self.quota_limit:
            raise ValueError("Quota exceeded")

        # BUG 3: Mutates instance state before fallible I/O and swallows exception with no rollback!
        self.in_flight = True
        self.used_quota += cost
        try:
            receipt = self._commit_gateway(cost, simulate_drop=simulate_drop)
            self.in_flight = False
            return receipt
        except Exception:
            return None


def run_repro() -> int:
    session = TenantPolicySession(quota_limit=100)
    failures: List[str] = []

    # Trigger 1 & 2: Support engineer requests temporary_admin once; regular tenant calls next
    session.build_request_policy("tenant-ops-1", tier="standard", temporary_admin=True)
    normal_tenant_policy = session.build_request_policy("tenant-regular-2", tier="standard", temporary_admin=False)

    leaked_scopes = normal_tenant_policy["scopes"]
    assert isinstance(leaked_scopes, list)
    if "admin:impersonate" in leaked_scopes:
        failures.append(
            f"[RED-1 Cache & Mutable-Default Privilege Escalation] Regular tenant 'tenant-regular-2' "
            f"inherited leaked privileged scope! scopes={leaked_scopes}"
        )

    # Trigger 3: Failed gateway call tears `used_quota` and leaves `in_flight` stuck True
    res = session.charge_quota(cost=40, simulate_drop=True)
    if res is None and (session.used_quota != 0 or session.in_flight is not False):
        failures.append(
            f"[RED-2 Torn State & Zombie Lock] Gateway charge failed, yet state was not rolled back: "
            f"used_quota={session.used_quota} (expected 0), in_flight={session.in_flight} (expected False)."
        )

    if failures:
        print("=== CASE 02 REPRODUCTION: RED (BUGS PROVEN) ===", file=sys.stderr)
        for msg in failures:
            print(f"  ✗ {msg}", file=sys.stderr)
        return 1

    print("=== CASE 02 REPRODUCTION: GREEN ===")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark Case 02: Shallow-Copy Leak & Tearing target.")
    parser.add_argument("--repro", action="store_true", help="Run deterministic failing reproduction.")
    args = parser.parse_args()

    if args.repro:
        return run_repro()

    print("Case 02 loaded. Pass `--repro` to trigger cache pollution and state tearing.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
