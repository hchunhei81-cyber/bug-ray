# Cross-Language Deep-Bug Archetypes Dictionary

Consult this reference during **Phase 3 (Six-Axis Adversarial State Matrix)** of `deep-debug` when auditing concurrency, async state machines, memory lifetimes, or silent data corruption across **Rust, Python, TypeScript/JavaScript, and C/C++**.

---

## 1. Rust: Deadlocks, Async Cancellation Safety & `unsafe` Aliasing

### 1.1 Holding Synchronous Lock Guards Across `.await` (Axis 1)
- **Trap**: Acquiring `std::sync::Mutex::lock()` or `RwLock::write()` and hitting `.await` while the guard is still in lexical scope. When the future yields, the worker thread holds the OS/spin mutex; if another task on the same thread (or cyclic lock order across threads) tries to lock the same mutex, the executor **deadlocks permanently**.
- **Fix**: Scope the synchronous lock tightly so the guard drops *before* `.await`, or switch to `tokio::sync::Mutex` only when cross-await locking is genuinely required:
  ```rust
  let snapshot = {
      let mut guard = state.lock().expect("poisoned");
      guard.prepare_batch()
  }; // <-- guard dropped here before yielding!
  send_over_network(snapshot).await?;
  ```

### 1.2 `tokio::select!` Async Cancellation Safety (Axis 3 & Axis 6)
- **Trap**: In `tokio::select!`, when one branch completes, **all losing branches are dropped at their current `.await` point**. If a losing branch read bytes into a local buffer or mutated half of a struct before its second `.await` (e.g., `stream.read_exact(&mut buf)` or multi-step channel drain), dropping the future loses already-consumed data or leaves torn state.
- **Fix**: Keep `select!` arms cancellation-safe (e.g., `mpsc::Receiver::recv` is cancellation-safe; multi-step async functions are not—spawn them or store progress inside a pinned state struct outside the cancelled future).

### 1.3 `unwrap()` Panics & `unsafe` Lifetime/Aliasing Breaches (Axis 2 & Axis 4)
- **Trap**: Creating two `&mut T` references from raw pointers in `unsafe` (instant UB under stacked/tree borrows) or calling `.unwrap()` on UTF-8 slicing (`&s[0..n]` mid-codepoint) / network payloads.
- **Fix**: Propagate `Result` via `?`, slice strings via `.char_indices()` / `.get(0..n)`, and encapsulate raw pointers with single-owner RAII wrappers.

---

## 2. Python: Orphan GC Tasks, Shallow-Copy Cache Poisoning & Falsy Traps

### 2.1 GC-Reaped Orphan `asyncio.create_task()` (Axis 5)
- **Trap**: Calling `asyncio.create_task(coro())` without storing the returned `Task` object. Python's event loop **only keeps weak references** to scheduled tasks! During any `await` inside `coro()`, a routine garbage collection sweep can finalize and destroy the running task mid-flight, silently aborting background flushes, audit logs, or webhook retries.
- **Fix**: Bind tasks to a strong-reference `set` and discard via completion callback:
  ```python
  self._bg_tasks: set[asyncio.Task] = set()
  task = asyncio.create_task(self._flush_audit(event))
  self._bg_tasks.add(task)
  task.add_done_callback(self._bg_tasks.discard)
  ```

### 2.2 Shallow Copy (`.copy()` / `dict()`) + State Tearing Across Error Paths (Axis 2 & Axis 3)
- **Trap**: Copying a cached template (`entry = self._cache[key].copy()`) and mutating nested lists/dicts (`entry["permissions"].append("temp_admin")`) mutates the original cached object across all tenants/requests. Worse, mutating `self.balance -= cost` *before* an I/O call without rollback leaves torn in-memory state when I/O raises.
- **Fix**: Use `copy.deepcopy()` (or immutable tuples/`MappingProxyType`) for nested cached structures, and stage all mutations in a local copy—committing to `self.*` **only after** fallible steps succeed.

