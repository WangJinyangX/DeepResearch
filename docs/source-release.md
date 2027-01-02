# 源码发布与本地运行

本页以已正式公开的 [`v1.0.3`](https://github.com/WangJinyangX/DeepResearch/releases/tag/v1.0.3) 为维护版本入口（源码 Tag `db559e5c5725ff45d9c991ba1eab84e770506e73`）。三个镜像的公开不可变引用见[版本页](https://github.com/WangJinyangX/DeepResearch/releases/tag/v1.0.3)，归档 SHA-256 与原制品标识见[发布清单](https://github.com/WangJinyangX/DeepResearch/releases/download/v1.0.3/publication-manifest.json)；[对应源码收据](https://github.com/WangJinyangX/DeepResearch/releases/download/v1.0.3/source-receipt.json)实际记录本次源码归档及其与原应用构建身份的映射。历史 [`v1.0.2`](https://github.com/WangJinyangX/DeepResearch/releases/tag/v1.0.2) 的 44 个附件与三个已验镜像保留，旧源码冷构建固定包缺失的事实见[维护记录](delivery-history.md#v103-维护与发布边界)。各版本的 Dockerfile、Compose 和构建脚本应配套使用。

## 克隆后启动

需要 Git、Python 3.11.5 至 3.13、uv 和 Linux/amd64 Docker Engine（含 Compose v2）。Windows 使用 Docker Desktop 的 Linux 容器。Java、Node.js 和容器内的应用依赖由 Docker 构建。首次构建需要联网下载上游镜像、源码和依赖。宿主机还会运行 `uv run`，请先检查[原生依赖](#原生依赖)。

```powershell
git clone --config core.autocrlf=false --branch v1.0.3 https://github.com/WangJinyangX/DeepResearch.git
cd DeepResearch
python scripts/local.py init
```

历史 v1.0.2 实际匿名新装改用[固定提交源码归档](https://github.com/WangJinyangX/DeepResearch/archive/82a6f2a08b36bf5c6ccb0d6b49cea2a0d7d80a37.zip)（两次 Git 克隆未成功），核对源码身份后使用已核验的运行依赖完成核心栈。归档不含完整 Git 历史，不能替代冷构建及历史输入的完整检出。该历史结果不是 v1.0.3 新装；[原交付记录](delivery-history.md#v102-交付与验收)与[对应源码分发清单](https://github.com/WangJinyangX/DeepResearch/releases/download/v1.0.2/publication-manifest.json)保留。

初始化只在 `.env` 不存在时创建配置，生成独立的数据库、存储和管理端密码，不输出其值。已有 `.env` 原样保留；生成器的原配置副本 `.env.before-service-roles` 也只留在本机。填写 `LLM_API_KEY`、`EMBEDDING_API_KEY`；新配置的 GPT 重排复用 `LLM_API_KEY`。仅启用 HTTP 重排时需要独立的 `RERANKER_API_KEY`，关闭重排时设置 `RERANKER_ENABLED=false`。

默认 `ALLOW_INTERNAL_MODEL_PROCESSING=false`，可先试公开研究。资料索引和内部研究都需要允许已配置的服务处理内部数据。确认文本、图片、嵌入与重排的处理范围后，才在启动前设为 `true`。内部模式关闭公开网页搜索，仍会调用已配置的服务。

### 模型、搜索及内部资料授权

模型、嵌入和搜索可能产生费用；只在私密 `.env` 配置对应已授权供应商。不打印或提交密钥。

| 配置 | 新安装时如何填写 |
| --- | --- |
| `LLM_API_KEY`、`EMBEDDING_API_KEY` | 分别填入模型和嵌入凭据。默认均使用官方 OpenAI 端点，嵌入为 `text-embedding-3-large`，3072 维 |
| `RERANKER_PROVIDER=openai` | 默认 `gpt-6-luna` 复用 `LLM_API_KEY`，留空 `RERANKER_API_KEY`。仅启用独立 `http` 重排时填写对应服务的专用密钥。关闭重排设 `RERANKER_ENABLED=false` |
| `WEB_SEARCH_PROVIDER=openai` | 默认使用 OpenAI 联网搜索。改用 `bocha` 时另填 `BOCHA_API_KEY` |
| `ALLOW_INTERNAL_MODEL_PROCESSING=false` | 默认禁止内部资料索引和内部研究。只试公开研究可保持默认。需要使用内部资料时，先确认供应商可处理问题、资料片段、会话和图片，再于启动前显式设为 `true` |

数据库、存储和管理端凭据自动生成。需要平台治理时将身份服务的账号 `sub` 填入 `PLATFORM_OPERATOR_SUBJECTS`，多个值用逗号分隔。已有索引需保留原嵌入配置，变更前先做[影子索引迁移](production-readiness.md#历史索引迁移与回退)。

联网搜索有两层等待配置：`WEB_SEARCH_TIMEOUT_SECONDS` 限制一次完整搜索，`REQUEST_TIMEOUT_SECONDS` 限制其中一次供应商 HTTP 请求。从 `v1.0.2` 起的新安装模板和 Compose 缺省值均为 120 秒；已有 `.env` 不会自动重写，显式配置的较短等待仍会生效，需维护者按实际需要同时调整两者。较短的外层等待会先取消仍在执行的请求；2026-11-13 的隔离测试保留了外层 20 秒、请求级 120 秒的超时失败，不能只提高请求级等待就认为搜索可等待 120 秒。取消后若未收到响应，供应商执行和费用仍未知，保留预留并核实后再决定是否发起新请求；增加等待时间不改变引用、事实或质量门槛，也不保证供应商会在时限内成功。

补齐服务凭据时支持 Windows UTF-8 BOM 配置；重复键按 Compose 的最后一次赋值判断，只补齐最终为空的值，不轮换最终已填写的密码。首次修改前的副本按原始字节保留，再次运行不会覆盖它。

```powershell
python scripts/local.py check
uv run --frozen --no-dev python scripts/local.py start
# 默认核心服务。暂停后保留容器、配置和数据。
python scripts/local.py stop
```

工作台默认 `http://localhost:8080`，Keycloak 管理台 `http://localhost:8180/admin`，管理员为 `admin`，密码从私密 `.env` 的 `KEYCLOAK_ADMIN_PASSWORD` 读取。工作台使用本地 IdP 注册的业务账号，不能拿 Keycloak 管理台账号直接当业务账号。

完整观测栈使用 `start --observability`，停止时同样加 `--observability`。`v1.0.3` 会先准备 MinIO 和 Milvus，观测模式再准备 Grafana，具体入口见下文。`--project-name`、`--env-file` 和重复的 `--compose-file` 用于明确指定项目与覆盖配置，启动和停止须使用同一套参数。已有日常部署应沿用原项目名、端口覆盖和 Compose 文件。

`check` 只核对必需配置、Docker 平台、Compose 解析及所选 profile，不验证 API Key 是否有效，也不发出模型请求或构建镜像。`start` 默认构建；`--no-build` 仅用于已有匹配镜像的环境，不代表本次重新构建过。完整观测栈的 `--no-build` 还会检查固定依赖的实际镜像和构建收据，缺失或不符时启动失败。

## 原生依赖

即使使用预构建应用镜像，宿主机上的 `uv run` 也会同步 Python 环境。首次安装或依赖变化时，编译 `meteorjson` 需要 Rust 1.95 或更高版本、Cargo、兼容的 C 编译器与链接器，以及对应的 Python 开发文件。请保留 [uv.lock](../uv.lock) 和[随仓库提供的回移源码](../deployment/vendors/meteorjson-3.13.0/meteorjson-3.13.0.tar.gz)。PyPI 上同为 `3.13.0` 的发行包不含这组改动。

[Rust 官方](https://rust-lang.github.io/rustup/installation/windows.html)建议大多数 Windows 用户选择 MSVC，所需组件见[构建工具和 Windows SDK 安装说明](https://rust-lang.github.io/rustup/installation/windows-msvc.html)。本项目在 Windows x64 上用 Rust GNU 和 LLVM-MinGW 验证了 CPython 3.11、3.12、3.13 的隔离安装与原生调用，尚未实测 MSVC。

使用当前分支的源码时，`uv sync --frozen` 还会按[锁定配方](../deployment/vendors/pillow-13.0.0/README.md)重建 Pillow 的 ImageMath 扩展。保留整个构建归档。Windows 上使用 MSVC 开发者命令行，或将 `CC` 设为匹配目标架构的 LLVM-MinGW 编译器。更新已有虚拟环境后，运行 `uv run --frozen pytest -q tests/test_pillow_distribution.py` 确认加载了新扩展。

当前锁定 Psycopg 3.3.11，沿用官方 binary 与 pool 安装方式，以保留 Windows/Linux 源码安装及企业检查点接口。该 wheel 随附独立的原生客户端库；系统 OpenSSL 回补不会自动修改 wheel 内部 OpenSSL。正式交付需按实际镜像分别核对系统与 wheel 内组件的来源、许可、扫描及运行依赖。默认项目使用 PostgreSQL 检查点；不把默认业务连接的验证范围扩大为所有外部配置或可选 LDAP/GSS 连接模式的安全结论。对仍待官方维护发布的组件限制应如实记录，不以版本升级或模拟结果替代实际验收。

使用预构建应用镜像时，`scripts/local.py prepare` 会检查私有配置与编排，准备本地依赖，不启动应用。与源码启动共用同一套配方。MinIO、Grafana 和中间镜像的校验导出只在本次命令的独立临时目录内使用。正常结束、子进程失败或键盘中断时清理该目录。Milvus 使用固定的源码和包缓存。需要留存完整诊断时，单独运行相应构建脚本，用 `--output-dir` 指定新的私有目录。强制终止后请先核对进程与目录归属，再清理遗留的 `.cache/prepare-*`。

## 安装 v1.0.0

以下兼容步骤仅用于新检出的 [v1.0.0](https://github.com/WangJinyangX/DeepResearch/releases/tag/v1.0.0)。该标签发布后仓库所有者更名，镜像名称空间需要更新。

```powershell
git clone --config core.autocrlf=false --branch v1.0.0 https://github.com/WangJinyangX/DeepResearch.git
cd DeepResearch
# v1.0.0 发布后账号已迁移。仅在新检出的标签中替换 GHCR 路径，保留版本与摘要。
foreach ($path in 'deployment/compose/compose.packages.yaml','deployment/docker/Dockerfile.minio-alpine-20261121','business-backend/Dockerfile') {
    $file = (Resolve-Path $path).Path
    [IO.File]::WriteAllText($file, [IO.File]::ReadAllText($file).Replace('ghcr.io/w205614/', 'ghcr.io/wangjinyangx/'))
}
python scripts/local.py init
```

填写私密配置后，按 [v1.0.0 原版快速上手](https://github.com/WangJinyangX/DeepResearch/blob/v1.0.0/README.md#v100-快速上手)从第 2 步继续。镜像模式使用 `DEEPRESEARCH_PACKAGE_VERSION=v1.0.0`，源码模式使用该标签内的启动器。

## 运行依赖如何获取

`v1.0.3` 的源码启动器使用 `scripts/build_minio_alpine_20261121.py` 准备 `deepresearch-minio-alpine:20261121`，用 `scripts/build_milvus_legacy.py` 从固定 Ubuntu 来源取得三个原版 Jammy SASL 构建包及[固定 curl/libcurl4 7.81.0-1ubuntu1.33 输入](../deployment/vendors/milvus/jammy-curl-20261228/source.lock.json)，逐包核对 SHA-256，在 legacy 镜像中检查两个 curl 包的准确版本，并构建 `deepresearch-milvus-legacy:20261122`，并从固定的 Milvus 与 GCC 源码构建 `deepresearch-milvus-native:20261205`。Compose 使用两份本地输入组装 Milvus。编译器签名、补丁和依赖归档摘要见[原生构建锁定清单](../deployment/vendors/milvus/runtime-20261205/source.lock.json)。启用观测并构建时，启动器先通过 `scripts/ci_reviewed_image_cache.py run --artifact grafana` 在独立目录准备和核验历史构建输入，再运行 `scripts/build_grafana_20261211.py` 构建 Grafana 13.2.8。请保留完整 Git 历史，冷构建需要读取历史提交及按摘要固定的上游镜像。`--no-build` 跳过这条构建链，仍会核验现有运行镜像。使用公开应用镜像时，按 [v1.0.3 核心栈快速上手](../README.md#v103-快速上手)准备运行依赖。

### v0.1.4 及更早版本的依赖记录

| 内容 | 来源与版本依据 |
| --- | --- |
| Java、Python、前端及其他带 `build` 的服务 | 从所检出标签中的 Dockerfile 和锁文件构建 |
| 核心 MinIO／Silo | `v0.1.4` 使用下述原生依赖修补入口与 `deepresearch-minio-source:20261113`；历史 `v0.1.3` 使用 `fetch_approved_image.py` 的固定输入 |
| 可选 Grafana | `v0.1.4` 使用下述统一入口与 `deepresearch-grafana-source:20261112`；历史 `v0.1.3` 使用 `scripts/build_grafana_source_20261110.py`／`deepresearch-grafana-source:20261110` |
| Redis、ClamAV 等上游镜像 | 使用 `compose.yaml` 中固定的版本与摘要 |

`v0.1.3` 阶段 PostgreSQL 配方实际更新官方 Kerberos、libxslt、zlib，保留 PostgreSQL 17.11／gosu；干净 CI 按源码配方通过。本机日常两个数据库角色使用签名 APK 在原准确制品上完成增量原生更新，完整运行配置、PostgreSQL／gosu 字节与十四张业务表逐行摘要保持；这是另行验收的本机路径，不称作完整无缓存冷构建或新公开 PostgreSQL Packages。Grafana 与其余第三方依赖也不因三个应用 Packages 已发布就自动取得完整基础栈二进制分发批准。

历史 `v0.1.3` 的 Grafana 路线使用已固定的前端与 13 个插件，重建主程序的官方 Thrift 0.25.0 依赖和 BusyBox HTTP 边界修复，并核对全部 14 个 ELF、编译图、源码输入、运行配置和完整文件清单。Compose 服务只引用该本地 tag；`docker compose up --build` 本身不会替它执行受控构建。检出 `v0.1.3` 时单独准备依赖可运行：

```powershell
python scripts/build_grafana_source_20261110.py --output-dir .cache/grafana-source-20261110
# 后续仅核对现有实际镜像与收据；不重新构建。
python scripts/build_grafana_source_20261110.py --no-build --output-dir .cache/grafana-source-20261110
```

这是本地源码构建入口，未新增公开第三方镜像，不继承旧 OCI 的安全批准；正常 profile 和原始全级别扫描的完整技术门槛独立核验。它仍依赖旧 `artifact-grafana-*` 中的精确输入与材料，不能删除旧 Release／附件或改变摘要。首次构建包含 Go／BusyBox 源码下载和编译，并非完全脱离旧镜像或离线安装。第三方许可和分发边界见 [THIRD_PARTY_NOTICES](../THIRD_PARTY_NOTICES.md)。

`v0.1.4` 沿用固定 Go 1.27.4 重建 MinIO／Silo 两个程序和 Grafana 主程序／十三插件；MinIO 另使用 2026-11-13 独立源码 profile 修补系统库、curl 和 Thrift。`scripts/local.py start` 会先准备 MinIO，带 `--observability` 时再准备 Grafana；`--no-build` 只核对现有实际镜像和收据，缺失或不符会失败。单独准备 `v0.1.4` 依赖使用以下入口，每次输出到新的证据目录：

```powershell
python scripts/build_minio_os_20261113.py --output-dir .cache/minio-source-20261113-build
python scripts/build_go_stdlib_security_20261112.py --artifact grafana --output-dir .cache/grafana-source-20261112-build
# 仅核对已有实际镜像；保留前次收据，使用新输出目录。
python scripts/build_minio_os_20261113.py --no-build --output-dir .cache/minio-source-20261113-verify
python scripts/build_go_stdlib_security_20261112.py --artifact grafana --no-build --output-dir .cache/grafana-source-20261112-verify
```

Go 升级使原 16 条 `CVE-2026-97054` 记录随真实修复消失，Grafana Trivy 54→40／Grype 10 保留。MinIO 后续对原 34 条 LOW/MEDIUM 逐项处理：17 条由签名包更新消除、4 条由实际源码修复、13 条有精确组件或架构不适用依据；另实际升级 curl／Thrift，消除补充扫描的 26 条记录。当时的准备候选 Trivy 保留 24 条、Grype 保留 23 条，全部严重级别及完整库存受新精确门槛约束，不是 raw zero；静态 OpenSSL 的已知受影响条件也单独保留。[修补和验证边界](minio-native-security-20261113.md)区分源码、正常功能、恶意回归未执行及二进制分发范围。旧 MinIO 下载器已不作为 `v0.1.4` 的默认运行镜像入口，但历史版本、构建基底与来源校验仍使用其冻结材料，不能删除；上述本地构建也没有新增公开第三方镜像或分发批准。

历史源码 `v0.1.1` 的启动仍使用它原来的 Grafana loader，不具有上述新入口；需要复现时明确检出 `v0.1.1`，不要混用当前 main 的脚本。三个旧应用镜像及材料从[历史应用制品入口](container-packages.md#历史-v011-公开制品)获取。源码发布本身不代表所有第三方制品的二进制分发验收完成。

单文件镜像下载若在声明的长度之前正常断流，加载器仅向同一可信存储地址最多补传两次剩余字节，严格核对 HTTP Range 和最终完整 SHA-256；不会把截断文件当成成功，也不向存储站转发 GitHub Token。仍失败时保留 partial 文件并停止，排查网络后重新运行启动命令。

Keycloak 构建从 Adoptium 固定发行地址下载 GNU x64 Temurin JRE，按锁定的 SHA-256 校验。更新时先核对官方资产摘要、发布者校验文件和 JRE、SBOM 两份签名，再生成文件清单。Prometheus／Alertmanager UI 仍按固定官方 Release asset ID 下载。构建传输最多额外尝试两次，单次限时 180 秒；错误页面不会成为新的预期摘要。原生扫描器从锁定版本的官方 Release API 核对资产名称、长度和摘要后下载，扫描工具、数据库门槛及镜像选择不变。

## 维护者发布步骤

1. 检查本次差异、许可证和待发布源码内容，不携带 `.env`、业务数据、恢复包或本地证据。源码与第三方镜像分别按实际分发内容核查。
2. 提交并推送；等待该提交的 CI、Security 和适用的观测规则检查完成。CI 的源码归档检查不等同于镜像许可检查。
3. 从最终提交的干净副本执行 `init`、`check`、构建启动和核心回归，记录复用的 Docker 缓存、外部镜像和未运行项目。停止隔离测试栈；不要操作既有业务卷。
4. 对最终提交运行 `python scripts/verify_source_release.py --ref HEAD --output .cache/source-release`。它核对 Git 归档内的必要文件、私密路径和符号链接，并输出源码逐文件摘要。仓库根目录的 `AGENTS.md` 与 `.env.example` 随源码交付，其他目录下的同名文件和私有环境配置会被拒绝。另行检查内容中的真实凭据，路径检查不能代替秘密扫描。
5. 为应用发布准备目标版本时，在最终提交执行 `python scripts/check_release_startup.py <版本标签>`，例如 `python scripts/check_release_startup.py v1.0.3`。检查通过后打 Tag 并准备 Release 草稿。该命令核对 README 的检出标签和显式镜像版本，并核对文档列出的 Compose 文件在默认和显式设置下都解析出该版本的应用镜像。不为同一版本的重测或文档更新新建标签，也不覆盖历史标签。源码归档使用 GitHub 自动生成入口；镜像、许可和对应源码按实际制品另行交付，`.cache/source-release` 只作本地核对材料。

现有常规 CI 只构建和验证，不因应用标签或 Release 自动推送镜像或部署生产。应用容器由[显式 Packages 工作流](../.github/workflows/publish-application-packages.yml)校验已验收制品后推送；Grafana 也保留独立手动工作流。Maven 用于源码编译与测试，不发布 Maven 应用包。纯文档或测试变更不要求重建镜像；构建输入改变时重新验证受影响制品，不能把旧镜像的来源标签改成新提交。

## 预取 Wolfi 构建输入

若 Docker 下载固定 APK 时连接中断，可在独立目录准备与镜像对应的完整输入。Backend 使用 [Java 运行包锁](../business-backend/runtime/wolfi-backend-packages.lock.json)，Web 使用 [前端运行包锁](../frontend/docker/wolfi-packages.lock.json)。每个目录只放以下公开文件，均保留原名。

- [官方公钥](https://packages.wolfi.dev/os/wolfi-signing.rsa.pub) 和 [签名索引](https://packages.wolfi.dev/os/x86_64/APKINDEX.tar.gz)。
- 锁中每个包的 `https://packages.wolfi.dev/os/x86_64/<P>-<V>.apk`，长度为 `S`，SHA-256 为 `apk_sha256`。
- [apko 1.5.26 Linux amd64](https://github.com/chainguard-dev/apko/releases/download/v1.5.26/apko_1.5.26_linux_amd64.tar.gz)，见[工具签名记录](../frontend/docker/apko-source-tool-signature.json)。

从仓库根目录执行，替换下方目录名。输入仅在构建阶段只读挂载。省略构建上下文时按原地址获取。提供非空目录后，缺少文件或签名、长度、摘要校验失败均会阻断构建。Maven、npm 与基础镜像仍可能访问网络。

```powershell
docker buildx build --load --platform linux/amd64 --build-context wolfi-inputs=../backend-inputs -f business-backend/Dockerfile -t deepresearch-scan-backend:ci .
docker buildx build --load --platform linux/amd64 --build-context wolfi-inputs=../web-inputs -f frontend/Dockerfile -t deepresearch-scan-web:ci frontend
```
