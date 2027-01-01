# 3.10–3.13 答案闸与群体纠偏

> [← 返回闸门体系索引](../README-gates.md)

### 3.10 答案闸（`answer_gate.py`，2026-12-06）

`ready` 拦的是「拿卡去 check」；模型仍可以直接读全文、手写一段看起来像引用的话。答案闸把**输出**卡住：结论先写成 claims JSON，逐条核对「卡片有凭证 → 引用确实在凭证里 → 数字在引用里」，全部通过才渲染 Markdown。

```bash
python gates/cli.py answer --file draft.json
```

draft 里每条：`text`（结论）、`card`（卡片路径）、`quote`（逐字引用，≥30 字）、`numbers`（可选）、`level`（可选）。两档：

- `level: evidence`（默认）：硬校验「卡片有凭证 → 引用在凭证里 → 数字在引用里」，不过就不渲染。
- `level: lead`：探索/假设/线索，不要求凭证和引用，渲染成「🟡 未核」，**不阻塞思考**。

退出码 0 才可用它渲染的文本；2 只打印拒绝原因，不渲染正文。这是边界不是锁：它只约束「把外部内容当结论」，不约束推理、假设、类比和方向判断。

2026-12-09：可加 `--entail` 再接 §3.16 的语义蕴含审计，抓「引文是真的、但结论被放大/因果化」。默认 `NOT_ENTAILED` 返回 3（warning），`--strict-entail` 才返回 2；不加时答案闸仍是纯逐字核验。

渲染结果就是**唯一版本**（元规则 10）：用户看到的这段，也是进模型上下文的那段；不许另写一版"给人看的简版"。

凭证还可带两类字段：

- `tables`：表行逐字引用；展示一律用 `quote` 原文（旧的 `render` 字段已停用，避免出现原文里没有的数字）。
- `caveats`：该卡的已知反例/口径提醒；渲染时以 ⚠️ 附在引用旁，不拦截。

另外，`check` 对「全面/所有/SOTA/最优/最好/最低/最高」这类概括，如果台账里有同指标 `best` 反例（`expect_violation` 命中），或探针只有单一维度背书（8 条里 75% 指向无关），会降为 `🟡 需复核`（退出码 3）；窄断言（如「中文 WER 0.065」）不受影响。

### 3.11 群体智能挑战卡（`council.py`，线索不阻塞）

一个人研究最大的风险不是算错，是问题本身偏了。`council` 是闸门的「纠偏延伸」，不判真伪，只做三件确定性的事：

1. **主线偏离步长**：当前问题 vs 原目标的 Jaccard 距离，0–1；<0.35 低、0.35–0.6 中、>0.6 高，并列出新增词与范围词（所有/全面/通用/多语言…）。
2. **过拟合风险**：概括断言 + 独立证据 <3、单一来源、单一 benchmark、假设 ≥5、连续失败 ≥3。
3. **强制五视角**：领域外行、方法学家、反方审稿人、复现者、落地工程师；每个都必须写反对意见、替代解释、最便宜测试、含数字的杀死标准。

```bash
python gates/cli.py council prepare --file stmt.json --out challenge.md
python gates/cli.py council prepare --file stmt.json --card research/paper_cards/AUD-XXXX.md
python gates/cli.py council verify  --file challenge.json
python gates/cli.py council drift   --goal "..." --current "..."
python gates/cli.py council audit   --file metrics.json
```

传 `--card` 时，会读卡片的 §5 技术方案与 §8 局限，在「方法学家」下生成 3 条针对性方法替代（抽样/模型/基准/外部效度/标注/判官/延迟/数值/随机性/识别）+ 1 条最便宜测试；不传则仍是通用模板。它是关键词触发的脚手架，不是语义理解，可能漏掉最重要的那条。

`audit` 只做确定性体检，不阻塞：人格反对率/认错率/迁移分/校准误差、同一术语的多个定义（概念漂移）、读前预期是否少于 3 条或全部 match、停止规则是否缺数字阈值；新增判官 held-out（调参集 vs 评估集落差 >10%、held-out 一致率 <60%、样本 <30）、rubric dropout 的 top2 稳定性（<3 次或平均重叠 <0.5）、多宇宙规格台账（单规格、>20 条未预注册、重复规格、缺 choice/rationale 都提醒）。它输出 🟡 提醒，不产出证据。

边界：输出一律 🟡 线索，不是证据；不阻塞探索。`verify` 不过只意味着「不许把该结论写成已定/可信」，不意味着不能继续想。它纠的是问题框架与过拟合，不替代 `check` / `answer`。

### 3.12 常驻反对票（`opposition.py`）

`check` 在每条结论后默认附 3 条反对意见；也可单独跑：

```bash
python gates/cli.py oppose --claim "Focus 在所有模型和下游任务上都零退化"
python gates/cli.py oppose --claim "..." --rotate week   # 按周轮换模板
python gates/cli.py oppose --claim "..." --seed 7        # 固定复现
```

固定先给「替代解释 + 反事实」，再按断言特征补一条：数字→测量、概括→范围、因果→识别、引用→溯源。模板池按天/周轮换，避免看久了脱敏；`--seed` 可复现某一次。它**不预测对错、不求准确率、不阻塞、不改退出码**；每条必须回应，答不上来的标 🟡 未核。价值在回应过程，不在反对票本身正确。

### 3.13 群体启发候选池（`council explore`）

不是 PSO/遗传算法，而是**一轮结构化多样性 + 显式选择**：

```bash
python gates/cli.py council explore --file stmt.json --out cands.json
python gates/cli.py council explore --candidates cands.json --scores scores.json
```

1. 生成 7 个方法家族 × 2 档（保守/探索）= 14 个候选：实证 / 因果 / 仿真 / 消融 / 复现 / 对抗 / **零假设**，每个配「最便宜测试 + 杀死标准」。
2. 先填 6 维评分（可证伪 / 成本 / 数据 / 信息 / 风险 / 多样性，0–1），再排序，避免事后合理化。
3. 先按族留最优（7 族存档），再用相似度惩罚选 top2 + 1 个野卡；**零假设即使没入选也强制保留一格**，因为 LLM 不主动提“没有效应”。
4. 加 `--drop-rubric` 会再做 6 次“丢一个维度”的排序，输出 `rubric_stability.runs`，可直接贴进 `council audit`；top2 平均重叠 <0.5 就报“评分表过拟合”。
5. 输出一律 🟡 线索；用前先跑最便宜测试。**不迭代、不自动选优。**
6. 对抗族可传 `adversarial_grid`（`risk_types × styles`），按新增覆盖格计分，不按样本数；覆盖网格会显示在候选池末尾。

没有可靠目标函数时，不要做多轮群体优化：评分标准本身会漂移，优化器只会找到“最会拿分”的题目。
