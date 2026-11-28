# Contributing / 贡献指南

Contributions that improve supported-syntax diagnostics, repair quality, reproducibility, and documentation are welcome. Discuss execution-language expansion before implementing it: changing that boundary requires revisiting the threat model and tests.

欢迎改进语法诊断、修复质量、可复现性和文档。扩展执行语法会影响安全边界，请先讨论设计和测试。

1. Use Python 3.12 and `uv sync --locked --group dev`.
2. Keep changes focused; describe the problem, expected behavior, and reproduction.
3. Preserve regression assertions. Explain changes to fixtures and expected digests.
4. Run `python scripts/check_docs.py`, the quick tests, `ruff check .`, `mypy src`, and `uv lock --check`.
5. For sandbox, graph, fixture, or approval changes, build the pinned image and run `pytest -q -m docker` serially. Never execute tutorial snippets on the host.
6. Record unrun checks explicitly. Do not call a paid model without explicit authorization and a valid budget.
7. Submit a pull request with the affected scope and actual verification results. Do not include secrets, state, private logs, or third-party source without redistribution rights.

保持单一目标，保留失败回归用例，如实说明已运行和未运行的检查。不要通过删断言、放宽门禁或过度 mock 换取测试通过。贡献代码应允许按本项目 MIT 许可证分发。
