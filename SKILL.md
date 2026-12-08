---
name: math-research
slug: math-research
version: 1.0.0
displayName: Math Research & Math-to-Code
summary: 面向个人低算力/有限 Token 的数学研究闭环：先证伪、计算外包、Lean 4 低内存形式化与反作弊审计。
tags: [lean4, mathlib, formal-verification, math-to-code, low-compute, oracle-testing, windows]
license: MIT
description: 面向个人研究者与低算力/有限 Token 预算的 AI 辅助数学研究与数学驱动工程开发工作流（附 Lean 4 低内存安全编译与反作弊审计脚本）。 AI-assisted mathematical research and math-driven engineering development workflow (Math-to-Code) for solo researchers and low-compute environments. Use when exploring conjectures, searching for counterexamples or constructive algorithms, auditing math papers, formalizing proofs in Lean 4 / Mathlib (especially on 8-16 GB Windows), verifying specifications with SymPy / Z3 / SMT / interval arithmetic / property-based testing, or turning math models into production software.
---

# Math Research & Math-to-Code Skill

面向**个人研究者与低算力 / 有限 Token 预算**的 AI 辅助数学研究与“数学驱动开发”实战工作流。
融合 **Lean 4 低内存形式化实战经验（8GB 单机、蓝屏防护、硬门禁止损、元短路审计）** 与 **AI4Math 社区共识（反奉承证伪、反误形式化、反 Reward Hacking、实验数学、Math-to-Code 桥接）**。

> **核心哲学**：把 LLM 当作**高杠杆的“代码生成器 + 文献/思路翻译层”**，而不是“直接输出证明的先知”。**生成便宜，核验昂贵**——不靠纯 Token 暴力搜索硬拼，把所有可机械化的计算、证伪与校验外包给确定性程序。

---

## 1. 先路由：这是哪类任务？

接到任务后先定模式，**只动用与风险匹配的验证阶梯**，避免杀鸡用牛刀：

| 模式 | 典型场景 | 核心验证工具 | 按需加载参考文档 |
|---|---|---|---|
| **A. 探索与猜想研究** | 推导公式、探索规律、评估猜想是否可能成立 | `SymPy` + `mpmath` + OEIS + 反例脚本 | [01_PITFALLS_CATALOG.md](./references/01_PITFALLS_CATALOG.md) |
| **B. 数学驱动开发 (Math-to-Code)** | 把论文/定理/几何/优化/仿真模型做成生产代码（C#/C++/Python/Rust） | 精确参考 Oracle + `Hypothesis` PBT + 对拍 + (按需) Z3 / 区间算术 | [04_MATH_TO_CODE.md](./references/04_MATH_TO_CODE.md) |
| **C. 反例与构造搜索** | 证伪猜想、寻找极值构造、启发式算法演化（FunSearch 思路） | 本地多线程 Python/C++ 搜索 + 确定性评分器 | [02_SOLO_COMPUTE_STRATEGY.md](./references/02_SOLO_COMPUTE_STRATEGY.md) |
| **D. Lean 4 形式化证明** | 编写/重构/验收 Lean 4 + Mathlib 定理证明 | `lean-lsp-mcp` + 沙箱编译护栏 + `#print axioms` | [03_LEAN4_FORMALIZATION.md](./references/03_LEAN4_FORMALIZATION.md) |
| **E. 文献复现与证明审计** | 查论文漏洞、核对 LLM 证明草图、评估证明路线可行性 | 独立盲审 + 逐行边界检查 + Python 数值抽检 | [01_PITFALLS_CATALOG.md](./references/01_PITFALLS_CATALOG.md), [02_SOLO_COMPUTE_STRATEGY.md](./references/02_SOLO_COMPUTE_STRATEGY.md) |

---

## 2. 六条不可违背的铁律

