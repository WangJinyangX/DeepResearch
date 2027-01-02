# 原生JVM与完整镜像安全检查

Java 后端和 Keycloak 均执行完整 Trivy 扫描。[后端检查](../scripts/check_backend_wolfi_runtime.py) 覆盖实际 Java 运行时、系统包与原始扫描。Keycloak 使用 `scripts/check_native_jvm.py` 检查 JVM 和完整镜像，再按 [Security 工作流](../.github/workflows/security.yml) 结合原始报告核对 zlib。

Keycloak 的 OpenTelemetry API 使用 [1.62.0 的原始 Maven 坐标](../deployment/vendors/keycloak/otel.lock.json)。构建时从上游 1.67.0 移植 W3C 解析类，写入 `pom.properties`、许可和修改说明。离线扫描需列出原版本，保留对应的版本告警。[镜像检查](../scripts/check_keycloak_zlib_20261113.py)另行核对唯一安装路径和修补包摘要。缺少组件记录时检查失败。

## 工具与数据库

[工具清单](../deployment/security/native-jvm-tools.json)固定官方Syft 1.58.0、Grype 0.124.0的URL、长度与SHA256。复用缓存时再次核对归档和可执行文件；Windows使用单独锁定的官方可执行文件摘要。切换版本时请用独立的 `--tool-dir` 和 `--db-cache`，保留历史报告及对应工具。当前检查导入独立数据库，重新生成清单与完整报告。

每轮检查从 Grype 官方 v6/latest.json 解析一次数据库版本并保存响应。要求状态有效、schema 匹配、带时间戳的文件名和 SHA-256，构建时间须在 7 天内。锁定本轮归档，校验下载字节后重新导入，关闭自动更新并核对数据库校验结果。清单中的旧 URL 和摘要仅用于追溯。解析、下载、导入或时效核验失败时终止。

## 实际镜像检查

工具创建不启动的审计容器，以 `docker cp` 读取实际 JRE。Backend 的 249 个文件、目录和链接逐项对照签名 APK 的[原始清单](../business-backend/runtime/wolfi-backend-jre-manifest.json)。Keycloak 对照 Temurin 21.0.13.1+2 的固定归档。

Backend 使用签名索引锁定的 35 个 Wolfi APK。历史基线中，Syft 1.55.0 还从 ELF 的 `.note.package` 生成来源包记录，例如三个 Brotli 运行库共用一个来源。检查分别核对安装数据库的 35 条身份和 18 组 ELF 来源的名称、版本、架构、包 URL 及全部路径。85 个文件均须与锁定包的归属和 SHA-256 一致，其中 `ldconfig` 与 `libc.so.6` 含多条注记，单条 JSON 解析器未收录，仍核对实际文件。证书辅助程序 `c_rehash` 依赖 `libcrypto.so.4`，两者均在校验范围内。

全量编目保留默认编目器，并保留已由系统包拥有的 JVM 二进制记录。独立 JVM 和完整镜像两次编目须匹配同一 JVM 身份。完整原始 SBOM 直接交给 Grype，不拼接或删行。发布前还会核对归档配置、已加载镜像、有序层和 Trivy 原始报告的身份。

Java 控制面仍按同一应用源码编译；原 Shell 脚本入口不用于当前 Backend 健康检查。真实 Backend 的 Compose 健康检查通过独立 Java 探针对应用的既有 HTTP 健康入口执行到期预算；网关与副本边缘的 Nginx 检查不改。实际非 root、挂载、TLS 信任和启动性能需按目标部署单独验收。

**历史构建（不用于当前源码入口）。** Backend 镜像从 v0.1.8 的固定镜像摘要取得 BusyBox 和静态库的源码归档，以 Alpine 1.37.0-r35 配方重新编译 BusyBox，保留本地 wget 补丁与常规行为测试。镜像检查核对实际 ELF、Shell 链接及全部对应源码。Java 应用仍按当前源码编译。默认构建从 Adoptium 下载四个 Alpine x64 发布文件。构建器访问 GitHub 受限时，可在宿主预取同一版本的 JRE、SBOM 及各自的签名，将它们依次命名为 `jre.tar.gz`、`temurin-sbom.json`、`jre.tar.gz.sig`、`temurin-sbom.json.sig`，然后为 `docker buildx build` 加上 `--build-context temurin-assets=<目录>`。两种入口共用同一组 SHA-256、签名公钥指纹及 PGP 验证步骤。

Keycloak 的原生 JVM 和完整镜像扫描共用一次校验过的 Grype 数据库导入。两份报告中的数据库版本、构建时间、导入来源和路径必须与该次导入一致。扫描成功生成文件后，检查程序先记录每组 SBOM 和报告的 SHA-256，再判定告警。即使告警阻断，复核时仍须逐一核对两组文件的原始摘要。缺少摘要的旧记录只供历史回放。

输出包括原生JVM和完整镜像两套SBOM／Grype报告。原生结果要求唯一JVM、正确版本、来源、ABI、路径和OpenJDK CPE；完整报告保留包清单和所有严重级别，HIGH／CRITICAL／UNKNOWN及忽略记录按门禁处理。 当前 Backend 完整 Grype 原始报告必须没有任何发现或忽略记录；同时 Trivy 的全部严重级别和 secret 检查仍强制通过。

Keycloak 使用 Temurin，构建时用 RPM 依赖检查移除旧 JDK 遗留的 NSS、NSPR 和 SQLite 包。完整镜像中的 38 条 RPM 记录须与工具清单逐项相符，包括两个签名公钥、版本前缀、架构和重复次数。变更基础镜像或 RPM 时，先对照实际 RPM 数据库和完整 SBOM 复核差异，再更新清单。Java 归档、JVM 文件和原始扫描仍独立检查。

CI分别上传Trivy、原生SBOM、完整SBOM、配置和摘要。历史提交 `b8153f5` 的[Security 22个作业](https://github.com/WangJinyangX/DeepResearch/actions/runs/42370035403)已成功；早期验证见[历史记录](https://github.com/WangJinyangX/DeepResearch/blob/b4bd48e0c98536f142c0c15243b377991700c2f5/docs/evidence/optimization-20261026/native-jvm-ci.json)。

## 本地运行

在 Linux amd64 上准备 Docker、仓库 Python 依赖和 Trivy 0.75.0，按 Security 工作流构建 `deepresearch-scan-backend:ci`。使用新输出目录，任一步失败即停止。

```powershell
python scripts/prefetch_native_scanners_20261122.py
trivy image --image-src docker --ignorefile /dev/null --ignore-unfixed=false --scanners vuln,secret --list-all-pkgs --severity UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL --exit-code 1 --timeout 10m --format json --output application-image.json deepresearch-scan-backend:ci
python scripts/check_backend_wolfi_runtime.py --image deepresearch-scan-backend:ci --report application-image.json --output-dir .cache/eval/native-jvm-unique
```

旧版 `check_native_jvm.py --profile business-java` 与 `check_backend_runtime_20261121.py` 依赖历史构建输入，仅用于对应版本的回放。Keycloak 使用 `check_native_jvm.py --profile keycloak`，完整判定还需要工作流中的后续检查。工具缓存与数据库路径可通过 `--tool-dir`、`--db-cache` 指定。后端脚本在退出时移除审计容器。Keycloak 检查保留未启动的审计容器，并在 summary 中记录身份，本地清理前先核对所属容器和证据。
