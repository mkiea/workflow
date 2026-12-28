# 工作流体系（专用仓库）

给项目用的「阶段 × 闸门」工作流：每个改动按阶段推进，每道闸留下带真实命令输出的台账，改完闸门或项目代码后旧记录会标「过期」，必须重跑。

本仓库只放工作流本身（脚本、模板、文档），不放任何具体项目的业务代码；各项目从这里复制一份使用。

## 目录

| 路径 | 内容 |
|---|---|
| `闸门/查验.py` | 统一入口：`flow`（阶段推进）、`spec/contract/testplan/release`（工程线四道清单闸）、`usage`、`overfit`、`selftest` |
| `闸门/工作流.py` | 阶段 × 闸门编排：`status / run / record / advance`；profile 决定闸门集合 |
| `闸门/工程闸门.py` | 工程线四道清单闸；`testplan check` / `release check` 会真跑台账里的命令并回填 exit/out/ran_at |
| `闸门/用法闸门.py`、`闸门/过拟合闸门.py` | 条件闸（不适用可在配置里声明 waivers） |
| `闸门/README-闸门体系.md` | 闸门体系说明 |
| `工作台/_模板/` | 新工作线的模板（工作台.py、工作台配置.json、阶段.json、README） |
| `工作流文档/` | 工作流说明、设计原则、两张全景图 |

## profile（决定闸门集合）

| profile | 段 | 必过闸 | 适用 |
|---|---|---|---|
| `engineering-lite` | S0 实现 / S1 交付 | testplan、release --lite | 小改动、文档收尾 |
| `engineering` | S0 需求 / S1 实现 / S2 验证 / S3 交付 | spec、contract、selftest、testplan、release（usage/overfit 可 waive） | 功能改动 |
| `research` | S0 检索 / S1 研究 / S2 回溯审计 / S3 成稿 | 研究线证据闸（需另装 `闸门/证据/`） | 论文/证据线 |

## 装进一个项目

```bash
# 1. 复制脚本、模板、文档到目标项目根目录
cp -r 闸门 工作台 工作流文档 <项目>/

# 2. 目标项目自检（只装工程线时自动跳过研究线证据闸）
python <项目>/闸门/查验.py selftest

# 3. 起第一条线：复制模板，改 工作台配置.json 的 profile 与 line，改 阶段.json 的 line 与 since
python <项目>/闸门/查验.py flow status --line <线名>
python <项目>/闸门/查验.py testplan init --slug <线名>
python <项目>/闸门/查验.py flow run --line <线名>
```

## 自检

```bash
python 闸门/查验.py selftest
```

- 工作流基础自检（任何项目都要过）：工作流编排、工作台守卫、用法闸门、过拟合闸门、工程线四道清单闸。
- 研究线证据闸：仅当项目里存在 `闸门/证据/` 目录时才一起自检（工程线项目不装，自动跳过）。

## 各项目里的副本

- `Adaptive AI Resource Hub`：研究线 + 工程线都在用（含 `闸门/证据/` 全套证据闸）。
- `another plan`（地外计划）：只装了工程线（脚本 + 模板 + 文档）。

以后改工作流以本仓库为准，再同步到各项目；同步后项目里已记账的闸门会因闸门代码指纹变化标「过期」，需按 `flow status` 提示重跑。
