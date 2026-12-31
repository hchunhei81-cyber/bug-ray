# 证据驱动型 AI Agent 工程技能套件 — Control Plane v2.0（`agent-engineering-skills`）

> **让轻量/快速编程 Agent 具备资深工程师的证据驱动排查与重构能力。**  
> **8 个生产级工程 Skill**（总统帅 `control-plane` + 7 大专业协议）+ **一键跨平台安装器（`install.sh`）** + **统一 CLI（`agent-cp`）** + **SQLite/FTS5 调用图谱** + **规则自进化引擎** + **CI & Hooks 门禁** · 100% Python 3.8+ 标准库（零 `pip` 依赖）· 适配 **Claude Code、Cursor、Windsurf、Google Antigravity**。

[English README](./README.md)

---

## 一键安装（全部 8 个 Skill + `agent-cp` 全局命令）

### 远程一键安装（推荐）
自动下载套件，挂载全部 **8 个 Skill** 到 **Claude Code、Cursor、Google Antigravity、Windsurf 与 `~/.agents/skills/`**，并注册全局命令 `agent-cp`（`~/.local/bin/agent-cp`）：

```bash
curl -fsSL https://raw.githubusercontent.com/hchunhei81-cyber/bug-ray/main/install.sh | bash
```

可选：同时合并 Claude Code 自动体检 Hooks 或生成当前 Git 项目的 `.cursor/rules/*.mdc`：
```bash
curl -fsSL https://raw.githubusercontent.com/hchunhei81-cyber/bug-ray/main/install.sh | bash -s -- --with-hooks --project-rules
```

一键卸载清理：
```bash
curl -fsSL https://raw.githubusercontent.com/hchunhei81-cyber/bug-ray/main/install.sh | bash -s -- --uninstall
```

### 本地仓库直装
```bash
./install.sh
```

---

## 常用命令速查表

### 1. 在 AI 对话框中（`/` 斜杠命令）
| 命令 | 用途 |
| :--- | :--- |
| `/control-plane <任务>` | 总统帅元技能：根据任务自动编排调用下方 7 大协议流水线 |
| `/deep-debug <问题>` | 深度排错：锁定竞态/状态撕裂/泄漏/假值边界，先写 RED 复现测试再改代码 |
| `/arch-guard <重构>` | 安全重构：Tarjan 循环依赖基线测绘 + 契约锁定 + 零新增环验证 |
| `/perf-xray <目标>` | 性能剖析：强制基线 Benchmark，对比 P50/P95/RSS 与 Welch's t 显著性 |
| `/safe-migrator <目标>` | 大仓库迁移：JSON 清单 → 小批次租约 → 逐批验证 → 失败自动回滚 |
| `/symbol-atlas <符号>` | 符号图谱：跨文件定义、3 跳调用树与共享状态写入点查询 |
| `/red-team-reviewer` | 红队审查：对 `git diff` 执行 3 轮 `/tmp` 实弹对抗破坏测试 |
| `/skill-evolver` | 规则进化：从 Bug 修复提炼新特征，通过正反例校验后热注入 `custom_rules.json` |

### 2. 在终端（Terminal）中（`agent-cp` 统一 CLI）
```bash
# 1. 全库 4 引擎一键健康体检（symbol-atlas + hotspot_xray + hazard_radar + dep_xray -> 0-100 评分）
agent-cp audit .
agent-cp audit ./src --json

# 2. 提交前 / PR 门禁（零循环依赖 + 零 HIGH 隐患 + git diff 攻击面）
agent-cp gate .
agent-cp gate . --staged

# 3. 单符号 360° 全景透视（定义 + 3 跳调用树 + 状态写入点 + 所在文件热点/隐患）
agent-cp inspect <函数名> .

# 4. 快捷透传至各子引擎
agent-cp evolve list-rules
agent-cp bench --py-baseline mod.py:v1 --py-candidate mod.py:v2 --runs 10
agent-cp migrate status
```

---

## 8 大核心技能矩阵

