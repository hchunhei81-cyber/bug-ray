# Deep-Debug Audit Report: `examples/`

## 1. Mode & X-Ray Triage
- **Active Mode**: `READ_ONLY_AUDIT_MODE` (zero modifications made to `examples/`)
- **Files Audited**:
  - `examples/order_service.py` (78 lines)
  - `examples/inventory.py` (53 lines)
  - `examples/notifier.py` (23 lines)
  - `examples/run_demo.py` (40 lines)
- **Scanner Signals**:
  - **`hazard_radar.py`**: 4 HIGH findings across Axis 2 (1), Axis 3 (1), Axis 4 (1), Axis 5 (1).
  - **`hotspot_xray.py`**: Top hotspots are `OrderService.create_order()` (Risk `15.94`), `InventoryStore.find_duplicate_skus()` (Risk `15.26`), `run_demo.py:main()` (Risk `9.58`), `NotificationClient._deliver()` (Risk `7.80`).
  - **`dep_xray.py`**: 1 circular dependency SCC detected (`inventory.py -> order_service.py -> inventory.py`).
- **Traced End-to-End Path**:
  `run_demo.py:18-21` -> `OrderService.create_order()` (`order_service.py:38-78`) -> `InventoryStore.get_product_snapshot()` / `has_stock()` / `deduct_stock()` (`inventory.py:14-28`) -> `NotificationClient.send_async()` (`notifier.py:18-23`) -> `NotificationClient._deliver()` (`notifier.py:12-16`)

---

## 2. Competing Hypotheses (Key Demo Failures)
- **H1 — Concurrent State Corruption (Confirmed)**: `OrderService.create_order()` validates balance and stock *before* `await asyncio.sleep(0.02)` without holding an async lock, allowing two concurrent coroutines to pass the same check and both deduct from the same balance/stock.
- **H2 — Miscomputed Order Total Causes Overdraft (Partially Confirmed / Contributing)**: `calculate_total()` turns `discount=0.0` into `0.1`, lowering each order total from `80.0` to `72.0`. Even with the right total (`80.0`), the race condition still allows both orders to pass the initial check (`100.0 >= 80.0` and `stock 2 >= 2`), proving H1 is the root cause of the oversell/overdraft.

---

## 3. Summary of All Findings (9 Bugs)

| # | Severity | Axis / Category | Location | Issue | Verification |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | **Critical** | Axis 1: Temporal & Concurrency | `examples/order_service.py:55-63` | Async TOCTOU race condition causes overselling and balance overdraft | `[REPRODUCED]` |
| 2 | **High** | Axis 4: Boundary & Coercion | `examples/order_service.py:16-17` | Falsy `or` trap turns valid `0` / `0.0` into defaults (`0.1` / `1`) | `[REPRODUCED]` |
| 3 | **High** | Axis 3: Failure & State Tearing | `examples/order_service.py:75-77` | `except Exception: pass` silently swallows all exceptions | `[STATICALLY VERIFIED TRACE]` |
| 4 | **High** | Axis 2: Reference & Ownership | `examples/inventory.py:30-37` | Mutable default arguments (`items=[]`, `meta={}`) leak state across calls | `[REPRODUCED]` |
| 5 | **High** | Axis 2: Reference & Ownership | `examples/inventory.py:14-17` | `get_product_snapshot()` returns direct reference to internal cache dict | `[REPRODUCED]` |
| 6 | **High** | Axis 5: Resource Lifecycle | `examples/notifier.py:23` | Unreferenced `asyncio.create_task(...)` orphan task drops exceptions / risks GC | `[STATICALLY VERIFIED TRACE]` |
| 7 | **High** | Axis 3: Failure & False ACK | `examples/notifier.py:21-23` | `sent_count += 1` executes before `_deliver()` succeeds (no rollback on failure) | `[STATICALLY VERIFIED TRACE]` |
| 8 | **Medium** | Architecture / Coupling | `examples/inventory.py:51` <-> `examples/order_service.py:6` | Circular dependency: `inventory.py -> order_service.py -> inventory.py` | `[STATICALLY VERIFIED TRACE]` |
| 9 | **Medium** | Performance Hotspot | `examples/inventory.py:39-47` | `find_duplicate_skus()` uses O(N^2) nested loops + linear `not in` check | `[STATICALLY VERIFIED TRACE]` |

