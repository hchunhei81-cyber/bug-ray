# Bug-Ray Playground (`examples/`)

这是一个专门用来测试和体验 `bug-ray`（`control-plane` / `deep-debug` / `arch-guard` / `perf-xray` / `symbol-atlas`）的小型多文件 Python 示例项目。

表面上它是一个能跑通的「订单与库存服务」，但内部故意埋藏了多处**隐蔽 Bug**和**架构/性能隐患**。

## 目录结构

```text
examples/
├── README.md
├── order_service.py   # 订单创建、折扣计算、余额扣减与通知调度
├── inventory.py       # 库存管理、商品缓存与 SKU 校验
├── notifier.py        # 异步通知发送与重试记录
└── run_demo.py        # 可直接运行的演示入口
```

## 快速运行

```bash
python3 examples/run_demo.py
```

## 用 `bug-ray` 体检

```bash
# 全量审计
python3 bin/agent-cp audit examples/

# 静态风险雷达
python3 skills/deep-debug/scripts/hazard_radar.py examples/

# 循环依赖检测
python3 skills/arch-guard/scripts/dep_xray.py examples/

# 符号与跨文件调用图
python3 skills/symbol-atlas/scripts/symbol_atlas.py index examples/
```

<details>
<summary>剧透：这里故意埋了哪些隐藏 Bug？</summary>

1. **异步竞态条件 (TOCTOU)**：`order_service.py` 中 `OrderService.create_order` 在检查余额/库存后通过 `await` 让出控制权，再扣减余额与库存，并发下单时会导致超卖或余额透支。
2. **Falsy 边界值漏洞**：`order_service.py` 中 `calculate_total` 使用 `discount or 0.1` 和 `quantity or 1`，当传入 `0`（零折扣或零数量）时会被错误地当成缺失值替换。
3. **静默吞异常**：`order_service.py` 中 `create_order` 捕获所有异常后直接 `pass`，掩盖了底层故障。
4. **可变默认参数**：`inventory.py` 中 `InventoryStore.reserve_batch` 使用 `items=[]` / `meta={}` 作为默认参数，导致跨调用状态污染。
5. **缓存引用泄漏**：`inventory.py` 中 `InventoryStore.get_product_snapshot` 直接返回内部缓存字典引用，外部修改会污染全局缓存。
6. **循环依赖**：`order_service.py` 与 `inventory.py` 存在 `order_service -> inventory -> order_service` 延迟/双向导入隐患。
7. **O(N^2) 性能热点**：`inventory.py` 中 `find_duplicate_skus` 使用双重循环做去重检查。
8. **孤儿异步任务 (GC Orphan Task)**：`notifier.py` 中 `NotificationClient.send_async` 调用 `asyncio.create_task(...)` 但不保存任务引用，可能被 GC 回收或静默丢失异常。
9. **非原子状态更新**：`notifier.py` 中先记录已发送计数，再执行实际发送；发送失败后计数不会回滚。

</details>
