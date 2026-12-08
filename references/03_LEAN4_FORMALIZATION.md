# Lean 4 + Mathlib 实战与低内存防护手册

适用于需要**机器内核级零容忍验证**的场景（关键数学定理、核心算法不变式、形式化项目）。
涵盖工作流、库搜索、**8GB 内存 Windows 物理防护**、Heartbeat 拆分、Mathlib 高频坑与反作弊审计。

---

## 1. 标准形式化闭环（战略与战术解耦）

参考 `lean4-skills` / `mathlib-quality` 与实战经验，把“写对结构”与“填满 tactic”分开：

1. **Plan / Blueprint**：先确定精确定义、API 签名、拆分出的独立小引理（避免巨型 `∧` 串联主定理）。
2. **Statement Audit**：把目标陈述回译为自然语言核对；用 `example` 或 Python 确认前提非真空。
3. **Library Discovery First**（先查再写，90% 的浪费来自重写 Mathlib 已有引理）：
   - `lean_local_search`：查当前仓库与本地依赖（注意 `index: consulted` 才可信，`warming` 说明索引仍在加载）
   - `lean_loogle`：按类型签名搜索（注意外部接口限流，如 3 次/30s）
   - `lean_leansearch`：自然语言搜 Mathlib
   - `lean_leanfinder`：语义/概念检索
   - `lean_hammer_premise`：为当前 Goal 推荐 `simp` / `aesop` 前提
4. **Draft & Small-Step Prove**：
   - 先搭骨架，逐个引理填 proof；**每个草稿分段 300–600 行（上限 ≤ 800 行）即编译验收**，严禁攒 2,000+ 行首编。
   - 若上游模块极重、尚未预编译，草稿阶段可用**定向 import**（首行务必含 `import Mathlib.Tactic`）+ 独立 `namespace` + `abbrev UpstreamProp : Prop` 接口契约先开发，总装前再逐字核对真实上游签名。
5. **Clean Audit**：关闭增量快照干净重编 + 静态守卫 + `#print axioms` + 逐字签名校验。
6. **Golf & Refactor**：删死代码与未用 `simp` 参数、清弃用 warning、合并重复辅助引理、补简明注释（去 AI Slop）。

---

## 2. `lean-lsp-mcp` 增量交互循环（省时间 + 省 Token）

导入完整 Mathlib 冷编译常需 2–6 分钟；LSP 常驻内存可把局部试错降到秒级：

1. `lean_file_outline` — 先看骨架和 import，最省 token
2. `lean_goal(file, line)` — 查光标处目标（`status=complete` = 已证完）
3. `lean_diagnostic_messages(file)` — 查报错（返回 `partial: true` + `still_elaborating_lines` 表示仍在计算，再查一次即可，不是报错）
4. `lean_multi_attempt(file, line, ["simp", "ring", "omega", "linarith", "nlinarith", "positivity"])` — **不改文件批量试 tactic**
5. `lean_code_actions(file, line)` — 提取 `simp?` / `exact?` 的 `Try this:` 精确替换
6. `lean_hover_info(file, line, col)` — 看完整类型签名（`col` 指向标识符**开头**）
7. `lean_verify(file, "Ns.thm")` — 公理与源码核验

> ⚠️ **并发禁令（低内存机器）**：`lean-lsp-mcp` 的 `lean --worker` 与单文件 `lean` / `lake build` **绝对不要同时运行**，否则瞬间双倍吃光物理内存。

---

## 3. 低内存（8GB RAM）/ Windows 物理防护与加速

以下参数均来自 `8GB RAM Windows + Lean 4.36.0 + Mathlib (1.83GB oleans)` 的真实排障与蓝屏（`0x116 VIDEO_TDR_FAILURE`, `0xC000009A STATUS_INSUFFICIENT_RESOURCES`）复盘：

