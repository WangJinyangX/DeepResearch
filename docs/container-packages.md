# 应用容器 Packages

应用制品分成三个 Linux/amd64 包。Agent 包还用于 Worker、资料 Worker、迁移、数据库初始化、容量指标和告警中继；角色命令由原 Compose 服务配置决定。

## v1.0.3 启动入口

[快速上手](../README.md#v103-快速上手)和[应用镜像覆盖](../deployment/compose/compose.packages.yaml)对应已正式公开的 [v1.0.3](https://github.com/WangJinyangX/DeepResearch/releases/tag/v1.0.3)，源码 Tag 指向 `db559e5c5725ff45d9c991ba1eab84e770506e73`。44 份正式附件、[发布清单](https://github.com/WangJinyangX/DeepResearch/releases/download/v1.0.3/publication-manifest.json)和[对应源码收据](https://github.com/WangJinyangX/DeepResearch/releases/download/v1.0.3/source-receipt.json)均已核验。三套 Linux/amd64 公开应用镜像的不可变引用如下：

- Agent：`ghcr.io/wangjinyangx/deepresearch-agent@sha256:97745ee85762ffeb1521e7366ca6c33a1b6e0d43019f55c0e59bf6085940c8d9`
- Backend：`ghcr.io/wangjinyangx/deepresearch-backend@sha256:2d8da6a4f979490d16a5cfe7fd29c779a4ec2200cebb9d89b3abc21671e3cc29`
- Web：`ghcr.io/wangjinyangx/deepresearch-web@sha256:71beef917daed5e186b05b91d70e88b898727d1b96c54ee0d0c52fc3ea0b64d0`

上述 v1.0.3 标签已实际公开，匿名 registry manifest、原始 config 和 22/9/11 个有序 DiffID 均与 v1.0.2 对应制品完全一致。

本次维护的是 Milvus 的本地 legacy 中间构建依赖，见[固定 Ubuntu 来源](../deployment/vendors/milvus/jammy-curl-20261228/source.lock.json)。三应用镜像精确复用原 v1.0.2 已验收的实际编译内容（原构建提交 `82a6f2a08b36bf5c6ccb0d6b49cea2a0d7d80a37`、原 OCI 构建版本及镜像内许可材料保持不变），在新发布清单重新绑定 v1.0.3 发行来源，并从真实发布物重新扫描与核验，不是新编译的三应用镜像。角色映射见下文历史表（同一 Agent 包覆盖相同角色），核心仍为 17 角色，观测为 25 角色；Milvus 仍按正式源码中的固定配方准备，不是第四个公开应用包。

## v1.0.2 启动入口

历史 [v1.0.2 快速上手](https://github.com/WangJinyangX/DeepResearch/blob/v1.0.2/README.md#v102-快速上手)和[原 Tag 镜像覆盖](https://github.com/WangJinyangX/DeepResearch/blob/v1.0.2/deployment/compose/compose.packages.yaml)保持 `v1.0.2`。该[正式版本页](https://github.com/WangJinyangX/DeepResearch/releases/tag/v1.0.2)包含三个 Linux/amd64 镜像摘要、44 个分发附件（33 个对应源码分片、1 份源码收据、9 个应用归档分片和 1 份发布清单）。原推广作业从公开入口实际核验全部附件，三个镜像完成匿名拉取及隔离新装；在该版验收记录时为非 Latest，已有环境日常升级未完成。旧冷构建包缺失见[维护记录](delivery-history.md#v103-维护与发布边界)。

| 应用 | 固定拉取引用（Linux/amd64 平台 manifest） | Portable config digest |
| --- | --- | --- |
| Agent | `ghcr.io/wangjinyangx/deepresearch-agent@sha256:97745ee85762ffeb1521e7366ca6c33a1b6e0d43019f55c0e59bf6085940c8d9` | `sha256:e3fafc4c4b5cfaa5dce29abb2c3aa558e5cc3a1c0abaf8d3f6a9e0e35e575dab` |
| Backend | `ghcr.io/wangjinyangx/deepresearch-backend@sha256:2d8da6a4f979490d16a5cfe7fd29c779a4ec2200cebb9d89b3abc21671e3cc29` | `sha256:058cfd6856cee32707824cac64dc28284d8a0fa888641b8e4fbcc1b0987f47e7` |
| Web | `ghcr.io/wangjinyangx/deepresearch-web@sha256:71beef917daed5e186b05b91d70e88b898727d1b96c54ee0d0c52fc3ea0b64d0` | `sha256:819d9cc3e05ff64f9a9cc716b46c8641e05a216919374e9a5cd66f3340d3625b` |

实际有序解压镜像层分别为 22 / 9 / 11 层，与验收制品一致。平台 manifest 用于不可变拉取，config digest 用于内容核对，不作为拉取地址。正式[发布清单](https://github.com/WangJinyangX/DeepResearch/releases/download/v1.0.2/publication-manifest.json)和[源码收据](https://github.com/WangJinyangX/DeepResearch/releases/download/v1.0.2/source-receipt.json)给出归档分片、长度和 SHA-256；GitHub 自动生成的项目源码归档不包含所有第三方对应源码及许可材料。

| 应用镜像 | 核心角色 | 完整观测栈追加角色 |
| --- | --- | --- |
| Agent | `agent`、`worker`、`document-worker`、`bootstrap-db`、`migrate` | `ops-exporter`、`alert-relay` |
| Backend | `backend` | 无 |
| Web | `web` | 无 |

同一行使用同一镜像摘要，保留各自的命令、权限、配置和挂载。默认核心栈为 17 个角色（13 常驻、4 一次性），完整观测栈为 25 个角色（21 常驻、4 一次性）；测试专用辅助服务不属于日常编排。检查 `docker compose @composeFiles ps -a`，确认四个一次性作业以 0 退出，常驻服务按各自探针或实际状态运行。不要把一次性作业退出当成服务故障。[真实匿名安装及隔离恢复证据](delivery-history.md#v102-交付与验收)与仍待完成的日常升级分别记录。

### v1.0.0 启动入口

按 [v1.0.0 快速上手](https://github.com/WangJinyangX/DeepResearch/blob/v1.0.0/README.md#v100-快速上手)启动。三个公开 Linux/amd64 应用镜像、不可变摘要与验收状态见 [v1.0.0 发布页](https://github.com/WangJinyangX/DeepResearch/releases/tag/v1.0.0)。该版本的 Compose 默认值和快速上手的显式设置均为 v1.0.0。

## 历史 v0.1.13

[v0.1.13 发布页](https://github.com/WangJinyangX/DeepResearch/releases/tag/v0.1.13)保留该版制品身份和验收范围。[旧版快速上手](https://github.com/WangJinyangX/DeepResearch/blob/v0.1.13/README.md#v0113-快速上手)仍可查阅。

## 历史 v0.1.12

[v0.1.12 发布页](https://github.com/WangJinyangX/DeepResearch/releases/tag/v0.1.12)保留该版本镜像摘要、对应源码和验收范围。[该版本的快速上手](https://github.com/WangJinyangX/DeepResearch/blob/v0.1.12/README.md#v0112-快速上手)仍可使用。

## 历史 v0.1.10

[v0.1.10 发布页](https://github.com/WangJinyangX/DeepResearch/releases/tag/v0.1.10)保留该版本镜像摘要、对应源码和已单独验证的下载修复入口。

## 历史 v0.1.8

[v0.1.8 发布页](https://github.com/WangJinyangX/DeepResearch/releases/tag/v0.1.8)保留该版本的三个应用镜像摘要及对应源码。复现旧版可按[原标签的快速上手](https://github.com/WangJinyangX/DeepResearch/blob/v0.1.8/README.md#v018-快速上手)执行。

## 历史 v0.1.7

[v0.1.7 发布页](https://github.com/WangJinyangX/DeepResearch/releases/tag/v0.1.7)记录的源码与镜像分发提交为 `28ae8767b18a4c4d8329cb5c38f3e0fa5d310e55`。三个应用镜像均完成 Linux/amd64 匿名拉取，OCI 配置和有序镜像层摘要与发布清单一致。

| 公开应用 | 固定镜像引用 |
| --- | --- |
| [Agent](https://github.com/users/WangJinyangX/packages/container/package/deepresearch-agent) | `ghcr.io/wangjinyangx/deepresearch-agent@sha256:71cfa7852f61029abd4219941f2d44b90ee6c76d5eaf644620a2592326dc6d2a` |
| [Backend](https://github.com/users/WangJinyangX/packages/container/package/deepresearch-backend) | `ghcr.io/wangjinyangx/deepresearch-backend@sha256:b91f22243572d997d86edce553a344d02c69a0234a8c4b5db0b2ce2c2248c7c4` |
| [Web](https://github.com/users/WangJinyangX/packages/container/package/deepresearch-web) | `ghcr.io/wangjinyangx/deepresearch-web@sha256:28dcaf46e8cb3c50f35e7f458267855c1b2c49a86b5b52e60bcf0eef507f9557` |

新安装请使用 [v1.0.3 启动入口](#v103-启动入口)。本节的 `v0.1.7` 制品身份、对应源码和验收范围见 [发布清单](https://github.com/WangJinyangX/DeepResearch/releases/download/v0.1.7/publication-manifest.json)、[源码收据](https://github.com/WangJinyangX/DeepResearch/releases/download/v0.1.7/source-receipt.json)和[验收记录](https://github.com/WangJinyangX/DeepResearch/releases/download/v0.1.7/acceptance-v017.json)。

## 正式 v0.1.6

本节记录 v0.1.6 的历史发布。[发布页](https://github.com/WangJinyangX/DeepResearch/releases/tag/v0.1.6)固定源码及应用镜像分发提交为 `758b48f0a6e1111d6703a86f7dd206d6f07261ba`。发布时三份 Linux/amd64 镜像均已匿名拉取并核对 OCI 配置与各层摘要，拉取后的镜像通过四项隔离浏览器测试，覆盖登录、权限、工作区导出和 Java 业务流程。

| 公开应用 | 固定镜像引用 |
| --- | --- |
| [Agent](https://github.com/users/WangJinyangX/packages/container/package/deepresearch-agent) | `ghcr.io/wangjinyangx/deepresearch-agent@sha256:a72e03acbb5b10ab2453a53e46f364b55bb5552f17ceb3df42b89636a4a4285b` |
| [Backend](https://github.com/users/WangJinyangX/packages/container/package/deepresearch-backend) | `ghcr.io/wangjinyangx/deepresearch-backend@sha256:e329231eca2d324a03f92ee8204680f199b7e6415bc94c20253815a96ebbe423` |
| [Web](https://github.com/users/WangJinyangX/packages/container/package/deepresearch-web) | `ghcr.io/wangjinyangx/deepresearch-web@sha256:debae702274ea775a17673877282b1d97b7f5ed8ee5e9129ceb7cfe6b0a5d4d9` |

### 2026-11-23 隔离回归

在 Windows Docker Desktop 上使用上表三个固定镜像，配合已有依赖镜像和独立数据库运行核心栈。PostgreSQL 业务库的结构从 `0019_embedding_migrations` 迁移到 `0021_supplement_query`，一条合成旧研究和对应正式报告的原有字段、正文及引用通过升级前后摘要比对。

[固定证据浏览器用例](../frontend/e2e/product-flow.e2e.ts)通过 1 项，验证了答题覆盖状态、引用查看、编辑检索词后定向补查、回看原研究、正式报告修订和独立审核。模型、嵌入和网页证据使用测试夹具，真实供应商请求为 0。真实模型、真实联网研究及从零构建整套依赖仍待单独验证。

对应源码、许可与归档摘要见该版本附件 `source-receipt.json` 和 `publication-manifest.json`。以下版本段落保留各自的历史部署和验收事实。

## 正式 v0.1.4

[Packages 推广作业](https://github.com/WangJinyangX/DeepResearch/actions/runs/43457488665)已成功，复用同一批已核验归档，没有重新构建。发布时明确豁免 CI 门槛：[原 CI](https://github.com/WangJinyangX/DeepResearch/actions/runs/43437807833)失败／取消保留；[同提交 Security](https://github.com/WangJinyangX/DeepResearch/actions/runs/43437807857)22 项成功。这不是 CI 全通过或零漏洞声明。

| 公开包（版本均为 `v0.1.4`） | Linux/amd64 平台 manifest digest | Portable config digest |
| --- | --- | --- |
| [Agent](https://github.com/users/WangJinyangX/packages/container/package/deepresearch-agent) | `sha256:298b2a25e3e22f8a482e6d00a6262717204570aecc6cbbc26a70d24b7dc0fadf` | `sha256:c22727159cfa4ebeda1a81c24f25caf1accfa426e7367bb6fe0a09d101ae8a9b` |
| [Backend](https://github.com/users/WangJinyangX/packages/container/package/deepresearch-backend) | `sha256:ec7efa7d1207c848ba46cc35a91ae3bfc14df436570125093daaf0a7f6a786aa` | `sha256:fd19ebef10f0e7af26f105921a29979212459c236d41cb039f3289792bfe17bb` |
| [Web](https://github.com/users/WangJinyangX/packages/container/package/deepresearch-web) | `sha256:013ba5daedc8d2d082f0b99ac88937781c8222c9321f28fdb8cd04ad253009e3` | `sha256:9ae657f7ba92e582275d1d472496d8e73009335dd645576ee752e774f5a84892` |

Agent／Backend 版本 Tag 是 OCI index，完整 Tag digest 分别为 `sha256:fb5ee66cec06d55ce01e0f43243048f2104423fe9a4ed5cef9b1c2312f75fcd1` 和 `sha256:95174a3b42279aafa8530a6eabd9068c1cbabb42bdf7c4e93796f4eafa2844ba`，不同于上表平台 manifest。Web Tag 与平台 manifest 相同。不可变拉取地址使用 `ghcr.io/wangjinyangx/deepresearch-<service>@sha256:…` 平台摘要；config digest 不能作为镜像拉取地址。精确发布收据见版本附件 `actual-registry-publication.json`。

发布阶段只完成匿名 manifest/config 与有序层身份核对，未完整拉取 Registry 镜像、运行日常迁移或业务／恢复验收；本机仅创建／替换后保持停止。`v0.1.3` 的拉取与运行结果不自动延伸至本版。后续独立验收必须另记实际日期、制品和范围，不能改写原发布结果。

真实复杂资料案例的 26 条结论获支持、0 删除、回答标记 true，仍为 `partial` 并保留向量不可用后的关键词回退；联网整份比较报告未完成。详见[项目示例及边界](delivery-history.md#纸桥历史案例)。Agent 原始扫描 94 条保留，精确已审查范围中适用未解决为 0，SoupSieve 库仍受影响；Backend／Web 本轮 Trivy 原始发现为 0。完整原始扫描与精确适用性见版本附件，不把有限审查说成所有依赖无漏洞。

MinIO／Silo 使用 `scripts/build_minio_os_20261113.py` 的固定原生依赖／Go 修复入口，可选 Grafana 使用 `scripts/build_go_stdlib_security_20261112.py --artifact grafana`；这些本地第三方依赖没有新增公开二进制 Packages。具体方法见[运行依赖](source-release.md#运行依赖如何获取)。已发布 `v0.1.4` Compose overlay 的旧缺省值不可更改；检出该 Tag 时仍必须显式设置 `DEEPRESEARCH_PACKAGE_VERSION=v0.1.4`。当前版本的启动说明见 [v1.0.3 启动入口](#v103-启动入口)。

## 正式 v0.1.3

本节记录历史版本。当前启动说明见 [v1.0.3 启动入口](#v103-启动入口)。

正式 [v0.1.3](https://github.com/WangJinyangX/DeepResearch/releases/tag/v0.1.3) 的源码与分发提交为 `78a19df9dfa6f072af6ebe40ff99cf164d0c4ff8`，[CI](https://github.com/WangJinyangX/DeepResearch/actions/runs/42968387539)全部 4 项、[Security](https://github.com/WangJinyangX/DeepResearch/actions/runs/42968387608)全部 22 项成功。[Packages 工作流](https://github.com/WangJinyangX/DeepResearch/actions/runs/42977626649)实际发布成功，三个原有 GHCR 目标保持公开，版本名和不可变 digest 均已实际匿名获取、拉取及运行核验。

| 公开包（版本均为 `v0.1.3`） | Registry manifest digest | Portable config digest |
| --- | --- | --- |
| [Agent](https://github.com/users/WangJinyangX/packages/container/package/deepresearch-agent) | `sha256:dd0ff5e0be21cf1ce7aed5f064752994d00dd2b11cb458e700372854e84d7c54` | `sha256:fbde5203f64cf35014e27a93717462506384e7b9afdb89b69ede5d2706d326bf` |
| [Backend](https://github.com/users/WangJinyangX/packages/container/package/deepresearch-backend) | `sha256:c63727c9a3ecbce4b5d4964e6a483a4535798bfa190e0b0b72b932c451459149` | `sha256:bef9e516a8daeaba7515ea24d4e6468d71ad3557694cbc91fe46349ecd1d5e89` |
| [Web](https://github.com/users/WangJinyangX/packages/container/package/deepresearch-web) | `sha256:013ba5daedc8d2d082f0b99ac88937781c8222c9321f28fdb8cd04ad253009e3` | `sha256:9ae657f7ba92e582275d1d472496d8e73009335dd645576ee752e774f5a84892` |

Manifest digest 用于 `docker pull ghcr.io/wangjinyangx/deepresearch-<service>@sha256:…`；portable config digest 是配置内容身份，不能代替 Registry 拉取地址。Agent／Backend 保留已经验收的 `v0.1.2` 完整 config、实际层、原内置 OCI 标签和 NOTICE（组件打包来源 `488550e`），没有伪造为重新编译。Web 真实修复官方 libxslt `1.1.43-r4`，最终扁平化移除旧层并更新法律与源码材料；整体版本和分发来源为上述 `78a19df`。

实际最终归档、云端发布加载制品和匿名拉取制品均执行安全复核：Agent 原始 88 条（3 HIGH、57 MEDIUM、23 LOW、5 UNKNOWN）逐项技术处置，适用未解决 0；Backend／Web 全部级别原始发现 0，三个制品 secret 均为 0。Agent 默认 raw-zero 失败及全部原始报告保留，精确门槛还核对完整 ELF／Python 闭包、官方 glibc 文件、SQLite、locale、运行配置与新增 OpenSSL 当前路径，具体边界见[安全复核](application-security-status-20261110.md)。

最终组合在隔离核心环境完成 4 个浏览器用例（0 跳过）、资料研究和引用检查，模型为固定夹具。Windows 宿主专用 TCP relay 只用于该隔离验收；普通日常端口由单独的日常启动／接口／运行指纹验收证明。原日常环境九个应用角色、Grafana 与两个 PostgreSQL 角色实际升级，其余十三个角色镜像身份保持；十四张业务表逐行摘要、十六卷、九网络、挂载及原配置保护项保持，验收后全部二十五容器恢复停止。

`v0.1.3` 交付阶段另复用 2026-11-10 在同一未变化 Agent 制品上的两次官方 API 实测：合成文本 JSON、3072 维 Embedding，均成功、0 重试，原总预算上限 1 USD；该交付阶段追加调用 0，未发送真实业务资料或重建历史向量。这些探针不等于全面模型质量评估。

可选 Grafana 是本地源码依赖 `deepresearch-grafana-source:20261110`，不是本轮公开 Packages。实际 Engine ID 为 `sha256:476eb9c63518bf1bd5776e66d15cdbe4198aea97201cc46902ceed16ec893f7c`；包含权限、软链等完整 15694 项文件清单 SHA 为 `d0707a9f15c66427df74f6c39daa3836dc47d294cc9fdf971e976b7a7c360010`，与干净 CI 一致。源码构建方法见[运行依赖](source-release.md#运行依赖如何获取)，保留旧固定输入制品，不另行公开新 Grafana 镜像。

## 历史 v0.1.1 公开制品

| 应用 | 固定版本示例 |
| --- | --- |
| Python Agent | `ghcr.io/wangjinyangx/deepresearch-agent:v0.1.1` |
| Java 业务后端 | `ghcr.io/wangjinyangx/deepresearch-backend:v0.1.1` |
| Web | `ghcr.io/wangjinyangx/deepresearch-web:v0.1.1` |

应用包与第三方服务分开维护。PostgreSQL、Keycloak、Milvus、MinIO／Silo、观测组件等继续采用原固定来源；三个应用包不是离线、自包含的完整环境。首次安装仍需取得这些依赖及供应商凭据。

截至 2026-11-10，三个包按原计划公开发布，Linux/amd64 匿名拉取已经验证；版本标签不覆盖。精确内容身份如下：

| 组件 | Registry manifest digest |
| --- | --- |
| Agent | `sha256:732fad95a682c28eedf66977b4860dafe971516fa7881a2908e9dee551ae4529` |
| Backend | `sha256:c12ef4e67f03a48a80de8de6f4bd9a4216fa60736cd84447fffb9889ca7b1188` |
| Web | `sha256:9819c4a5e0704bfbf697b8ddf7bee8516da545979a1cec31719f8529846329bd` |

打包提交为 `0005df53b742cdc2b79ef9196208cf0d00f8a0b8`，保留 `b8d1500` 的应用运行字节；源码 `v0.1.1` 为 `b2da9da7`。分发时补充法律材料并移除继承层中已删除／覆盖的旧内容，不把当前 `main` 说成旧镜像来源。

上述旧 Agent digest 原始扫描为 3 HIGH、43 MEDIUM、15 LOW；旧高危门槛只证明其 3 条 HIGH 的固定库代码、加载摘要与定向回归。新源码和候选中的 glibc 修复没有写回这个不可变旧 digest。Backend／Web 旧制品本次原始扫描为 0。镜像扫描与[70 条源码告警](security-alert-review-20261110.md)属于不同范围；本轮候选的完整结论见上节及[安全复核](application-security-status-20261110.md)。

## 获取与启动

首次安装按 [v1.0.3 快速上手](../README.md#v103-快速上手)执行。确认正式发布后检出对应标签，在同一终端显式设置 `DEEPRESEARCH_PACKAGE_VERSION=v1.0.3`。MinIO、Milvus 等依赖按[源码与运行依赖指引](source-release.md#运行依赖如何获取)准备。

已有部署应保留项目名、私密配置、端口和网络覆盖、账号以及业务卷。升级前核对[现有数据升级与恢复条件](deployment-security-operations.md#现有数据升级)。需要固定镜像时，在最后加载的私有覆盖文件中将上表各角色的 `image` 指向该版本页列出的 `ghcr.io/wangjinyangx/deepresearch-<包名>@sha256:<平台摘要>`。拉取后核对实际镜像，查看状态、日志或暂停时沿用启动时的 Compose 参数。

### 完整观测栈

以下命令用于全新安装预构建应用镜像。Grafana 构建需要从完整 Git 历史读取已核验的旧版本输入，请使用快速上手中的完整克隆，确认临时导出所需的磁盘空间充足。完成快速上手前两步并设置同一版本变量后，用下列命令替换第 3 步的其余命令。直接使用 Compose 时，省略 `compose.core.yaml` 即可启用观测服务。`--observability` 是 `scripts/local.py` 的选项。

```powershell
$composeFiles = @('-f', 'compose.yaml', '-f', 'deployment/compose/compose.packages.yaml')
uv run --frozen --no-dev python scripts/local.py prepare --observability --compose-file deployment/compose/compose.packages.yaml
docker compose --parallel 1 @composeFiles build postgres keycloak-postgres etcd milvus keycloak redis storage-init clamav alert-token-init otel-collector tempo loki alertmanager prometheus
docker compose @composeFiles pull agent backend web
docker compose @composeFiles up -d --no-build --wait --wait-timeout 600
docker compose @composeFiles ps -a
```

确认核心服务与观测服务就绪后，可在 `http://localhost:3000` 访问 Grafana。暂停时沿用上面的文件组合执行 `docker compose @composeFiles stop --timeout 60`。

## 制品来源与许可材料

历史 [v0.1.4 Release](https://github.com/WangJinyangX/DeepResearch/releases/tag/v0.1.4)提供 42 个附件，包括发布清单、原应用归档／对应源码、11 份 MinIO 来源输入、原始安全与模型边界、实际推广收据和补充说明。发布清单 SHA-256 为 `860ef31e44be39bfcc0941b125414e42a364c763c7bccd43fa7e2e58dca8715e`。依清单核验分片长度、SHA-256 和重组结果，遵循其对应源码索引；历史来源 Release 仍可能是固定输入，不能因已有新版本而删除。源码包准备期说明的更正见该版本补充 JSON，不能据旧阶段说明否认已发生的发布。

以下保留 `v0.1.3` 及更早版本的材料身份，不能当作 `v0.1.4` 的清单或源码获取完成证明。

镜像内 `/usr/share/deepresearch-distribution/` 提供原创 MIT LICENSE、第三方声明、实际依赖／许可清单、保留的版权与许可文本，以及对应源码的准确获取说明。整个镜像不统一改为 MIT；第三方组件保留自身许可。

历史 [v0.1.3 Release](https://github.com/WangJinyangX/DeepResearch/releases/tag/v0.1.3) 的原 24 个附件继续保留：发布清单、验收摘要、17 个应用镜像分片和 5 个新对应源码分片；2026-11-12 另追加该阶段 CI 补充收据，合计 25 个附件。原发布清单 SHA-256 仍为 `a783597268a3d48f2154554e8517b8a2e9341d655822bdecc14fa117ec9e2ce8`。

对应源码采用 reference-v3，**不是自包含包**。先按该清单长度／摘要合并五个 `sources.tar.gz.partNNN`，得到 `distribution-source-reference.tar.gz`（82,413,180 字节，SHA-256 `4ace5acbf322d7f152d3f22aebc8f2cb1ff6423cabfd711bed2cf8d23f92ed5b`），解包阅读索引；其中包括工程归档、准确 libxslt r4 完整源码补充和重建配方。还必须取得固定 [v0.1.2 Release](https://github.com/WangJinyangX/DeepResearch/releases/tag/v0.1.2) 的 74 个源码分片并按其清单合并：旧清单 SHA-256 `890685dde617ffe3b8afbade8aa3cab61eb77e4c731b98e467cc11fd409ce9fd`，完整源码归档 1,227,806,395 字节，SHA-256 `5f87eea184278c15d621971cec53774d4177a1ca60a128d148d04888f2bcd88a`。合并按分片编号排序，以二进制方式拼接，先验证每个分片，再验证整包与索引成员，不能用文本拼接。新五分片及旧七十四分片的实际匿名完整获取和成员验证均已完成，曾发生的下载断流和范围恢复记录保留。

`v0.1.2` 源码 Tag 仍为 `488550ecb61e7f369dd4967c7fa35e4c64369e75`，正常 Release 的 93 个附件继续保留，承担上述对应源码职责。其旧 Packages 作业因新漏洞库发现被门槛阻断，失败发生在 Registry 推送前；不将它写作已发布的 `v0.1.2` Packages。`v0.1.3` 是真实 libxslt／工程修复版本，不为验证轮次重复创建版本。

历史 [v0.1.1 版本页](https://github.com/WangJinyangX/DeepResearch/releases/tag/v0.1.1) 自 2026-11-12 起集中提供源码说明及原应用制品 Release 的完整 88 个附件。原 Release ID `439279902`、全部 asset ID 和字节保持，只有版本页及浏览器下载路径迁移；源码 Tag 保持 `b2da9da7`，应用分发提交仍为 `0005df53`。它提供下列历史材料，不以当前源码身份替换：

- `publication-manifest.json`：最终源码、三个实际 image ID、分片长度／SHA-256、归档 SHA-256 和本地验收状态。
- 应用镜像归档分片：由经过验收的同一候选生成，发布工作流只校验、加载和推送，不重新构建。
- 对应源码与许可材料归档分片：实际 Debian／Alpine 版本的源码、补丁和构建配方，CPython／Temurin、相关 Python／Java 组件源码及原版权材料；具体覆盖与摘要见材料清单。
- 发布收据：三个包的不可变拉取地址及与候选 image ID 的对应关系。

镜像从无业务挂载、无运行过程的临时容器导出最终文件系统，排除 Docker 自动生成的主机名、hosts、resolv.conf 和运行标记，然后加上分发材料；保留原应用文件、权限、入口、环境、健康检查和信号设置。最终文件系统与新增许可文件分别核验，重新执行制品安全与运行验证。历史基础镜像中已被删除／覆盖的内容不会被作为隐含旧层再次分发。

源码版 `v0.1.1` 保留原标签。镜像的原运行源码 revision 和本次打包配方 revision 分开记录，不能把补充许可材料写作原应用重新编译。历史真实 API 证据的复用必须核对实际运行字节和配置；发布／拉取成功不代表模型质量、目标云环境、容量或异机恢复通过。

## 维护者发布

先确定源码提交、实际候选与许可材料，完成本地安全和运行验收，生成归档分片与清单。先确认版本、现有 Release 和镜像来源，核对所有材料后发布；同一待发版本复用草稿，不为重测或传输轮次新增版本。旧 `artifact-applications-v0.1.1-r1` 的附件已并入 `v0.1.1`，原清单的 `artifact_release` 字段保留历史值，仅供追溯；当前历史材料从版本页下载，不用它重新触发发布器或覆盖镜像。迁移和保留依据见[辅助发布记录](release-asset-retention-20261112.md)。保留失败及未知结果，不上传私密 `.env`、业务数据、恢复包、私有维护记录或本地证据目录。根 `AGENTS.md` 随公开源码交付。

按最终源码 SHA 准备候选。归档内标签为 `dr-package-candidate-<包名>:<版本>-<提交前12位>`，`image_id` 使用可移植配置摘要。核验最终镜像文件、许可、对应源码和实际运行结果。镜像与对应源码归档分别记录完整 SHA-256、分片顺序、长度和 SHA-256，每片最多 64 MiB。检查 [发布器](../scripts/publish_application_packages.py) 的清单契约，并将 `publication-manifest.json` 和全部分片附入草稿。

确认同一提交的主线 CI／Security 推送检查成功，并核对标签和 Release 的 `target_commitish` 均指向该完整 SHA。公开附带材料的 Release，注明镜像推广及验收进度。随后在对应标签上显式运行 [Publish verified application packages](../.github/workflows/publish-application-packages.yml)，传入对应单一 Release 标签与已验收清单的 SHA-256。发布器在推送前对实际加载归档执行完整 Trivy 漏洞和秘密扫描，默认要求全部级别 raw zero；Agent 仅可显式采用与实际字节和运行配置匹配的[固定技术审查](../scripts/check_agent_full_scope.py)，逐项核对 ELF、Python 源码、glibc 清单和扫描发现。新发现、证据或配置变化失败，不能凭历史绿色 CI 或 `security` 布尔值放行。原始失败、扫描与裁决保留，秘密值不放进公开附件。

正式版本的 Packages 工作流会再次核对 README、Compose 应用镜像与目标 Tag。工作流使用仓库自己的 `GITHUB_TOKEN` 和 `packages: write`，推送前检查命名空间及既有版本，拒绝覆盖不同字节的版本。

发布后用工作流的 `publication.json` 更新 Release 的三个应用镜像 digest，再运行 `python scripts/check_release_startup.py <版本标签> --published`。该检查以匿名方式核对 Release 列出的 digest 与 GHCR 版本标签对应的 Linux/amd64 镜像。随后按预期身份实际拉取 digest，验证 config ID 与候选一致，再更新约定日常环境、验收并恢复原启停状态。收尾后才清理已经结束使用的普通临时文件；许可和对应源码材料继续随制品保留。
