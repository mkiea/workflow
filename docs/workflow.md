# 工作流说明

> 配套图：[工作流全景图](./workflow-overview.png) · [闸门工作流详解](./gate-workflow.png)
>
> 本文只讲工作流本身：三类工作流、工程型 UI Design & Validation 子流程、闸门工作流（S0 → S3）与工作台守卫。不涉及平台实现、接口或资源调度。
> 模板的设计原则（适配、特化、文档规模自适应、约束分级）单独成文：[design-principles.md](./design-principles.md)。
>
> **本页是索引（树状文件层 + 索引）**：正文按主题拆在 `docs/workflow/` 下（每篇 20–140 行），按需读对应篇即可，不必整本加载；小节编号沿用原 `§` 编号，按编号查下表。
>
> **适用范围**：当前只限定个人/小团队、单根小项目（一个项目根目录）；大项目 / 多根 / monorepo 是否适用尚未验证，详见仓库 `README.md`「适用范围」。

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

## 篇目索引

| 篇 | 内容 | 原小节 |
|---|---|---|
| [01-overview.md](./workflow/01-overview.md) | 总览：三层结构 | §1 |
| [02-workflow-types.md](./workflow/02-workflow-types.md) | 三类工作流：研究型 / 工程型 / 通用型、对比与选择 | §2（2.1–2.5） |
| [03-ui-design.md](./workflow/03-ui-design.md) | 工程型子流程：UI Design & Validation | §3（3.1–3.8） |
| [04-gates-stages-matrix.md](./workflow/04-gates-stages-matrix.md) | 闸门工作流：阶段、profile 与闸门矩阵 | §4.1–4.2 |
| [05-gates-status-commands.md](./workflow/05-gates-status-commands.md) | 闸门状态、命令 | §4.3–4.4 |
| [06-gates-guard-fingerprint.md](./workflow/06-gates-guard-fingerprint.md) | 推进守卫、记账与指纹 | §4.5–4.6 |
| [07-gates-workbench-eng.md](./workflow/07-gates-workbench-eng.md) | 工作台文件与结构、工程线四道清单闸 | §4.7–4.8 |
| [08-gates-research.md](./workflow/08-gates-research.md) | 研究线 15 闸一览 | §4.9 |
| [09-coordination-boundaries.md](./workflow/09-coordination-boundaries.md) | 两条主线配合、边界与常见误区 | §5–6 |
| [10-quickstart.md](./workflow/10-quickstart.md) | 快速上手：建线、日常循环、工程线、自检 | §7.1–7.4 |
| [11-token-selftest-registration.md](./workflow/11-token-selftest-registration.md) | 省 token 与中断恢复、小模型路由、工作流开销审计、研究线登记层从简与小模型辅助 | §7.5–7.9 |
| [12-reference.md](./workflow/12-reference.md) | 相关工作流文档、术语表、设计原则入口 | §8–10 |

> 按编号查：§4.1–4.9 在 04–08 篇；§7.1–7.4 在 10 篇；§7.5–7.9 在 11 篇；§8–10 在 12 篇。相关文档、术语与原则入口见 [12-reference.md](./workflow/12-reference.md)。