| # | Skill | 核心铁律 | 零依赖 Python 引擎 | 解决的 AI 典型短板 |
| :-: | :--- | :--- | :--- | :--- |
| 1 | **[`deep-debug`](./skills/deep-debug/SKILL.md)** | **无红灯复现禁止改代码**（支持 Fix/Audit 模式切换 & Fast-Track） | `hotspot_xray.py` & `hazard_radar.py`（热加载 `custom_rules.json`） | 直觉猜测、表面打补丁、漏查异步竞态与孤儿 Task |
| 2 | **[`arch-guard`](./skills/arch-guard/SKILL.md)** | **零新增循环依赖 & 锁定公共契约** | `dep_xray.py`（Tarjan SCC 环检测 + 扇入/扇出枢纽） | 重构引入 `A -> B -> A` 循环导入或破坏下游调用 |
| 3 | **[`perf-xray`](./skills/perf-xray/SKILL.md)** | **无 Baseline Benchmark 禁止优化** | `bench_runner.py`（P50/P95/StdDev + 峰值 RSS/Heap + Welch's t） | 单次抖动误判优化、提速却引发内存泄漏 |
| 4 | **[`safe-migrator`](./skills/safe-migrator/SKILL.md)** | **先生成清单 → 小批次原子替换 → 验证或回滚** | `migration_tracker.py`（`.migration_state.json` 状态机） | 一次性大改导致编译级联崩溃且漏改残留 |
| 5 | **[`symbol-atlas`](./skills/symbol-atlas/SKILL.md)** | **增量索引一次，结构化查询替代盲目 grep** | `symbol_atlas.py`（`sqlite3` + FTS5 `.agent-atlas.db`） | 全文 grep 浪费大量 Token 且漏掉多跳调用链 |
| 6 | **[`red-team-reviewer`](./skills/red-team-reviewer/SKILL.md)** | **不信作者解释；必须扛住 3 轮 `/tmp` 实弹攻击** | `diff_attack_surface.py`（提取 diff 签名、入参、await 与状态写） | 走马观花式 "LGTM"，放过并发/边界/撕裂漏洞 |
| 7 | **[`skill-evolver`](./skills/skill-evolver/SKILL.md)** | **每次 Bug 修复沉淀为通过正反例校验的静态规则** | `evolve_rule.py`（TP/FP 门禁 → 热写入 `custom_rules.json`） | 同类线上 Bug 反复复发，缺乏经验沉淀 |
| 8 | **[`control-plane`](./skills/control-plane/SKILL.md)** | **一条命令（`agent-cp`）调度全部 7 大工程协议** | `control_plane.py`（`audit` / `gate` / `inspect` + 透传路由） | 复杂任务中手动串联 7 个分散脚本 |

---

## 全面体检（`agent-cp audit .`）包含什么？

1. **`symbol-atlas`**：增量构建 `.agent-atlas.db`（SQLite + FTS5），统计全库文件数、符号数、调用边与共享状态写入点。
2. **`hotspot_xray`**：计算每个函数的圈复杂度、最大嵌套深度、异步 `await` 断点密度及近 30 天 Git 高频修改分。
3. **`hazard_radar`**：使用 Python AST + 多语言正则扫描 6 大维度高危隐患（竞态/TOCTOU、浅拷贝/可变默认参数、静默吞异常/状态撕裂、假值 `0`/`""` 覆盖、孤儿任务/资源泄漏、`unsafe`/`unwrap`/`strcpy` 等）。
4. **`dep_xray`**：运行 Tarjan 算法检测循环依赖（Circular SCCs）及扇入/扇出耦合枢纽。
5. **统一输出**：`0–100` 综合健康分、Top 3 高危文件、循环依赖与 `HIGH` 隐患清单，以及下一步建议命令。

---

## 实战示例（`examples/` → `result.md`）

想立刻体验 `bug-ray` 排查多文件隐蔽 Bug 的效果？可以直接跑仓库内置的订单与库存演练场 [`examples/`](./examples/README.md)（4 个 Python 文件，共埋藏 9 个真实隐患）：

```bash
python3 examples/run_demo.py          # 运行演示脚本触发异常
agent-cp audit examples/              # 一条命令跑完 4 引擎体检
```

为验证本套件在轻量级模型上的实际功效，本项目使用 **Helium (Low)** 模型执行了以下排查指令，并生成了完整的深度审计报告 **[`result.md`](./result.md)**（**9/9 隐藏 Bug 全部命中**：`1 Critical`、`6 High`、`2 Medium`）：

- **测试模型**：Helium (Low)
- **输入指令**：`/deep-debug Help me find the bugs in examples/ and make a result.md,check carefully`

| # | 严重度 | 问题 | 位置 |
| :-: | :---: | :--- | :--- |
| 1 | **Critical** | 异步 TOCTOU 竞态导致超卖与余额透支 | `examples/order_service.py:55-63` |
| 2 | **High** | Falsy `or` 陷阱吞没合法的 `0` / `0.0` | `examples/order_service.py:16-17` |
| 3 | **High** | `except Exception: pass` 静默吞异常 | `examples/order_service.py:75-77` |
| 4 | **High** | 可变默认参数（`items=[]`, `meta={}`）跨调用污染 | `examples/inventory.py:30-37` |
| 5 | **High** | 直接返回内部缓存字典引用导致外部篡改 | `examples/inventory.py:14-17` |
| 6 | **High** | 未持有引用的孤儿 `asyncio.create_task(...)` | `examples/notifier.py:23` |
| 7 | **High** | 在 `_deliver()` 成功前提前累加 `sent_count += 1` | `examples/notifier.py:21-23` |
| 8 | **Medium** | 循环依赖（`inventory.py <-> order_service.py`） | `examples/inventory.py:51` |
| 9 | **Medium** | `find_duplicate_skus()` 存在 $O(N^2)$ 双重循环热点 | `examples/inventory.py:39-47` |

---

## 自动化 12/12 自检套件

```bash
python3 benchmark/run_self_test.py
```

包含全部 8 个 Skill、3 个真实可复现 Bug 靶子（`benchmark/cases/`）、GitHub Actions 门禁工作流、Claude Code Hooks 模板以及 `install.sh` 沙盒安装/卸载验证。