1. **先证伪，后证明（反奉承）**：LLM 存在强烈奉承倾向（*BrokenMath* 效应），默认提问“帮我证明 X”会促使模型对**假命题**编造看似严谨的伪证明。任何未验证命题，第一步必须尝试**找反例、找边界退化、找隐藏前提**。
2. **计算外包给代码，禁止心算**：绝不靠纯文本思维链硬算多项式展开、积分、矩阵、高精度常数或组合计数。一律写 `SymPy` / `mpmath` / `gmpy2` / `Z3` 脚本在本地执行（0 token 运行成本），只把精简结果或失败堆栈喂回上下文。
3. **语义对齐高于“编译通过”**：Lean 编过或 Z3 返回 `unsat` 只证明**形式化模型内部的逻辑一致性**，不保证它等于你的真实问题（误形式化 / 过约束 / 真空前提）。必须做**非真空见证**与**独立回译审计**。
4. **软规则必丢，硬门禁必须代码化**：多轮长对话或上下文压缩后，靠“模型记性”执行的检查（如“编译前检查内存与单实例锁”“交付前跑公理与对拍校验”）必然失效。所有防空转、防 OOM、反作弊检查必须焊死在脚本/命令入口。
5. **容量前置 + 量力止损**：动手前先用 2 分钟估算**时间、内存、文件体积与代码体量**。若是单机/当前约束下物理不可达或差多个数量级的路线，立刻 `NO-GO` 并记录定量负结果。允许并鼓励明确**承认做不到**。
6. **零幻觉汇报**：没有**同一版本/同一提交**的真实工具输出与退出码，绝不宣称“已证明 / 已通过 / 已修复”。`sorry` 清零、公理审计通过、或对拍误差达标之前，只能如实标明未完成状态与已知缺口。

---

## 3. 通用六阶段研究闭环

对于非平凡问题，严格按序推进；简单子任务可压缩合并，但**Phase 1（语义）与 Phase 3（证伪）不得跳过**。

### Phase 0 — 选题、ROI 与可行性门禁
- **价值与杠杆判断**：聚焦真正服务于研究或开发目标的问题。个人低算力优势在**领域建模、反例搜索、构造程序、轻量核心引理**，详见 [02_SOLO_COMPUTE_STRATEGY.md](./references/02_SOLO_COMPUTE_STRATEGY.md)。
- **先读一手源材料**：若有原始论文/LaTeX/标准规范，先核对**精确参数、常数放缩、边界符号与加强方向**（警惕“看似推论、实则严格强于原定理/论文”的陷阱）。
- **物理与计算容量快算**：先算规模上限（搜索空间、记录密度、单文件体积、内存占用、内核耗时）。明显差几个数量级的路线直接判 `NO-GO`。
- **反沉没成本**：绝不因为“已经预编好依赖 / 已经写了草稿”而继续死磕明显低 ROI 或已被证伪的方向。

### Phase 1 — 问题刻画与语义审计
- 写出无歧义的**形式化/半形式化陈述**，明确所有量词顺序（`∀ε ∃δ` vs `∃δ ∀ε`）、定义域、开闭区间与隐含前提（非空、有限、连续、可测、互素、无自交等）。
- **非真空检查**：至少构造 **1 组具体见证（witness）**，用代码确认所有前提能同时满足，排除 `False → Q` 真空成立。
- **退化与边界扫雷**：检查空集、`0`、`1`、`±∞`、负数、相等/共线/重合点、极小/极大尺度。
- **双盲回译**：若已写成 Lean / SMT / 代码契约，把形式化语句单独回译为自然语言，逐词比对原始意图（防范 Erdős #124 式误形式化）。

### Phase 2 — 文献与库先查后造
- **查库优先于重写**：
  - 整数数列 / 系数规律 → 先查 **OEIS**；未知常数关系 → 用 `mpmath.pslq` / `identify`；
  - Lean 4 / Mathlib → 按 `lean_local_search` → `lean_loogle` → `lean_leansearch` → `lean_leanfinder` 顺序检索；
  - 工程算法 → 先查成熟开源实现与经典论文（如 Shewchuk 自适应几何谓词、CGAL、SciPy/OR-Tools）。
- **严防引用幻觉**：绝不凭记忆引用论文编号、定理名、作者或常数。凡被引用的文献/定理，必须通过联网检索或本地文件核实标题、年份、精确陈述与适用前提；无法核实时显式标注 `[UNVERIFIED]`。

### Phase 3 — 实验数学与对抗性证伪
- **快速反例搜索**：先跑小尺度穷举、边界点集、随机采样或 `Hypothesis` 属性测试。能 0.5 秒证伪的猜想，绝不花 2 小时去证。
- **防“小数强定律”**：前 5–10 个小整数吻合极可能是巧合（Richard Guy 警示）。必须把测试推向更大尺度、非对称/随机/极端病态输入，并追问**背后的结构性原因**。
- **反例本身也要验证**：LLM 同样会产出“假反例”（算术错、漏前提）。每个声称的反例必须附带**独立可运行验证脚本**，逐条断言其满足全部前提且违背结论。
- **构造/优化问题优先走程序演化**：若目标是找更优界、更好构造或更快启发式，优先采用 **FunSearch / AlphaEvolve 思路**——让 LLM 迭代修改“构造/评分函数代码”，由本地确定性评估器打分筛选，并留出独立测试集防过拟合。

