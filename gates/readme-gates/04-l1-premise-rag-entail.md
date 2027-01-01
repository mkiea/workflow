# 3.14–3.16 研究前提、RAG 片段与语义蕴含

> [← 返回闸门体系索引](../README-gates.md)

### 3.14 研究前提闸（`premise_gate.py`）

结论错很多时候不是算错，是**前提不一致**：两个实验默认了不同的「人格长在哪」，或 S0 换了判据口径却没同步。数据都真，结论却不可比。这一层把前提变成可机核的台账：

```bash
python gates/cli.py premise --file research/premises/main.json
python gates/cli.py premise --template --out research/premises/_TEMPLATE.json
```

每条前提登记：`id / statement / scope / applies_if / status / source / evidence / depends_on / conflicts_with / used_by / checked / note`。`status` 只认 `assumed / tested / refuted / dropped`。`used_by` 可写实验名，也可写 `{experiment, holds, fails}` 来机核「前提条件在这个实验里成立/不成立」；台账另可带 `experiments`（每个实验的 conditions）与 `claims`（每句话的 scope + based_on）。

十二类检查（前四条硬冲突，其余为 🟡）：

| 检查 | 含义 | 级别 |
|---|---|---|
| `refuted_used` | 已被推翻，却仍被实验使用 | ⛔ |
| `dangling` | `depends_on` / `conflicts_with` 指向不存在的前提 | ⛔ |
| `cycle` | 前提依赖成环 | ⛔ |
| `not_applicable` | 使用点声明某条件不成立，前提却仍被用（文献方法搬过来但不适用） | ⛔ |
| `conflict` | 显式登记了冲突，尚未裁决 | 🟡 |
| `assumed_load` | 仍是 `assumed`，却被 `used_by` 当承重前提 | 🟡 |
| `scope_unverified` | 使用点没声明 `applies_if` 里的条件成立 | 🟡 |
| `scope_overreach` | 结论的 `scope` 超出依据实验的 `conditions`（「这个做法不行」≠「这个概念不重要」） | 🟡 |
| `stale` | 超过 90 天没复核，或 `checked` 缺失/格式错 | 🟡 |
| `no_evidence` | 登记的 evidence 路径不存在 | 🟡 |
| `no_scope` | 没写适用范围 | 🟡 |
| `duplicate` | 同一句话登记了两遍 | 🟡 |

边界：它**不判断前提真假**，也不做语义矛盾推断——语义冲突要么在 `conflicts_with` 里显式登记，要么交给 `council`。范围检查也是**字面匹配**：`scope`、`conditions`、`applies_if` 要用同一套写法，换个说法就核不出来。它只保证「承重的前提被看见、被标状态、被定期复核；结论不超过实验条件」。

### 3.15 RAG 片段闸（`rag_gate.py`）

答案闸管「论文卡片 → 结论」；这一层管「检索片段 → 生成结论」。它**不碰检索器**、不引入向量库依赖，只验证检索到的 chunk 能不能支撑模型写下的那句话。

```bash
python gates/cli.py rag --chunks chunks.jsonl --file draft.json
```

chunk 用 JSONL，每行一个：

```json
{"id":"c1","doc":"research/fulltext/x.txt","doc_sha":"db69fd...","span":[0,260],
 "text":"……","trust":"B","conditions":["同歌手"]}
```

结论仍写成 claims JSON：

```json
{"claims":[{"text":"FLAWS 有 713 个 paper-error 对","chunk":"c1",
 "quote":"automated benchmark consisting of 713 paper-error pairs",
 "numbers":["713"],"level":"evidence"}]}
```

`level: evidence` 过四条硬检查：chunk 存在且 `trust` 为 A/B/C（D 只能当 lead）；`quote` ≥30 字且逐字出现在 chunk 文本里（给了 `span` 还必须落在 span 内）；`numbers` 都在 `quote` 里；`doc` 本地存在且 sha256 与 `doc_sha` 对得上（无本地快照不得引用）。`level: lead` 不要求 chunk 和引用，渲染成 🟡 未核。chunk 的 `conditions` 与 claim 的 `scope` 只做字面比较，超出时附 ⚠️ 提醒，不拦、不改退出码。

