# Pillow ImageMath 回移

在 [Pillow 13.0.0 官方源码](https://files.pythonhosted.org/packages/ce/a4/9cc30690a394a8305e8be4c9036aa16d0dfddadd09079860b582f562496d/pillow-13.0.0.tar.gz) 的 ImageMath 扩展上应用[上游生产修复](https://github.com/python-pillow/Pillow/commit/f1d7ae17507a9131ee5f7599dd045a6ef4d40e08)。原源码包摘要为 `sha256:cdcd1ba258178f7356d74170c9a81ba4eab6a5d55748bc402a5a2a6fe6be3510`。保留[上游许可证](LICENSE)，五个编译头文件与该版本一致。

## 构建与核验

仓内的 `pillow-13.0.0.tar.gz` 是 uv 使用的构建配方。它包含可审查的后端、源码、许可和输入清单，与上游完整源码包用途不同。安装时需要 C 编译器、对应 Python 的开发文件，以及当前平台的官方 wheel。见[宿主机要求](../../../docs/source-release.md#原生依赖)。

[构建后端](build.py)根据解释器和平台在[清单](wheels.json)中选择由原锁固定的官方 wheel，按 URL 和 SHA-256 作为隔离构建输入。只编译 `_imagingmath`，保留原来的编解码器、许可和包版本，标记 `Build: 1dr` 并重建 `RECORD`。安装目标限本机和项目镜像，不发布单独的重打包 wheel。Linux amd64 Agent 额外校验 CPython 3.11 扩展摘要和完整原生清单。保留所有原始扫描结果。

维护时从仓库根执行 `python deployment/vendors/pillow-13.0.0/pack.py` 生成归档，再运行 `uv lock`，复核源码、平台输入和锁差异。用 `uv sync --frozen --all-groups` 验证新装和从原始 wheel 换源。运行 `uv run --frozen pytest -q tests/test_pillow_distribution.py tests/documents/test_image_attachments.py tests/documents/test_document_security.py`，并重验生产和验证镜像。新上游发行版可用并确认包含修复后，恢复官方依赖来源，移除本目录及相应构建步骤，重新审核。