### Phase 4 — 分层验证与实现
- **战略与战术解耦（Blueprint-first）**：先写 `blueprint.md`（定义、接口签名、引理依赖 DAG 或算法模块契约），确认无“显然 / 同理 / 由对称性”掩盖的逻辑黑洞（证明草图死亡谷）后，再逐块实现。
- **小步快验**：
  - Lean 4：单段草稿 **300–600 行（上限 ≤ 800 行）** 即编译；单引理超过 **~300 行** 主动拆分防 heartbeat 累积超时；严禁盲写 2,000+ 行再首编。详见 [03_LEAN4_FORMALIZATION.md](./references/03_LEAN4_FORMALIZATION.md)。
  - 工程开发：先写慢但精确的 **Oracle 参考实现**（`Fraction` / `SymPy` / 高精度 `mpmath`），再写高性能生产实现并与 Oracle 做 **Differential Testing 对拍**。详见 [04_MATH_TO_CODE.md](./references/04_MATH_TO_CODE.md)。
- **三层信任隔离**（多人/多任务仓库推荐）：
  - `Tier 1 (Certified Core)`：零 `sorry`/零作弊公理/全量测试通过的稳定核心；
  - `Tier 2 (Conditional Core)`：显式声明外部假设（如 GRH、特定容差假设）的模块；
  - `Tier 3 (Research Sandbox)`：草稿、数值实验、负结果，**严禁被 Tier 1/2 导入**。

### Phase 5 — 独立审稿、重构与知识沉淀
- **独立上下文盲审**：不要在已经聊了几十轮的同上下文里让 LLM 自夸“没问题”。开启**新会话或独立审稿子智能体**，只给“原始问题 + 最终证明/代码 + 检查命令”，指令其**专找漏洞、隐藏假设、边界失效与作弊向量**。
- **清理 AI Slop，保留人类洞察**：把冗长脆弱的暴力脚本/tactic 提炼为清晰模块，并输出 **1 页以内的自然语言直觉说明**（核心想法、关键放缩/不变量、为什么能成立、在哪会失效）。
- **负结果也是资产**：若证实某路线不可行或命题为假，记录精确前提、实测数字、反例脚本与失败原因，避免日后重复踩坑。
- **环境隔离与版本卫生**：多会话/多任务并行必须一任务一 `git worktree`；严禁手改 `refs/remotes/origin/*` 或篡改校验脚本来“通过检查”；输出中严禁泄露 API key / token / 凭据密钥。

---

## 4. 状态外置（State-in-Files）

超过 1 个小时或跨会话的数学研究，**禁止把状态只留在聊天记录里**。按需在项目目录维护以下精简文件（小任务可合并为单文件）：

- `research.md`：原始问题、源文献核实结果、OEIS/库检索记录、初步直觉。
- `blueprint.md`：精确定义、非真空见证、引理依赖图 / 数学契约卡（Math Spec Card）。
- `state.md`：各子引理/模块当前状态（`todo / draft / compiled / audited / blocked`）、真实命令退出码与日期。
- `counterexamples.md`：已证伪的猜想、失败边界用例、定量 `NO-GO` 负结果。
- `HANDOFF.md`：跨会话/跨模型接力文档（必须写**诚实现状**、未编译文件警告、精确报错行号、已知根因、下一步最小动作）。

---

## 5. Token 预算与硬止损闹钟

### 省 Token 三板斧
1. **严禁全文吞吐大文件**：大 JSON（如数百 KB 元数据目录）、长编译日志（数十 KB 原始输出）一律先用本地 Python 脚本过滤、聚合，只向模型输出 **≤ 2–3 KB 的 `.summary.txt`**（实测大报错日志可压缩 **15–24×**）。
2. **局部交互代替整文件重发**：Lean 调试优先看 `lean_file_outline` / 单行 `lean_goal` / `lean_multi_attempt`；排错按行号切片读日志。
3. **禁止模型定时自唤醒轮询**：监控长跑计算/后台进程用**仓库外纯 Python 静默脚本**（正常时 0 输出、0 token），异常或结束时退出报警；把前置状态校验焊进重操作前的硬门禁脚本。
4. **默认关闭重型诊断日志**：自动循环中禁用 `set_option diagnostics true` / `trace.*` / `profiler`（防日志与内存暴涨），仅在人工定向排查单个慢引理时局部开启。

### 硬止损触发条件（命中任一条立即暂停并向用户汇报）

