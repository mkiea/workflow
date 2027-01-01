# 3.1–3.9 L1 硬闸门：判据、边界、精读准入、算术、清洗与凭证

> [← 返回闸门体系索引](../README-gates.md)


## 3.1 判据（零 LLM、零网络、确定性）

**轨道 A：论文断言**，过关须同时满足

1. 全文在 `research/fulltext/<id>.txt`，字符数 ≥ `--min-chars`（默认 20000）
2. `quote` 非空（空 = 摘要级 = 直接拒）
3. `quote` 能在全文里**逐字找到**（归一化后子串匹配）

**轨道 B：消息/事实**，过关须

1. `source_url` 域名在分级表里是 A 或 B
2. 声明的 tier **不能高于**实测 tier（不许自我升级）
3. C 级（SEO / 厂商软文 / 自述 AIGC 生成 / 失效链接的二手转述）**一律不能当证据**

**轨道 C：非论文证据**（网页 / 条款 / LICENSE / 数据集卡），`track: "web"`

1. 域名 A/B 级
2. `quote` 非空
3. `research/snapshots/` 里有本地快照
4. quote 能在快照里逐字查到

## 3.2 为什么是这三条，不是别的

**"逐字匹配"是唯一能机械化的真实性判据。** 语义相似能骗过任何模型，但骗不过子串匹配。
代价是它**只认原句**——所以第 2 条（quote 非空）是硬性的：允许"概括"就等于放弃这条轨道。

**"不许自我升级"治的是一种具体的病。** 我会在写结论时把 C 级来源说成"据报道"，
把 B 级说成"研究显示"。这条把声明值和实测值**分开存**再比大小，升级就报错。

**轨道 C 是补进来的。** 一开始只认论文，结果「绮萱禁训练」「LEM 允许训练」这类
决定"能不能用"的结论只有条款页做依据，`lit_fulltext` 管不到。补的时候踩到一个坑：
`magichub.com` 数据集页 404 后，那条「NC-ND」判定当场失去一手依据——所以轨道 C 强制要求
**本地快照**，快照抓不到就报失败，不存空壳。

## 3.3 边界（写死在代码里）

- ⛔ 它**不判断"说得对不对"**，只判断"这句话是不是真的出自那里"。引对了但论文本身错，不归它管。
- ⛔ 它**不判断"这句话重不重要"**。
- ⛔ 它**不防"引一句边角料当主结论"**——这正是 L2 存在的理由。

## 3.4 精读准入闸（`readiness.py`，2026-12-06）

任何卡片在进入 L2 之前先过准入：

- 只放行 `deep-read`（卡片头部「读取状态」= 已读，或「未读：无」）；
- `partial / unknown / no-card` 一律拒绝：`card_audit` 判「不足」，`llm_referee` 硬短路为「不稳」，`evidence_bind --eval` 直接以退出码 2 拒绝。

理由：AUTO/❓ 卡是产线摘要，未精读就引用等于让幻觉当证据。命令：

```
python gates/cli.py ready research/paper_cards/M3-2610.00833.md   # 单卡
python gates/cli.py ready --all                              # 全库
```

边界：本层只保证「读过并写了卡」，不保证「读对了」；后者仍由 L2 探针与 L4 量具负责。

## 3.5 算术一致性闸（`arith_audit.py`，2026-12-06）

八类检查：`row_sum`（表行合计）、`col_sum`（表列合计）、`pct100`（百分比和为 100）、`diff`（差值；`unit: "pp"` 表示百分点）、`ratio`（比值）、`best`（指标最优性；`direction: "min"|"max"`，`total` 填论文声称的最优值）、`formula`（论文自己给的关系式；`expr` + `vars`，只允许四则、幂和 mean/sum/min/max/abs/sqrt/log）、`unit_eq`（同一量的不同 SI 写法；`parts` 如 `["500 Hz","0.5 kHz"]`）。`best` 和 `formula` 是给跨领域用的：表头有 ↑/↓ 就能核「最低/最高」，论文给了 NRC/RT60 这类公式就能重算，不需要知道学科。单位只认国际单位制（含 SI 词头）：`unit_eq` 会把 `500 Hz`/`0.5 kHz`、`500 ms`/`0.5 s`、`1 kPa`/`1000 Pa` 换算到基本单位再比；`dB`、复合单位、未知新量一律降级 skip，不猜。`formula` 的 `vars` 仍按论文实际用法先归一，`unit` 只用于展示。台账 JSON 用可选 `tables` 声明：

```json
"tables": [
  {"label": "Table 2 row mini", "kind": "row_sum",
   "parts": ["19.7%", "28.0%"], "total": "47.7%", "src": "§6 Table 2"},
  {"label": "40% + 75%", "kind": "pct100",
   "parts": ["40%", "75%"], "src": "注入例", "expect_violation": true}
]
```

