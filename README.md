# DeepResearch 研究工作台

DeepResearch 是面向个人和小团队的 AI 研究工作台。它把公开网页或经授权的内部资料，经过多步骤研究、检索和证据核验，整理为带原文引用的中文报告。重点不是生成一段看似完整的回答，而是让结论的出处、未回答的问题和人工审核过程可以追溯。

- **公开研究：** 针对问题规划和联网查找资料，回看可用证据与缺口；可选快速问答、深度研究或自动判断。
- **内部资料：** 关键词和向量混合检索、可选模型重排，保留资料版本和权限边界。
- **审阅交付：** 按未答项补查、比较报告版本、提交另一位工作空间管理员审核，正式报告冻结发布范围和证据快照。

**正式版本与镜像：** [Releases](https://github.com/WangJinyangX/DeepResearch/releases) · [Agent Package](https://github.com/WangJinyangX/DeepResearch/pkgs/container/deepresearch-agent) · [Backend Package](https://github.com/WangJinyangX/DeepResearch/pkgs/container/deepresearch-backend) · [Web Package](https://github.com/WangJinyangX/DeepResearch/pkgs/container/deepresearch-web)。使用 [v1.0.1](https://github.com/WangJinyangX/DeepResearch/releases/tag/v1.0.1) 时先核实正式版本页与三个镜像摘要均已提供；若尚未齐备，沿用 [v1.0.0](https://github.com/WangJinyangX/DeepResearch/releases/tag/v1.0.0)。

[快速上手](#v101-快速上手) · [真实界面](#从问题到报告) · [两个研究示例](#两个研究示例) · [研究流程与架构](#研究流程) · [开发与测试](#开发测试与排错) · [运维与恢复](docs/deployment-security-operations.md) · [边界与历史验收](docs/delivery-history.md)

## 从问题到报告

![v1.0.0 研究工作台，已切换到公开问题，可选择研究模式或填入示例](docs/images/v100-workspace.png)

任务执行结束后，先看「答题覆盖」。下方示例中，报告引用了第 2 页的资料，但还无法判断长期效果。审核人批准了已有证据支持的内容，正式版仍然保留这个缺口。

| 草稿中的引用与未答项 | 审核后的发布范围与冻结原文 |
| --- | --- |
| [![研究草稿标出未回答的长期效果和原文入口](docs/images/v100-research-report.png)](docs/images/v100-research-report.png) | [![正式版保留限定范围、批准说明与原文](docs/images/v100-report-review.png)](docs/images/v100-report-review.png) |

以上为 v1.0.0 隔离环境截图，审核流程使用预置报告和测试账号。[手机资料库](docs/images/v100-documents-mobile.png) · [截图来源](docs/images/README.md) · [真实联网研究结果](#版本镜像与安全状态)

## 研究流程

```mermaid
flowchart TD
  Q[输入问题并确认范围] --> P{资料范围}
  P -->|公开| W[检索网页并读取原文]
  P -->|内部| D[按当前权限检索资料片段]
  W --> V[核对事实、引用和冲突]
  D --> V
  V --> R[生成草稿并标出未答项]
  R -->|仅补查此项| S[补充来源并重新核验]
  S -->|保留原报告| R
  R -->|作者送审| A[另一位管理员审核]
  A -->|批准| F[冻结正文、证据与发布范围]
  A -->|驳回| R
```

- **研究 Agent** 使用 LangGraph 编排规划、检索、分析和写作。可以让系统自动判断研究方式，也可选快速问答或深度研究。需要澄清时，先调整时间、地区、对象和交付要求。
- **内部检索（RAG）** 结合 BM25 关键词和 Milvus 向量检索，融合后可用 GPT 重排。重排超时或响应无效时沿用融合排序，记录降级。检索和回看引用都受当前资料授权约束。[检索与重排](docs/retrieval-document-hardening.md)
- **证据核验** 区分有依据的结论、来源冲突和未回答项。选择「仅补查此项」可调整联网查询、指定网页，或在新资料索引完成后重查。通过核验且能填补所选缺口的结论才会合入草稿。
- **协作与交付** 支持会话追问、Markdown 导出、决策摘要、修订和撤回。正式报告保留审核说明和证据快照。模型结论仍需人工判断。[资料与报告生命周期](docs/evidence-lifecycle.md)
- **任务可靠性** 区分研究执行进度、完整回答与人工审核。Worker 使用检查点处理领取、取消和恢复；来源不足或链路失败时，只保留有依据的部分结果并标出缺口，不能把 `partial` 当作完整报告。[任务与恢复](docs/project-structure.md#修改与测试入口)

## 架构与目录

```mermaid
flowchart LR
  Browser[浏览器工作台] --> Web[Vue 3 / Nginx]
  Browser --> IdP[Keycloak / OIDC]
  IdP --> IDPG[(独立身份库)]
  Web --> Java[Spring Boot 业务控制面]
  Java --> PG[(业务 PostgreSQL)]
  Java --> Redis[(Redis)]
  Java -->|Outbox 调度| API[Python FastAPI]
  API --> Worker[Worker / LangGraph]
  Worker --> PG
  Worker --> Redis
  Worker --> Vector[Milvus / etcd]
  Worker --> Objects[MinIO / Silo]
  Worker --> Scan[ClamAV]
  Worker --> External[已配置的模型 / 搜索 / 嵌入 / 可选重排]
```

Java 管理身份、空间权限、事务、研究命令与报告审核，Python Worker 执行研究图并保存检查点；业务与身份数据库分别持久化。并发和用量由服务端约束，浏览器重新连接后可按事件游标继续查看。完整观测栈另提供实际监控、日志和追踪入口。当前源码的后端使用固定签章的 Debian 13 Distroless Java 21 基础层（无通用 Shell）；前端公开源码构建入口使用固定包清单自行构建 Wolfi/Nginx 运行层。正式版本实际镜像与验收仍以发布页为准。三个应用镜像覆盖九个应用角色，Agent 镜像复用给各 Worker 与初始化作业。[角色与部署](docs/container-packages.md#v101-启动入口)

| 路径 | 职责 |
| --- | --- |
| `business-backend/` | Java 业务控制面、权限、任务和审核 |
| `backend/` | Python 编排、检索、资料处理及 Worker |
| `frontend/` | Vue 工作台与前端测试 |
| `migrations/` | 数据库迁移与版本顺序 |
| `deployment/` | 编排、构建、第三方来源与安全证据 |
| `scripts/`、`tests/`、`eval/` | 维护工具、回归和评测 |

完整调用路径与本机文件边界见[源码导航](docs/project-structure.md)。云接入、多副本 Compose 和 Kubernetes 是部署入口；目标环境的 IAM、TLS、MFA／SMTP、告警和恢复仍需[部署后验收](docs/production-readiness.md#部署与发布验收)。

<a id="本地快速部署"></a>

## 选择启动方式

| 目的 | 来源与入口 | 需要的工具 |
| --- | --- | --- |
| 获取预构建应用镜像 | [v1.0.1 快速上手](#v101-快速上手)，先确认版本页已列出三个镜像摘要 | Git、Python 3.11.5 至 3.13、uv、Docker Linux/amd64、Compose v2、[原生编译工具](docs/source-release.md#原生依赖) |
| 从固定源码构建 | [源码启动](docs/source-release.md#克隆后启动) | 同上，Java 和 Node 由 Docker 构建 |
| 修改当前开发源码 | [开发指南](CONTRIBUTING.md#开发环境) | 完整开发检查另需 Python／uv、JDK 21／Maven、Node.js 22／npm |

即使使用预构建应用镜像，首次安装仍需联网构建 MinIO 与 Milvus。完整观测栈另需准备 Grafana。依赖的固定输入和构建方式见[依赖获取说明](docs/source-release.md#运行依赖如何获取)。

### v1.0.0 快速上手

使用已发布的 [v1.0.0](https://github.com/WangJinyangX/DeepResearch/releases/tag/v1.0.0) 时，按[旧标签安装说明](docs/source-release.md#安装-v100)更新迁移后的 GHCR 路径。保留该标签的版本、摘要和依赖配置。

## v1.0.1 快速上手

**先确认可用性。** 以下命令适用于 [v1.0.1 版本页](https://github.com/WangJinyangX/DeepResearch/releases/tag/v1.0.1) 已公开源码标签并列出 Agent、Backend、Web 三个 Linux/amd64 镜像摘要的情况。准备发布期间请使用 [v1.0.0](#v100-快速上手)。各项验收结果以对应版本页为准。

**前置条件。** 以下命令面向 Windows PowerShell 和 Docker Desktop 的 Linux/amd64 引擎。准备 Git、Python 3.11.5 至 3.13、uv 和 Compose v2。

即使使用预构建镜像，宿主机首次执行 `uv run` 也可能需要编译 `meteorjson` 和 [Pillow 的 ImageMath 扩展](deployment/vendors/pillow-13.0.0/README.md)。请准备 Rust 1.95 或更高版本、Cargo 和兼容的 C 编译工具链，详见[原生依赖说明](docs/source-release.md#原生依赖)。

首次安装需要联网下载并构建 Milvus、MinIO 等依赖。Docker 引擎需能访问镜像仓库、固定上游源码、Go 模块代理和 ClamAV 特征库。正式发布的镜像平台为 Linux/amd64。原生 arm64 和其他宿主系统的完整安装未验。已有部署请沿用原项目名和覆盖文件，先核对[升级与恢复条件](docs/deployment-security-operations.md#现有数据升级)。

首次构建 Milvus 时，安装脚本还会构建 GCC 14.4.0 运行库和 Milvus 的 C++ 依赖。安装期间可通过 Docker 构建输出查看进度。

1. **配置。** 在独立且无同名 Compose 项目、端口和数据卷冲突的 Docker 环境中，从空白父目录检出发布标签并初始化本机配置。已有 `deepresearch` 部署不得混用此首次安装入口，应先按上方升级条件保护既有配置与数据；任何命令失败，停止并排查后再继续。

   ```powershell
   git clone --config core.autocrlf=false --branch v1.0.1 https://github.com/WangJinyangX/DeepResearch.git
   cd DeepResearch
   python scripts/local.py init
   ```

2. **配置模型与资料权限。** 在初始化生成的私密 `.env` 中填写 `LLM_API_KEY`、`EMBEDDING_API_KEY`。默认 OpenAI 联网搜索，内部资料处理默认关闭；启用内部资料、独立重排或其他搜索服务前，按[模型、搜索及内部资料授权](docs/source-release.md#模型搜索及内部资料授权)确认配置和供应商处理范围。不要提交密钥或覆盖已有私有配置；真实模型、嵌入及搜索可能产生费用。

3. **启动。** 在同一 PowerShell 会话逐条执行以下命令，每条成功后再执行下一条。首次启动时 ClamAV 还会下载病毒特征库。

   ```powershell
   $env:DEEPRESEARCH_PACKAGE_VERSION = 'v1.0.1'
   $composeFiles = @('-f', 'compose.yaml', '-f', 'deployment/compose/compose.core.yaml', '-f', 'deployment/compose/compose.packages.yaml')
   python scripts/local.py check --compose-file deployment/compose/compose.packages.yaml
   uv run --frozen --no-dev python scripts/build_minio_alpine_20261121.py
   python scripts/build_milvus_legacy.py
   docker compose --parallel 1 @composeFiles build postgres keycloak-postgres etcd milvus keycloak redis storage-init clamav alert-token-init
   docker compose @composeFiles pull agent backend web
   docker compose @composeFiles up -d --no-build --wait --wait-timeout 600
   ```

   从源码重建应用时，完成前两步后运行 `uv run --frozen --no-dev python scripts/local.py start`。启动器会准备依赖并构建核心栈。

4. **访问。** 工作台在 `http://localhost:8080`，默认 Keycloak 管理台在 `http://localhost:8180/admin`。

5. **首次使用。** 注册或登录业务账号。首次访问且尚未加入任何空间时，系统自动创建工作空间并授予管理员角色。接下来可[发起第一条研究](#启动后的第一条研究)。

6. **查看状态与暂停。** 镜像路线用 `docker compose @composeFiles ps` 查看状态，用 `docker compose @composeFiles stop --timeout 60` 暂停。源码路线用 `python scripts/local.py stop`。两种方式都保留配置和数据卷。

   需要完整观测栈时，源码路线给 `scripts/local.py` 的 `check`、`start` 和 `stop` 都加 `--observability`。使用预构建应用镜像时，按[完整观测栈](docs/container-packages.md#完整观测栈)准备额外依赖并使用对应的 Compose 文件组合。Grafana 默认在 `http://localhost:3000`。

### 启动后的第一条研究

1. 在工作台确认当前空间。默认资料范围为内部资料。新安装建议先切换到「公开问题（联网检索）」，该模式不读取本地资料、私有历史和个人记忆。
2. 填入下面的公开问题，选择「快速问答」，点击「开始研究」。点击示例只会填入文本。若出现澄清建议，确认后继续。
3. 打开正文引用，核对原文和适用条件。在「答题覆盖」查看未答项，按需补查、追问或导出 Markdown。任务完成、回答完整和审核通过分别显示。

## 两个研究示例

**公开问题 · 核实数据库备份范围**

> 请根据 PostgreSQL 官方文档说明，pg_dump 能否备份整个集群的角色和表空间？请给出原文依据，并说明还需使用什么工具。

**内部资料 · 对照两轮评审**

完成内部资料处理授权后，在「本地资料库」上传[纸桥案例的四份合成 Markdown](docs/examples/paperbridge/README.md)，等待扫描和索引状态变为「可检索」，再选「内部资料（不搜索公开网页）」。该模式关闭公开搜索，配置的模型、嵌入和重排服务仍可能处理数据。

> 纸桥第一版应该只用关键词检索，还是加入向量检索？对照两次评审，说明平均延迟和 P95 能否直接比较，以及上线前还缺哪些证据。

支持 TXT、Markdown、DOCX、PDF 和图片，单文件上限 10 MB，每轮最多 4 张图片。详见[多模态说明](docs/multimodal.md)。

## 版本、镜像与安全状态

[v1.0.1 部署说明](docs/container-packages.md#v101-启动入口)涵盖九个应用角色。对应源码、镜像摘要、检查和真实研究结果以[版本页](https://github.com/WangJinyangX/DeepResearch/releases/tag/v1.0.1)为准。下文仅记录 v1.0.0。

**已发布 v1.0.0 的实际范围：** 企业冒烟和 7 项浏览器回归通过；真实联网 PostgreSQL 案例保留有证据支持的结论，仍标为 `partial`。历史模型效果、检索评测、失败及费用以[完整验收记录](docs/delivery-history.md#2026-12-14-v100)为准，不等同于 v1.0.1 的实际结果。

历次发布的扫描记录、失败和费用范围见[交付历史](docs/delivery-history.md)。部署到目标环境前还需核验身份、网络、告警和恢复能力，见[生产验收](docs/production-readiness.md)。

## 开发、测试与排错

Python 使用 `uv.lock`，Java 使用 `business-backend/pom.xml`，前端使用 `frontend/package-lock.json`。按[贡献指南](CONTRIBUTING.md)运行相关检查，回归示例：

```powershell
uv run --frozen pytest -q tests/test_consistency.py
mvn -B test -f business-backend/pom.xml
npm test --prefix frontend -- --run
```

集成测试使用隔离依赖，真实供应商评测按独立预算和账本执行。常规 CI 包括 Python、Java、前端、真实组件恢复演练与编排浏览器测试。各版实际结果见对应版本页和工作流，失败、取消和跳过状态按原记录保留。

安装失败时先查看对应版本的 `local.py check` 或 Compose 服务状态，不更改预期摘要来接受错误下载，也不要将测试命令指向日常数据。[本机启动排错](docs/operations.md#本机启动排错)保留常见网络、模型、原生构建、身份和资料索引故障的检查方法。

[登录与注册](docs/local-keycloak-login.md) · [运维与备份](docs/operations.md) · [升级与恢复](docs/deployment-security-operations.md#现有数据升级) · [观测手册](docs/production-observability.md) · [源码导航](docs/project-structure.md) · [Java 与 Python 职责](docs/java-python-ownership.md)

## 许可证与参与

独立原创代码和文档采用 [MIT License](LICENSE)，Copyright (c) 2026 W205614。第三方代码、字体、模型、依赖和容器组件保留各自许可，见[第三方说明](THIRD_PARTY_NOTICES.md)。Grafana、Loki、Tempo 和 MinIO／Silo 涉及 AGPL，项目 MIT 不覆盖它们。问题与改进通过 [Issues](https://github.com/WangJinyangX/DeepResearch/issues)／[PR](https://github.com/WangJinyangX/DeepResearch/pulls)讨论；漏洞按[安全政策](SECURITY.md)私下报告。