### 3.1 环境一次性加固
- **预编译缓存**：初始化 Mathlib 项目务必跑 `lake exe cache get`，绝不本地从头编 Mathlib。
- **锁死版本**：以 `lean-toolchain` + `lake-manifest.json` 为准，**严禁随意 `lake update`**。
- **页面文件（Pagefile）**：8GB RAM + 4GB 页面文件导入 `Mathlib` 峰值提交 > 12GB，会随机报 `failed to read file ... .olean(.private)`（底层 `os error 1455`）——**这不是文件损坏，是提交内存不足**。建议配置 ≥ 16GB 页面文件（使 commit limit ≥ 26–28GB）。
- **杀软排除**：将 `.lake` 与 `~\.elan` 加入 Windows Defender 排除路径。实测未排除时 `MsMpEng.exe` 吃掉 629 CPU 秒，冷编译 `import Mathlib.Tactic` 需 **144s**；排除/热缓存后降至 **24s**（~6× 加速）。
- **MCP 常见补丁**（`uv tool upgrade` 后会丢失，需重打）：
  - `leanclient/aio/client.py`：`initialize` 超时默认硬编码 `30.0s`，低内存加载 Mathlib 需 ~2 分钟 → 改为读环境变量 `LEAN_INIT_TIMEOUT_S`（如 `900`）。
  - `lean_lsp_mcp` 找不到 `rg`：MCP 子进程 `PATH` 不可靠 → 将 `rg.exe` 放入 `~\.local\bin` 并在检索脚本加绝对路径兜底。改 venv 内文件时务必用**该 venv 自带的 `python.exe`** 验证，防二进制依赖不匹配。

### 3.2 安全编译封装（已内置 [scripts/safe_lean.py](../scripts/safe_lean.py)）

本技能已附带纯 Python 标准库实现的 [safe_lean.py](../scripts/safe_lean.py)，自动探测 `lake`（`--lake` / `LAKE_BIN` / `PATH` / `~/.elan/bin`）与 Lean 项目根目录（`lakefile.toml` / `lakefile.lean` / `lean-toolchain`）：

```bash
# 迭代调试（增量快照，命中约 4-5.5x 提速；连续试错同一引理可加 --no-save）
python scripts/safe_lean.py path/to/Proof.lean --incr full

# 最终验收（关闭增量，完全干净重编）
python scripts/safe_lean.py path/to/Proof.lean

# 跨平台压缩任意已有 Lean 编译日志（省 Token）
python scripts/safe_lean.py --summarize-log build.log

# 清理快照缓存
python scripts/safe_lean.py --clean-snaps
```

核心机制：

1. **跳过 `lake.exe` 空挂**：Windows 无 `exec()`，`lake env lean` 会让 `lake.exe` 常驻等待，白占 **~444 MB 物理内存 + ~963 MB 提交内存**。应缓存 `lake env` 环境变量（以 `lakefile.*`/`lake-manifest.json`/`lean-toolchain` 作失效哨兵），直接启动 `lean.exe`。
2. **硬工作集上限（防 0x116 蓝屏）**：冷 `.olean` 页驻留物理内存会压穿显卡驱动分配。使用免管理员 Win32 API `SetProcessWorkingSetSizeEx(..., HARDWS_MAX_ENABLE)` 将工作集锁在 `avail_ram - 800 MB`。
3. **Job Object + 看门狗 + 单实例锁**：
   - 启动前检查无其他 `lean.exe`/`lake.exe`（含 LSP worker）；
   - `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`（杜绝僵尸 `lean`）+ 提交内存上限（如 `12000 MB`）+ `BelowNormal` 优先级 + `-j 2`；
   - 看门狗监控 `avail_ram < 250 MB` 或 `avail_commit < 2500 MB` 持续 12s 强杀（退出码 `137`），墙钟超时强杀（退出码 `124`）。
