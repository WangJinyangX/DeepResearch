# DeepResearch 研究工作台

DeepResearch 帮助团队把公开网页或经授权的内部文档整理成中文研究报告。研究者可以沿引用核对原文，单独补查未回答的问题，再由另一位空间管理员审核结论。

**选定资料范围**　公开研究可以联网查找资料。内部研究按空间权限检索已上传的文档，结合关键词和向量召回。启用外部模型、嵌入或重排前，请先确认资料处理权限。

**核对报告**　点击引用查看原文，在「答题覆盖」里检查证据缺口。补查会保留旧版报告。审核通过后，系统冻结正文、证据和批准范围。

[快速上手](#v103-快速上手) · [真实界面](#从问题到报告) · [两个研究示例](#两个研究示例) · [研究流程与架构](#研究流程) · [开发与测试](#开发测试与排错) · [运维与恢复](docs/deployment-security-operations.md) · [边界与历史验收](docs/delivery-history.md)

## 从问题到报告

**一次真实研究 · v1.0.1**　启用 PostgreSQL 行级安全后，策略管哪些行？表所有者也受约束吗？`FORCE ROW LEVEL SECURITY` 改变了什么？

工作台检索并引用了 [PostgreSQL 官方文档](https://www.postgresql.org/docs/current/ddl-rowsecurity.html)。表所有者通常不受行级策略限制，启用强制模式后也要遵守策略。报告回答了三个子问题，但只保留了 9 条待核验结论中的 8 条。系统删去缺少证据支持的一条，仍将整份报告标为 **`partial`**。[查看这次研究的取消、恢复、检查点与用量](docs/delivery-history.md#2026-12-26-v101)

![v1.0.1 的 PostgreSQL 研究报告。四条候选网页被排除，保留官方文档，三个子问题都能点开查看依据](docs/images/v101-postgres-coverage.png)

点击「查看依据」可逐项核对答案。上图使用 v1.0.1 正式前端回放真实联网结果。[截图来源与回放范围](docs/images/README.md)

**如何核对与送审**　下面换用另一组 v1.0.0 界面实拍，使用测试账号和预置报告演示人工审核。

![v1.0.0 研究工作台，已切换到公开问题，可选择研究模式或填入示例](docs/images/v100-workspace.png)

任务执行结束后，先看「答题覆盖」。下方示例中，报告引用了第 2 页的资料，但还无法判断长期效果。可以选择未答项发起补查，也可以提交限定范围的报告。这里审核人只批准了已有证据支持的内容，正式版仍然保留这个缺口。

| 草稿中的引用与未答项 | 审核后的发布范围与冻结原文 |
| --- | --- |
| [![研究草稿标出未回答的长期效果和原文入口](docs/images/v100-research-report.png)](docs/images/v100-research-report.png) | [![正式版保留限定范围、批准说明与原文](docs/images/v100-report-review.png)](docs/images/v100-report-review.png) |

[手机资料库](docs/images/v100-documents-mobile.png) · [截图来源](docs/images/README.md) · [真实联网研究结果](#版本镜像与安全状态)

## 研究流程

研究任务由 LangGraph 编排。选择「快速问答」「深度研究」或自动判断后，系统根据资料范围执行检索，核对引用并生成草稿。证据不足时，报告会指出哪些问题仍未解决。

```mermaid
flowchart LR
  Q[问题] --> P{资料范围}
  P -->|公开| W[检索网页]
  P -->|内部| D[检索有权访问的资料]
  W --> R[核对原文与生成草稿]
  D --> R
  R -->|补查未答项| P
  R --> A[另一位管理员审核]
  A -->|批准| F[冻结报告与证据]
  A -->|驳回| R
```

- [内部检索](docs/retrieval-document-hardening.md)融合 BM25Plus 与 Milvus 向量结果。可选重排超时或响应无效时沿用融合排序并记录降级。检索和回看原文都检查当前资料权限。
- [补查与审核](docs/evidence-lifecycle.md)保留原报告。补查只合入有证据支持、能填补所选缺口的结论。
- [任务取消与恢复](docs/project-structure.md#修改与测试入口)会检查权限和任务状态。取消时系统记录取消状态并通知 Worker 停止。恢复时，Worker 可复用检查点，也可能重新执行研究流程。任务结束后仍可能标为 `partial`，请检查未答项。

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

Spring Boot 校验身份和空间权限，管理业务事务、研究命令和报告审核。Python Worker 执行研究任务并保存检查点。断线重连后，工作台按事件游标继续显示进度。身份库与业务库独立持久化。

[三个应用镜像](docs/container-packages.md#v103-启动入口)覆盖九个角色。Backend 使用 Wolfi OpenJDK 21 无头运行时，Web 使用 Wolfi 与 Nginx。Agent 镜像也供 Worker、初始化和迁移作业使用。

完整调用路径与本机文件边界见[源码导航](docs/project-structure.md)。云接入、多副本 Compose 和 Kubernetes 是部署入口。目标环境的 IAM、TLS、MFA／SMTP、告警和恢复仍需[部署后验收](docs/production-readiness.md#部署与发布验收)。

<a id="本地快速部署"></a>

## 选择启动方式

| 目的 | 来源与入口 | 需要的工具 |
| --- | --- | --- |
| 获取预构建应用镜像 | [v1.0.3 快速上手](#v103-快速上手) · [正式版与镜像摘要](https://github.com/WangJinyangX/DeepResearch/releases/tag/v1.0.3) | Git、Python 3.11.5 至 3.13、uv、Docker Linux/amd64、Compose v2、[原生编译工具](docs/source-release.md#原生依赖) |
| 从固定源码构建 | [源码启动](docs/source-release.md#克隆后启动) | 同上，Java 和 Node 由 Docker 构建 |
| 修改当前开发源码 | [开发指南](CONTRIBUTING.md#开发环境) | 完整开发检查另需 Python／uv、JDK 21／Maven、Node.js 22／npm |

即使使用预构建应用镜像，首次安装仍需联网构建 MinIO 与 Milvus。完整观测栈另需准备 Grafana。依赖的固定输入和构建方式见[依赖获取说明](docs/source-release.md#运行依赖如何获取)。

## v1.0.3 快速上手

以下命令对应 [v1.0.3 版本入口](https://github.com/WangJinyangX/DeepResearch/releases/tag/v1.0.3)。v1.0.3 已正式公开，源码 Tag、三个 Linux/amd64 应用镜像摘要及 44 份附件均已实际核验；启动前请以版本页上的不可变摘要为准。已有部署请先阅读[升级与恢复条件](docs/deployment-security-operations.md#现有数据升级)。历史 [v1.0.2 正式版](https://github.com/WangJinyangX/DeepResearch/releases/tag/v1.0.2) 的镜像和附件保留，但其冷构建的旧 Jammy 包固定版本已被 Ubuntu 软件源替换；不要把旧版实际匿名安装证据当作新版本验收。

以下命令用于 Windows PowerShell 和 Docker Desktop 的 Linux/amd64 引擎。准备 Git、Python 3.11.5 至 3.13、uv、Compose v2，以及编译 meteorjson 和 Pillow 所需的 [Rust 1.95 或更高版本、Cargo 和 C 工具链](docs/source-release.md#原生依赖)。首次安装还会构建 Milvus 的 C++ 依赖和 GCC 14.4.0 运行库，需要能访问固定上游源码和 Go 模块代理。

1. **初始化。** 在空白父目录执行。先排除同名 Compose 项目、端口和卷冲突。以下命令逐条执行，失败时先排查。

   ```powershell
   git clone --config core.autocrlf=false --branch v1.0.3 https://github.com/WangJinyangX/DeepResearch.git
   cd DeepResearch
   python scripts/local.py init
   ```

   v1.0.2 历史匿名验收曾在两次 Git 克隆失败后使用[固定提交源码归档](https://github.com/WangJinyangX/DeepResearch/archive/82a6f2a08b36bf5c6ccb0d6b49cea2a0d7d80a37.zip)，配合已核验运行依赖安装。该历史结果不证明 v1.0.3 新装或 Git 克隆已通过；冷构建仍需完整 Git 历史。

2. **配置模型与资料权限。** 在初始化生成的私密 `.env` 中填写 `LLM_API_KEY`、`EMBEDDING_API_KEY`。默认 OpenAI 联网搜索，内部资料处理默认关闭。启用内部资料、独立重排或其他搜索服务前，按[模型、搜索及内部资料授权](docs/source-release.md#模型搜索及内部资料授权)确认配置和供应商处理范围。不要提交密钥或覆盖已有私有配置。真实模型、嵌入及搜索可能产生费用。

3. **启动。** 在同一 PowerShell 会话逐条执行以下命令，每条成功后再执行下一条。首次启动时 ClamAV 还会下载病毒特征库。

   ```powershell
   $env:DEEPRESEARCH_PACKAGE_VERSION = 'v1.0.3'
   $composeFiles = @('-f', 'compose.yaml', '-f', 'deployment/compose/compose.core.yaml', '-f', 'deployment/compose/compose.packages.yaml')
   uv run --frozen --no-dev python scripts/local.py prepare --compose-file deployment/compose/compose.packages.yaml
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

在 [Releases](https://github.com/WangJinyangX/DeepResearch/releases) 获取对应源码、验证记录和镜像摘要。应用镜像分为 [Agent](https://github.com/WangJinyangX/DeepResearch/pkgs/container/deepresearch-agent)、[Backend](https://github.com/WangJinyangX/DeepResearch/pkgs/container/deepresearch-backend) 和 [Web](https://github.com/WangJinyangX/DeepResearch/pkgs/container/deepresearch-web)。

v1.0.3 的维护范围是 Milvus 本地中间构建依赖：固定 Ubuntu Jammy curl/libcurl4 官方后续安全版本及对应源码校验，Noble 最终健康客户端入口不变。v1.0.2 修复了切换工作空间后旧请求覆盖会话列表的问题，更新 Keycloak 26.8.4。自动搜索检测到执行权丢失、权限撤销或预算耗尽时，会停止尝试下一家供应商。任务完成不等于完整回答：证据不足时保留 `partial` 和未答项。

[v1.0.3 维护与发布边界](docs/delivery-history.md#v103-维护与发布边界)区分本次维护检查与新制品验收；[v1.0.2 的交付与验收](docs/delivery-history.md#v102-交付与验收)保留正式制品、实际隔离业务、原失败与限定结果、真实调用、安全告警和恢复边界。[v1.0.1 的隔离验收](docs/delivery-history.md#2026-12-26-v101)及其示例仍保留；线上部署还需完成[生产验收](docs/production-readiness.md)。

<a id="v102-快速上手"></a>

**历史安装入口：** [v1.0.2 原版快速上手](https://github.com/WangJinyangX/DeepResearch/blob/v1.0.2/README.md#v102-快速上手)（原冷构建依赖限制见[维护记录](docs/delivery-history.md#v103-维护与发布边界)）。

## 开发、测试与排错

Python 使用 `uv.lock`，Java 使用 `business-backend/pom.xml`，前端使用 `frontend/package-lock.json`。按[贡献指南](CONTRIBUTING.md)运行相关检查，可先执行以下回归检查。

```powershell
uv run --frozen pytest -q tests/test_consistency.py
mvn -B test -f business-backend/pom.xml
npm test --prefix frontend -- --run
```

集成测试使用隔离依赖，真实供应商评测按独立预算和账本执行。常规 CI 包括 Python、Java、前端、真实组件恢复演练与编排浏览器测试。各版实际结果见对应版本页和工作流，失败、取消和跳过状态按原记录保留。

安装失败时先查看对应版本的 `local.py check` 或 Compose 服务状态，不更改预期摘要来接受错误下载，也不要将测试命令指向日常数据。[本机启动排错](docs/operations.md#本机启动排错)保留常见网络、模型、原生构建、身份和资料索引故障的检查方法。

[登录与注册](docs/local-keycloak-login.md) · [运维与备份](docs/operations.md) · [升级与恢复](docs/deployment-security-operations.md#现有数据升级) · [观测手册](docs/production-observability.md) · [源码导航](docs/project-structure.md) · [Java 与 Python 职责](docs/java-python-ownership.md)

## 许可证与参与

独立原创代码和文档采用 [MIT License](LICENSE)，Copyright (c) 2026 W205614。第三方代码、字体、模型、依赖和容器组件保留各自许可，见[第三方说明](THIRD_PARTY_NOTICES.md)。Grafana、Loki、Tempo 和 MinIO／Silo 涉及 AGPL，项目 MIT 不覆盖它们。问题与改进通过 [Issues](https://github.com/WangJinyangX/DeepResearch/issues)／[PR](https://github.com/WangJinyangX/DeepResearch/pulls)讨论。漏洞按[安全政策](SECURITY.md)私下报告。
