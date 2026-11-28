# Third-party notices / 第三方说明

The MIT license applies to this project's original code, documentation, and synthetic fixtures. It does not relicense third-party packages or Docker images.

本项目的原创代码、文档及合成夹具采用 MIT；第三方包和 Docker 镜像仍适用其各自的许可证。

- Python dependencies are declared in `pyproject.toml` and resolved in `uv.lock`; their source distributions and wheels carry their own license notices. No installed dependency tree is vendored here.
- The Dockerfile uses the official Python slim image, pinned by digest. Python and the underlying distribution components retain their upstream licenses.
- The miniature payment SDK is a synthetic test fixture, not a third-party SDK. Its bundle contains only newly constructed fixture commits authored as `Synthetic Fixture <fixture@example.invalid>`.
- Cross-block fixtures contain synthetic constants and invented text. Business-project excerpts, private reports, credentials, state databases, and original development Git history are excluded from this distribution.
- DeepSeek is an optional external service. Its terms, data handling, model availability, and charges are separate from this software's license. This project is not affiliated with the provider.

发布容器或打包第三方依赖时，请同时遵循并保留这些组件的许可证要求。源码仓库中的锁文件不是完整的第三方许可证清单。
