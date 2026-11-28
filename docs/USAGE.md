# Usage / 使用说明

Install and build the image using [README](../README.md) or [中文说明](../README.zh-CN.md). Run commands from the public repository root. All tutorial execution requires Docker; mock mode replaces only the model.

先按 README 安装并构建镜像。mock 只替代模型，教程仍由真实 Docker 执行。

## Check / 检测

```sh
uv run --locked tutorial-doctor doctor
uv run --locked tutorial-doctor check examples/tutorial.md --repo .
```

`doctor` checks prerequisites. `check` executes eligible blocks without remote requests or modifying the tutorial. The deliberately broken example exits 1. Unsupported syntax returns a diagnostic and exit 2.

`doctor` 检查环境；`check` 只检测，不上传、不写回。示例故意失败，预期退出 1；不支持的语法返回诊断和退出 2。

## Propose, review, approve, apply / 建议、审阅、审批、写回

```sh
uv run --locked tutorial-doctor heal examples/tutorial.md --repo . --model mock --mock-response examples/mock-response.json --state-dir ../tutorial-doctor-demo-state
```

Exit 3 means the candidate passed the gates and full Docker rerun and is waiting for review. Read `job_id` and `artifacts` from the JSON. Replace `JOB_ID` below with that value; do not type the literal placeholder.

退出 3 表示候选验证通过、等待审批。从输出取得 `job_id`，替换下方的 `JOB_ID`。打开 `artifacts` 中的 `report.html` 并查看补丁。

```sh
uv run --locked tutorial-doctor diff JOB_ID --state-dir ../tutorial-doctor-demo-state
uv run --locked tutorial-doctor approve JOB_ID --accept --state-dir ../tutorial-doctor-demo-state
uv run --locked tutorial-doctor apply JOB_ID --state-dir ../tutorial-doctor-demo-state
uv run --locked tutorial-doctor check examples/tutorial.md --repo .
```

Approval does not write the file; `apply` does. Do not change the document or repository between proposing and applying: changed snapshots are rejected. To reject instead, use `approve JOB_ID --reject`; the document remains untouched. Reapplying an already applied job is idempotent.

审批本身不写文件，`apply` 才会写回。生成候选后不要改动仓库或教程，否则哈希绑定会拒绝应用。也可用 `--reject` 拒绝。已应用作业重复应用不会重复修改。

To undo the demo, review the generated `fix.patch`, then run `git apply --reverse --check PATH_TO_FIX_PATCH` followed by `git apply --reverse PATH_TO_FIX_PATCH` from the target repository. Do not reverse a patch over unrelated edits without checking it first.

演示回退可先检查反向补丁，再执行反向应用；不要覆盖其他改动。Windows 自动演示已包含哈希核对和回退。

## Optional remote repair / 可选远程修复

Configure `TUTORIAL_DOCTOR_API_KEY` in your process environment through your preferred secret manager. The program does not load `.env` automatically. Do not paste keys into issues, scripts, or committed files.

将密钥配置到进程环境，不要写入仓库。以下命令会在确需候选时向 DeepSeek 发送失败块和脱敏诊断，可能产生费用：

```sh
uv run --locked tutorial-doctor heal examples/tutorial.md --repo . --model deepseek --state-dir ../tutorial-doctor-live-state
```

Additional flags:

| Flag | Meaning / 含义 |
|---|---|
| `--allow-source path/to/module.py` | Permit evidence from this repository-relative file; repeat per file / 允许指定文件的源码证据，可重复 |
| `--allow-preceding-blocks` | Permit related earlier blocks in this tutorial / 允许相关前置代码块 |

Only pass flags for content you are authorized to transmit. The current gateway uses `https://api.deepseek.com/chat/completions`, model `deepseek-flash`, and fixed conservative rates of CNY 2 / million input tokens and CNY 8 / million output tokens. These are implementation assumptions dated 2026-11-26, not a promise of current provider pricing. Review `src/tutorial_doctor/llm.py` and provider documentation before paid use.

当前费率和模型是代码中的固定假设，不保证持续有效。修改未实现的 `BASE_URL`、`BUDGET_CNY` 等环境变量不会改变行为。

Paid usage is stored in a global ledger, independent of job-state directories. On Windows it uses the local application-data directory; on other platforms it uses the XDG state directory or the implementation's home-directory fallback. Changing `--state-dir` does not reset the paid budget. Unknown requests remain reserved; do not delete the ledger to bypass limits or assume transport errors cost zero.

付费账本独立于作业目录。更换状态目录不会重置预算；网络失败的未知费用保留预留，不能按零费用处理。当前累计停止线为 12 元、硬上限为 15 元。

## Parsing and execution / 解析与执行

- UTF-8 `.md`, maximum 1 MiB and 20 executable blocks. Only explicit `python` / `py` fences execute.
- `<!-- doctor:skip -->` on the immediately preceding line skips a block.
- Blocks share a scalar namespace and stop at the first error. Timeout is 20 seconds overall; output is capped at 64 KiB per block/channel.
- Flat scalar-constant modules are resolved under `src/` then the repository root. Module files are capped at 256 KiB; unsafe paths and unsupported syntax are rejected.
- Supported statements are single-name assignment, `if`, `while`, `assert`, `pass`, expressions, `print`, and restricted `from` imports. Scalars are strings, integers, floats, booleans, and `None`.
- Functions, packages, general calls, collection literals, attribute access, external services, and runtime package installation are outside scope.

这些是受限解释器的契约，不是完整 CPython 兼容承诺。对超范围输入返回错误是预期行为。

## Exit codes / 退出码

| Code | Meaning / 含义 |
|---|---|
| 0 | Success / 成功 |
| 1 | Tutorial failure, timeout/OOM, or exhausted repair / 教程失败或修复耗尽 |
| 2 | Input/environment/protocol error, or intentionally unverified eval / 输入、环境、协议错误或未验证评测 |
| 3 | Candidate waiting for approval / 候选等待审批 |
| 4 | Rejected or unauthorized operation / 拒绝或未授权操作 |
| 5 | Budget failure / 预算失败 |

## Benchmark / 评测

```sh
uv run --locked tutorial-doctor eval --split dev --mock-comparison
uv run --locked tutorial-doctor eval --split holdout --mock-comparison
```

These use real Docker with fixed mock candidates and make no model requests. The current `eval` command intentionally returns exit 2 and `unverified`: it does not certify all quality metrics. Inspect per-sample outcomes instead of treating the exit code as a successful product benchmark. Paid evaluation is separate and is not needed for setup or CI.

以上命令验证编排与固定候选，不代表真实模型能力。当前 eval 总体标记为未验证并退出 2，应查看逐样本结果。
