# 工作流说明

> 配套图：[工作流全景图](./workflow-overview.png) · [闸门工作流详解](./gate-workflow.png)
>
> 本文只讲工作流本身：三类工作流、工程型 UI Design & Validation 子流程、闸门工作流（S0 → S3）与工作台守卫。不涉及平台实现、接口或资源调度。
> 模板的设计原则（适配、特化、文档规模自适应、约束分级）单独成文：[design-principles.md](./design-principles.md)。

## 目录

- [0. 一页看懂](#0-一页看懂)
- [1. 总览：三层结构](#1-总览三层结构)
- [2. 三类工作流](#2-三类工作流)
- [3. 工程型子流程：UI Design & Validation](#3-工程型子流程ui-design--validation)
- [4. 闸门工作流：S0 → S3](#4-闸门工作流s0--s3)
- [5. 两条主线怎么配合](#5-两条主线怎么配合)
- [6. 边界与常见误区](#6-边界与常见误区)
- [7. 快速上手](#7-快速上手)
- [8. 相关工作流文档](#8-相关工作流文档)
- [9. 术语表](#9-术语表)
- [设计原则（独立文档）](./design-principles.md)

---

## 0. 一页看懂

![工作流全景图](./workflow-overview.png)

工作流由三层组成：

| 层 | 回答的问题 | 具体内容 |
|---|---|---|
| **工作流类型** | 按什么方式做 | 研究型 `research` / 工程型 `engineering` / 通用型 `general` |
| **阶段** | 先做什么、后做什么 | 每类工作流各自维护阶段顺序；闸门工作流统一使用 S0 → S3 |
| **闸门** | 做到什么程度算通过 | 必过闸 / 非必过闸 / 手工闸，按真实执行记录判定 |

三条闸门原则贯穿全部流程：

1. **切阶段 ≠ 过闸**：阶段只是位置，闸门结果看 `gate_records`。
2. **空必过闸 ≠ 通过**：某一段没有必过闸时，`advance` 拒绝放行。
3. **记录只认真实执行**：闸门真实运行结果，或人写的命令 + 真实输出；不认「已通过」三个字。

再加一条模板原则：**模板提供起点，不预设终点**——可参考、可裁剪、可调整，不可机械照搬（详见 [design-principles.md](./design-principles.md)）。

---

## 1. 总览：三层结构

### 1.1 两条主线

| 主线 | 作用 | 范围 | 产物 |
|---|---|---|---|
| **任务类工作流** | 按任务性质选择做事方式 | 研究型 / 工程型 / 通用型；每类有阶段、规则、工具、上下文、验收标准 | 阶段推进 + 验收清单；工程型涉及 UI 时调用 UI 子流程 |
| **闸门工作流** | 把硬证据与推进条件接成可记账、可拦截的流程 | `profile`：`research` / `engineering` / `engineering-lite` / `hybrid`；阶段统一用 S0 → S3，默认段名按 profile（研究线 检索→研究→回溯审计→成稿；工程线 需求→实现→验证→交付；lite 实现→交付） | `gate_records` 闸门记录 + `stage_log.jsonl` 切段流水 |

### 1.2 关系

```text
任务进来
  │
  ├─ 识别 / 选择工作流类型（研究型 / 工程型 / 通用型）
  │       │
  │       ├─ 工程型且涉及 UI 变更 ──→ 调用 UI Design & Validation 子流程
  │       │
  │       └─ 按该类型的阶段推进、按验收标准检查
  │
  └─ 需要硬闸门的工作线（论文 / 证据 / 工程实现）
          │
          ├─ profile=research  → 研究线 15 闸
          ├─ profile=engineering → 工程线 7 闸
          ├─ profile=engineering-lite → 小改动短路径（2 段 2 闸）
          └─ profile=hybrid    → 按 phase_profile 逐段切换
                  │
                  └─ flow status / run / record / advance
                          │
                          ├─ 必过闸全部 exit 0 → 允许进入下一段
                          ├─ 不过返工 → S2 退回 S1（回退放行，不改历史）
                          └─ 指纹变化（代码/输入/仓库内容）→ 旧记录标「过期」，必须重跑（仓库内容只对 testplan/release）
```

一句话：**任务类工作流决定「怎么做事」，闸门工作流决定「哪些硬证据必须齐、什么时候才准往前走」**。两者可以配合使用：工程型任务选工程线 `profile=engineering`，研究型任务选研究线 `profile=research`，通用型任务通常不需要建闸门线。

---

## 2. 三类工作流

每类工作流各自维护 **阶段、规则、工具、上下文、验收标准**。工作流只负责识别、选择与协调，不重写各类型的内部专业逻辑。

### 2.1 研究型 `research`

**定位**：文献、证据、实验、审计、结论约束。

| # | 阶段 | 要做什么 |
|---|---|---|
| 1 | 问题定义 | 明确研究问题、假设与边界 |
| 2 | 文献检索 | 检索、筛选并登记来源 |
| 3 | 证据提取 | 从来源提取可引用证据，标注来源、时间与置信度 |
| 4 | 实验与分析 | 设计并执行实验或分析，记录输入、过程与结果 |
| 5 | 审计 | 核对证据、数字、引用与结论的一致性 |
| 6 | 结论 | 在证据约束下给出结论、局限与反证 |

**规则**

- 每个结论必须能追溯到证据来源，并标注来源、时间与置信度。
- 区分证据强度，不把推测写成结论。
- 实验与分析记录输入、过程与结果，保证可复现。
- 结论受证据约束，存在反证或冲突证据时明确说明。

**工具**：文献检索 · 证据登记 · 数据分析 · 引用校验 · 审计台账

**上下文**：研究问题与假设 · 证据清单（来源 / 时间 / 置信度）· 实验记录与数据 · 结论与局限

**验收标准**

- [ ] 结论有可溯源证据支撑
- [ ] 关键证据经过审计
- [ ] 结论与证据一致，未过度推断
- [ ] 实验或分析过程可复现

### 2.2 工程型 `engineering`

**定位**：需求、设计、实现、测试、交付；涉及界面变更时调用 UI Design & Validation 子流程。

| # | 阶段 | 要做什么 |
|---|---|---|
| 1 | 需求 | 明确问题、需求、约束、验收判据与非目标 |
| 2 | 设计 | 给出方案与接口 / 契约；涉及 UI 时先出 UI 草案并通过设计审查 |
| 3 | 实现 | 按设计实现，不擅自扩大改动范围 |
| 4 | 测试 | 补充或回归测试，按验证矩阵核对结果 |
| 5 | 交付 | 变更说明、回滚方式、发布后检查与复盘 |

**规则**

- 需求可追溯到设计、实现与测试。
- 变更必须补充或回归测试，不跳过验证。
- 交付物附带变更说明与回滚方式。
- 冲突与未决问题显式记录，不静默覆盖。
- 涉及界面（UI）变更时须调用 UI Design & Validation 子流程：先出 UI 草案并通过设计审查再实现，实现不得擅自扩大改动范围，验收按草案逐项对照并记录偏差。

**工具**：代码读写 · 测试运行 · 构建与部署 · 版本控制 · 差异审查 · UI 草案与原型 · 截图对照验收

**上下文**：需求说明 · 设计文档 · 代码与测试 · 交付清单与变更记录 · UI 草案与验收记录（涉及 UI 变更时）

**验收标准**

- [ ] 需求均有对应实现与测试
- [ ] 测试通过且无新增回归
- [ ] 构建产物可复现
- [ ] 交付清单与变更记录齐全
- [ ] 涉及 UI 变更时，UI Design & Validation 偏差检查全部 PASS 或偏差已记录并处理

### 2.3 通用型 `general`

**定位**：信息整理、查询、文档、日常任务。

| # | 阶段 | 要做什么 |
|---|---|---|
| 1 | 明确请求 | 澄清目标、范围与格式 |
| 2 | 收集信息 | 检索、整理输入资料与来源 |
| 3 | 处理与整理 | 结构化处理与归纳 |
| 4 | 产出文档 | 按要求生成交付物 |
| 5 | 核对交付 | 检查完整性、来源与格式 |

**规则**

- 不编造来源，引用信息需注明出处。
- 敏感信息不外发给未授权资源。
- 结果结构化呈现，便于复核与复用。
- 需求不明确时先确认再执行。

**工具**：信息检索 · 文档编辑 · 表格整理 · 日程与提醒

**上下文**：任务背景与请求 · 输入资料与来源 · 产出文档与链接

**验收标准**

- [ ] 完整满足请求内容
- [ ] 引用来源可查
- [ ] 格式与篇幅符合要求
- [ ] 交付物可直接使用

### 2.4 三类对比

| 维度 | 研究型 | 工程型 | 通用型 |
|---|---|---|---|
| 适用任务 | 文献、证据、实验、审计、结论 | 需求、设计、实现、测试、交付 | 信息整理、查询、文档、日常任务 |
| 阶段数 | 6 | 5 | 5 |
| 核心约束 | 结论可溯源、证据分级、可复现 | 需求可追溯、变更必测、交付可回滚 | 不编造来源、不越权外发、先确认再执行 |
| 验收重点 | 证据审计、结论与证据一致 | 测试与回归、交付齐全、UI 偏差闭环 | 请求满足、来源可查、格式合规 |
| 子流程 | — | UI Design & Validation | — |

### 2.5 如何识别与选择

选择优先级：

1. **显式指定类型**优先；若同时选了工作流线，线自身的类型必须与指定类型一致，不一致直接拒绝（`workflow_type_mismatch`）。
2. 只选了工作流线：以该线的 `profile` 对应类型为准（`researcher` / `dev` / `generic` 等别名会归一）。
3. 都没指定：按任务文本（`goal` + `input`）做确定性规则识别，不调用外部模型。

文本识别规则：

- 强信号词命中一次计 **3 分**，弱信号词命中一次计 **1 分**；取总分最高者。
- 没有任何信号命中：落到**通用型**，来源标 `default`、置信度 `0.3`，不伪装高置信。
- 同分时优先专业类型：**研究 > 工程 > 通用**。
- 置信度计算：`min(0.95, 0.4 + 0.1 × 最高分)`。
- 返回结果包含命中的信号词与各类型分数，便于复核。

信号词示例：

| 类型 | 强信号（3 分） | 弱信号（1 分） |
|---|---|---|
| 研究型 | 文献、综述、论文、研究、证据、实验、假设、引用、审计、系统评价、literature、paper、evidence、experiment、hypothesis、citation、survey、meta-analysis | 调研、结论、数据、报告、report、study、research |
| 工程型 | 代码、实现、开发、重构、接口、api、测试、部署、构建、脚本、函数、模块、仓库、提交、编译、调试、程序、修复、bug、refactor、implement、deploy、debug、commit、repository、sdk、cli | 工程、设计、需求、交付、版本、git、feature、release、维护、优化 |
| 通用型 | 整理、总结、摘要、查询、翻译、写作、文档、纪要、邮件、日程、清单、问答、汇总、对比、表格、ppt、excel、会议、日常、通知 | 信息、检索、搜索、格式、模板、记录、说明、summarize、translate、organize、query、format、meeting、notes、write |

---

## 3. 工程型子流程：UI Design & Validation

### 3.1 定位与触发

- **定位**：UI 设计不是实现任务的附属品，而是需要独立验证的设计产物。该子流程可独立存在，也可被工程型工作流在涉及界面变更时调用；定义与具体项目无关，游戏 / 桌面 / Web 产品均可复用。
- **触发条件**：工程任务涉及界面（UI）变更——字体 / 间距 / 颜色 / 图标 / 动画微调、组件或交互变化、页面或系统级布局与视觉重构。
- **简单修改**可以只更新局部设计，不强制走完整大型流程（见 L1 / L2 / L3 分级）。

### 3.2 六个阶段

| # | 阶段 | 要做什么 |
|---|---|---|
| 1 | 需求与变更分析 | 说明为什么要改、解决什么问题、影响哪些页面与组件 |
| 2 | UI 草案 | 给出页面布局、信息层级、交互方式、视觉方向与状态变化；按 L1 / L2 / L3 决定草案粒度 |
| 3 | 设计审查 | 检查是否符合产品定位、是否破坏已有交互、是否引入新问题 |
| 4 | 工程实现 | 按草案实现组件、状态与交互，不允许擅自扩大改动范围 |
| 5 | 视觉与交互验收 | 截图对照、实际操作、不同分辨率测试 |
| 6 | 归档与更新 | 保存最终设计、已知问题、实现偏差与后续改进事项 |

### 3.3 UI 草案七部分

| 部分 | 要写清的内容 |
|---|---|
| 设计目标 | 为什么修改，解决什么问题 |
| 页面结构 | 区域划分、布局、组件关系 |
| 信息架构 | 哪些信息常驻，哪些按需展开 |
| 交互定义 | 点击、拖动、缩放、切换等行为 |
| 状态定义 | 默认、选中、加载、异常、完成等状态 |
| 验收标准 | 什么样才算完成，哪些情况不能出现 |
| 设计约束 | 不可违背的产品定位、交互与数据约束，防止实现偏离原产品方向（例如把 3D 观测环境改成二维图表、把未观测信息显示为已知事实） |

### 3.4 三级分级

避免每次 UI 修改都变成大型设计流程：

| 级别 | 名称 | 权重 | 适用范围 | 必需产物 |
|---|---|---|---|---|
| **L1** | 局部调整 | 轻量 | 字体、间距、颜色、图标、动画微调 | 变更说明 + 前后截图 |
| **L2** | 组件或交互变化 | 标准 | 窗口结构、按钮行为、面板展开、交互状态 | 局部 UI 草案 + 状态定义 + 验收标准 |
| **L3** | 页面或系统重构 | 完整 | 页面整体布局、导航结构、视觉体系、交互模式 | 完整草案 + 设计审查 + 原型验证 + 实现验收 |

### 3.5 草案形态

不限于图片，可采用：HTML/CSS 可交互原型 · 静态线框图 · 页面结构说明 · 组件与状态定义 · 设计规范 · 截图与验收记录。

### 3.6 偏差检查

| 检查项 | 要确认什么 |
|---|---|
| 布局是否符合草案 | 实际页面结构、区域划分与草案一致 |
| 交互是否真正实现 | 点击、拖动、缩放、切换等行为真实可用 |
| 状态是否完整 | 默认、选中、加载、异常、完成等状态齐全 |
| 原有功能是否保留 | 改动没有破坏已有能力 |
| 分辨率适配是否通过 | 不同窗口尺寸 / 分辨率下表现正常 |
| 是否产生未授权改动 | 没有超出草案与需求范围的改动 |

**处理策略**：任一项 FAIL 即记录偏差（修复，或在归档中说明）；**不得因为页面看起来漂亮就直接验收**。

典型偏差：

- 图层开关只是装饰按钮，没有真正实现交互。
- 真实数据被静态演示数据替代。
- 只适配当前窗口，换分辨率就坏。
- 重构时删掉原有功能。

### 3.7 归档内容

最终设计 · 已知问题 · 实现偏差 · 后续改进事项。

### 3.8 与工程型工作流的关系

- 工程型规则第 5 条：涉及 UI 变更时调用本子流程，先出草案并通过设计审查再实现，实现不得擅自扩大范围，验收按草案逐项对照并记录偏差。
- 工程型验收第 5 条：涉及 UI 变更时，偏差检查全部 PASS，或偏差已记录并处理。

---

## 4. 闸门工作流：S0 → S3

![闸门工作流详解](./gate-workflow.png)

闸门工作流把「闸门」与「工作台阶段守卫」接成一条可记账、可拦截的流程。它只做四件事：

| 动作 | 作用 |
|---|---|
| `status` | 看：当前阶段、库存、各段闸门状态、未结事项、推进提示 |
| `run` | 跑：按顺序执行本段可自动化的闸门，逐闸真实记账 |
| `record` | 记：手工闸由人把命令与真实输出写进台账 |
| `advance` | 进：复用工作台阶段守卫，且本段必过闸全部 exit 0 才放行 |

### 4.1 阶段

阶段 id 固定为 S0 → S3（engineering-lite 默认只用 S0 → S1）；**默认段名按 profile**：

| profile | S0 | S1 | S2 | S3 |
|---|---|---|---|---|
| `research`（默认） | 检索 | 研究 | 回溯审计 | 成稿 |
| `engineering` | 需求 | 实现 | 验证 | 交付 |
| `engineering-lite` | 实现 | 交付 | —（无此段） | —（无此段） |

- 在 `workbench_config.json` 里**显式写 `stages` 时以配置为准**（id 仍建议用 S0…S3，不新增阶段 id）。
- 研究线默认段名对应的重点：

| 阶段 | 重点（research 默认名） | 通过后的典型产物 |
|---|---|---|
| **S0** 检索 | 选题、检索、撞车检查：先确认这题别人做过没有 | 撞车检查记录、需求与约束清单 |
| **S1** 研究 | 研究、实验、实现：写清对比对象、指标出处与负结果 | 前提台账、用法基线、过拟合体检、接口契约 |
| **S2** 回溯审计 | 逐条核对数字与出处，冲突单列；发现问题退回重做 | 精读准入、答案闸记录、自检与验证矩阵 |
| **S3** 成稿 | 成稿与交付：稿件与 claims 对齐，或发布与复盘 | 论文闸记录或发布闸记录 |

**不过返工**：S2 回溯审计发现证据、数字或用法问题 → 退回 S1 研究重做（必要时回到 S0）。回退放行，但不改写历史记录。

### 4.2 profile 与闸门矩阵

工作台配置中的 `profile` 决定使用哪套闸门集合；切换只发生在阶段边界，不是新开项目。

#### 研究线 `profile = research`（默认）

共 15 条闸门，其中 7 条必过：

| 阶段 | 必过闸（★） | 非必过闸 | 手工闸（✋） |
|---|---|---|---|
| S0 检索 | `preflight` 开题撞车检查 | `status` 精读状态视图、`swarm` 群体检索查全（线索） | `pipeline` 论文入库 / 精读 |
| S1 研究 | `premise` 承重前提台账、`usage` 用法闸门、`overfit` 过拟合闸门 | — | `model` 换模型 / 训练闸 |
| S2 回溯审计 | `ready` 精读准入（卡片逐张）、`answer` 答案闸（claims 台账） | — | `check` 单条用法总闸、`arith` 算术一致性、`entail` 语义蕴含审计、`council` 群体挑战 / 反对票 |
| S3 成稿 | `paper` 论文闸（引用闭环 / 数字 / 结构） | — | — |

#### 工程线 `profile = engineering`

共 7 条闸门，全部为必过闸（`usage` / `overfit` 可用 `waivers` 声明不适用，见下）：

| 阶段 | 必过闸（★） | 说明 |
|---|---|---|
| S0 需求 | `spec` 需求与约束闸 | 问题 / 需求 / 约束 / 验收判据 / 非目标 |
| S1 实现 | `usage` 用法闸门、`overfit` 过拟合闸门、`contract` 接口契约闸 | 动手前认社区基线；接口 / 调用方 / 兼容迁移；实现收尾时 `flow status` / `flow advance --to S2` 提示对照 `spec` 的 acceptance 逐条自查（只提示不拦截） |
| S2 验证 | `selftest` 闸门自检、`testplan` 验证矩阵闸 | 闸门全绿才算验证过；check 真跑台账里的命令，exit / out / ran_at 由脚本回填，手填不算 |
| S3 交付 | `release` 发布闸 | 影响面 / 验证证据（真跑）/ 回滚 / 发布后检查 / 复盘 |

工程线复用两类都成立的用法、过拟合、自检，加工程专属四道清单闸；研究专属闸（`preflight` 开题撞车、`ready` / `answer` / `paper`）不搬过来——工程线不做文献撞车检查，需求由 `spec` 台账把关。

**`waivers` 不适用声明**：`usage` / `overfit` 这类条件闸，只在涉及调参、选模型或引入新方法时才应该必过。本次不涉及就在 `workbench_config.json` 写：

```json
"waivers": {"usage": "本次为纯文档修复，不调参不选模型不引入新方法"}
```

理由 ≥10 字才算数：声明后该闸降为非必过，`status` 显「➖ 不适用」而不是 ✅；理由过短仍按必过处理并提示。脚本只把关「写没写清为什么」，判断本身交给人。

`waivers` 只对 `usage` / `overfit` 生效；`spec` / `contract` / `testplan` / `release` / `selftest` 等硬闸写 waiver 会被忽略并提示，仍按必过处理（C0 类约束不可绕过）。

#### 短路径 `profile = engineering-lite`

小改动（修配置、改文案、动一个函数）不必套全套 7 闸：默认两段、两道必过闸。

| 阶段 | 必过闸（★） | 说明 |
|---|---|---|
| S0 实现 | `testplan` 验证矩阵闸 | check 真跑台账里的命令，全部 exit 0 |
| S1 交付 | `release` 发布闸（`--lite` 简版） | 变更说明 / 影响面 / 验证证据（真跑）/ 回滚；不要求发布后检查与复盘 |

末段门槛同工程线（不要求稿件、`final_evidence_min = 0`）。要补 `spec` / `contract` 时应升级回完整工程线。

#### 混合线 `profile = hybrid`

- 按 `phase_profile` 逐段指定 `research` / `engineering`，例如 `{"S1": "engineering"}`；未指定段默认 `research`。
- 切换发生在阶段边界，不是新开项目；共享底座（指纹过期、收口记录、日志、守卫），不共享门槛尺度。
- 任何一段在所选 profile 下没有必过闸时，`status` 会标出，`advance` 会拒绝推进并提示先定门槛或加 `--force --note`（**空集合 ≠ 通过**）。
- 末段门槛默认按 profile：`require_manuscript` / `final_evidence_min` 不写时，研究线默认 `true / 1`（进末段要有稿件与至少 1 条 `level=evidence` 的 claims），工程线与 engineering-lite（含 hybrid 末段划给工程线）默认 `false / 0`；要覆盖就在 `workbench_config.json` 显式写。

### 4.3 闸门状态

| 图标 | 状态 | 判定条件 | 是否算通过 |
|---|---|---|---|
| ✅ | 通过 | 最近一条记录退出码 `exit 0` | 是 |
| 🟡 | 不足 | 最近一条记录退出码 `exit 3` | 否，未收口 |
| 🔴 | 拒绝 | 最近一条记录退出码 `exit 1` 或 `2` | 否，未收口 |
| ⚠️ | 过期 | 有记录，但闸门代码、输入文件或仓库内容（仅 `testplan` / `release`）与记账时不一致 | 否，必须重跑 |
| ❔ | 未判定 | 有记录，但退出码不是 0 / 1 / 2 / 3 | 否 |
| ⬜ | 未跑 | 没有任何 `gate_record` | 待办 |
| ⛔ | 缺输入 | 无记录，且必过闸缺少输入文件 | 先补输入 |
| ✋ | 手工 | 无记录，且没有自动命令 | 人工 `record` |
| ➖ | 不适用 | 在 `waivers` 里声明不适用（理由 ≥10 字）且没跑过 | 否（已降为非必过） |

**判定优先级**：真实记录（通过 / 不足 / 拒绝 / 过期 / 未判定）> 不适用 / 缺输入 > 手工 / 未跑。

- 只看**最近一条**该闸门记录。
- 已有真实记录时，即使输入后来被挪走，也不会把已通过的闸门洗成「缺输入」。
- 非必过闸的 🟡 / 🔴 / ⚠️ 同样列入「未结事项」，不算收口。

### 4.4 命令

入口：`python gates/cli.py flow …`（等价于直接运行 `python gates/flow.py …`）。

```bash
# 看状态：阶段、库存、每段闸门状态、未结事项、推进提示
python gates/cli.py flow status --line <线>

# 跑本段可自动化的闸门，逐闸真实记账；--stage 可指定阶段，--tail 控制输出尾行数
python gates/cli.py flow run --line <线> [--stage Sx] [--tail 3]

# 手工闸记账：必须写清命令与真实输出摘要
python gates/cli.py flow record --line <线> --gate <id> --exit <0|2|3> --out "命令 + 真实输出摘要"

# 切段：先过工作台阶段守卫，再要求本段必过闸全部 exit 0；前进必须 --note（至少 4 字）
python gates/cli.py flow advance --line <线> --to Sx --note "切段理由"

# 确需跳段：--force 必须配 --note（至少 4 字）
python gates/cli.py flow advance --line <线> --to Sx --force --note "确需跳段的理由"

# 自检
python gates/flow.py --selftest
```

**退出码约定**

| 退出码 | 含义 |
|---|---|
| `0` | 通过 |
| `1` / `2` | 拒绝 |
| `3` | 不足 |

- `flow run`：本段必过闸失败时，失败退出码最大值为 `2` 返回 `2`，否则返回 `3`；必过闸缺输入返回 `3`；本段没有必过闸时返回 `0` 但会提示「空集合不算通过，advance 会拦」；可自动化的必过闸全部 exit 0 返回 `0`。
- `flow record`：只接受手工闸（无自动命令）；有自动命令的闸（如 `spec` / `testplan` / `release` / `selftest`）调用即拒并返回 `2`，必须用 `flow run` 真跑；`--out` 必填且不能为空，否则返回 `2`；未知闸门返回 `2`。
- `flow advance`：未知阶段、守卫不通过、必过闸未完成、空必过闸集合、前进或 `--force` 缺 `--note`（或短于 4 字）均返回 `2`；回退放行、可不写 `--note`。

**`flow status` 输出要点**

- 线名、`profile`（hybrid 会展开每段归属）、当前阶段、库存（卡片 / 精读凭证 / claims / 稿件）；`engineering-lite` 会额外提示适用面（表现层 / 小改动；涉及接口、契约、数据边界或绑定改用 `engineering`）。
- 每段闸门逐条列出：`*` 表示必过，图标表示状态，带日志路径；声明不适用的闸显「➖ 不适用」并附声明理由，理由过短会给 ⚠ 提示。
- 本段必过闸未完成清单，或「本段必过闸已全部 exit 0；可 flow advance 进下一段」；当前已是末段时改提示「末段必过闸已全部 exit 0：本线在 Sx 收口，没有下一段可进」（不再提示去 advance）。
- 历史越段警告、未结事项（所有 🟡 / 🔴 / ⚠️，含非必过闸）。
- 某段在所选 profile 下没有必过闸时，明确标出。

### 4.5 推进守卫

推进由 **工作台阶段守卫** 与 **`flow advance` 的闸门检查** 双重把关：

1. **一次只进一段**：跨段前进被拦；确需跳段必须 `--force` 且 `--note` 写理由。
2. **前进必须写理由**：任何前进（含 `--force`）都要 `--note`，至少 4 字；回退放行、可不写。
3. **前一段必须有收口记录**：前进时前一段 `gate_records` 为空，不让进下一段。
4. **进末段门槛**：研究线默认要求稿件存在，且 claims 台账至少 1 条 `level=evidence`；工程线与 engineering-lite 默认不要求稿件、`final_evidence_min = 0`。
5. **回退放行**：往回切阶段允许，且不改历史记录；未知阶段直接拒绝。
6. **必过闸全部 exit 0 才放行**：本段必过闸必须全部为「通过」；「不足 / 拒绝 / 过期 / 未判定 / 未跑 / 缺输入 / 手工」都算未完成。
7. **空集合 ≠ 通过**：本段在所选 profile 下没有必过闸时，`advance` 拒绝。
8. **历史越段只提示**：检测到历史阶段没有收口记录只 warning，不自动补记录。
9. **`--force` 的边界**：跳过「一次只进一段」限制与「本段必过闸全部 exit 0」检查，但：
   - 必须配 `--note` 写理由；
   - 工作台守卫中的「前一段有收口记录」「末段稿件 / claims 门槛」仍然生效；
   - 不会写入、修改或伪造任何闸门记录。

### 4.6 记账与指纹

`gate_records` 是闸门结果的唯一账本；**没有记录就没有通过**。

一条记录包含：

| 字段 | 含义 |
|---|---|
| `at` | 记录时间（`YYYY-MM-DD HH:MM:SS`） |
| `gate` | 闸门 id |
| `name` | 闸门名称 |
| `cmd` | 实际命令（手工闸为提示命令或闸门 id） |
| `exit` | 退出码 |
| `auto` | 是否由脚本自动执行（`true` / `false`） |
| `ok` | 是否 `exit === 0` |
| `out` | 输出摘要（过长会截断，最多约 1200 字符） |
| `log` | 原始输出落盘路径 |
| `fp` | 指纹：`{ code, inputs, repo?, repo_ignore? }`（`repo` 只有真跑命令的工程闸 `testplan` / `release` 有；`repo_ignore` 为项目声明的忽略项） |

**指纹与过期**

- **代码指纹**：`gates/` 下所有 `.py` 文件按路径排序后整体哈希（取前 16 位）。闸门逻辑一改，旧记录自动标 ⚠️ 过期。
- **输入指纹**：闸门登记的关键输入文件逐个计算 sha256（取前 16 位）。输入一改或文件被删，旧记录自动标 ⚠️ 过期。
- **仓库内容指纹（只给 `testplan` / `release`）**：`fp.repo` = 排除根级目录后全仓库文件的**路径 + 内容哈希**，**不带 git `HEAD`**：只提交、内容不变时指纹不变（记录不过期）；改了内容无论是否提交、改过再改都会变。git 仓库用 `git ls-files -co --exclude-standard` 取「已跟踪 + 未忽略」文件，**遵循 `.gitignore`**（构建产物、日志、`.venv`、子目录 `node_modules` 等忽略文件不算）；没有 git 或不在仓库里时退回全目录遍历（按文件内容算）。**测试通过后再改项目代码，旧记录自动过期**，堵住「改了代码旧 ✅ 还挂着」的漏洞。只排除**仓库根下**的 `research/`、`workbench/`、`gates/`、`_tmp/`、`node_modules/`、`.git/`，任意层的 `__pycache__/`，以及**确定的说明文档**（根 `README.md` 与主仓库带下来的 `docs/workflow.md`、`docs/design-principles.md`、`docs/workflow-overview.png`、`docs/gate-workflow.png`）；其余 Markdown（如 `src/prompts/system.md`、网站文章、测试样本）与 `docs/` 下的网页（如 `docs/index.html`）都算运行内容，改了照样过期；嵌套在 `src/research/` 这类子目录里的代码照常计入。项目自己不想触发过期的路径写在 `workbench_config.json` 的 `repo_fp_ignore`（如 `["docs/", "assets/", "*.min.js"]`：`dir/` 按路径前缀、含 `* ?` 的通配符、无 `/` 时匹配任意层文件名、其余精确相对路径），生效于新记账的记录。`research/` 是证据日志，`workbench/` 与 `gates/` 是记账自写文件（stage.json、`gates/engineering/*.json` 台账会被 check 回写），不排除就会让闸门互相打成过期。前期清单闸（`spec` / `contract` / `usage` / `overfit` / `selftest`）和全部研究闸（含研究线的 `preflight`）不带仓库指纹：它们的记录只管「当时那份清单写过」，不该跟着项目代码改动一直变 ⚠️（台账本身改了仍按输入指纹过期）。
- 老记录没有 `fp` 字段时不判过期，但也不能假装它现在仍成立。
- 过期不算通过，`advance` 会被拦，必须重跑并写入新记录；旧记录保留用于追溯。

**原始输出与摘要**

- 完整输出落盘：`research/evidence/audits/<线>/<日期>/<闸门>-<时分秒>.log`（重名自动加序号）。
- 台账里只存摘要，不塞全文；`status` 会显示最近一条记录的日志路径。

**记录来源**

只允许两种：

1. 闸门真实执行结果（`flow run`）。
2. 人写的命令 + 真实输出（`flow record --out "…"`，仅限手工闸）。

不允许凭空写「已通过」三个字。`flow record` 只接受手工闸（无自动命令）；有自动命令的闸（如 `testplan` / `selftest`）必须用 `flow run` 真跑，`record` 调用即返回 `2` 并提示该闸的自动命令；`--out` 为空也直接拒绝。

### 4.7 工作台文件与结构

每条工作线一个目录：`workbench/<line>/`。

| 文件 | 作用 |
|---|---|
| `workbench.py` | `status / next / stage` + 阶段守卫；不手改；闸门编排交给 `flow` |
| `workbench_config.json` | 线名、阶段表、profile、库存路径、提示语；复制模板时改 |
| `stage.json` | 当前阶段 + 各段 `gate_records`（人写记录，脚本切阶段） |
| `stage_log.jsonl` | 切段流水：谁、何时、从哪到哪、理由（`--note`），首次切段时自动生成 |

模板复制与初始配置步骤见 §7.1。

**路径规则**：`./x` 或不含 `/` 的裸名（如 `卡片`、`claims.json`）相对本线目录，其余路径（如 `research/paper_cards`）相对仓库根；`workbench.py` 依赖 `workbench/<line>/` 位置推导仓库根，目录必须留在该位置（详见模板 README）。

**`workbench_config.json` 关键字段**

| 字段 | 说明 |
|---|---|
| `profile` | `research`（默认）/ `engineering` / `engineering-lite` / `hybrid` |
| `phase_profile` | hybrid 时逐段指定，如 `{"S1": "engineering"}` |
| `waivers` | 不适用声明：只对 `usage` / `overfit` 生效，`{"usage": "理由（≥10 字）"}`；声明后该闸降为非必过、显「➖ 不适用」；其它闸写 waiver 被忽略并提示 |
| `line` | 线名 |
| `stages` | 阶段表；模板省略，按 profile 取默认（研究线 检索/研究/回溯审计/成稿；工程线 需求/实现/验证/交付；lite 实现/交付）；显式写则以配置为准 |
| `final_stage` | 末段，默认 `S3` |
| `inventory` | 库存口径：卡片目录与模式、精读凭证模式、claims 文件与字段、稿件候选 |
| `hints` | 各阶段提示语与 `next` 动作提示 |
| `require_manuscript` / `final_evidence_min` | 末段门槛；省略时按 profile 取默认 |

### 4.8 工程线四道清单闸

工程线专属的 `spec` / `contract` / `testplan` / `release` 共用一套清单闸：

```bash
# 建档案：gates/engineering/<spec|contract|testplan|release>-<slug>.json
python gates/cli.py spec init --slug <线>
python gates/cli.py contract init --slug <线>
python gates/cli.py testplan init --slug <线>
python gates/cli.py release init --slug <线>

# 填完台账后核查；缺项 ⇒ exit 2
# testplan / release 的 check 会把台账里的命令逐条真跑（相对仓库根），
# exit / out / ran_at 由脚本回填进台账——手填的退出码不算验证。
# 单条命令超时按 --timeout（默认 600 秒）中止，记 exit 124。
python gates/cli.py spec check --slug <线>
python gates/cli.py contract check --slug <线>
python gates/cli.py testplan check --slug <线>
python gates/cli.py release check --slug <线>
python gates/cli.py release check --slug <线> --lite   # 简版（engineering-lite 用）
```

- `spec`：问题 / 需求 / 约束 / 验收判据 / 非目标；约束每条以 `[C0]`/`[C1]`/`[C2]` 开头，至少一条 `C0`（确无硬约束写 `[C0] 无`）
- `contract`：接口 / 调用方 / 兼容迁移
- `testplan`：验收判据 → 一条命令（check 真跑并回填 `exit` / `out` / `ran_at`）
- `release`：影响面 / 验证证据（真跑）/ 回滚 / 发布后检查 / 复盘；`--lite` 简版不要求发布后检查与复盘（`post_checks` / `review` 可留空，只给 🟡 提示；正式发布去掉 `--lite` 补齐）
- `release.verification_from`（可选）：填 `testplan` 的 slug（如 `lite-trial`、`testplan-lite-trial` 或路径）；`release check` 会自动从 `gates/engineering/testplan-<slug>.json` 的 `cases[].cmd` 取命令并回填 `verification`，不用手抄两遍命令。`testplan check` 真跑通过后会写入 `ran_fp`（仓库指纹 + 该线 `repo_fp_ignore` 忽略项 + 命令清单摘要）：release 时忽略项、指纹与命令清单都没变就直接复用上次结果（输出 `♻ 复用 N 条，不重复执行`），仓库内容或命令改了才重跑；没有 `ran_fp`、忽略项或命令不一致时一律重跑。每次 check 都重新同步，验证矩阵改了不会漂移。

台账文件不存在时，对应闸门在 `flow status` 里显示「缺输入」，`flow advance` 会拦；`flow run` 也不会执行缺输入的闸门。`report` / `list` 是离线体检表，不执行命令；没跑过的验证条目在体检表里会以缺 `ran_at` 标出。

### 4.9 研究线 15 闸一览

| 阶段 | 闸门 | 必过 | 类型 | 命令 / 提示 | 关键输入 |
|---|---|---|---|---|---|
| S0 | `preflight` 开题撞车检查 | ★ | 自动 | `python gates/cli.py preflight --slug <slug>` | `research/_litcheck/preflight/<slug>.md` |
| S0 | `status` 精读状态视图 |  | 自动 | `python gates/cli.py status` | — |
| S0 | `swarm` 群体检索查全（线索） |  | 自动 | `python gates/cli.py swarm report --plan <plan> --merged <merged>` | `research/swarm/<线>-S0.plan.json`、`<线>-S0.merged.json` |
| S0 | `pipeline` 论文入库 / 精读 |  | 手工 | `python gates/cli.py pipeline <DOI/arXiv/PMC>` | — |
| S1 | `premise` 承重前提台账 | ★ | 自动 | `python gates/cli.py premise --file <premise>` | `research/premises/<线>.json` |
| S1 | `usage` 用法闸门（社区基线） | ★ | 自动 | `python gates/cli.py usage check --slug <slug>` | `gates/usage/baseline-<slug>.json` |
| S1 | `overfit` 过拟合闸门（调参 / 评估分离） | ★ | 自动 | `python gates/cli.py overfit check --slug <slug>` | `gates/overfit/checkup-<slug>.json` |
| S1 | `model` 换模型 / 训练闸 |  | 手工 | `python gates/cli.py model check --model <名>` | — |
| S2 | `ready` 精读准入（卡片逐张） | ★ | 自动 | `python gates/cli.py ready <卡片…>` | 卡片目录全部卡片 |
| S2 | `answer` 答案闸（claims 台账） | ★ | 自动 | `python gates/cli.py answer --file <claims>` | `claims.json` |
| S2 | `check` 单条用法总闸 |  | 手工 | `python gates/cli.py check --card <卡> --use "<用法>"` | — |
| S2 | `arith` 算术一致性 |  | 手工 | `python gates/cli.py arith <卡或表>` | — |
| S2 | `entail` 语义蕴含审计（范围 / 因果） |  | 手工 | `python gates/cli.py entail --file <draft.json>` | — |
| S2 | `council` 群体挑战 / 反对票 |  | 手工 | `python gates/cli.py council verify` / `oppose --claim "..."` | — |
| S3 | `paper` 论文闸（引用闭环 / 数字 / 结构） | ★ | 自动 | `python gates/cli.py paper --file <稿件> [--claims <claims>]` | 稿件 + `claims.json` |

> `slug` 默认等于线名，可在 `workbench_config.json` 中用 `slug` 覆盖。

---

## 5. 两条主线怎么配合

| 场景 | 任务类工作流 | 闸门线 | 关键动作 |
|---|---|---|---|
| **研究任务**（论文、证据综述） | 研究型 6 阶段 | `profile=research` | S0 `preflight` → S1 `premise`/`usage`/`overfit` → S2 `ready`/`answer` → S3 `paper`；S2 发现问题退回 S1 |
| **工程任务**（需求 → 交付） | 工程型 5 阶段 | `profile=engineering`（段名 需求/实现/验证/交付） | S0 `spec` → S1 `usage`/`overfit`/`contract`（不适用就写 `waivers`） → S2 `selftest`/`testplan`（真跑） → S3 `release` |
| **工程小改动**（修配置、改文案） | 工程型（简化执行） | `profile=engineering-lite` | S0 `testplan` 真跑通过 → S1 `release --lite`（变更说明/影响面/回滚） |
| **工程任务且涉及 UI** | 工程型 + UI 子流程 | `profile=engineering`（或独立使用子流程） | 先定 L1/L2/L3 → 写 UI 草案 → 设计审查 → 实现 → 视觉与交互验收（6 项偏差检查）→ 归档 |
| **同一项目跨研究 / 工程** | 按阶段调用 | `profile=hybrid` | `phase_profile` 逐段指定，例如 `{"S1": "engineering"}`；切换只发生在阶段边界 |
| **通用任务**（整理、查询、文档） | 通用型 5 阶段 | 通常不建闸门线 | 按验收标准核对交付；需要硬证据时再挂闸门线 |

---

## 6. 边界与常见误区

| 常见误区 | 实际规则 |
|---|---|
| 切到下一阶段就算过了 | 切阶段 ≠ 过闸；阶段只是位置，通过与否看 `gate_records` |
| 这一段没有必过闸，直接过 | 空集合 ≠ 通过；`advance` 拒绝并提示先定门槛或 `--force --note` |
| 前进不写 `--note` 也行 | 前进与 `--force` 都要求 `--note`（至少 4 字）；回退放行 |
| 记录里写「已通过」就行 | 不认；必须写命令 + 真实输出摘要，`--out` 为空会被拒 |
| 跑过一次就永远有效 | 闸门代码、输入文件或仓库内容（`testplan` / `release`）变了，记录标 ⚠️ 过期，不算通过，必须重跑；`testplan` / `release` 连「改了项目代码还没提交、改过再改」都算 |
| 台账里手填 exit 0 就算验证过 | 不认；`testplan` / `release` 的 check 会真跑命令并回填 `exit` / `out` / `ran_at`，缺 `ran_at` 即视为手填，直接拒 |
| 回退会清掉历史记录 | 回退放行，不改历史记录 |
| 历史阶段没记录，补一下就行 | 历史越段只 warning，不自动补记录，也不得把历史写成已收口 |
| `--force` 可以绕过一切 | 只跳过「一次只进一段」与「本段必过闸」检查，仍需 `--note`（至少 4 字）；前一段记录、末段稿件 / claims 门槛仍生效；不伪造任何闸门记录 |
| 非必过闸失败了不用管 | 非必过闸的 🟡 / 🔴 / ⚠️ 同样进入「未结事项」，不算收口 |
| 阶段切了但闸门没跑，应该也算通过 | 没跑就是「未跑 / 未判定 / 缺输入 / 手工」，不能算通过 |
| 不同工作线可以互相搬数字 | 不承诺跨线可比；不同线的材料口径不同 |

**明确不做什么**

- 不替代任何闸门，不判断研究价值或结论对错。
- 不自动补 `gate_records`，避免把「切了阶段」洗成「过了闸」。
- 不自动写入、修改或伪造闸门结果。
- 不提供各线专属的六视图、判据、决策日志、错误墙：方向不同，套模板只会得到空话。
- 不写死任何数字、阈值、准确率。
- 不承诺跨线可比。

---

## 7. 快速上手

### 7.1 新建一条闸门线

```powershell
# 1. 脚手架建线（复制 workbench/_template 并写好 line / profile / since；默认 engineering-lite）
python gates/cli.py flow init --line <line> --profile engineering-lite

# 2. 按本线补 workbench_config.json 的 inventory / hints（模板不写死 stages/final_stage/hints，改 profile 即生效）
#    也可手动 Copy-Item workbench/_template workbench/<line> -Recurse 后改 line/profile/since

# 3. 自检与看状态
python workbench/<line>/workbench.py --selftest
python workbench/<line>/workbench.py status
python workbench/<line>/workbench.py next

# 4. 看闸门工作流状态
python gates/cli.py flow status --line <线名>
```

分档用：纯文档/调研不上闸；纯视觉/小修 `engineering-lite`；接口/契约/数据边界/物理/存档走 `engineering` 完整七闸。

### 7.2 日常循环

```powershell
# ① 看：当前段哪些必过闸还没过
python gates/cli.py flow status --line <线名>

# ② 跑：自动执行本段可自动化闸门，逐闸记账
python gates/cli.py flow run --line <线名>

# ③ 记：手工闸由人写命令 + 真实输出
python gates/cli.py flow record --line <线名> --gate check --exit 0 --out "python gates/cli.py check --card A1.md --use ...；输出：... exit 0"

# ④ 进：本段必过闸全 exit 0 后切段
python gates/cli.py flow advance --line <线名> --to S1 --note "S0 收口：撞车检查通过，检索词与纳入排除已登记"

# ⑤ 返工：S2 发现问题退回 S1（回退放行，不改历史）
python gates/cli.py flow advance --line <线名> --to S1 --note "回溯发现数字与出处不一致，退回 S1 重做"
```

### 7.3 工程线

```powershell
# 建四道清单闸台账
python gates/cli.py spec init --slug <线名>
python gates/cli.py contract init --slug <线名>
python gates/cli.py testplan init --slug <线名>
python gates/cli.py release init --slug <线名>

# 填完逐项核查（testplan / release 会真跑台账里的命令并回填结果）
python gates/cli.py spec check --slug <线名>
python gates/cli.py contract check --slug <线名>
python gates/cli.py testplan check --slug <线名>
python gates/cli.py release check --slug <线名>

# 用 flow 统一推进
python gates/cli.py flow status --line <线名>
python gates/cli.py flow run --line <线名>
python gates/cli.py flow advance --line <线名> --to S1 --note "..."
```

工程线只需在 `workbench_config.json` 写 `"profile": "engineering"`：阶段名自动用 需求/实现/验证/交付，末段不再要求稿件；`usage` / `overfit` 不适用时写 `waivers`（理由 ≥10 字）。

小改动走短路径：`"profile": "engineering-lite"`——两段两闸（`testplan` 真跑 + `release --lite`），改完跑测试、写清变更说明与回滚就能交付。lite 只用于表现层 / 小改动；涉及接口、契约、数据边界或绑定的改动改回 `engineering`（spec / contract 先行），`flow status` 会给出这条提示；`release --lite` 对 `post_checks` / `review` 留空只给 🟡 提示，正式发布去掉 `--lite` 补齐。

### 7.4 自检

```powershell
python gates/cli.py selftest   # 一次跑完：工作流编排 / 工作台守卫 / 用法 / 过拟合 / 工程线四道闸 / 研究线证据闸（有 evidence 时）
```

`cli.py selftest` 已包含 `flow.py --selftest` 与工作台守卫自检，无需重复跑；只改某一模块时可单独跑对应 `--selftest`。

### 7.5 省 token 与中断恢复

面向人 / AI 的使用成本建议，不参与闸门判定：

- **大文件不整读**：先 `Grep` 定位行号，再 `Read` 只看目标区间（如 ±30 行），定位后立即 `Edit`；避免整文件反复读或读了又读。
- **同轮合并读操作**：互不依赖的 `Read` / `Grep` 放在同一轮；读完马上用于修改；工具结果被清理或截断时，只重新读取所需最小范围，不盲目重放整轮。
- **台账只留必要信息**：写变更范围、命令、结论与证据路径即可；`exit` / `out` / `ran_at` 由 `testplan` / `release` check 真跑回填，无需逐条抄断言细节，完整输出留在 `research/evidence/audits/` 日志里。
- **树状文件层 + 索引**：记录和文档按主题分层（总入口 → 分类索引 → 单件记录），每层放一份短索引（`README.md` / `*索引.md` / `workbench_index.md`）；主模型先读索引，再只读本次要动的叶文件，不整目录、不整篇加载。新增内容进对应层并刷新索引，不往单个大文件里继续堆。
- **长文档按需跳读**：先看仓库 `README.md` 与本文目录；`gates/README-gates.md` 这类规则详表与历史实录不要默认整篇加载。
- **中断 / 额度重试恢复**：先看 `flow status --line <line>`（或 `workbench/<line>/stage.json`）确认当前段、已完成闸门与未结事项，再决定继续还是重跑，不凭记忆重做已完成步骤；`flow run` 的输出只看尾行即可。

### 7.6 定期自检与新增项核验

**什么时候跑**（不每轮都跑）：改过闸门 / 模板 / `sync.py` 后；`sync.py --verify` 同步时自动跑；里程碑或隔一段时间一次全量；阶段推进前看 `flow status` 即可，不必重复跑自检。

**新增的东西是否真的执行**：

- 看 `python gates/cli.py selftest` 末行汇总「共 N 项：通过 X，失败 Y」：新增闸门或检查后 N 应增加；N 未变说明未注册，出现「研究线证据闸不在安装范围，未自检」说明被跳过。
- 新增自动闸必须用 `flow run` 真跑一次：`flow status` 应显示 ✅ 而非 ⬜ / ⚠️，台账 `gate_records` 有本次 `ran_at`，对应 `research/evidence/audits/<line>/<日期>/` 日志存在。
- 负例按「退出码 + 拒绝标记 + 无 Traceback/ImportError」判定，不看「非零」。
- 新参数或新命令至少跑一次 `--help` 或临时线验证。

**省 token 做法**：只跑 `cli.py selftest`（已含 flow / workbench 等，不重复单跑）；看末行汇总与 🔴 行，不展开全部日志；只在上述触发点跑，不每轮对话跑。

### 7.7 研究线：判定层保厚、登记层从简

研究线的价值在**判定层**：冻结字节 + sha 身份绑定、预注册判据写死、独立审计与被审方自校分离、授权与范围一次写死。这些一律不动。冗余在**登记层**：同一事实在多份文档各写一遍，改一处要同步五到八处。约定四条（只约束登记，不参与任何闸门判定）：

1. **README 状态行只留最新 3 条**：更早的状态靠 git log、决策日志或台账追溯，不在 README 里逐条追加历史行。
2. **台账条目四行**：范围 / 命令 / 结论 / 证据路径。sha、枚举值、完整数字只写在冻结稿或证据文件里，台账用「文件 + sha 前 12 位」引用，不重抄；同一事实只留一个权威出处（单一事实源），结论页、验收件、裁决页引用 `冻结稿 §x` 而不是复制正文。
3. **待签稿一行登记**：状态为「待签 / 待裁决」的稿只在台账写一行（日期 + 文件名 + sha 前 12 位 + 状态），签署或裁决后才补完整段、改状态；未签稿不写结论、不进 README 状态行。
4. **镜像交给脚本**：工作台只放索引就够（哪份在仓库哪条路径、大小、sha、有没有副本）。
   ```bash
   python scripts/sync_workbench.py --src <仓库记录目录> --dst <工作台目录>          # 只写索引 workbench_index.md
   python scripts/sync_workbench.py --src <仓库记录目录> --dst <工作台目录> --copy   # 复制并逐件复核 sha256
   python scripts/sync_workbench.py --src <仓库记录目录> --dst <工作台目录> --check  # 索引/副本过期 exit 1
   ```
   索引不含时间戳，`--check` 直接比内容；副本被改或源文件更新都会发现，不再靠人手逐件核对 sha。

该瘦身不改闸门、冻结、审计、判据、编号体系本身；只有研究线用到，工程线不受影响。

**记录按树状文件层 + 索引组织**（与 OCTD 工作台现行布局一致）：根层只放总入口 `README.md`、各视图/索引（工具索引、数据索引、过程文件索引、`workbench_index.md`），记录按主题分入子树（如 `ALO-01/<类别>/`）；主模型只读索引 + 本次要动的叶文件，输入代价小、层次分明、维护方便；新增文件进对应层并由 `sync_workbench.py` 刷新索引（索引保留子树相对路径），不把新内容继续堆进根层或单个大文件。

### 7.8 研究线小模型辅助：只加工，不判定

重复、机械、低风险的整理活可交给本机小模型（如本地 Ollama），主模型只做判断、落稿、验收。约定（来自 OCTD 工作台小模型任务区的实际运行）：

- **位置独立**：放在工作台 `小模型任务/`（`任务/`、`产出/`、`README.md`、`任务清单.md`、运行脚本），与视图平级但不是视图；不进仓库镜像（`sync_workbench.py` 只扫仓库记录目录）、不入库、不构成证据。
- **三条硬规矩**：
  1. 只加工不判定：产出头部固定 `status: draft_for_human_check`，不得写 pass / fail / 已证明 / 已复现 / 显著，不得进台账、README 状态行或论文；
  2. 只读输入、只写 `产出/`：不碰仓库记录、冻结稿、签认件、`claims.json`、`results_*`、`.git`；
  3. 每个数字可回查：产出里的数字必须带来源（文件 + 行号或 JSON 键），主模型逐条复核后才可用，查不到来源直接作废。
- **能派 / 不能派**：

  | 派给小模型 | 归主模型 / 脚本 |
  |---|---|
  | 长文按固定字段抽表（逐字摘录）、语义拆解（主张—依据—限定）、归类去重、摘要候选、JSON 转可读表、给新文档起索引条目 | 任何判定（pass / fail / unverified / 已证明 / 已复现）、结论或数值改写、闸门状态、git 操作、写台账正文；**计数 / 统计 / 列出所有数字 / 禁写词扫描 / 字段缺失检查一律脚本，永不派模型** |

- **任务与溯源**：任务文件 `---` 头（`id` / `model` / `inputs` / `output` / `max_chars` / `chunk` / `slice_from`）+ `## 提示词`；运行器把任务号、模型、状态、耗时、输入文件 sha256 与字节数写进产出文件头，临时活可用 `ask.py`。统一 `temperature=0`，思考型模型关 `think`；按任务类型路由模型（代码与逐字摘录、语义拆解通常不是同一个），换模型或换参数先盲评（脚本判分 + 对照）再进路由表。
- **验收与后处理**：主模型回查数字来源、越界词、编造文件名 / sha、表格结构错位；通过后只摘结论，不整段照抄。模型不擅长精确字符处理：数学式里的 `|` 会断列、计数会错，这类后处理交给脚本。

---

## 8. 相关工作流文档

| 文档 / 位置 | 内容 |
|---|---|
| [workflow-overview.png](./workflow-overview.png) | 三类工作流、UI 子流程、闸门工作流总览、设计原则（适配 / 特化 / 文档规模 / 约束分级） |
| [gate-workflow.png](./gate-workflow.png) | 阶段 × 闸门矩阵（研究线 / 工程线 / lite / hybrid）、状态、命令、守卫、记账与指纹 |
| [design-principles.md](./design-principles.md) | 模板自身的设计原则：适配、项目级特化、文档规模自适应、约束分级与工作模式 |
| [工作台模板说明](../workbench/_template/README.md) | 工作台文件、复制步骤、路径规则、守卫、profile 说明 |
| [闸门体系说明](../gates/README-gates.md) | 各闸门的判定标准与体系总说明（工作流之外的门槛细节） |
| `gates/flow.py` | 闸门工作流编排脚本，文件头 docstring 即行为规范 |
| `workbench/<line>/` | 具体工作线的配置、阶段与记录 |

---

## 9. 术语表

| 术语 | 含义 |
|---|---|
| **工作流类型** | 研究型 `research`、工程型 `engineering`、通用型 `general`；决定做事方式、阶段与验收标准 |
| **工作线** | 一个具体工作目录 `workbench/<line>/`，有自己的配置、阶段与闸门记录 |
| **闸门** | 一道可判定的检查；通过时退出码为 0 |
| **必过闸** | 必须全部 `exit 0` 才允许进入下一段的闸门；为空时视为不通过 |
| **非必过闸** | 参考项，不阻塞推进，但未结（🟡 / 🔴 / ⚠️）会列入「未结事项」 |
| **手工闸** | 没有自动命令、需要人执行并 `flow record` 记账的闸门 |
| **`gate_records`** | 各阶段闸门执行记录的账本，存放在 `stage.json` |
| **指纹 `fp`** | 闸门代码哈希 + 输入文件 sha256（`testplan` / `release` 另加仓库内容指纹 `repo`：排除根级目录、`__pycache__` 与确定的说明文档后的文件路径+内容哈希，不带 git HEAD，git 仓库遵循 `.gitignore`，只提交不改内容不变；改根 README 与工作流文档不过期，改提示词 / 网页等运行内容会过期，项目可用 `repo_fp_ignore` 声明忽略）；用于判断旧记录是否过期 |
| **过期 ⚠️** | 有记录，但代码或输入与记账时不一致；不算通过，必须重跑 |
| **收口** | 某阶段的闸门记录齐备且无未结事项 |
| **未结事项** | 所有 🟡 不足 / 🔴 拒绝 / ⚠️ 过期的记录（含非必过闸） |
| **阶段守卫** | 工作台 `stage_guard`：限制跨段、要求前一段有记录、控制末段门槛 |
| **`profile`** | 闸门集合的选择：`research` / `engineering` / `engineering-lite` / `hybrid` |
| **`phase_profile`** | hybrid 时逐段指定使用哪套闸门集合 |
| **`waivers`** | 不适用声明：对 `usage` / `overfit` 等条件闸写 ≥10 字理由后降为非必过，状态显「➖ 不适用」 |
| **engineering-lite** | 小改动短路径：两段（实现/交付）两闸——`testplan` 真跑 + `release` 简版 |
| **不过返工** | S2 回溯审计发现问题后退回 S1（或 S0）重做 |
| **历史越段** | 当前阶段之前的历史阶段没有收口记录；只提示，不自动补 |
| **UI Design & Validation** | 工程型在涉及界面变更时调用的设计与验证子流程 |
| **偏差检查** | UI 验收的六项对照检查；任一项 FAIL 即记录偏差 |
| **工作流适配原则** | 可参考、可裁剪、可调整，不可机械照搬；模板提供起点，不预设终点（[设计原则](./design-principles.md) §1） |
| **基础骨架** | 某类场景下的组织方案：任务理解 → 规划分解 → 执行协作 → 验证审计 → 状态反馈；具体工作流围绕项目需求生长，骨架本身也可调整甚至重构（[设计原则](./design-principles.md) §2） |
| **项目特化** | 从基础骨架出发，按项目需求做剪枝 / 增加 / 修改 / 组合 / 重构，形成项目专属工作流（[设计原则](./design-principles.md) §2） |
| **文档规模自适应（Documentation Scaling）** | 按规模、职责、访问、变更、依赖评估文档是否该拆分或合并；按需拆分、允许反向合并（[设计原则](./design-principles.md) §3） |
| **约束分级（C0 / C1 / C2）** | 硬约束不可绕过；受控约束可改但需说明理由与验证；软约束可自由挑战（[设计原则](./design-principles.md) §4） |
| **工作模式** | 探索 / 设计 / 执行 / 审计四种开放程度：探索允许发散，审计严格的是证据标准而非禁止思考（[设计原则](./design-principles.md) §4） |

---

## 10. 设计原则（已独立成文）

模板自身的设计原则——工作流适配、项目级特化、文档规模自适应、约束分级与工作模式——已拆到独立文档，本文不再重复：

| 方向 | 去哪看 |
|---|---|
| 工作流适配原则（可参考、可裁剪、可调整，不可机械照搬） | [design-principles.md](./design-principles.md) §1 |
| 项目级特化与骨架演化（剪枝 / 增加 / 修改 / 组合 / 重构） | [design-principles.md](./design-principles.md) §2 |
| 文档规模自适应（Documentation Scaling：按需拆分、允许合并） | [design-principles.md](./design-principles.md) §3 |
| 约束分级（C0 / C1 / C2）与工作模式（探索 / 设计 / 执行 / 审计） | [design-principles.md](./design-principles.md) §4 |
| 落地方式（不新增工具，落在哪些配置项） | [design-principles.md](./design-principles.md) §5 |

> 为什么拆：这组文档自身按「文档规模自适应」的规则组织——操作说明（阶段、闸门、命令）与设计原则（怎么用、怎么改）职责不同、更新频率不同、读者按需读取的部分不同，因此分成两篇，原入口保留导航。

---

*本文只描述工作流本身；配套图片与文档同目录存放。*

