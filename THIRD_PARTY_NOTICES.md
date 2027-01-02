# 第三方代码、素材与分发说明

初次核查日期：2026-11-10；Backend BusyBox / MinIO 增补日期：2026-11-13。根目录 [MIT LICENSE](LICENSE) 适用于 W205614 有权授权的独立原创代码和文档。第三方源码、字体、依赖、容器基础层及其派生程序保留各自的版权与许可证；MIT 不替换这些许可证，也不授权第三方商标。

本文列出已识别的来源和发布前仍需验证的事项，**不代表所有二进制分发义务已经完成**。固定版本、源码提交和字节身份以对应锁文件、构建配方与实际制品记录为准；历史锁和原始证据保持原样。

源码归档本身提供 Git 跟踪的项目源码和第三方声明，不包含运行数据；另行发布的应用容器及材料按[源码发布与运行](docs/source-release.md)和对应版本页核对。源码内的第三方文件仍按本页所列各自许可。既有 `artifact-*` 镜像及下载器仍有各自的来源职责，其待验事项不会因应用源码发版而消失；CI 临时镜像归档也不能仅因保留时间短就视为不涉及分发。

## 仓库内保留的第三方内容

| 内容与位置 | 许可与已保留说明 | 来源与边界 |
| --- | --- | --- |
| grpc-gateway v1.16.0 构建补丁，`deployment/vendors/grpc-gateway/` | Copyright (c) 2015, Gengo, Inc. [原版权与许可全文](deployment/vendors/grpc-gateway/LICENSE.txt) | 在[原版本](https://github.com/grpc-ecosystem/grpc-gateway/tree/v1.16.0)的独立构建副本中采用[上游变更](https://github.com/grpc-ecosystem/grpc-gateway/commit/72123cd4f32545f6e1376873f412dcdcbcf29acc)提供的禁用行为。用于本地构建 etcd 和 Milvus。 |
| Bricolage Grotesque 字体，`frontend/public/fonts/` | SIL Open Font License 1.1；[原版权与全文](frontend/public/fonts/OFL.txt) | Copyright 2022 The Bricolage Grotesque Project Authors；[字体来源](frontend/public/fonts/README.txt)。字体不改为 MIT。 |
| Docker Library Python 原始配方，`deployment/vendors/python311/Dockerfile.upstream` | MIT；[原版权与全文](deployment/vendors/python311/LICENSE.docker-library-python) | Copyright (c) 2014 Docker, Inc.；[精确上游提交与配方摘要](deployment/vendors/python311/source-lock.json)。CPython 本身与运行时依赖另按其许可证。 |
| Loki `pkg/push` 的 Go／Proto 文件，`deployment/vendors/loki/push/` | Apache-2.0；[原许可证](deployment/vendors/loki/push/LICENSE) | [固定上游提交、原文件摘要及模块锁修改](deployment/vendors/loki/source.lock.json)。此子目录的许可不能代表整个 Loki 服务。 |
| OpenTelemetry Collector 生成源，`deployment/vendors/otel-collector/source/` | Apache-2.0；[许可证](deployment/vendors/otel-collector/LICENSE) | [生成器、组件选择与构建说明](deployment/vendors/otel-collector/README.md)、[来源锁](deployment/vendors/otel-collector/source.lock.json)。保留生成文件标记。 |
| Milvus／milvus-storage／Arrow 头文件与相关构建输入，`deployment/vendors/milvus/` | Apache-2.0；[Milvus 许可](deployment/vendors/milvus/licenses/milvus-LICENSE)、[storage 许可](deployment/vendors/milvus/licenses/storage-LICENSE) | [每项上游提交、归档与头文件来源](deployment/vendors/milvus/source.lock.json)。归档内文件声明继续适用。 |
| Milvus legacy Jammy curl／libcurl4 7.81.0-1ubuntu1.33（仅中间构建镜像） | curl 原始及 Debian/Ubuntu 打包文件的逐文件版权与许可 | [Ubuntu USN-9929-1](https://ubuntu.com/security/notices/USN-9929-1)；[固定二进制与对应源码、签名索引来源](deployment/vendors/milvus/jammy-curl-20261228/source.lock.json)。Noble 最终健康客户端仍使用独立固定来源；此维护不重发历史应用镜像。 |
| Milvus 的 Ubuntu glibc 2.39-0ubuntu8.14 源码与 Noble 软件包索引 | glibc 归档内 GNU LGPL、GPL 及相应文件的许可；保留 Ubuntu 原始发布签名 | [上游归档与签名](deployment/vendors/milvus/runtime-20261202/README.md)和[Ubuntu 补丁与软件包索引](deployment/vendors/milvus/runtime-20261224/README.md)。 |
| Milvus telemetry 示例原文测试夹具，`tests/fixtures/milvus-telemetry-example-20261110/` | Apache-2.0；[Milvus 许可](deployment/vendors/milvus/licenses/milvus-LICENSE)，原文件头保留 | 来自上述固定 Milvus 源码归档，仅验证维护补丁可应用；补丁及修改范围见夹具来源说明。 |
| librdkafka `rdkafka_mock.h`，`deployment/vendors/milvus/` | BSD 两条款；版权、条件和免责全文保留在[文件头](deployment/vendors/milvus/rdkafka_mock.h) | Magnus Edenhill（2019–2022）及 Confluent Inc.（2023）；其他头文件按上述来源锁及各自文件声明。 |
| Prometheus 的 libopenapi v0.38.7 | [MIT 许可原文](deployment/vendors/prometheus/libopenapi.LICENSE) | 仅回移[上游修正](https://github.com/pb33f/libopenapi/commit/47a34d4746f34ad451cac1c0119f4da05d4da1fb)中 YAML 缩进处理的[补丁](deployment/vendors/prometheus/libopenapi-yaml-v4.patch)。镜像内保留许可和[来源摘要](deployment/vendors/prometheus/source.lock.json)。 |
| Debian／IANA 时区数据，`deployment/vendors/etcd/runtime-data/` | 原包版权文件；IANA 数据为 public domain | [原版权文件](deployment/vendors/etcd/runtime-data/tzdata.copyright)、[legacy 版权文件](deployment/vendors/etcd/runtime-data/tzdata-legacy.copyright)、[来源记录](deployment/vendors/etcd/runtime-data/provenance.json)。Debian 包中的其他文件保留原许可。 |
| 其他运行时 CA／时区包 | 按原软件包版权，不统一归为 MIT | [包来源与摘要](deployment/vendors/runtime-data/packages.lock.json)、[打包说明](deployment/vendors/runtime-data/README.md)。 |
| Agent 的 glibc 2.43-7 运行库与 gconv | LGPL 及源文件所列许可，保留 Debian 软件包版权材料 | [Debian 二进制包及对应源码](deployment/security/agent-glibc-runtime-20261110.json)提供完整运行库和转换模块。构建再从同一 Debian 源重新编译 libc、加载器和四个转换模块，补丁见[Agent 原生源码锁](deployment/vendors/agent-native-20261122/source.lock.json)。 |
| Agent 的 libstdc++ 与 OpenSSL 3.5 | GCC 运行库 GPLv3 与 GCC Runtime Library Exception，OpenSSL Apache-2.0 | [Agent 原生源码锁](deployment/vendors/agent-native-20261122/source.lock.json)记录实际编译的归档、修订和补丁。镜像在 `/usr/share/licenses/gcc-source` 与 `/usr/share/licenses/openssl-source` 携带上游许可。 |
| [Grafana 历史审核源码与补丁](https://github.com/WangJinyangX/DeepResearch/tree/78a19df9dfa6f072af6ebe40ff99cf164d0c4ff8/deployment/security/grafana-source-20261110-evidence/extra22) | 按实际文件分别保留 AGPL-3.0-only、Apache-2.0 等原许可，不改为 MIT | [逐文件许可映射](https://github.com/WangJinyangX/DeepResearch/blob/78a19df9dfa6f072af6ebe40ff99cf164d0c4ff8/deployment/security/grafana-source-20261110-evidence/extra22/source-license-map.json)、[完整许可与来源回执](https://github.com/WangJinyangX/DeepResearch/blob/78a19df9dfa6f072af6ebe40ff99cf164d0c4ff8/deployment/security/grafana-source-20261110-evidence/extra22/legal-source-receipts.json)。映射覆盖精确 Grafana 提交、历史修复补丁及经 Go 模块摘要验证的 Loki／MySQL／Tempo／Alerting 源码；`packages/grafana-data` 使用其真实 Apache 例外。这些源码证据不构成新第三方二进制分发批准。 |

## v1.0.1 应用运行时

Backend 使用 [Wolfi 软件包锁](business-backend/runtime/wolfi-backend-packages.lock.json)中的 OpenJDK 21 无头运行时。Java 健康探针随应用构建。Web 使用[另一份软件包锁](frontend/docker/wolfi-packages.lock.json)中的 Nginx 及运行依赖，并从[项目源码](frontend/docker/web_health_probe.go)编译 Go 健康探针。两份锁分别记录包版本、来源和完整 APK 摘要。

PostgreSQL 镜像构建使用随源码提供的上游 [fake-git.sh](deployment/vendors/gosu/fake-git.sh)。[Apache-2.0 原许可](deployment/vendors/gosu/fake-git.LICENSE)和[固定来源与摘要](deployment/vendors/gosu/source.lock.json)与脚本保存在同一目录。

正式分发时，请从[同一版本](https://github.com/WangJinyangX/DeepResearch/releases)获取镜像声明、源码清单与对应源码，并按[应用镜像说明](docs/container-packages.md)核验版本。上游原文、构建配方和适用补丁随对应源码提供。OpenJDK、Wolfi 软件包、Go 标准库及第三方应用依赖各自保留原有许可。

## 2026-11-13 Backend BusyBox 修补材料

以下三段仅描述 2026-11-13 的历史候选。当前 Backend 的 Java 运行时及探针见上节。

Backend 候选复用[锁定的 BusyBox 构建输入](deployment/vendors/grafana-20261110/busybox/source.lock.json)，重新构建带 HTTP 请求边界修补的实际程序；不是官方 Alpine 新修订版。BusyBox 保留 GPL-2.0-only、原 AUTHORS 与完整 LICENSE，参与构建的 utmps／skalibs 保留各自 ISC 许可；不把这些组件改为 MIT，也不据此改变独立 Java 源码的许可。

候选镜像中的 `/usr/share/deepresearch/backend-busybox/` 提供 `licenses/`、`metadata/` 和 `corresponding-source/`：包括三个实际源归档、Alpine 补丁、本地修补、配置、来源及工具链锁、构建脚本，以及 Backend Dockerfile 和普通回归入口。83 个普通文件的精确清单、实际程序和动态依赖身份见[新制品绑定](deployment/security/backend-busybox-20261113-profile.json)。构建期使用的 APK 与源码继续按锁定长度、摘要和官方 APK 签名核验；不声称所有包均为本次无缓存下载。

这份记录描述实际候选内的材料，不替代新版本发布时对完整镜像、应用依赖、对应源码获取路径和匿名可用性的核验。历史版本内置的声明与字节保持原样；候选状态与尚未完成的扫描见[Backend 修补记录](docs/backend-busybox-security-20261113.md)。

## 2026-11-13 MinIO 原生依赖补充

新源码配方使用签名 Red Hat glibc / ncurses 源包、GNU Bison、curl 原始源码与签名，以及摘要核验的 Apache Thrift Go 模块。各自保留 GNU LGPL / GPL、ncurses、curl、Apache 等原有许可；新增补丁不替换上游许可。具体源包、构建工具、依赖和签名来源见[固定输入](deployment/security/minio-os-20261113/source.lock.json)，实际修补和仍存在的嵌入 OpenSSL 条件见[本次技术范围](docs/minio-native-security-20261113.md)。构建工具的 APK、二进制 RPM 与基础镜像属于外部获取输入，不因列入锁文件就作为新附件重新分发。

本轮 MinIO 仅提供经逐项核实的对应源码、补丁、配方和来源材料，不批准或发布新的 MinIO 二进制 Package。历史辅助 Release 中仍被固定下载器依赖的来源不能只为清洁列表而删除；[53 个必要资产的索引和迁移边界](docs/release-asset-migration-20261113.md)继续适用。新版本如附来源补充包，应按其精确清单与实际匿名获取记录判断完整性，不能将“有源码链接”视为全部分发义务已经履行。

## AGPL 组件与对应源码

Grafana、Loki、Tempo 和 MinIO／Silo 是独立部署的第三方程序。其上游代码、修改后的派生程序及适用的补丁保留对应 AGPL 条款；根 MIT 不改变该范围。仅因容器或仓库一起交付，不能省略逐组件的分发义务，也不能据此把所有原创应用代码笼统标为 AGPL 或把第三方程序标为 MIT。

| 组件 | 精确源码入口与本地修改材料 |
| --- | --- |
| Grafana 13.2.9 | [固定上游版本](https://github.com/grafana/grafana/tree/f90462b4df7762d4c6b5b2d7216dca927829c919)与[许可范围](https://github.com/grafana/grafana/blob/f90462b4df7762d4c6b5b2d7216dca927829c919/LICENSING.md)。`scripts/build_grafana_20261211.py` 和 `deployment/docker/Dockerfile.grafana-20261211` 重建服务程序和 [CSV 模块](deployment/docker/grafana-csv.cjs)。浏览器端使用 [Papa Parse 5.7.1](https://registry.npmjs.org/papaparse/-/papaparse-5.7.1.tgz) 的官方发行文件，MIT 许可随本地镜像保存于 `/usr/share/doc/papaparse/LICENSE`。构建时使用 [sourcemap-codec 1.6.0](https://www.npmjs.com/package/@jridgewell/sourcemap-codec/v/1.6.0)（MIT）更新源码映射。该镜像仅在本地构建。 |
| 历史 Grafana 13.2.5 | [上游固定提交](https://github.com/grafana/grafana/tree/ce471d869a4810cd83c987dd3521c4b67689dbb6)、[该版本许可范围](https://github.com/grafana/grafana/blob/ce471d869a4810cd83c987dd3521c4b67689dbb6/LICENSING.md)。默认 AGPL-3.0-only，部分目录另有许可。历史批准制品的 DeepResearch 构建输入为 [`c6acf98ca5d753b6981153f49108f43c62dbef0d`](https://github.com/WangJinyangX/DeepResearch/tree/c6acf98ca5d753b6981153f49108f43c62dbef0d)，包括 `deployment/docker/Dockerfile.grafana-20261107`、`deployment/vendors/grafana-20261107/` 与复用的 `deployment/vendors/grafana/` 输入。 |
| 13 个 Grafana 插件 | [逐插件源模块、版本、提交和摘要](deployment/vendors/grafana-20261107/plugin-modules.json)；依赖锁及签名验证修改由上述固定构建输入提供。每个插件及其依赖按自身许可，不能仅凭 Grafana 主程序许可推定。官方前端资产继续来自锁定的原始插件，修改后的后端明确使用维护者信任。 |
| Loki 3.7.9 | [上游固定提交](https://github.com/grafana/loki/tree/d3b4a2f76bfc5625abee7ceb00b8896fa3c31549)、[该提交许可证](https://github.com/grafana/loki/blob/d3b4a2f76bfc5625abee7ceb00b8896fa3c31549/LICENSE)、[本地来源及修改锁](deployment/vendors/loki/source.lock.json)、[构建配方](deployment/docker/Dockerfile.loki)。 |
| Tempo 2.10.10 | [上游固定提交](https://github.com/grafana/tempo/tree/f317720e7e5191a7f282e8f7d6fe5387ae6015b4)、[仓库内 AGPL 全文](deployment/vendors/tempo/LICENSE)、[本地来源及修改锁](deployment/vendors/tempo/source.lock.json)、[构建配方](deployment/docker/Dockerfile.tempo)。 |
| MinIO／Silo | [Silo 固定提交](https://github.com/pgsty/silo/tree/0cd388c666f8211f552604ae73448a066e9c25ce)、[该提交 AGPL 许可](https://github.com/pgsty/silo/blob/0cd388c666f8211f552604ae73448a066e9c25ce/LICENSE)、[本地原许可副本](deployment/security/minio-fixed-evidence/UPSTREAM-LICENSE.txt)、[原构建配方](https://github.com/WangJinyangX/DeepResearch/blob/6bec3f00d883f0de0aac89b29d3a30cd7325fdf3/Dockerfile.minio)、[兼容性补丁和测试](deployment/vendors/minio/)、[批准制品绑定](deployment/security/minio-fixed-disposition.json)。镜像还包含 `mcli`，其源码和依赖也须纳入对应核查。 |

修改记录和日期见固定提交历史、来源锁、补丁、生成器及[当前批准制品说明](docs/approved-image-artifacts.md)。这些入口提供可核对的来源，尚不能单独证明某个发布附件已经提供完整的 Corresponding Source。

[AGPLv3 第 1、5、6、13 节](https://www.gnu.org/licenses/agpl-3.0.en.html)规定对应源码、修改声明、非源码分发和修改版网络服务的要求。网络下载二进制采用第 6(d) 节方式时，需要在二进制旁提供明确的对应源码获取指引；源码可位于另一服务器，但分发者仍负责其可用性。修改版网络服务还须向远程交互用户显著提供源码获取机会。源码应覆盖实际版本、修改、构建／安装脚本及适用的依赖，不能只给上游首页或另一版本。另见 [GNU FAQ 的对应源码说明](https://www.gnu.org/licenses/gpl-faq.en.html#AnonFTPAndSendSources)和 [Grafana 官方许可说明](https://grafana.com/licensing/)。

截至本次核查，既有 Grafana／MinIO 制品 Release 主要提供 OCI 归档或分片；本轮未完成其完整对应源码包、插件各自许可、下载路径及网络服务源码入口的逐项验收。再次正式分发这些二进制前，需要：

1. 对照实际 ELF、依赖图、源码提交和实际模块锁整理完整对应源码；保留原 LICENSE、版权、NOTICE 和修改日期，核对每个插件与依赖的分发条件。
2. 验证源码可以免费获取且与目标二进制一致，运行构建入口验证所需材料；在二进制 Release 旁给出准确指引。可使用同一 Release 的源码附件，或满足第 6(d) 节条件的等效网络路径。
3. 核对修改版服务向远程用户提供的显著源码入口。修改精确镜像需要重新构建、扫描和审查；不得把新增说明当作旧制品已自动完成合规。

## Pillow ImageMath 回移

保留 Pillow 13.0.0 的 [MIT-CMU 许可](deployment/vendors/pillow-13.0.0/LICENSE)和官方 wheel 中随附的第三方许可。仅将 ImageMath 扩展替换为按[上游修复及构建配方](deployment/vendors/pillow-13.0.0/README.md)编译的版本。原始 wheel 和修改后安装包的版本号一致，构建标记为 `1dr`。发行镜像附带对应源码和配方，安装目录的 `pillow-13.0.0.dist-info/licenses/LICENSE` 包含编解码器声明。

## meteorjson 回移构建

[meteorjson](https://github.com/trailofbits/meteorjson) 源自 orjson。DeepResearch 将上游改动回移到 3.13.0，保留 ijl、Trail of Bits 及各源文件所列作者的版权声明。可从同一标签获取[对应源码](deployment/vendors/meteorjson-3.13.0/meteorjson-3.13.0.tar.gz)和[许可与归属声明](deployment/vendors/meteorjson-3.13.0/meteorjson-notices.zip)。Linux/amd64 Agent 镜像的 `/app/deployment/vendors/meteorjson-3.13.0/` 目录也提供这两个文件。请按声明包内 `source.json` 的 `candidate_sha256` 核对源码包，勿用 PyPI 同号发行包替代。

`src/serialize/error.rs` 的修改及其他 MPL 覆盖文件按 [MPL 2.0](https://www.mozilla.org/en-US/MPL/2.0/) 提供。另三个改动文件 `src/ffi/pydatetimeref.rs`、`src/util.rs`、`src/ffi/numpy/datetime.rs` 均允许 Apache-2.0 或 MIT，本次分发选择 MIT。其余文件保留各自许可。声明包的 `changes.json` 列出改动前后摘要和来源提交，包内另附 yyjson、随包 Cargo 组件和 Rust 标准库的声明。

## 应用依赖与容器运行时

Python 依赖由 [pyproject.toml](pyproject.toml) 和 [uv.lock](uv.lock) 锁定；Java 依赖由 [Maven 配置](business-backend/pom.xml)解析；前端依赖由 [package-lock.json](frontend/package-lock.json)锁定。它们属于独立第三方软件，各包附带的版权、许可和 NOTICE 继续适用。

本次本地元数据检查识别到：

- Python 栈包含 MIT、Apache-2.0、BSD、Pillow 的 MIT-CMU、`psycopg`／`psycopg-binary` 的 LGPL-3.0-only，以及 `pypdfium2` 的 `(Apache-2.0 OR BSD-3-Clause) AND LicenseRef-PdfiumThirdParty`。PDFium 的第三方清单、Psycopg 和其二进制捆绑库需要随实际分发核对，不能概括为全 MIT。
- 前端锁包含 MIT、Apache-2.0、ISC、BSD 和 MPL-2.0。DOMPurify 为 `MPL-2.0 OR Apache-2.0`，Lucide 为 ISC；开发工具 Lightning CSS 的 MPL 许可适用于其自身。打包前端时保留适用版权与许可；开发依赖是否进入附件或镜像要按实际产物判断。
- Java／Python 依赖的完整传递闭包、原生库、容器基础层和第三方程序各有分发要求；安全扫描成功不等同于许可证验收通过。Keycloak、PostgreSQL、Redis、Milvus、ClamAV、Prometheus、Alertmanager、OpenTelemetry Collector 及其运行时按各自固定版本的上游许可分发。

本次未对每个传递依赖和基础层文件出具完整的许可证清单，也未把构建锁当作许可证全文。正式分发打包附件或镜像前，应基于最终制品补齐该清单、适用许可与 NOTICE，并核对 LGPL／MPL／GPL／AGPL 等所需的源代码或可替换性条件。已有的上游声明不得删除；新增根 MIT 不表示上述待验事项已经完成。
