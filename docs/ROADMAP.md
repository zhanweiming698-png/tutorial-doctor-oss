# Roadmap / 路线图

This is a list of directions, not committed delivery dates.

以下是后续方向，不是交付承诺。

1. **Real maintenance cases:** collect naturally occurring tutorial failures and measure supported-input coverage, repair success, false repairs, and reviewer time.
   **真实维护场景：**衡量覆盖率、修复率、误修率与人工节省时间。
2. **Execution coverage:** design a safe extension for practical function-based examples before adding framework support.
   **执行覆盖：**先设计函数示例的安全边界，再考虑框架。
3. **Contract changes:** distinguish obsolete tutorial setup from obsolete assertions and route ambiguous cases to maintainers.
   **契约变更：**区分错误准备代码和过时断言，歧义交给维护者。
4. **Evidence quality:** disambiguate same-named modules and strengthen cross-block dependency analysis.
   **证据质量：**改进模块身份和跨块依赖识别。
5. **Usability:** simplify setup and review while preserving explicit remote-data permission and separate approval/application.
   **易用性：**降低配置与审阅成本，保留明确上传授权和审批边界。

Cloud execution, arbitrary hostile-code isolation, notebooks, GPU workloads, automatic PR publication, and a hosted multi-user service are not implemented.

云端执行、任意恶意代码强隔离、Notebook、GPU、自动发布 PR 和多用户托管服务均未实现。
