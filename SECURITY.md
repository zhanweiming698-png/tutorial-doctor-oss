# Security / 安全说明

This experimental tool is intended for trusted maintainers working with possibly broken examples. It does not promise safe execution of arbitrary malicious tutorials.

本工具面向受信任维护者提供的可能错误示例，不承诺对任意恶意教程的强安全执行。

## Execution boundary / 执行边界

- Tutorial code runs only in Docker, through a restricted AST interpreter. There is no host-execution fallback.
- One tool container at a time; non-root user; no network; read-only root and repository; 256 MiB memory limit; bounded CPU, processes, output, and temporary storage; 20-second overall timeout.
- An unavailable engine/image or unsupported syntax is an execution/environment failure, not something the model is allowed to fix by changing the environment.
- The model proposes block replacements only. Gates and a clean Docker rerun determine eligibility for human approval; approval and application remain separate.
- Repository text, code comments, retrieved evidence, and model responses are data, not authorization.

教程只在 Docker 的受限解释器中执行。模型没有工具权限，也不能修改裁判、预算或审批条件。容器限制不等于消除了内核、镜像或解释器漏洞。

## Data and credentials / 数据与凭据

Remote repair sends the failing block and redacted diagnostics to the configured provider. Additional source and preceding blocks require explicit flags. Redaction is a best-effort safeguard, not a guarantee that arbitrary personal data can be recognized. Do not authorize confidential content you cannot share.

远程修复会发送失败代码块及脱敏摘要，额外源码和前置块需显式授权。脱敏无法保证识别所有个人或机密信息，请自行确认上传范围。

Keep API keys in process environment variables, never in committed files. `.env` files are not automatically loaded. Keep state directories, checkpoints, cost ledgers, and generated reports outside tracked source. Reports may include source snippets and should be reviewed before sharing.

## Reporting / 报告问题

For ordinary bugs, open an issue with a minimal synthetic reproduction. Do not include credentials, private source, or raw sensitive logs. For a security issue, use the repository's private vulnerability reporting interface if available; otherwise open a content-free request for a private reporting channel before sharing details.

普通问题请提交最小合成复现。安全问题优先使用 GitHub 私密漏洞报告；若未启用，先请求私密渠道，不在公开 issue 中粘贴漏洞细节或敏感资料。
