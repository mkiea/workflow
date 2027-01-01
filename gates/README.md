# 闸门总览（Gatehouse）

> **所有外部资料都从这里过。** 论文、网页、数据集卡、视频平台的"经验说法"，无一例外。
> 一个入口：`python gates/cli.py <子命令>`。
> 本文件是入门总览；体系化的规则与实录见 [README-gates.md](README-gates.md)（索引，正文按主题拆在 `gates/readme-gates/`）。

## 一、四条路，一目了然

```
外部资料
 ├─ 论文/官方文档 ──► cli.py pipeline   （取全文 + 节树 + 卡片）
 │                      └─► cli.py evidence  （断言：全文 + 逐字引用 + 分级）
 ├─ 网页/条款/数据卡 ─► cli.py fetch      （存快照）
 │                      └─► cli.py evidence
 ├─ 视频/短视频/公众号 ─► gates/clue_ledger.md （只记「来源→声称→怎么验→现状」，**永不作证据**）
 ├─ 任何文件下载 ─────► gates/download_gate.py fetch （准入分级 + 落盘七步检测）
 └─ 开论文/开实验前 ───► cli.py preflight  （撞车检查：这题别人做过没有）
```

## 二、下载闸门

两件事分开判，不许互相顶替：

| 判什么 | 用什么表 | 结论 |
|---|---|---|
| **要不要问你**（准入） | `gates/download_grading.json` | 知名学术站/包仓库/大公司 → 免问；小公司、个人站、网盘、**任何未收录域名** → 先问 |
| **文件干不干净**（落盘） | 不用表，七步信号检测 | PASS / WARN / BLOCK |

准入顺序：`block` 白名单 → `free_academic` → `free_corp` → 证据表 C 级（拒）→ 证据表 A/B/D（放）→ 已批准记录 → 未收录（问）。

七步检测（每步都可能 BLOCK）：

| 步 | 查什么 | 拦下来的典型 |
|---|---|---|
| S1 | 魔数 vs 扩展名 | `<html>` 冒充 `.wav`（下载失败/被劫持） |
| S2 | 可执行头 | ELF / PE(MZ) / Mach-O —— 研究产线不需要，出现即拦 |
| S3 | 双扩展名 | `x.wav.exe`、`x.exe.wav` 两个方向都查 |
| S4 | 脚本特征 | 媒体文件里出现 shebang、`powershell -enc`、`curl\|sh`、`<script>` |
| S5 | 归档内嵌 | zip/tar 成员里的 exe/dll/so/bat/ps1/vbs |
| S6 | **pickle opcode** | 权重文件（`.pt/.ckpt/.bin/.pkl`）里的 `os`/`subprocess`/`ctypes`/`system` |
| S7 | 指纹 | sha256 + 字节数写 `gates/download_ledger.jsonl` |

S6 最要紧：`torch.load` 默认**反序列化即执行**，权重文件多是 pickle。扫 opcode（不解反序列化）是唯一安全的查法。

```bash
python gates/download_gate.py selftest
python gates/download_gate.py fetch <url> --dir _dl     # 下载 + 全量检测
python gates/download_gate.py scan <file...>            # 只扫已有文件
python gates/download_gate.py pending
python gates/download_gate.py approve <host> --note "为什么可信"
```

退出码：0 PASS｜2 ASK（等拍板 / 有 WARN）｜3 BLOCK。

## 三、子命令

| 命令 | 干什么 |
|---|---|
| `evidence` | 断言核验：全文 ≥2 万字符 + quote 逐字可查 + 域名 A/B 级 |
| `fetch` | 取 arXiv 全文 / 给网页存本地快照 |
| `pipeline` | 论文精读产线：元数据 + 全文 + 节树 + 卡片一条命令 |
| `status` | 精读状态视图：哪些卡片已经"可引用" |
| `preflight` | 开题 / 开实验前的文献撞车检查 |
| `msg` | 消息闸门：URL 分级 / 无源转述 / 未收录域名先问 |
| `model` | 模型闸门：换模型 / 训练前，六道闸 + 文档闸 |
| `usage` | 用法闸门：动手前先认社区基线，五问未答不许开实验 |
| `overfit` | 过拟合闸门：调参/评估重叠、未预注册、样本数与措辞不符 ⇒ 拦 |
| `policy` | 打印四级用途路由（A/B/C/D 各能干什么） |
| `clue` | 打开线索台账（D 级线索） |
| `check` | 单条用法总闸（精读准入→算术→绑定→探针） |
| `sanitize` / `search` | 入模清洗（隐藏文字/零宽/bidi）｜检索预筛（去重 + BM25） |
| `deepread` / `answer` / `rag` / `entail` / `paper` | 精读凭证核验｜答案闸｜RAG 片段闸｜语义蕴含审计｜论文成稿闸 |
| `values` / `premise` | 数值台账渲染｜研究前提台账（承重/过期/冲突/依赖环） |
| `council` / `swarm` / `oppose` | 群体挑战卡｜群体检索查全｜常驻反对票（均为线索，不阻塞） |
| `flow` | 阶段 × 闸门编排：`status / run / record / advance` |
| `spec` / `contract` / `testplan` / `release` | 工程线四道清单闸 |