2026-12-09 修（真实 5 问 / 6 claim 实测暴露）：
- **PDF 重复折叠**：全文里 `44.4%44.4\%` 这类提取重复，在匹配前折叠成 `44.4%`，再比 quote；只折叠完全重复的百分数，不做模糊匹配。修前真结论被误拒，修后 Q1 通过。
- **数字绑定**：结论里出现的数字（即使模型没填 `numbers`）也必须在 `quote` 里，防止漏填绕过。
- **支持提醒**：claim 与 quote 的句向量相似度 < 0.35 时，默认降为 🟡「结论支持未核」，不混进证据；`--strict-support` 则直接拒。实测 Q3a（真引用 + “与人类相似”的更强结论）从 ✅ 降为 🟡，`--strict-support` exit 2。
- 这只是提醒，不是 NLI。Q2「一个 OLMo checkpoint → 全称后训练导致坍缩」仍会过；要抓它得另做蕴含评估，不能拿 61.7% 的 NLI 当硬闸。

边界：不做完整语义等价判定；不改检索算法；`trust` 继承证据闸的域名分级，低信任片段只能当线索。

### 3.16 语义蕴含审计（`entail_gate.py`）

`rag` 证明 quote 是原文，`entail` 判断 quote 是否真的支撑 claim。专抓两类：

- **范围越界**：一个 OLMo-3-7B checkpoint → “后训练导致人格坍缩”；
- **因果越界**：quote 只说 “after / associated”，claim 说 “导致 / 必然”。

```bash
python gates/cli.py entail --chunks chunks.jsonl --file draft.json
python gates/cli.py entail --chunks chunks.jsonl --file draft.json --strict
# 或挂在 rag 后
python gates/cli.py rag --chunks chunks.jsonl --file draft.json --entail
```

输出三档：ENTAILED / PARTIAL / NOT_ENTAILED，并标 `scope_overreach` / `causal_overreach`。NOT_ENTAILED 默认 exit 3（不足，不硬拦），`--strict` 才 exit 2。模型默认 `models/Qwen2.5-3B-Instruct`，CPU 4 条约 2 分钟，可 `--model` 换。

边界（2026-12-09 实测）：

- 4 条定向样本：Q2/Q3a **NOT_ENTAILED**，Q3b/Q5 **ENTAILED**。
- **两阶段复核**：第一阶段判 PARTIAL 的，再问一次“是否只是忠实翻译/复述”；6 条定向样本里 Chameleon、BFI 从 PARTIAL 升为 ENTAILED，Q2/Q3a 仍是 NOT_ENTAILED。
- 7 条真实结论：**6 ENTAILED / 1 PARTIAL / 0 NOT_ENTAILED**；剩下 1 条 PARTIAL 是真部分支持（引文只谈 low-rank bias，没提“文化对齐”）。硬误杀 0/7。
- 50 条精读 claim（44 张卡轮转，`--fast` 两阶段）：**38 ENTAILED / 7 PARTIAL / 5 NOT_ENTAILED**。按闸门合同（引文是否支撑全句）**硬误杀 0/50**；按“结论在论文里是否为真” **3/50 = 6%（95% CI 2–16%）** 属于引文不足/选错句（#09、#42、#44），不是模型把真结论判死。
- 警告误报 **6/50 = 12%**：7 条 PARTIAL 里 6 条是直译/截断/PDF 重复数字（#01、#07、#13、#19、#46、#48），1 条是真 PARTIAL（#43 把 “cosines reach 0.8” 说成“接受率 82.6%”）。
- 边界不变：NLI 总体约 61.7%，默认只当 warning；`--strict` 只适合人工校准过的小范围。
