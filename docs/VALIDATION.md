# Public snapshot validation / 公开快照验证

Date / 日期: 2026-11-28.

This export starts a new public Git history. Original development commits, private progress records, private evaluation logs, business-project excerpts, and operational state are not part of the public repository.

本次发布重新建立公开 Git 历史，不包含原开发提交、私人进度记录、私有评测日志、业务摘录或运行状态。

## Export changes / 导出调整

- Runtime code is preserved except for frozen benchmark digests needed by newly generated synthetic fixture history.
- The SDK fixture keeps the same synthetic source snapshots and 16 tutorial cases, but its two commits use an invented author and fixed date. Manifests and enforced hashes are updated together.
- Cross-block fixture text is replaced with invented text and minimal synthetic constants. The integrity assertion is updated to the new bytes; semantic and failure assertions are retained.
- Public documentation and its link checker replace private task-tracking documents. This checker verifies public links and required publication files; it does not claim private requirement traceability.
- The CI workflow retains quick, static, lock, and real Docker checks. No paid credentials are required.

调整只影响公开包装、夹具元数据和合成文本；保留回归断言与防篡改校验，不以删断言换通过。

## Verification / 验证

Environment: Windows, CPython 3.12.10, Docker Linux engine 29.9.2, isolated project virtual environment. Commands were run against the public export, not the original workspace.

环境：Windows、CPython 3.12.10、Docker Linux 29.9.2、公开副本独立虚拟环境。以下结果来自本次公开副本。

| Check / 检查 | Result / 结果 |
|---|---|
| `uv sync --locked --group dev` | PASS, fresh project virtual environment / 新建项目虚拟环境安装通过 |
| `python scripts/check_docs.py` | PASS, 10 public documents and local links / 10 份文档及本地链接通过 |
| `uv run --locked pytest -q -m "not docker and not live_llm"` | 157 passed, 1 existing Windows skip; 79.48 s / 157 通过、1 项既有 Windows 跳过 |
| `uv run --locked pytest -q -m docker` | 43 passed; 341.54 s / 43 项真实 Docker 测试通过 |
| `uv run --locked ruff check .` | PASS |
| `uv run --locked mypy src` | PASS, 13 source files |
| `uv lock --check` | PASS |
| `docker build --network none -t tutorial-doctor-s03:restricted docker` | PASS, pinned base image cached / 固定基础镜像已缓存 |
| `uv build --no-sources` | PASS, source distribution and wheel / 源码包及 wheel 构建通过 |
| `scripts/demo_s09.ps1` | PASS, expected exits 1/3/0, approval/apply/recheck/reverse and original SHA-256 restored / 完整演示及原文哈希恢复通过 |
| README manual example / README 手动示例 | PASS, complete mock approval/apply/recheck/reverse in a temporary repository with the published Git attributes; original bytes restored / 含公开行尾规则的临时仓库完整流程通过，原字节恢复 |
| Independent read-only publication review / 独立只读发布审查 | PASS, content, docs, fixture objects, integrity checks / 内容、文档、夹具对象和完整性校验通过 |
| `detect-secrets` 1.5.0, `scan --no-verify` | 24 findings, all independently matched to fixture IDs or actual artifact hashes; no credential finding / 24 处均核对为夹具版本或文件哈希，无凭据命中 |

The first quick-test run found one old fixture-commit prefix in a retrieval assertion. It was replaced with exact full IDs for the regenerated fixture; the final full run above passed. No semantic test assertion was removed. A separate scan found no private project commit references, private links, personal absolute paths, or state files in the 79 publication files. This is a bounded check, not a universal guarantee of absence of sensitive data.

首轮快速测试发现一处旧夹具提交号，现以新夹具完整哈希校验，未删除语义断言。79 个发布文件另行核查未发现原项目提交引用、私人链接、本机绝对路径或运行状态文件。扫描不等于对所有敏感信息的绝对保证。

The initial manual-example harness omitted the repository's `.gitattributes`; Windows Git reversed the patch using CRLF rather than LF. Repeating with the published attributes restored the original bytes. This was a harness omission, not a change to the application or its tests. Tool-container cleanup was checked after the Docker suite and demonstrations, with no remaining labeled containers.

首次手动示例复现遗漏 `.gitattributes`，Windows Git 回退时转换了行尾；按公开仓库的行尾规则复跑后字节一致。未修改应用或断言。Docker 套件和演示后检查无工具标签容器残留。

The initial GitHub workflow could not resolve the previous ref during the history-free snapshot upload. The whitespace step now checks the entire tree against an empty tree when the event's old commit is unavailable. Existing reachable bases still use the original diff check; whitespace validation is retained.

首次无历史快照上传使 CI 事件中的旧提交不在新历史中，空白检查无法解析它。现对缺失旧提交使用空树检查全部文件，正常可达基线仍检查对应 diff，未移除空白校验。

Live model requests for this export: **0**. Paid-model quality, resource benchmarks, and a cold network image download were not re-run. Public Linux CI runs the checked-in workflow on push; consult [Actions](https://github.com/zhanweiming698-png/tutorial-doctor-oss/actions) for its independent result.

本次模型请求 **0**。未重跑付费效果、资源基准和冷网络镜像下载。Linux CI 结果以 Actions 为准。

## Historical effectiveness / 历史效果

Internal evaluation of the original 16 synthetic cases reported 2/16 successes in each of the one-shot and two-attempt arms. Private raw records are not published and those paid runs have not been repeated for this export. This is context, not independently reproducible public performance certification. Deterministic fixture tests validate the public artifacts separately.

历史 2/16 只作背景，不冒充本次公开版实测，也不证明对通用教程有效。
