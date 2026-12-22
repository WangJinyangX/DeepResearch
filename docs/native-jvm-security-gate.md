# 原生JVM与完整镜像安全检查

Java 后端和 Keycloak 镜像均执行完整 Trivy 扫描。后端通过 `scripts/check_backend_runtime_20261121.py` 检查 JRE、BusyBox 和精简后的 Alpine 运行环境。Keycloak 通过 `scripts/check_native_jvm.py` 检查 JVM 和完整镜像，另按 [Security 工作流](../.github/workflows/security.yml) 结合原始报告核对 zlib。

## 工具与数据库

[工具清单](../deployment/security/native-jvm-tools.json)固定官方Syft 1.55.0、Grype 0.121.0的URL、长度与SHA256。复用缓存时再次核对归档和可执行文件；Windows使用单独锁定的官方可执行文件摘要。

每轮检查从 Grype 官方 v6/latest.json 解析一次数据库版本并保存响应。要求状态有效、schema 匹配、带时间戳的文件名和 SHA-256，构建时间须在 7 天内。锁定本轮归档，校验下载字节后重新导入，关闭自动更新并核对数据库校验结果。清单中的旧 URL 和摘要仅用于追溯。解析、下载、导入或时效核验失败时终止。

## 实际镜像检查

工具创建一个不启动的审计容器，以 `docker cp` 读取实际JRE，并逐文件及符号链接对照各自固定的官方 Temurin 归档（Backend 为 21.0.13.1+2，Keycloak 为 21.0.13+9）。JRE的release文本与实际ELF共同核验。

Backend 镜像从 v0.1.8 的固定镜像摘要取得 BusyBox 和静态库的源码归档，以 Alpine 1.37.0-r35 配方重新编译 BusyBox，保留本地 wget 补丁与常规行为测试。镜像检查核对实际 ELF、Shell 链接及全部对应源码。Java 应用仍按当前源码编译。默认构建从 Adoptium 下载四个 Alpine x64 发布文件。构建器访问 GitHub 受限时，可在宿主预取同一版本的 JRE、SBOM 及各自的签名，将它们依次命名为 `jre.tar.gz`、`temurin-sbom.json`、`jre.tar.gz.sig`、`temurin-sbom.json.sig`，然后为 `docker buildx build` 加上 `--build-context temurin-assets=<目录>`。两种入口共用同一组 SHA-256、签名公钥指纹及 PGP 验证步骤。

输出包括原生JVM和完整镜像两套SBOM／Grype报告。原生结果要求唯一JVM、正确版本、来源、ABI、路径和OpenJDK CPE；完整报告保留包清单和所有严重级别，HIGH／CRITICAL／UNKNOWN及忽略记录按门禁处理。 后端完整 Grype 报告不得有未审查的发现。

Keycloak 使用 Temurin，构建时用 RPM 依赖检查移除旧 JDK 遗留的 NSS、NSPR 和 SQLite 包。完整镜像中的 38 条 RPM 记录须与工具清单逐项相符，包括两个签名公钥、版本前缀、架构和重复次数。变更基础镜像或 RPM 时，先对照实际 RPM 数据库和完整 SBOM 复核差异，再更新清单。Java 归档、JVM 文件和原始扫描仍独立检查。

CI分别上传Trivy、原生SBOM、完整SBOM、配置和摘要。历史提交 `b8153f5` 的[Security 22个作业](https://github.com/WangJinyangX/DeepResearch/actions/runs/42370035403)已成功；早期验证见[历史记录](evidence/optimization-20261026/native-jvm-ci.json)。

## 本地运行

在有 Docker 和仓库 Python 依赖的环境中，用待检查的后端镜像和新输出目录运行以下命令。

```powershell
uv run --frozen python scripts/check_backend_runtime_20261121.py --image IMAGE --output-dir .cache/eval/native-jvm-unique
```

旧版 `check_native_jvm.py --profile business-java` 依赖历史构建输入，仅用于对应版本的回放。Keycloak 使用 `check_native_jvm.py --profile keycloak`，完整判定还需要工作流中的后续检查。工具缓存与数据库路径可通过 `--tool-dir`、`--db-cache` 指定。后端脚本在退出时移除审计容器。Keycloak 检查保留未启动的审计容器，并在 summary 中记录身份，本地清理前先核对所属容器和证据。
