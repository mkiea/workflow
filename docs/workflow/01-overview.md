# 1. 总览：三层结构

> [← 返回工作流说明索引](../workflow.md)


## 1.1 两条主线

| 主线 | 作用 | 范围 | 产物 |
|---|---|---|---|
| **任务类工作流** | 按任务性质选择做事方式 | 研究型 / 工程型 / 通用型；每类有阶段、规则、工具、上下文、验收标准 | 阶段推进 + 验收清单；工程型涉及 UI 时调用 UI 子流程 |
| **闸门工作流** | 把硬证据与推进条件接成可记账、可拦截的流程 | `profile`：`research` / `engineering` / `engineering-lite` / `hybrid`；阶段统一用 S0 → S3，默认段名按 profile（研究线 检索→研究→回溯审计→成稿；工程线 需求→实现→验证→交付；lite 实现→交付） | `gate_records` 闸门记录 + `stage_log.jsonl` 切段流水 |

## 1.2 关系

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
