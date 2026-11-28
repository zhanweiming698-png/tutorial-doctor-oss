# Synthetic SDK benchmark / 合成 SDK 评测

This fictional constant-only SDK has two versions, `v1.0` and `v2.0`. Eight Dev and eight Holdout tutorials pass against v1 and fail against v2. The split manifests bind version IDs, tutorial hashes, exceptions, source positions, and expected signatures.

虚构 SDK 只定义常量，包含两个版本及 8 Dev + 8 Holdout 教程。清单绑定版本、教程哈希、异常和源码证据。

`history.bundle` is a newly generated, self-contained fixture repository containing **two synthetic commits only**, with author `Synthetic Fixture <fixture@example.invalid>` and a fixed date. It contains no Tutorial-Doctor development history. The synthetic code snapshots are kept to preserve test behavior; public commit IDs and manifest hashes are newly generated.

bundle 只有两个新建虚构提交，不包含本项目开发历史。不要把这些虚构提交当作真实业务演进证据。

```sh
git clone benchmarks/fixtures/mini_pay_sdk/history.bundle ../tutorial-doctor-fixture
git -C ../tutorial-doctor-fixture log --all --oneline
git -C ../tutorial-doctor-fixture diff v1.0 v2.0 -- mini_pay_sdk.py
```

Changes cover renaming, integer cents, time units, status codes, retry defaults, feature flags, batch limits, and null sentinels. These cases are deliberately narrow and do not establish general Python repair quality. Git inspection is safe on the host; tutorial execution must go through the Docker backend.
