# math-research

面向**个人研究者、8–16 GB Windows 低配主机与有限 Token 预算**的 AI 辅助数学研究与 **Math-to-Code（数学驱动工程开发）** Agent Skill。低内存、省 Token、**零第三方依赖**（纯 Python 3.10+ 标准库）。

> **核心定位**：不靠纯 Token 暴力搜索硬拼；把 LLM 当作“代码生成器 + 文献/思路翻译层”，把计算、证伪、对拍与内核校验外包给确定性程序。

## 为什么做这个 Skill？

现有 AI4Math 技能大多面向 32–64 GB Mac/Linux 环境和纯学术论文写作。本技能补充了两个个人开发者最容易踩坑的缺口：

1. **低内存 Windows（8–16 GB RAM）跑 Lean 4 / Mathlib 的工程护栏（自带纯标准库脚本）**
   - 直接解决 `0x116 VIDEO_TDR_FAILURE`（`0xC000009A`）蓝屏、Windows 下 `lake env lean` 空挂浪费 ~1 GB 内存、LSP 并发 OOM 与原始日志爆 Token 问题。
2. **工程师视角的 Math-to-Code 桥接 + 反奉承证伪闭环**
   - 按风险分级选型（`SymPy` / `mpmath` / `Hypothesis` PBT / `Z3` / 区间算术 / `Lean 4`），用精确 Oracle 对拍弥合实数定理与 IEEE-754 浮点代码之间的鸿沟。

## 实测参考数据（8 GB RAM Windows + Lean 4.36.0 + Mathlib）

### 发布包 `scripts/safe_lean.py` 实测（1,132 行 / 65 KB，9 个 Mathlib 模块，默认 `--heartbeats 200000`）

| 场景 | 退出码 | 耗时 | 峰值 Commit | 物理驻留 (`ws`) | 系统最低可用内存 (`avail_min`) | 备注 |
|---|---|---|---|---|---|---|
| 首次冷编 + 建快照 (`--incr full`) | `0` | **93s** | 5,748 MB | **1,506–1,507 MB**（硬锁 `ws_cap=1507 MB`） | **700 MB** | 保存快照 218.9 MB（`.snap` 214.8 MB + `.deps` 4.1 MB） |
| 同文件命中快照 (`--incr full --no-save`) | `0` | **6.3s** | 4,618 MB | —（< 采样间隔） | **2,005 MB** | 约 **14.8×** 提速 |
| 末尾新增引理命中 (`--incr full --no-save`) | `0` | **4.3s** | 4,618 MB | —（< 采样间隔） | **1,961 MB** | 约 **21.7×** 提速 |

### 同底层核心对比项（历史 8 GB 主机实测）

| 指标 | 优化前（裸跑 `lake env lean`） | 优化后（`safe_lean.py` 核心机制） |
|---|---|---|
| `lake.exe` 空挂开销 | ~444 MB 物理 + ~963 MB 提交 | **0 MB**（缓存 `lake env` 后直连 `lean.exe`） |
| ~2,900 行重型文件（含大量错误） | 360–480s / 触发 `0x116` 蓝屏 | 首次建快照 230s → 命中快照 **86s（4–5.5× 提速）** |
| 喂给 LLM 的诊断日志 | 3.4–65.8 KB 原始输出 | `.summary.txt` **0.6–2.7 KB（实测压缩 3–24×，大报错日志 ~15–24×）** |
| Defender 排除 `.lake`/`.elan` | 冷编译 `Mathlib.Tactic` 144s | 热缓存 **24s** |

> 注：以上数据来自单台 8 GB RAM Windows 主机实测，不同硬件、导入规模与 Mathlib 版本下会有差异。`--incr` 为 Lean 实验特性，**最终验收务必关闭 `--incr` 全量重编**。

## 目录结构