- 数值类检查（`row_sum`/`col_sum`/`pct100`/`diff`/`ratio`/`best`）只认纯数字与百分比，区间一律跳过，不猜。
- `formula` 只在白名单 AST 里求值（数字、`+ - * / **`、括号、`mean/sum/min/max/abs/sqrt/log`），出现别的函数或未知变量就 skip；`unit_eq` 只认 SI 与 SI 词头，`dB`、复合单位、未知新量一律 skip。
- 容差 `0.5×10^{-d}×(n+1)`，`d` 为最大小数位，`n` 为项数；**整数计数用精确容差 0**（`6811+4564` 必须精确等于总数），小数/百分比才用四舍五入容差。
- `expect_violation: true` 登记已知注入错误：拦住记 `caught`，没拦住记 `missed`。
- `evidence_bind --eval` 遇到未标记的违反直接退出码 2；已标记的注入例不阻断。
- `llm_referee --hybrid` 与 held-out 链：台账算术不一致直接判「不稳」，先于 bind 反对；已标记的 `caught` 不触发。
- 命令：`python gates/cli.py arith research/evidence/<卡名>-values.json`。

依据：arXiv:2611.17052 的 numerics 模块把「表行合计 / 表列合计 / 百分比和为 100」列为 11 类算术检查的前三类；本层先落地这三类，后扩到八类（`row_sum`/`col_sum`/`pct100`/`diff`/`ratio`/`best`/`formula`/`unit_eq`）。

卡片 §13.1 的展示表不再手写，由 `python gates/cli.py values --card <卡> --write` 从 §13.2 台账生成；`--check` 只比对，不一致退 2。展示与 JSON 冲突时以 JSON 为准。

## 3.6 一条命令（`check.py`，2026-12-06）

一个人研究时只记这一条：

```bash
python gates/cli.py check --card research/paper_cards/<卡>.md --use "<要写进论文的那句话>"
```

依次跑：精读准入 → 台账算术 → 数字绑定 → 卡片探针，最后给一个结论。退出码 `0` 可信、`2` 不稳/未精读/算术不一致、`3` 不足。加 `--json` 输出机器可读结果。

它不是新判据，只是把已有四层串起来；任何一层否决，总闸就否决。
结论层还有两条提醒：指标超过可信上限（如 `WER 120%`）会从 ✅ 降为 `🟡 需复核（指标越可信上限）`；全面/因果断言但卡片没有零假设/负结果，会降为 `🟡 需复核（未提零假设）`。两者都是退出码 3，不是硬否决。

## 3.7 入模前文本清洗（`text_sanitize.py`，2026-12-06）

下载闸门管「文件能不能落地」，这一层管「落地后的文字能不能直接喂给模型」：

```bash
python gates/cli.py sanitize <file> [--out <txt>] [--json]
```

- PDF：剔除极小字号、白色、页外文字（这些在阅读器里看不见，在抽取文本里是完整句子）；含 `/JavaScript`、`/Launch`、`/EmbeddedFile` 直接 `BLOCK`。
- HTML：剔除 `display:none`、`visibility:hidden`、`font-size:0`、`opacity:0`、`color:white` 的元素与脚本/iframe。
- 文本：剔除零宽字符与 bidi 覆盖；异常密度、超长 base64、提示注入句式标 `WARN`。
- 退出码：`0` 干净、`2` 可疑、`3` 主动内容；`safe_to_ingest=false` 时不要直接喂模型。

## 3.8 检索预筛（`search_prefilter.py`，2026-12-06）

人看不过来、LLM 上下文也有限，所以先确定性排序，再交给 LLM 复核：

```bash
python gates/cli.py search --query "..." --candidates cand.json --top 20 --json
```

- 输入可以是列表或 `{"results": [...]}`；字段认 `title/abstract/summary/url/doi/arxiv`。
- 去重：DOI > arXiv > URL > 标题归一化。
- 排序：BM25（标题命中全词 ×1.2），中文按双字切。
- 它**只缩小范围，不判断相关性**；某条能不能引用仍要走 `check`。

## 3.9 精读凭证（`deep_read.py`，2026-12-06）

只写 `读取状态：deep-read` 不能证明真的读过，也**不再需要**在卡片里写 `精读凭证：required` 当作开关——那句话本身也是模型写的。现在的规则是默认拒绝：任何 `deep-read` 卡片都必须有 `research/evidence/<card-stem>-deepread.json`，没有就按未读处理。核验规则：

- 凭证绑定全文 `sha256`，全文一变即失效；全文编号必须与卡片编号对应。
- **≥6 条逐节引用**，每条 ≥40 字且能在全文里逐字找到，覆盖 ≥4 个顶层章节。
- **≥5 条关键断言**，每条带原文引用，断言里的数字必须出现在它自己的引用里。
- **核心理论** ≥30 字、**假设 ≥2 条**、**可证伪点 ≥2 条**（每条带原文引用）。
- 方法 / 局限 / 效度威胁各 ≥40 字；未决问题 ≥2 条。

```bash
python gates/cli.py deepread --card research/paper_cards/XXX.md
python gates/cli.py deepread --all
```

`ready` 对无凭证的 `deep-read` 卡直接降为 `partial`，`check` 直接返回 `⛔ 未精读`（退出码 2）。
**存量卡没有豁免**：没凭证就不能引用；要引用先补凭证（旧卡可按 `legacy-reconstruction` 重建，但必须在凭证里注明，且引用逐字可查）。