退出码约定：`0` 通过，非 `0` 未通过；各闸内部会细分拒因（如 1/2/3/4），但**输入文件不存在属于输入错误**（返回非 0，不算通过，也不算规则拒绝）。`selftest` 的负例按「预期退出码 + 预期拒绝标记 + 无 Traceback/ImportError」判定，避免把程序没跑起来当成正确拦截。

## 四、分级（`gates/grading.json`，机器可读）

| 级 | 含义 | 能干什么 |
|---|---|---|
| **A** | 论文 / 官方 / 数据集官方页 | 可作证据（须全文 + 逐字引用） |
| **B** | 百科 / 聚合 / 新闻转述 | 可作线索；作证据须 ≥2 独立来源，不得当原文引 |
| **C** | SEO / 软文 / 自述 AIGC | 一律不可作证据，换源 |
| **D** | 视频 / 短视频 / 社交 / 公众号 | **只用于确认行话与生成假设**；必须进 `gates/clue_ledger.md` |

查某个链接能怎么用：`python gates/cli.py evidence --tier <url>`

## 五、数据放哪

| 内容 | 位置 |
|---|---|
| 论文全文 | `research/fulltext/`（≥2 万字符才可用） |
| 网页快照 | `research/snapshots/` |
| 论文卡片 | `research/paper_cards/` |
| 分级表 | `gates/grading.json` |
| D 级线索 | `gates/clue_ledger.md` |
| 模型台账 | `gates/model_ledger.json` |
| 下载台账 | `gates/download_ledger.jsonl` |
| 待批记录 | `gates/pending/`（运行时生成，不入库） |

## 六、模型闸门（六道闸 + 两级放行）

**为什么要有它**：试新模型前必须先确认目标能力在模型输入里**真的有通道**，而不是只凭社区说法。

| 闸 | 问什么 | 什么算证据 |
|---|---|---|
| **L 许可** | 允许我们这么用吗？ | 协议原文 + 行号 + 适用条款 |
| **G1 通道** | 目标能力有**独立输入**吗？ | 代码 `文件:行号` + 原文签名，不接受「听说有」 |
| **G2 权重** | 拿得到吗？ | 直链 + 实测 HTTP 状态 + **字节数** |
| **G3 算力** | 本机跑得动？ | 官方数值 或 实测显存 |
| **G4 效果** | 目标指标保得住？ | 实测对比 |
| **G5 复用** | 数据 / 桥能复用？ | 说清哪条管线要改 |

两级放行：
- `--stage install`（默认）：**L + G1 + G2** 过 ⇒ 允许下载权重 / 装环境 / 跑第一条样本
- `--stage train`：六道全过 ⇒ 允许迁移数据 / 开训 / 接产品

**fail 是绝对的**：任何一道判死，不管本级需不需要，都不许放行。

**文档闸（自动核验）**：本地文档合计 **≥ 15000 字符**，且正文里能搜到四章：安装 / 推理接口 / 显存·资源 / 许可。缺任一项 ⇒ blocked。

```bash
python gates/cli.py model status
python gates/cli.py model check --model <名> --stage install
python gates/cli.py model check --model <名> --stage train
python gates/cli.py model doc   --model <名>
python gates/cli.py model selftest
```

## 七、消息闸门

外界消息（链接、转述、截图）一律先过 `msg`：

```bash
python gates/cli.py msg audit doc.md      # 审一份消息文本
python gates/cli.py msg pending          # 看待批的未收录域名
python gates/cli.py msg approve <domain> --level <A|B|C|D> --note "为什么可信"
```

规则：A/B 级来源按分级路由；无源转述不作证据；未收录域名先问再放行。
