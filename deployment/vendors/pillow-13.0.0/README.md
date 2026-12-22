# Pillow ImageMath 回移

[Agent 构建](../../../Dockerfile)仅在 Linux amd64、CPython 3.11 的 Pillow 13.0.0 上回移[上游生产修复](https://github.com/python-pillow/Pillow/commit/f1d7ae17507a9131ee5f7599dd045a6ef4d40e08)。源码包与 [uv.lock](../../../uv.lock) 同源，保留[原许可证](LICENSE)。补丁只涉及上游的 ImageMath 扩展。其他编解码器仍取自锁定的 wheel。

从锁定的 [13.0.0 源码包](https://pypi.org/project/pillow/13.0.0/#files) 提取 src/libImaging/ 下这里列出的五份原版头文件和 src/_imagingmath.c。对该 C 文件应用上述上游提交中的生产差异，不带入其他主线改动。原始文件 SHA-256 为 ec159e5f604c49120db05879aecb50bf18e69a9ec71e1d765fb2315cfe5712a9。仓库仅保留已修复的 C 源码，逐文件摘要见 [Agent 审查证据](../../security/agent-pillow-imagemath-20261222-evidence.json)。

构建核对修复后的 C 文件和编译产物。安装脚本再检查旧扩展和对应的 RECORD 条目，在复制运行层前替换扩展并更新文件摘要和长度。保留真实包名、版本、完整许可证和扫描结果。单独执行 uv sync 的宿主环境仍使用原始 wheel。

复验时分别检查 Agent 与安装开发依赖后的验证镜像。在非 root 进程中核对 PIL._imagingmath 的实际加载路径、文件摘要、RECORD、许可证和图像解析结果。完整 ELF 审查必须拒绝旧扩展。升级 Pillow、CPython 或工具链时重新检查输入和输出。确认上游发行版已包含修复并通过对应验证后，再移除这一回移步骤和专用文件。
