# Deep-Bug Archetypes & Language-Specific Traps

Load this reference during **Phase 3 (Six-Axis Adversarial State Matrix)** when inspecting concurrency, async workflows, caching layers, or subtle language edge cases.

---

## 1. Async State Tearing & Stale Response Overwrite (JS/TS, Python, UI/Backend)

### The Trap
Function checks or mutates shared state, yields at `await`, and then writes derived state assuming nothing changed while paused.

```ts
// BUG: Out-of-order response tearing + zombie lock
async loadDocument(docId: string) {
  this.loading = true;
  const data = await api.fetchDoc(docId); // <-- Yield window!
  this.currentDoc = data;                 // Slow Doc A overwrites fast Doc B!
  this.loading = false;                   // If fetchDoc throws, loading stays true forever!
}
```

### Adversarial Check
1. User clicks `Doc A` (takes 800ms), then 50ms later clicks `Doc B` (takes 100ms).
2. `Doc B` renders at 150ms. At 800ms, `Doc A` resolves and **silently overwrites** `this.currentDoc` with stale data.
3. If `fetchDoc` rejects, `this.loading` is permanently stuck at `true` (missing `try / finally`).

### Canonical Fix Pattern
Use a monotonic request sequence counter or `AbortController`, and always reset transient locks inside `finally`:

```ts
async loadDocument(docId: string) {
  const seq = ++this.requestSeq;
  this.abortController?.abort();
  const controller = (this.abortController = new AbortController());
  this.loading = true;
  try {
    const data = await api.fetchDoc(docId, { signal: controller.signal });
    if (seq !== this.requestSeq) return;
    this.currentDoc = data;
  } finally {
    if (seq === this.requestSeq) {
      this.loading = false;
    }
  }
}
```

---

## 2. Check-Then-Act (TOCTOU) Across `await` / I/O

### The Trap
Two concurrent coroutines/requests pass a cache-miss, balance-check, or idempotency check before either writes the lock/record.

```python
# BUG: Two concurrent requests both see token=None and refresh twice (invalidating each other)
async def get_token(self) -> str:
    if self._token is None or self._is_expired():
        self._token = await self._fetch_new_token()
    return self._token
```

### Canonical Fix Pattern
Guard the critical section with an `asyncio.Lock` (double-checked locking) or coalesce in-flight promises (Single-Flight pattern storing the pending `Task`/`Promise` synchronously *before* `await`).

---

## 3. Shallow Copy & Cache Reference Pollution

### The Trap
`{ ...obj }`, `Object.assign({}, obj)`, `dict.copy()`, or `list[:]` only copies the outer container. Nested objects/arrays/dicts still point to the exact same memory address.

```python
# BUG: Mutating nested list poisons DEFAULT_TEMPLATE for all future callers
config = DEFAULT_TEMPLATE.copy()
config["headers"]["Authorization"] = user_token  # Mutates DEFAULT_TEMPLATE["headers"]!
```

### Adversarial Check
- Trace every dictionary/object returned from an in-memory cache (`Map`, `lru_cache`, module constant, Redux/Zustand/Pinia store).
- If any caller mutates nested keys or calls `.sort()`, `.reverse()`, `.splice()`, `.push()` on a nested field, all subsequent cache hits receive corrupted or cross-tenant data!

---

## 4. Python & JS Runtime Landmines

| Language | Pattern | Hidden Failure |
| :--- | :--- | :--- |
| **Python** | `asyncio.create_task(coro())` without saving return value | Event loop holds only a **weak reference**; garbage collector can destroy the task mid-await, and unhandled exceptions vanish or print late warnings. Store in `tasks = set(); t = create_task(...); tasks.add(t); t.add_done_callback(tasks.discard)`. |
| **Python** | `def add(item, bucket=[]):` | Default `[]` is shared across every call that omits `bucket`. Use `bucket: list | None = None`. |
| **Python** | `val = timeout or 30` | When caller passes `timeout=0` (meaning non-blocking), `0 or 30` evaluates to `30`! Use `30 if timeout is None else timeout`. |
| **Python** | Late-binding closure `[lambda: x for x in items]` or `for x in items: tasks.append(run(lambda: x))` | All lambdas capture the final loop value of `x`. Bind via `lambda x=x: x`. |
| **JS / TS** | `items.forEach(async (item) => { await save(item); })` | `forEach` ignores returned Promises: outer function returns *before* `save` finishes, all iterations race in parallel, and rejections become `UnhandledPromiseRejection`. Use `for (const item of items)` or `await Promise.all(items.map(...))`. |
| **JS / TS** | `const port = opts.port \|\| 8080; const offset = req.offset \|\| 10;` | `0 \|\| 10` evaluates to `10` (and `"" \|\| "fallback"` overrides empty string). Always use nullish coalescing `??` when `0`, `false`, or `""` are domain-valid. |
| **JS / TS** | `[10, 2, 1].sort()` | Default `.sort()` coerces numbers to UTF-16 strings (`[1, 10, 2]`) **and** mutates the array in-place! Use `toSorted((a, b) => a - b)` or `[...arr].sort((a, b) => a - b)`. |
| **Go** | `defer file.Close()` or `defer mu.Unlock()` inside a `for` loop | `defer` runs on *function* exit, not loop iteration exit — holding locks across iterations (deadlock) or leaking FDs until OOM/EMFILE. Wrap loop body in a helper function. |
| **Go** | Returning typed `nil` pointer as `error` interface (`var p *MyErr = nil; return p`) | An interface holding `(type=*MyErr, val=nil)` is **`!= nil`**! Downstream `if err != nil` triggers false failure path. Return literal `nil`. |
| **Rust** | Holding `std::sync::MutexGuard` or `RefCell::borrow_mut` across `.await` | Deadlocks worker thread or panics at runtime on re-entrant borrow. Scope guard in `{ ... }` block so it drops before `.await`. |