| 触发信号 | 阈值 / 现象 | 动作 |
|---|---|---|
| **局部不收敛** | 同一引理/核心算法连续 **3 轮** 修复无实质收敛（缺库 API / 真数学缺口 / 持续 heartbeat 超时） | 停手退回 Phase 1/3，重新检查命题真伪或换路线 |
| **进度失控** | 投入 **60 分钟**（或预设 Token 预算 40%）核心原型仍未过半验证 | 暂停重估体量与 ROI，征求用户是否换路线/降维 |
| **资源红线** | 编译 OOM、单次验证 > 10 分钟、系统可用物理内存持续告急 | 立即终止并降并发/拆模块/加工作集限额 |
| **配额预警** | 当前模型周期剩余额度低于安全阈值（如 10%–12%） | 停止开启重任务，立刻生成诚实 `HANDOFF.md` 便于接力 |

---

## 6. 交付前强制核验清单（Delivery Gate）

- **通用项（所有模式必查）**：
  - [ ] 原始问题与最终陈述/契约已做语义比对，无偷换前提或弱化目标
  - [ ] 至少 1 组具体见证验证前提非真空；极端/退化边界已测
  - [ ] 所有引用论文/定理/外部库均已核实，无编造来源
  - [ ] 所有结论均有**当前最新版本**的真实命令输出与退出码作证
  - [ ] 附带简洁可读的数学直觉说明（非纯黑盒代码堆砌）
  - [ ] 日志与输出已脱敏（无 token / secret）
- **若涉及 Lean 4 形式化**（详查 [03_LEAN4_FORMALIZATION.md](./references/03_LEAN4_FORMALIZATION.md)）：
  - [ ] 运行 `python scripts/lean_audit.py <file.lean>` 静态扫描通过（零 `sorry` / `admit` / `axiom` / `native_decide` / `unsafe` / `debug.skipKernelTC` / `@[csimp]`）
  - [ ] 关闭增量快照（`python scripts/safe_lean.py <file.lean>` 无 `--incr`，或 `lake build`）干净重编通过，退出码 `0`
  - [ ] `#print axioms` 仅含标准白名单 `[propext, Classical.choice, Quot.sound]`（可用 `lean_audit.py --axioms <Module> <Theorem>`）
  - [ ] `example : <逐字目标陈述> := <目标定理>` 类型精确匹配（可用 `--statement-file`）
- **若涉及 Math-to-Code 工程开发**（详查 [04_MATH_TO_CODE.md](./references/04_MATH_TO_CODE.md)）：
  - [ ] 精确 Oracle 与生产实现完成对拍，误差界有实测最大值与理论依据
  - [ ] 浮点特殊值（`0`, `-0`, `subnormal`, `NaN`, `±∞`）与退化几何/数值边界已覆盖
  - [ ] 编译器/运行环境未启用破坏数学假设的激进优化（如 `-ffast-math`）
  - [ ] 所有测试与基准固定随机种子，可一键复现

---

## 7. 自带脚本、示例与参考手册

- **可执行脚本（Python 3.10+ 纯标准库，零外部依赖）**：
  - [scripts/safe_lean.py](./scripts/safe_lean.py) — Windows 低内存 Lean 4 安全编译器（防蓝屏/增量快照/单实例锁）+ 跨平台日志摘要器（`--summarize-log`）
  - [scripts/lean_audit.py](./scripts/lean_audit.py) — 跨平台 Lean 4 静态反作弊扫描 + `#print axioms` 白名单与逐字签名核验
- **最小示例**：
  - [examples/oracle_diff_geometry.py](./examples/oracle_diff_geometry.py) — Math-to-Code 精确 `Fraction` Oracle vs IEEE-754 浮点大坐标方向谓词对拍
  - [examples/sample_lean_audit.lean](./examples/sample_lean_audit.lean) — `lean_audit.py` 测试样例
- **专题参考手册**：
  - [references/01_PITFALLS_CATALOG.md](./references/01_PITFALLS_CATALOG.md) — 28 条踩坑百科（按症状查）
  - [references/02_SOLO_COMPUTE_STRATEGY.md](./references/02_SOLO_COMPUTE_STRATEGY.md) — 个人低算力策略、容量估算、负结果与交接模板
  - [references/03_LEAN4_FORMALIZATION.md](./references/03_LEAN4_FORMALIZATION.md) — Lean 4 + Mathlib 与 8GB 低内存防护手册
  - [references/04_MATH_TO_CODE.md](./references/04_MATH_TO_CODE.md) — 数学研究 → 工程软件开发桥接指南
