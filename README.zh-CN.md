# Tutorial-Doctor

**发现 Markdown 中失效的 Python 示例，生成最小补丁，经真实执行验证后交由维护者审批。**

[English](README.md) · [使用说明](docs/USAGE.md) · [架构](docs/ARCHITECTURE.md) · [贡献指南](CONTRIBUTING.md)

Tutorial-Doctor 是面向简单、受控 Python 教程的实验性命令行工具，结合源码检索、可选 AI 建议、确定性门禁、真实 Docker 重跑和持久化人工审批。

**0.1.0 是受限原型，不是通用 Python 执行器，也不是全自动文档维护服务。** 当前只支持较小的 Python 语法子集，普通函数调用、类、包和框架应用均超出执行范围。

## 解决什么问题

源码变了，教程却没有同步更新。常量重命名、配置值变化等问题会让示例失效。本工具检查 Markdown 中可执行的代码块，寻找相关源码证据，并输出可审阅的补丁。

适用于常量导入、标量计算、断言，以及预期明确的简单示例。如果只有少量示例、也不需要修复建议，普通测试或 doctest 可能更省事。

## 核心能力

- 识别 `python` / `py` 围栏，仅替换目标代码内容，保留其他字节和原有格式。
- 在受限 Docker 环境中按顺序执行，多块之间共享标量变量。
- 使用 AST、BM25 和 Git 差异检索有界证据，无本地 embedding 或向量库。
- 默认使用离线 mock；显式选择时可调用 DeepSeek。
- 拒绝删除断言、已列出的断言弱化、危险调用等候选行为。
- 每个作业最多两个候选；通过门禁后从第一块开始完整重跑。
- 输出标准补丁和离线 HTML 报告，等待人工审批。
- 审批与写回分离，以文档、仓库和补丁哈希绑定，执行原子写回。
- 保存跨进程恢复状态和追加式费用账本。

```mermaid
flowchart LR
    A[Markdown] --> B[Docker 基线检测]
    B -->|通过| C[结束：零模型请求]
    B -->|教程报错| D[检索证据]
    D --> E[生成补丁建议]
    E --> F[确定性门禁]
    F --> G[干净 Docker 完整重跑]
    G -->|通过| H[人工审批]
    H --> I[独立原子写回]
```

## 快速开始

需要 **Python 3.12**、Git、[uv](https://docs.astral.sh/uv/) 和已启动的 **Docker Linux 容器引擎**。Windows 可使用 Docker Desktop 的 Linux 引擎。首次安装依赖和获取基础镜像需要网络；教程执行期间断网。

```sh
git clone https://github.com/zhanweiming698-png/tutorial-doctor-oss.git
cd tutorial-doctor-oss
uv sync --locked --group dev
docker build --network none -t tutorial-doctor-s03:restricted docker
uv run --locked tutorial-doctor doctor
```

基础镜像未缓存时，Docker 需要先下载它。`--network none` 限制构建步骤的网络，不代表首次拉取镜像无需联网。

### Windows 无密钥演示

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/demo_s09.ps1
```

脚本在临时目录创建示例仓库，检测失败教程，提供 mock 候选，经真实 Docker 验证后显式批准、应用、复检，再反向恢复原文。**不调用模型 API。** 输出中会显示临时产物位置，便于检查。

### Linux、macOS、Windows 手动演示

仓库附带的示例故意写成 `value = 1` 与 `assert value == 2`。在仓库根目录执行：

```sh
uv run --locked tutorial-doctor check examples/tutorial.md --repo .
uv run --locked tutorial-doctor heal examples/tutorial.md --repo . --model mock --mock-response examples/mock-response.json --state-dir ../tutorial-doctor-demo-state
```

预期退出码分别是 **1**（教程失败）和 **3**（候选已验证、等待审批），并非安装失败。查看 JSON 中的 `job_id` 和 `artifacts`，然后按[使用说明](docs/USAGE.md)审阅、审批和应用。`heal` 不修改原文。

## 支持范围

| 支持 | 暂不支持 |
|---|---|
| UTF-8 Markdown，最多 1 MiB / 20 个执行块 | Notebook 和其他语言 |
| 标量、单名称赋值、算术、比较 | 列表、字典、属性访问、任意函数调用 |
| `if`、`while`、`assert`、`pass`、内建 `print` | 自定义函数、类、包导入 |
| `from module import NAME` 及别名 | 通用 SDK、FastAPI、数据库、GPU 示例 |
| 只定义标量常量的平铺模块 | 执行时联网或安装依赖 |
| 显式授权的相关前块证据 | 任意语义正确性证明、恶意代码强隔离保证 |

在 Python 围栏紧邻的上一行写 `<!-- doctor:skip -->` 可跳过该块。解析规则与执行限制见[使用说明](docs/USAGE.md)。

## AI、隐私与费用

`check` 和离线 mock 修复不调用模型。远程修复需显式指定 `--model deepseek`，并在进程环境中配置 `TUTORIAL_DOCTOR_API_KEY`；基线已经通过时仍然零请求。

默认远程请求包含失败代码块、脱敏异常摘要及候选格式说明。`--allow-source` 允许发送指定仓库相对路径中的 Python 源码证据；`--allow-preceding-blocks` 允许发送相关前置代码块。发送前会脱敏，但仍应只授权允许传给服务商的内容。请求体上限为 8192 字节。

当前网关在代码中固定服务地址、模型和保守人民币费率。全局账本的新增调用停止线为 12 元，硬上限为 15 元；这是账本累计额度，不是月费。未知用量保留预留。付费前请核对模型可用性与最新费率，未实现的环境变量不会改变这些设置。详见[安全说明](SECURITY.md)和[使用说明](docs/USAGE.md)。

## 效果与局限

此前内部冻结的 16 篇合成漂移样本中，单轮修复和最多两轮修复的成功数均为 **2/16**。这是狭窄场景下的历史结果，不代表普遍成功率。公开版测试夹具重新生成了虚构 Git 元数据，不包含私人日志或原开发历史；本次公开快照尚未重新认证付费模型效果。

当前优势是验证、审批与恢复流程；主要短板是语法覆盖窄、修复成功率有限，以及旧断言是否应该更新仍需维护者判断。有限规则通过不等于语义正确性证明。

公开副本的检查记录见[发布验证](docs/VALIDATION.md)，后续方向见[路线图](docs/ROADMAP.md)。

## 本地开发

```sh
python scripts/check_docs.py
uv run --locked pytest -q -m "not docker and not live_llm"
uv run --locked ruff check .
uv run --locked mypy src
uv run --locked pytest -q -m docker
```

Docker 测试必须串行，不使用并行 pytest worker。CI 不需要 API 密钥，运行确定性检查和真实 Docker 测试。测试 bundle 只有重新构造的两个虚构 SDK 版本，不是本项目开发提交历史。

## 许可证

[MIT](LICENSE)。依赖和 Docker 基础镜像仍遵循各自许可证，见[第三方说明](THIRD_PARTY_NOTICES.md)。
