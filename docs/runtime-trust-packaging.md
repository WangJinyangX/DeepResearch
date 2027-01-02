# 运行时与信任数据打包

Python 镜像从签名的 CPython 3.11.18 源码构建，使用固定摘要的 Debian 13 distroless 基础镜像。构建阶段校验 SQLite 和 zlib 的 Debian 包摘要，保留包记录和动态链接。构建时将 [FTS5 补丁](../deployment/vendors/sqlite-3.55.0/fts5-production.patch) 应用到 SQLite 3.55.0，包括上游的[索引同步修订](https://github.com/sqlite/sqlite/commit/775866a8b0cc2640e487c8cea2eefb084a642273)和[排序游标修订](https://github.com/sqlite/sqlite/commit/106755d1166e88aeb9bb2e97647514871af46204)。随后应用 [SQLite 维护补丁](../deployment/vendors/sqlite-3.55.0/maintenance.patch)，逐一核对修改后的 13 个源文件，重新编译共享库并校验其 SHA-256。最终镜像用这份共享库替换发行包中的库。`uv 0.13.17` 用于应用构建和集成验证镜像。应用最终镜像不包含该工具。详见[应用配方](../backend/Dockerfile)和[运行层整理工具](../scripts/prepare_python_runtime.py)。

SQLite 维护补丁按顺序回移了[FTS5 词表](https://github.com/sqlite/sqlite/commit/932afe8238c0ff7c665c6ec16d75119a6b361a18)、[RTree](https://github.com/sqlite/sqlite/commit/ed87e3c0f2c4b880f4fdfdcef80a1e073b90d051)、[FTS3](https://github.com/sqlite/sqlite/commit/2845f9e77b8bbea9927bc3aca028824df69145ac)、[生成列](https://github.com/sqlite/sqlite/commit/318e80e8f8a1c16476597e17ad268405f91e638c)、[JSON](https://github.com/sqlite/sqlite/commit/7d7f091ddeed8278646a999fd3c3e97cd189031a)、[删除操作](https://github.com/sqlite/sqlite/commit/d2708a67f8a10270ad563b2f21933a4caf580bcb)的上游修订。FTS3 保留 3.55.0 的节点读取方式，跳过该版本没有的高度读取。生成列保留该版本的错误计数类型，不引入后续分支的子类型处理。

Agent 在 OpenSSL 3.5.10 发布源码上依次应用[锁定的修订](../deployment/vendors/agent-native-20261122/source.lock.json)。其中两项 CCM 修订有先后依赖，先应用 [9174ab1d](https://github.com/openssl/openssl/commit/9174ab1d126ac2b10b38c9ca825fa7330f4250f1)，再应用 [f89bf3e8](https://github.com/openssl/openssl/commit/f89bf3e87a0927178b054f1de40df9b84c83b2f2)。编译前校验本次四项上游修订涉及的六个源文件。运行时需分别核对系统动态库与 Python 包自带的库，不能用系统库的修订证明其他副本已更新。

Agent 和 Operator 使用预装的虚拟环境。构建时[关闭 CPython 的引导安装](https://docs.python.org/3.11/using/configure.html#cmdoption-with-ensurepip)，并从安装目录移除随附的 `ensurepip` 和 wheel 文件。签名源码包保持原样，仍含上游附带的安装包。容器中不提供 `pip`，也不支持用 `venv` 默认创建带 `pip` 的环境。更新应用依赖时须在开发环境维护 `uv.lock` 并重建镜像。

Java Backend 通过签名索引和 [APK 锁](../business-backend/runtime/wolfi-backend-packages.lock.json) 构建 Wolfi OpenJDK 21 无头运行时。JRE 的证书链接指向系统 Java 证书库，检查会核验链接、证书字节与运行时仓库公钥。镜像不带通用 Shell，健康检查使用独立 Java 探针。详见 [JVM 检查](native-jvm-security-gate.md)。

Web 由 [前端 Dockerfile](../frontend/Dockerfile) 自行构建。构建工具为固定公开 APKO v1.5.26；[包锁](../frontend/docker/wolfi-packages.lock.json) 固定 29 个 Linux/amd64 Wolfi APK 的精确版本、包摘要与来源，[受控构建脚本](../frontend/docker/wolfi_build.py) 验证官方签署索引、实际控制记录与 payload，随后在无网络的构建步骤生成和复核独立根文件系统。固定的 BusyBox 未编译 wget 或可直接复用的 HTTP 客户端；项目自有小型 Go 探针只请求本容器固定 loopback /healthz（仍实际经过 Nginx 到后端），原有 Docker 健康超时及 K8s HTTP 探针不变。探针采用现有固定官方 Go 1.27.5 构建器的纯标准库、无网编译；最终层携带实际二进制身份和原 Go 许可，最终全量扫描与真实健康验证另行执行。最终 Nginx 层只包含运行时和当前 Web 应用。实际新镜像仍须以完整 all-severity 原始扫描、真实 APK DB、镜像配置／层、健康检查和部署验收证明；这些构建规则不意味着尚未检查的正式版本已发布。

## MinIO 和 Milvus 的健康检查

[MinIO 配方](../deployment/docker/Dockerfile.minio-alpine-20261121)在固定摘要的 Alpine 3.24.4 上编译静态 curl 8.24.0。[构建脚本](../scripts/build_minio_alpine_20261121.py)校验源码、签名和构建包摘要。Milvus Noble 从 MinIO 复制同一个健康检查客户端。更新 Alpine 或静态库后，即便 curl 版本和文件大小都没变，也须重新核对两个镜像中的可执行文件、构建包清单及健康检查。

[共享客户端记录](../deployment/security/milvus-noble-20261230-shared-curl-identity.json)保留原构建及扫描摘要。[构建输入更新](../deployment/security/milvus-noble-20270102-shared-curl-inputs.json)将构建环境的 sqlite-libs 从 3.54.1-r1 更新到 3.54.1-r2。隔离构建的 curl 可执行文件摘要相同，构建包清单和 APK 校验清单已变化。MinIO 与 Milvus 均需核对最终镜像内的客户端、许可证目录和实际健康检查，分别执行完整扫描。

MinIO 和 Grafana 复用[同一构建阶段](../deployment/docker/Dockerfile.minio-alpine-20261121)及[补丁](../deployment/vendors/minio/busybox-wget.patch)，关闭 BusyBox wget 的网址认证和 FTP，保留普通 HTTP 下载。Grafana 单独构建 `fixed-shell`，只接收校验过的二进制、对应源码和许可证，无需启动 MinIO。后端配置保持原样。两种镜像均在 `/usr/share/deepresearch/minio-busybox/` 提供对应源码、构建脚本、补丁、实际配置和许可证。更新时须重新构建，`--no-build` 会拒绝保留旧二进制或缺少对应材料的镜像。

MinIO 和 Grafana 的 APK 数据库仍列出 `busybox` 和 `busybox-binsh` 1.37.0-r35。Grype 对两包各报一次 [CVE-2026-157324](https://www.cve.org/CVERecord?id=CVE-2026-157324) 和 [CVE-2026-157325](https://www.cve.org/CVERecord?id=CVE-2026-157325)。[MinIO 检查](../scripts/check_minio_alpine_20261121.py)和 [Grafana 检查](../scripts/check_grafana_20261211.py)分别保留四条原始匹配，核对实际二进制和配置摘要、对应源码、applet 链接及完整报告。此构建没有编入 httpd，也没有编入 wget 的 URL 认证和 FTP 功能。只有这些条件与审核结果完全一致时，才将四条匹配判为不适用于对应的最终镜像。原始 Alpine 和其他镜像须单独评估。

## CA与时区

应用和 etcd 各自在构建配方中校验包摘要。[信任数据工具](../scripts/prepare_runtime_trust.py)核对包名、版本及证书指纹，替换完整 CA 目录、bundle、OpenSSL 别名、配置和包记录，再展开为最终运行层。完整替换可避免旧证书因层叠加而残留。[历史审查记录](../deployment/runtime-packages.lock.json)保留了当时的依赖和工具版本。核对现行构建输入时请直接查阅配方和脚本。

包来自Debian签名仓库并核对独立SHA256，版本记录直接来自实际安装包。`SSL_CERT_FILE` 指向有效bundle，Python还核对锁定的certifi数据。测试覆盖已移除根证书的DER指纹、所有可读PEM文件、默认HTTPX信任上下文和过期CAPATH。

[etcd 配方](../deployment/docker/Dockerfile.etcd)使用 Go 1.27.5 构建 etcd 3.5.34 的服务端、etcdctl 和 etcdutl，使用固定摘要的 distroless static Debian 13 基础镜像。构建时校验 CA 包以及仓库提供的 `tzdata` 和 `tzdata-legacy` 包。实际入口、用户、工作目录和端口均在配方中声明。

## 验证入口

单元测试覆盖整树替换、包身份、路径约束与包记录一致性；需要符号链接的用例使用Linux夹具。镜像验证检查真实信任路径与数据摘要、TLS握手、移除根证书的负例、时区文件、etcd读写和Milvus查询。

核验新版本时，请检查目标提交的 [Security 工作流](../.github/workflows/security.yml)和对应镜像的原始报告。[历史运行](https://github.com/WangJinyangX/DeepResearch/actions/runs/42370035403)和 [2026-10-26 隔离验证](https://github.com/WangJinyangX/DeepResearch/blob/b4bd48e0c98536f142c0c15243b377991700c2f5/docs/evidence/optimization-20261026/runtime-trust-window-closure.json)仅对应各自当时的镜像与包版本。