---

## 4. Detailed Root-Cause Traces

### [01] Critical — Async TOCTOU Race Condition (`examples/order_service.py:55-63`)
- **Primary Axis**: Axis 1 (Temporal & Concurrency)
- **Precondition**: `alice` has balance `100.0`; `BOOK-001` has stock `2`.
- **Trigger / Interleaving**: Two `create_order("alice", "BOOK-001", quantity=2, discount=0.0)` coroutines run concurrently via `asyncio.gather`. Both check `balances["alice"] >= 72.0` and `has_stock("BOOK-001", 2)` before yielding at `await asyncio.sleep(0.02)`.
- **Invariant Breach**: Check and deduction are separated by an `await` yield without a lock or reservation step.
- **Downstream Symptom (`[REPRODUCED]`)**:
  - Both orders return `status: 'paid'`.
  - `Alice balance: -44.0`
  - `BOOK-001 stock: -2`
- **Recommended Fix**: Wrap the check-and-deduct critical section in an `asyncio.Lock` (or atomically reserve before awaiting payment and roll back if payment fails).

### [02] High — Falsy Boundary Value Trap (`examples/order_service.py:16-17`)
- **Primary Axis**: Axis 4 (Boundary & Coercion)
- **Code**:
  ```python
  qty = quantity or DEFAULT_QUANTITY
  disc = discount or DEFAULT_DISCOUNT
  ```
- **Invariant Breach**: In Python, `0` and `0.0` are falsy, so `0 or default` evaluates to `default`.
- **Downstream Symptom (`[REPRODUCED]`)**: `calculate_total(40.0, quantity=1, discount=0.0)` returns `36.0` instead of `40.0`. Passing `quantity=0` would also silently bill for `1` item.
- **Recommended Fix**:
  ```python
  qty = DEFAULT_QUANTITY if quantity is None else quantity
  disc = DEFAULT_DISCOUNT if discount is None else discount
  ```

### [03] High — Silently Swallowed Exceptions (`examples/order_service.py:75-77`)
- **Primary Axis**: Axis 3 (Failure, Tearing & False ACK)
- **Code**: `except Exception: pass` followed by `return None`.
- **Invariant Breach**: Any unexpected exception during lookup, calculation, deduction, or notification is silently discarded with no logging, rollback, or error propagation.
- **Recommended Fix**: Remove the blanket `except Exception: pass`, catch only expected domain errors explicitly, log failures, and roll back any mutated balance/stock on error.

### [04] High — Mutable Default Arguments (`examples/inventory.py:30-37`)
- **Primary Axis**: Axis 2 (Reference & Ownership)
- **Code**: `def reserve_batch(self, sku: str, items: list = [], meta: dict = {}) -> dict:`
- **Invariant Breach**: Default `list` and `dict` objects are created once at function definition time and shared across every call that omits them.
- **Downstream Symptom (`[REPRODUCED]`)**:
  - `Reserve 1: {'sku': 'BOOK-001', 'items': ['BOOK-001'], 'meta': {'count': 1}}`
  - `Reserve 2: {'sku': 'CUP-002', 'items': ['BOOK-001', 'CUP-002'], 'meta': {'count': 2}}`
- **Recommended Fix**: Use `None` sentinels (`items: Optional[list] = None, meta: Optional[dict] = None`) and initialize new containers inside the method body.