4. **增量快照提速（Lean 4.36+ 实验特性）**：
   - `--incr full`：修改文件末尾无需重编前面已通过引理（实测 2,879 行文件：`360–480s / 蓝屏` → 建快照 `230s` → 命中快照 **`86s`**，**4–5.5× 提速**）；连续试错同一处可加 `--no-save` 跳过快照回写。
   - `--incr header`：适合多份共享相同 import 头的轻量草稿。
   - ⚠️ **伴随文件坑**：`--incr-save=<X>` 会同时生成 `<X>` 与 `<X>.deps`，原子重命名/清理时**必须成对处理**，否则报 error `4058`。
   - ⚠️ **最终验收严禁带 `--incr`**，必须全量干净重编！
5. **自动生成精简日志摘要**：原始日志逐行刷盘，编译结束自动提取 `errors / timeouts / warnings` 计数与关键行到 `<log>.summary.txt`（实测 65.8 KB 报错日志 → 2.7 KB，约 24× 压缩）。
6. **默认拦截诊断选项**：在封装层拒绝源码或 `-D` 中的 `diagnostics` / `trace.` / `profiler`，防自动循环日志与内存暴涨。

---

## 4. Heartbeat / `whnf` 超时治理

`maxHeartbeats`（默认 `200000`）衡量**整个顶层声明（declaration）**累计的内部分配开销，不是单个 tactic 的预算。**不要靠盲目调大 `set_option maxHeartbeats` 掩盖性能病根。**

- **拆分巨型引理**：单个 lemma **超过 ~300 行** 就有累计 heartbeat 爆炸风险（反面教材：900 行单引理整体 `whnf` 超时）。把主要分支、上下界子估计抽成独立 `private lemma`；跨子引理共用的复杂对象改成顶层 `noncomputable def`（带显式参数），不要在每个引理里重复 `let`。
- **原子化大表达式**：含巨大积分（`∫ ... sinh/cosh`）或嵌套和式的上下文直接喂给 `linarith` / `ring` / `isDefEq` 极易超时。先用 `set X := <大表达式> with hX` 把它变成黑盒原子，再用 **`linarith only [h1, h2, ...]`**。
- **禁无界裸 `simp`**：全局 `simp` 遍历整个 Mathlib `@[simp]` 库，慢且易死循环。用 `simp?` 查出实际规则后固化为 **`simp only [...]`**，并清理 `linter.unusedSimpArgs`。
- **避免小数隐式转换**：给 `gcongr` / `linarith` 传 `1.42` 会触发昂贵 coercion，改写为显式有理数 `71 / 50`。
- **局部定向诊断**（仅人工排查单个慢引理时使用，查完删除）：
  ```lean
  set_option diagnostics true in
  set_option diagnostics.threshold 5 in
  theorem slow_one ... := by ...
  ```
  或 `set_option trace.profiler true` / `set_option trace.profiler.useHeartbeats true` / `#count_heartbeats in`。

---

## 5. Mathlib 4.36+ 高频战术坑速查