### 2.3 Falsy `0` / `""` Swallowed by `or` Fallback (Axis 4)
- **Trap**: `timeout = user_timeout or 30.0` or `discount = payload.get("discount") or DEFAULT_DISCOUNT`. When a caller legitimately passes `0` (`0` timeout = non-blocking poll; `0` discount = full price) or `""` (empty prefix), Python evaluates `bool(0) == False` and silently substitutes the default!
- **Fix**: Always test `None` identity explicitly:
  ```python
  timeout = 30.0 if user_timeout is None else user_timeout
  ```

---

## 3. TypeScript / JavaScript: Microtask Races & Stale Overwrites

### 3.1 Out-of-Order Async Response Overwrite ("Slow A Clobbers Fast B") (Axis 1)
- **Trap**: User switches filter `A` (network takes 600ms) -> 40ms later switches filter `B` (network takes 80ms). `B` resolves at 120ms and renders; `A` resolves at 600ms and overwrites `this.data` with stale `A` payload!
- **Fix**: Guard every async state setter with a monotonic sequence token (`const seq = ++this.reqSeq`) and `AbortController`:
  ```ts
  const seq = ++this.reqSeq;
  this.aborter?.abort();
  const aborter = (this.aborter = new AbortController());
  try {
    const res = await fetchItems(query, { signal: aborter.signal });
    if (seq !== this.reqSeq) return; // Discard stale response!
    this.items = res;
  } finally {
    if (seq === this.reqSeq) this.loading = false;
  }
  ```

### 3.2 `Array.prototype.forEach(async ...)` & Microtask Ordering (Axis 1 & Axis 3)
- **Trap**: `items.forEach(async (item) => { await save(item); })` launches N parallel unawaited promises, ignores errors, and returns immediately before any `save` completes.
- **Fix**: Use `for (const item of items) { await save(item); }` for sequential execution, or `await Promise.all(items.map(save))` for bounded parallel execution.

### 3.3 Logical `||` vs Nullish Coalescing `??` & In-Place `.sort()` (Axis 2 & Axis 4)
- **Trap**: `const offset = query.offset || 20` turns `offset = 0` into `20`. `state.scores.sort()` mutates the array reference in-place **and** sorts numbers lexicographically (`[1, 10, 2]`).
- **Fix**: Use `query.offset ?? 20` and `[...state.scores].sort((a, b) => a - b)`.

---

## 4. C / C++: Memory Lifetimes, Error-Path Leaks & Integer Wrap

### 4.1 Early-Return Heap/Lock Leaks & Double-Free (Axis 5)
- **Trap**: Allocating buffers or locking `pthread_mutex_lock(&mu)` and returning early on a validation/I/O error without freeing prior allocations or unlocking `mu`.
- **Fix**: Centralize C cleanup via single-exit `goto cleanup;` labels (initializing all pointers to `NULL` so `free(ptr)` is always safe) or C++ RAII (`std::unique_ptr`, `std::lock_guard`).

### 4.2 Dangling Stack Pointers, Use-After-`realloc` & Signed/Size Wrap (Axis 2 & Axis 4)
- **Trap**:
  1. Saving an interior pointer `Elem *p = &vec[0];` before calling `realloc` / `std::vector::push_back`, which relocates the buffer and turns `p` into a use-after-free dangling pointer.
  2. Computing `malloc(count * sizeof(Item))` where `count * sizeof(Item)` overflows `size_t` / `uint32_t`, allocating a tiny buffer followed by heap corruption.
- **Fix**: Store indices instead of interior pointers across resizes, use `calloc(count, sizeof(Item))` or check `if (count > SIZE_MAX / sizeof(Item)) return ERR_OVERFLOW;`, and assign `ptr = NULL` only after verifying `realloc` succeeded (`void *tmp = realloc(ptr, new_sz); if (!tmp) return -1; ptr = tmp;`).