```text
math-research/
├── SKILL.md                              # 核心入口（路由、6条铁律、6阶段闭环、硬止损、交付门禁）
├── README.md                             # 本说明文档
├── LICENSE                               # MIT License
├── package.json                          # DSH bundle 清单（dsh.bundle.patch）
├── cordis.patch.yml                      # 注册 math-research 插件行
├── index.js                              # Cordis 插件：把 SKILL.md 注册为运行时技能
├── icon.svg                              # 插件图标
├── locale/{en,zh}.json                   # 插件面板标题/描述
├── references/
│   ├── 01_PITFALLS_CATALOG.md            # 28 条 AI4Math 与 Math-to-Code 踩坑百科（按症状查）
│   ├── 02_SOLO_COMPUTE_STRATEGY.md       # 低算力/Token 策略、容量估算、6类元短路审计、负结果与交接模板
│   ├── 03_LEAN4_FORMALIZATION.md         # Lean 4 + Mathlib 工作流、低内存防护、Heartbeat 拆分、战术坑
│   └── 04_MATH_TO_CODE.md                # 数学研究 → 工程软件开发 7 步 SOP（Oracle/IEEE-754/Z3/FunSearch）
├── scripts/
│   ├── safe_lean.py                      # Windows 低内存 Lean 4 安全编译器 + 跨平台日志摘要器（纯 stdlib）
│   └── lean_audit.py                     # 跨平台 Lean 4 静态反作弊扫描 + `#print axioms` 白名单审计（纯 stdlib）
├── examples/
│   ├── oracle_diff_geometry.py           # Math-to-Code 最小示例：大坐标方向谓词精确 Oracle vs 浮点对拍
│   └── sample_lean_audit.lean            # `lean_audit.py` 最小测试样例
└── tests/
    └── test_scripts.py                   # 纯 stdlib 离线单元测试
```

## 快速上手

### 1. 安装（两种方式，任选其一）

**A. 作为 DSH 插件（推荐）**

在 DSH 中打开 **插件（Plugins）→ 添加插件（Add plugin）**，选择本目录（含 `package.json` 的根目录）并启用。插件会在加载时把 `SKILL.md` 注册为运行时技能 `math-research`：不复制技能文件、不新增工具、不后台运行，卸载插件即同时移除技能。

**B. 作为纯 Skill**

将 `math-research/` 整个目录复制到 Agent 技能目录即可（兼容标准 `SKILL.md` 规范）：
- **DeepSeek Harness (DSH)**：`~/.dsh/skills/math-research/`
- **Antigravity**：`~/.gemini/config/skills/math-research/`
- **项目级通用目录**：`<your-repo>/.agents/skills/math-research/`

> 两种方式不要同时启用：同名技能会重复出现，DSH 会保留其中一个并记录重名警告。

### 2. 运行自带工具（Python 3.10+，零第三方依赖）

```bash
# ① Lean 4 静态反作弊审计（跨平台）
python scripts/lean_audit.py path/to/Proof.lean

# ② 联动 `#print axioms` 白名单与逐字陈述检查（需已安装 Lean / lake）
python scripts/lean_audit.py path/to/Proof.lean \
  --axioms MyPkg.MyModule MyPkg.my_theorem \
  --statement-file expected_stmt.txt \
  --project path/to/lean-project

# ③ Windows 低内存安全编译 Lean 4（自动探测 lake 与项目根）
python scripts/safe_lean.py path/to/Proof.lean --incr full   # 迭代调试（增量快照）
python scripts/safe_lean.py path/to/Proof.lean               # 最终验收（干净全量重编）
python scripts/safe_lean.py --clean-snaps                    # 清理快照缓存

# ④ 跨平台压缩任意 Lean 编译日志（省 Token）
python scripts/safe_lean.py --summarize-log build.log

# ⑤ 运行 Math-to-Code 浮点灾难性抵消对拍示例
python examples/oracle_diff_geometry.py

# ⑥ 运行离线单元测试
python -m unittest discover -s tests -v
```

## 适用场景

- 探索数学猜想、数值验证与反例搜索
- 把论文算法、计算几何、运筹优化或仿真模型落地为稳健生产代码
- 在普通笔记本（尤其 8–16 GB Windows）上进行 Lean 4 / Mathlib 形式化证明
- 审计 LLM 生成的证明草图、Lean 代码（防 `sorryAx` / `native_decide` / 误形式化）与 SMT 模型

## 许可证

[MIT License](./LICENSE)