| 现象 / 坑 | 根因 | 正确写法 |
|---|---|---|
| 定向 import 后 `norm_num`/`omega`/`linarith` 报 `unknown tactic` | 如 `Mathlib.Data.Nat.Prime.Basic` 不含 tactic 定义 | 额外加 `import Mathlib.Tactic` |
| `rcases ht0 with rfl \| rfl` 后出现一串 `Unknown identifier T` | 对 `ht0 : t0 = T ∨ ...` 用 `rfl` 会把**变量 `T` 本身**代换消掉 | 改用 `rcases ht0 with h \| h <;> subst t0` 或 `rw [h]`，确保消掉的是 `t0` |
| `rw [this]` 造成意外 `Type mismatch` | `rw` 把等式/不等式**两边**的 `1`（或同模式项）全改了 | 改用 `calc` 精确指定单侧改写，或 `conv_lhs => rw [...]` |
| `rw [h] at *` 报错或假设消失 | 把假设 `h` 自身也改写了 | 显式列出目标假设 `rw [h] at h1 h2 ⊢` |
| `linarith` 认不出 `4 / x` 和 `2 / x` 的倍数关系 | `linarith` 把它们视为不同线性原子 | 先手动拆成 `2 * (2 / x)` 或 `field_simp` / `ring` 对齐 |
| `if_pos` / `if_neg` 弃用 warning | Mathlib 4.36+ 弃用旧引理 | 用 `ite_eq_left_iff.mpr` / `ite_eq_right_iff.mpr`（`if` 在等式右侧加 `.symm`）或 `simp only [..., ↓reduceIte]` |
| `push_neg` 弃用 warning | 新版语法变更 | 改用 `push Not` |
| `Real.le_sqrt_of_sq_le` 不能 `rw` | 它是蕴含（`→`），不是 `↔` | 用 `exact` / `apply` / `refine` |
| `Finset.prod_le_prod` / `mul_le_one₀` 在 `ℝ` 上报错或弃用 | 类型类条件严格或已弃用 | 写轻量 `private lemma prod_le_prod_real` 或用 `mul_le_mul` + `pow_le_one₀` |
| `ContinuousLinearMap.integral_comp_comm` 方向搞反 | 方向已是 `∫ L (f x) = L (∫ f x)` | 无需 `.symm` |
| 严格仓库/沙箱静态守卫拦截 | 部分仓库 CI/沙箱禁用 `"`、`«»`、`%`、`notation`（**含注释**）、`Lean`/`IO`/`Meta` 独立词 | 提前读目标仓库守卫正则；用 `Nat.mod a b` 替 `a % b`，`fun n : ℕ => f n` 替 `↗f` |

---

## 6. 最终反作弊与零幻觉审计清单

并入 `Tier 1` 核心或正式交付前，**全部需保留真实终端输出**（可直接调用内置脚本 [scripts/lean_audit.py](../scripts/lean_audit.py)）：

```bash
# 静态反作弊扫描（纯 stdlib，跨平台）
python scripts/lean_audit.py path/to/Proof.lean

# 静态扫描 + 实时 `#print axioms` 白名单 + 逐字签名校验
python scripts/lean_audit.py path/to/Proof.lean \
  --axioms Your.Target.Module Your.Target.Theorem \
  --statement-file expected_statement.txt \
  --project path/to/lean-project
```

1. **静态关键词扫描**（确认源码无以下高危项）：
   - `sorry` / `admit` / `sorryAx` / `axiom ` / `unsafe` / `extern` / `implemented_by`
   - `native_decide` / `bv_decide`（若业务明确允许须人工审计无 `@[csimp]` 篡改）
   - `debug.skipKernelTC` / `run_cmd` / `#eval` / `initialize` / `IO.Process` / `IO.FS` / `macro` / `elab`
   - `set_option maxHeartbeats`（若必须放宽须使用局部 `... in` 并书面说明理由）
2. **干净全量编译**（关闭 `--incr`）：
   - `lake build <Module>` 或 `safe_lean.py <file.lean>`（无 `--incr`），确认退出码 `0`、尽量 `0 warning`。
   - 推荐默认开启严格选项：`-D autoImplicit=false -D relaxedAutoImplicit=false`。
3. **公理白名单审计 + 逐字签名检查**（在仓库外临时 `.lean` 文件运行，不污染目标文件）：
   ```lean
   import <Your.Target.Module>

   #print axioms <Your.Target.Theorem>
   -- 仅允许出现子集: [propext, Classical.choice, Quot.sound]
   -- 若出现 sorryAx / Lean.ofReduceBool / Lean.trustCompiler / 自定义公理 -> 立即判 FAIL

   example : <从原始规范逐字复制的目标陈述> := <Your.Target.Theorem>
   ```
4. **高价值独立内核复核**（可选，用于核心发布/关键安全证明）：
   - 使用独立 checker（如 `leanchecker -v` 或 `Lean4Lean`）重放环境导出。
5. **Git 净度校验**：
   - `git diff --name-status origin/main..HEAD` 仅含预期变更；
   - `git status --porcelain --untracked-files=all` 为空；
   - 编译验证与最终 `HEAD` 为**同一提交**。
