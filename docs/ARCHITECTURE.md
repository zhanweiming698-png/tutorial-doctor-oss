# Architecture / 架构

The dependency direction is `cli → graph → domain modules`. The CLI presents structured results; the graph owns workflow decisions; domain modules implement parsing, execution, retrieval, patch gates, model access, and reporting.

依赖方向为 CLI → 工作流 → 领域模块。模型只生成候选，不能决定审批或获得工具权限。

| Module | Responsibility / 职责 |
|---|---|
| `markdown.py` | UTF-8 byte positions, fences, selective replacement / 字节定位和无损切片 |
| `sandbox.py`, `sandbox_protocol.py` | Docker lifecycle and ordered result validation / 容器生命周期及结果协议 |
| `docker/restricted.py`, `docker/runner.py` | Restricted AST interpreter and trusted output / 受限解释器与可信输出 |
| `retrieval.py` | Bounded AST/BM25/Git evidence and preceding definitions / 有界检索及前置定义 |
| `anti_cheat.py` | Deterministic finite patch rules / 确定性有限门禁 |
| `llm.py` | Structured candidates, remote gateway, ledger / 候选、网关和费用账本 |
| `graph.py`, `binding.py` | Two-attempt loop, checkpoints, approval, atomic apply / 有限闭环、审批和原子应用 |
| `reporting.py` | Escaped offline HTML and standard patch / 转义报告和标准补丁 |
| `evals.py` | Frozen synthetic benchmark collection / 冻结合成评测 |

## Workflow / 工作流

1. Parse bounded input and take a repository/document snapshot.
2. Run the baseline in Docker. Healthy tutorials stop without a model request; environment failures terminate with diagnostics.
3. Retrieve bounded evidence, propose one candidate, and enforce patch gates.
4. Run every executable block again from the start in a clean container. Allow at most two candidate attempts, including rejected ones.
5. Save immutable review artifacts and pause in a persistent checkpoint.
6. Record the human decision. An independent apply step rechecks bindings and atomically replaces the document.

基线通过即结束；模型候选必须通过门禁及完整重跑。人工审批后仍需独立写回，并重新校验输入快照。崩溃恢复不应重新请求模型或重复扣费。

## Boundaries / 边界

Runtime state and the global paid ledger are local, separate from review artifacts. Approval is tied to content hashes. Repository-wide snapshot checks can reject application after unrelated file changes; there is no guarantee against arbitrary concurrent external editors.

The sandbox permits only the documented language subset. The 256 MiB container limit is separate from host CLI memory and Docker Desktop/VM overhead. AST gates detect listed patterns; they do not prove arbitrary semantic correctness. Source evidence linked by module filename may be ambiguous for same-named modules in different packages; package-level expansion needs new tests and a stronger identity model.

受限语法、可信镜像和 Docker 共同构成当前边界。扩展函数、包、框架支持必须重新评估协议、身份关联、安全与资源验收。
