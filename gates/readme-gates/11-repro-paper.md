# 11–12 复现命令、如果要写论文

> [← 返回闸门体系索引](../README-gates.md)

## 11. 复现命令

```bash
PY=~/.workbuddy/binaries/python/envs/train-gpu/Scripts/python.exe   # 需要 torch 的用它
PY2=python                                                          # 纯规则跑这个就够

# 0) 每次会话先自检（24 项）
$PY2 gates/cli.py selftest

# 1) 资料入口：检索 → 下载 → 清洗 → 产线 → 凭证 → 准入 → 总闸 → 答案闸
$PY2 gates/cli.py search --query "persona drift" --candidates cand.json --top 20
$PY2 gates/download_gate.py fetch <url>                 # ALLOW / ASK / BLOCK
$PY2 gates/cli.py sanitize <file>
$PY2 gates/cli.py pipeline 2611.10628
$PY2 gates/cli.py status
$PY2 gates/cli.py deepread --card research/paper_cards/AUD-2611.10628.md
$PY2 gates/cli.py ready research/paper_cards/AUD-2611.10628.md
$PY2 gates/cli.py check --card research/paper_cards/AUD-2611.10628.md --use "……"
$PY2 gates/cli.py answer --file draft.json

# 2) 纠偏（线索，不阻塞）
$PY2 gates/cli.py council prepare --file stmt.json --card research/paper_cards/AUD-XXXX.md
$PY2 gates/cli.py council verify  --file challenge.json
$PY2 gates/cli.py council drift   --goal "……" --current "……"
$PY2 gates/cli.py council audit   --file metrics.json
$PY2 gates/cli.py council explore --file stmt.json --out cands.json
$PY2 gates/cli.py council explore --candidates cands.json --scores scores.json
$PY2 gates/cli.py oppose --claim "……" --seed 7

# 3) 其他入口
$PY2 gates/cli.py evidence --claims research/claims_1115.json
$PY2 gates/cli.py arith research/evidence/<卡名>-values.json
$PY2 gates/cli.py premise --file research/premises/main.json
$PY2 gates/cli.py preflight --slug <实验名>
$PY2 gates/cli.py msg audit doc.md
$PY2 gates/cli.py model check --model <name>
$PY2 gates/cli.py policy

# 4) L4 量具：没有 cli.py 子命令，可直接跑；
#    但回复里必须附命令与真实输出，不得拿文档数字代替
$PY2 gates/evidence/tau_baseline.py --selftest      # 6/6
$PY2 gates/evidence/tau_baseline.py                 # 分四支减 τ
$PY2 gates/evidence/gate_eval_large.py              # 547 例
$PY2 gates/evidence/neg_label_diag.py               # 标签失效 vs 真漏拦
$PY2 gates/evidence/polarity_probe.py               # P6 证伪
$PY2 gates/evidence/p7_symmetry.py                  # 反转/同义对称检验
$PY2 gates/evidence/p7_robust.py                    # 字面相似度旋钮
$PY  gates/evidence/holdout_direction.py --scorer embed   # 独立集
$PY  gates/evidence/nli_probe.py                    # NLI 探路
$PY2 gates/evidence/probe_diversity.py --selftest   # 探针独立性量具（8/8）
$PY2 gates/evidence/probe_diversity.py --input <判决.json>  # Q / 有效维度 / 冗余效率
```

---

## 12. 如果要写论文，能写什么（我的判断，标注为意见）

**能立住的贡献**（有数据、可复现、结论是负的也成立）

1. **一个"判据自己也要被验证"的框架**：τ 基线 + 三态判决 + 负控制 + 标签失效诊断。
   重点不是工具，是**这套检查顺序**：先查量具 → 再谈判据 → 再报 τ。
   这条是通用的，不限于本仓库。
2. **规则闸门的能力边界有具体数字**：字面材料 100%，人手写材料接近随机（56.7%），
   句向量对方向不可区分（+0.009）。这是一条**可量化的负结果**。
3. **一个可复现的对照**：同一个任务、同一批材料，规则法 4.3% / 0.5B 判据坍缩 /
   3B 61.7%（一对全对）。它说明的是**"判据形式 vs 模型规模"的交互**，不是"哪个模型好"。
4. **一个反例家族**：P6 那种"把先验当检测"的判据。这个概念可以用在任何
   "自建评估"的场合，不限于本仓库。

**不能写的**

- ❌ "我们的闸门准确率 99.6%"——材料太容易，三支负例全 100%，没有信息量
- ❌ "语义匹配优于字面匹配"——在我们的材料上它只解决改写的定位，不解决方向，且阈值未校准
- ❌ "NLI 解决了方向问题"——3B 在独立测试集上是 29/47 = 61.7%，每三对错一对

**最诚实的题目可能是**：
> *"在没有审稿人的条件下，如何知道自己错了——一个单人研究者的可执行自检框架及其失效边界"*

这个题目的好处是：**负结果也是结果**，而且负结果（56.7%、+0.009、1/15）比正结果更硬。