### [05] High — Cache Reference Leak (`examples/inventory.py:14-17`)
- **Primary Axis**: Axis 2 (Reference & Ownership)
- **Code**: `return self._products.get(sku, {})`
- **Invariant Breach**: Returns a direct reference to the internal mutable dictionary (and its nested `tags` list).
- **Downstream Symptom (`[REPRODUCED]`)**: Setting `snap["price"] = 0.01` outside `InventoryStore` mutates the internal product price to `0.01` globally.
- **Recommended Fix**: Return `copy.deepcopy(product)` when found (or return an immutable snapshot/dataclass).

### [06] High — Orphan `asyncio.create_task` (`examples/notifier.py:23`)
- **Primary Axis**: Axis 5 (Resource Lifecycle)
- **Code**: `asyncio.create_task(self._deliver(user_id, message))`
- **Invariant Breach**: The event loop keeps only weak references to tasks. Without storing the task in a strong reference set or attaching a done callback, the task can be garbage-collected mid-execution and exceptions (such as `RuntimeError("Delivery failed for fail-user")`) go unobserved.
- **Recommended Fix**: Store spawned tasks in `self._tasks: set[asyncio.Task] = set()`, attach `task.add_done_callback(self._on_task_done)` to discard the reference and log any exception.

### [07] High — Non-Atomic State Mutation / False-Positive Counter (`examples/notifier.py:21-23`)
- **Primary Axis**: Axis 3 (Failure, Tearing & False ACK)
- **Code**: `self.sent_count += 1` executes *before* `self._deliver(...)` runs.
- **Invariant Breach**: If delivery fails (e.g., `user_id == "fail-user"` raises `RuntimeError`), `self.history` does not record the message, yet `self.sent_count` has already been permanently incremented.
- **Recommended Fix**: Increment `self.sent_count += 1` inside `_deliver()` only after delivery succeeds (right alongside `self.history.append(...)`).

### [08] Medium — Circular Dependency (`examples/inventory.py:51` <-> `examples/order_service.py:6`)
- **Scanner Signal (`dep_xray.py`)**: `Cycle #01 (2 modules): inventory.py -> order_service.py -> inventory.py`
- **Invariant Breach**: `order_service.py` imports `InventoryStore` at module level, while `InventoryStore.format_order_summary()` lazily imports `get_order_status_label` back from `order_service.py`.
- **Recommended Fix**: Extract `get_order_status_label` (or order status types/helpers) into a shared module (e.g. `status.py` or `models.py`) or move `format_order_summary` into `order_service.py`.

### [09] Medium — O(N^2) Duplicate SKU Detection (`examples/inventory.py:39-47`)
- **Scanner Signal (`hotspot_xray.py`)**: Ranked `#02` (Risk `15.26`).
- **Invariant Breach**: Uses nested `for i` / `for j` loops plus `skus[i] not in duplicates` (another linear scan).
- **Recommended Fix**: Track `seen = set()` and `added = set()` in a single O(N) pass to preserve insertion order.

---

## 5. Verification Proof
- **Dynamic Demo Run** (`python3 examples/run_demo.py`):
  ```text
  Discount=0.0 total (expected 40.0): 36.0
  Orders created: [{'user_id': 'alice', 'sku': 'BOOK-001', 'quantity': 2, 'total': 72.0, 'status': 'paid'}, {'user_id': 'alice', 'sku': 'BOOK-001', 'quantity': 2, 'total': 72.0, 'status': 'paid'}]
  Alice balance: -44.0
  BOOK-001 stock: -2
  Reserve 1: {'sku': 'BOOK-001', 'items': ['BOOK-001'], 'meta': {'count': 1}}
  Reserve 2: {'sku': 'CUP-002', 'items': ['BOOK-001', 'CUP-002'], 'meta': {'count': 2}}
  Mutated internal price: 0.01
  Notifications sent_count: 2 history len: 2
  ```
- **GREEN Verification**: `N/A` (`READ_ONLY_AUDIT_MODE` — no production files modified).
