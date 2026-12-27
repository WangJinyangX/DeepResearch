# 项目结构与本地文件

首次部署与使用见[README](../README.md)，开发环境和验证方式见[CONTRIBUTING](../CONTRIBUTING.md)。本文说明现行目录职责与请求路径。

| 目录 | 职责 |
| --- | --- |
| `business-backend/` | Java 业务控制面、身份权限、工作空间、任务与审核发布 |
| `backend/` | Python 研究编排、检索、文档处理与 Worker |
| `frontend/` | Vue 工作台及前端依赖、测试与构建配置 |
| `migrations/` | Alembic 数据库迁移；保留既有迁移及版本顺序 |
| `deployment/keycloak/` | 身份服务的公共配置与初始化材料 |
| `deployment/observability/` | Prometheus、Grafana、日志与追踪配置 |
| `scripts/` | 开发、运维、备份恢复、验证与评测工具；按需阅读，不批量运行 |
| `tests/` | 研究编排与引用核验见 [research](../tests/research/)，资料解析与检索见 [documents](../tests/documents/)，真实组件测试见 [integration](../tests/integration/) |
| `eval/` | 固定评测集、来源、策略、评分与历史验证证据 |
| `docs/examples/` | 单份研究资料和多文档对照示例 |
| `deployment/compose/` | 开发、资源受限、验收、组件验证、性能与告警测试编排 |
| `deployment/cloud.env.example`、`deployment/postgres/`、`deployment/nginx/` | 外部服务配置模板、专用云数据库初始化与 TLS 入口示例；按[接入指南](production-readiness.md)使用 |
| `deployment/kubernetes/` | [应用层清单和迁移作业](../deployment/kubernetes/README.md)，通过生成器维护 |
| `deployment/docker/` | 基础组件、共用构建阶段及验证镜像的配方 |
| `deployment/vendors/`、`deployment/security/` | 上游依赖、锁定来源、安全审查及绑定证据 |
| `docs/` | 使用说明、职责边界、运维与历史交付证据 |
| `.github/workflows/` | CI、安全扫描和模型评测入口 |

## 一条研究请求的调用路径

以工作台发起一条公开研究为例，按请求实际经过的顺序阅读。

1. **提交问题**　[App.vue](../frontend/src/App.vue) 先请求 `POST /api/research/intakes` 判断是否需要确认范围。无需确认时直接提交 `POST /api/research/runs`。
2. **身份与任务**　[ResearchController](../business-backend/src/main/java/com/deepresearch/business/api/ResearchController.java) 接收请求，通过 [WorkspaceAccess](../business-backend/src/main/java/com/deepresearch/business/security/WorkspaceAccess.java) 解析工作空间身份。[ResearchCommandService](../business-backend/src/main/java/com/deepresearch/business/service/ResearchCommandService.java) 创建任务，并写入 `research.schedule` 待发命令。
3. **调度与执行**　[OutboxService](../business-backend/src/main/java/com/deepresearch/business/service/OutboxService.java) 投递命令，[Python 内部 API](../backend/api/app.py) 接受调度。[Worker](../backend/worker.py) 调用 [Runtime.execute_run](../backend/services/runtime.py) 执行[研究图](../backend/research/graph.py)。调整公开检索策略看 [search_policy.py](../backend/research/search_policy.py)，调整内部资料检索看 [documents.py](../backend/services/documents.py)。
4. **进度与报告**　[前端 API](../frontend/src/api.ts) 按事件游标接收进度；工作台加载报告并处理引用点击，[ReportReader.vue](../frontend/src/ReportReader.vue) 负责报告阅读布局。
5. **版本比较**　[发布服务](../business-backend/src/main/java/com/deepresearch/business/service/ReportPublicationService.java) 读取请求者可见的两份报告，核对同一系列后交给 [ReportVersionDiff](../business-backend/src/main/java/com/deepresearch/business/service/ReportVersionDiff.java) 比对正文与证据。旧报告缺少证据快照时按引用 ID 集合比较。

## 修改与测试入口

- 工作空间切换时，[资料库](../frontend/src/useDocumentLibrary.ts) 管理文档刷新、版本和替换状态，[报告发布](../frontend/src/useReportPublications.ts) 管理列表、详情和审核表单。页面只触发这些操作。切换空间或角色后，先前请求的结果不得写入新视图。
- [研究记忆](../frontend/src/useResearchMemories.ts)的偏好草稿跟随登录账号。列表同时包含按当前工作空间和来源权限筛选的研究摘要，因此切换空间或角色后必须重新加载，只有最新一次查询可以更新列表。
- [工作空间诊断](../frontend/src/useWorkspaceDiagnostics.ts)按当前工作空间展示研究指标，只有管理员可加载和恢复死信任务。切换空间或角色时清空旧数据，恢复后的刷新优先于先前发出的轮询。
- 研究上下文由 [research_context.py](../backend/services/research_context.py) 筛选，向量检索后重查工作空间角色和资料授权。权限回归见 [test_document_acl.py](../tests/documents/test_document_acl.py)。
- 启动器与运行时共用 [provider_keys.py](../backend/core/provider_keys.py)。配置改动验证 [test_local_delivery.py](../tests/test_local_delivery.py)。
- 工作空间成员操作由 [useWorkspaceMembers.ts](../frontend/src/useWorkspaceMembers.ts) 维护。前端代理和成员回归随 Vitest 运行。
- 数据库迁移和历史数据升级见 [migrations](../migrations/README.md)。真实组件测试位于 [tests/integration](../tests/integration)，使用独立环境。
- Python 核心层依赖约束见 [test_core_dependencies.py](../tests/test_core_dependencies.py)。安全证据回放与当前候选的扫描分别执行，旧证据不能给新镜像放行。
- [索引契约](../backend/core/embedding_contract.py) 统一模型配置指纹和迁移期间的调用限制。检索与恢复沿用原有指纹，修改时同时验证旧索引可读、访问权变化和缓存失效。
- [Worker 运行时](../backend/services/runtime.py) 负责领取、取消与恢复，执行异常只允许更新该 Worker 已领取的执行代次。[核验契约](../backend/research/verification_contract.py) 筛选有完整来源记录的已核验结论，运行时复查当前权限，再用[报告模块](../backend/research/reporting.py) 输出。恢复部分报告时，同一来源 ID 的核验快照若不一致，排除引用它的结论，只列出保留结论实际引用的来源。部分结果不算完整报告。

## 常用脚本

从仓库根目录使用。先按任务选入口，再核对其运行前提。

| 任务 | 入口与效果 |
| --- | --- |
| 部署与迁移 | [prepare_service_credentials.py](../scripts/prepare_service_credentials.py) 补齐本机配置中的服务凭据；Compose 的迁移作业调用 [migrate_services.py](../scripts/migrate_services.py)，执行 Alembic、索引回填和数据库授权。 |
| 隔离验证 | [验证脚本](../scripts/verification/)分别检查 Linux 解析子进程、PostgreSQL 可靠性与用量、数据库权限、存储身份和回环告警投递。从仓库根目录运行 `python -m scripts.verification.reliability_postgres --help` 查看参数，涉及写入的检查仅在对应隔离环境运行。容器复验时保留仓库内的完整目录结构及脚本依赖，历史记录中复制单文件到临时目录的命令只适用于原版本。可靠性检查默认只输出到终端，指定 `--output` 时只新建报告，不覆盖原件。 |
| 用量并发验证 | 在隔离网络的 `postgres:5432` 上准备专用库 `dr_opt_usage`，完成角色初始化和迁移，创建 ID 与测试用户 ID 相同的工作空间并授予该用户成员身份。只向探针进程注入 `ISOLATED_USAGE_PROBE=dr-opt-acceptance` 和该库 `dr_python` 的 `ISOLATED_USAGE_DB_PASSWORD`，运行 `python -m scripts.verification.usage_postgres --workspace <测试用户ID>`。探针不读取 `.env`，不使用应用的 `DATABASE_URL`，核实实际库、角色和成员关系后写入合成用量记录。 |
| 离线基线 | `uv run --frozen python scripts/evaluate.py --verify` 在临时 SQLite 和演示模式下运行 [固定用例](../eval/frozen_cases.json)。只检查完成状态、路由事件、来源数量和核验计数，保留 JSON 和 Markdown 摘要。 |
| 评测 | [回答质量工作流](../.github/workflows/answer-quality.yml) 调用 [evaluate_research.py](../scripts/evaluate_research.py)；[检索质量工作流](../.github/workflows/rag-quality.yml) 默认只准备环境。真实供应商评测会产生费用。 |
| 压测 | [k6 场景](../scripts/k6/) 仅用于隔离环境。[健康检查](../scripts/k6/load-health.js) 通过 `BASE_URL` 选择目标，`VUS` 和 `DURATION` 控制负载。[认证读取](../scripts/k6/load-authenticated-read.js) 需要隔离环境签发的测试令牌。 |
| 系统压测 | [性能编排](../deployment/compose/compose.performance.yaml) 中的 `performance-k6` 只读挂载场景目录，默认运行[阶梯负载](../scripts/k6/load-system-k6.js)。[稳态负载](../scripts/k6/load-system-steady-k6.js) 需要至少 32 个测试身份。两个场景都从隔离卷读取 `/load/tokens.json`。 |
| 运维：本地备份轮换 | 从根目录手动运行 [install-backup-task.ps1](../scripts/install-backup-task.ps1)，无必填参数。它注册或覆盖 Windows 任务 `DeepResearchDailyBackup`，默认 02:00 调用 [backup-retention.ps1](../scripts/backup-retention.ps1)，保留最近七份并清理过期备份。 |
| 运维：校验冷备与容量探测 | [运维手册](deployment-security-operations.md#配置调度) 使用 [install_backup_task.ps1](../scripts/install_backup_task.ps1)，必填 `-Configuration` 私密配置。它在宿主机注册 `DeepResearch-Verified-Cold-Backup` 与 `DeepResearch-Host-Probe` 两个任务，分别调用 [scheduled_backup.py](../scripts/scheduled_backup.py) 和 [ops_probe.py](../scripts/ops_probe.py)。安装这两类调度均应在明确选择备份策略后进行。 |
| 当前构建 | [local.py](../scripts/local.py) 选择核心或完整观测栈，调用固定的构建脚本。首次部署见[启动方式](../README.md#选择启动方式)。 |
| 交付检查 | [check_release_startup.py](../scripts/check_release_startup.py) 核对版本和镜像角色。[Security 工作流](../.github/workflows/security.yml) 选择扫描和审查工具。 |
| 历史制品 | [fetch_approved_image.py](../scripts/fetch_approved_image.py) 和 [fetch_grafana_fixed_20261107.py](../scripts/fetch_grafana_fixed_20261107.py) 供对应的历史归档回放。日期命名的脚本也可能仍被当前构建引用，调整前检查调用方和证据绑定。 |

### 在隔离环境验证认证读取

[认证压测驱动](../scripts/verify-authenticated-load.py) 会创建临时 Keycloak 客户端和用户，读取 `/api/metrics` 并写入测试工作空间。只在已启动的本机隔离栈运行，使用独立的身份库、业务库和私有配置。项目名须为 `dr-load-*`。例如，以下命令假设已用 `dr-load-demo` 和同一测试配置启动该栈。

```sh
uv run --frozen python scripts/verify-authenticated-load.py --project-name dr-load-demo --env-file .local/load/.env --vus 1 --duration 30s
```

脚本只从指定文件读取测试管理员密码 `KEYCLOAK_ADMIN_PASSWORD`，不读取仓库根目录的日常 `.env`，也不展开环境变量。它核对本机 Docker 中 `web`、`backend`、`keycloak`、`postgres`、`keycloak-postgres` 的 Compose 项目、服务和唯一运行容器，确认两个数据库使用该项目默认命名的数据卷，并要求 Web 与 Keycloak 分别只有一个绑定到 `127.0.0.1` 的 HTTP 端口。k6 使用该 Web 容器的网络。运行中不要重建或切换服务。

退出时按本轮用户 ID 从已核实的 PostgreSQL 容器清理测试记录，再核对 Keycloak 目标并移除临时身份。若中断或清理报错，检查该隔离栈的残留再复用。结果保存在 `.cache/verification/authenticated-load.txt`，只反映认证读取负载。

## 示例与运维配置

- [单份研究资料](examples/research-notes.md)可用于首次上传，[多份资料](examples/paperbridge/)用于对照来源。
- [备份调度示例](../deployment/backup-schedule.example.json)默认禁用。按[部署手册](deployment-security-operations.md)在私有位置配置调度。

## 根目录入口

- `pyproject.toml` 与 `uv.lock` 分别声明和锁定 Python 依赖，应配套保留。
- `main.py` 是 Python 入口；`alembic.ini` 配合 `migrations/` 使用。
- `compose.yaml` 是默认部署编排；`deployment/compose/compose.production.yaml` 用于生产覆盖。变更路径前核实已有容器的配置引用和恢复入口。
- `deployment/` 是唯一部署目录。Python 的本地依赖锁、镜像内 Rust 编译器包装脚本和对应源码清单共用 `deployment/vendors/` 相对路径。编排、共享配方、身份配置和监控配置按职责分目录，避免在构建和交付时复制或改写供应商目录。
- `deployment/compose/` 按运行场景保存覆盖配置和独立编排。覆盖文件以根目录 `compose.yaml` 为第一份配置；`compose.cloud.yaml` 是独立的外部服务应用编排，不叠加根目录配置。单独使用独立编排时，显式指定 `--project-directory .`，保持构建上下文和挂载路径以仓库根目录为基准。
- Agent 配方放在 [backend/Dockerfile](../backend/Dockerfile)，从仓库根目录构建。默认和云端编排中的各个 Python 服务复用同一配方。目录构建通过 `.dockerignore` 排除配方；为兼容不会读取该规则的归档流构建，非最终阶段还会从暂存源码中移除顶层配方。最终镜像只复制已过滤的源码树，两种入口均保留业务模块、排除构建配方，且不依赖新版 Dockerfile 解析器的排除参数。
- Milvus 的旧版构建阶段仍使用 [原始配方](../deployment/docker/Dockerfile.milvus)。构建工具先校验原始字节，再生成锁定依赖的构建输入。PostgreSQL 配方由业务数据库和身份数据库共用，数据分别持久化。
- 早期 Grafana 和 MinIO 固定镜像的配方仅用于审核重放。校验器从提交 `6bec3f00d883f0de0aac89b29d3a30cd7325fdf3` 读取原件，并拒绝根目录中同名文件。历史校验需要完整 Git 历史。
- Grafana、MinIO 和 Milvus 的旧构建图、扫描原件及重复的源码取证副本可从 [v1.0.1 原始记录](https://github.com/WangJinyangX/DeepResearch/tree/b4bd48e0c98536f142c0c15243b377991700c2f5/deployment/security) 重放。完整质量检查在独立临时目录验证文件名和内容摘要，结束后释放。当前依赖清单、构建输入和正式镜像须分别核对。
- 组件配方按服务命名，例如 `deployment/docker/Dockerfile.tempo`，可从相应 Compose 服务的 build 配置追到配方；构建上下文仍是仓库根目录。
- `.env.example`、`.dockerignore`、`.gitattributes`、`.gitignore` 保留在根目录。
- Java 的 `pom.xml` 在 `business-backend/`；前端的 `package.json` 和 `package-lock.json` 在 `frontend/`，不移动到根目录或删除锁文件。

## 公开指引与本机文件

根目录 [AGENTS.md](../AGENTS.md) 随源码分发。仅供本机使用的配置、维护记录和恢复材料应留在 Git 忽略范围。构建镜像使用独立干净检出，Git 忽略规则不会自动过滤 Docker 上下文。

- 保留实际部署使用的环境文件、端口和网络覆盖配置。迁移前核对容器的实际挂载和数据库。
- 运行数据、研究资料和索引需按恢复职责保护。清理构建输出前检查是否仍有评测账本、扫描证据或回退输入依赖它们。

## 编排命令

以下命令从仓库根目录运行；`config --quiet` 只解析配置，不启动服务。

```sh
docker compose -f compose.yaml -f deployment/compose/compose.core.yaml config --quiet
docker compose -f compose.yaml -f deployment/compose/compose.development.yaml config --quiet
docker compose --project-directory . -f deployment/compose/compose.verify.yaml config --quiet
docker compose --project-directory . -f deployment/compose/compose.verify.yaml -f deployment/compose/compose.performance.yaml config --quiet
```

### 隔离系统压测

只在专用的 Linux/amd64 Docker 环境中从同一提交的干净源码根目录执行。将 `DR_PERF_PROJECT` 设为未使用的项目名，先核实没有同名容器、网络和卷。构建会写入固定镜像标签，项目名不能隔离镜像。不要使用日常 Docker 环境、已有身份库、真实资料或私有配置，也不要向外部服务发起压测。清除继承的 Compose 覆盖和 profile 设置。

本机先构建 [MinIO](../scripts/build_minio_alpine_20261121.py) 和 [Milvus 构建输入](../scripts/build_milvus_legacy.py)，后者默认同时准备 legacy 与 native 两个镜像。压测独立编排使用与启动器相同的依赖准备函数，结束后回收本次临时镜像导出。仅有验证镜像无法完成冷启动。以下 Bash 步骤使用[组件编排](../deployment/compose/compose.verify.yaml)和[性能覆盖](../deployment/compose/compose.performance.yaml)，仅在前一步成功时继续。

```bash
(
  set -e
  : "${DR_PERF_PROJECT:?请先指定并核对全新隔离项目名}"
  perf_compose() {
    docker compose --project-directory . -p "$DR_PERF_PROJECT" \
      -f deployment/compose/compose.verify.yaml \
      -f deployment/compose/compose.performance.yaml "$@"
  }
  perf_compose config --quiet
  uv run --frozen --no-dev python -c 'from scripts.local import prepare_dependencies; prepare_dependencies(observability=False, verify_only=False)'
  docker build -f backend/Dockerfile -t deepresearch-verify-base .
  docker build -f deployment/docker/Dockerfile.verify -t deepresearch-verify .
  perf_compose up -d --build --wait --wait-timeout 600
  perf_compose --profile performance run --rm --no-deps performance \
    python scripts/load_system_performance.py --principals 64 --tokens-file /load/tokens.json
  perf_compose --profile performance run --rm --no-deps performance-k6
)
```

[身份准备脚本](../scripts/load_system_performance.py) 会在临时 `deepresearch-perf` realm 创建或更新客户端和测试用户。指定 `--tokens-file` 才会写入共享卷并在签发后退出，省略该参数会执行另一套负载。只在签发成功后运行 k6。改测稳态时把最后一条命令末尾的 `performance-k6` 改为 `performance-k6 run /scripts/load-system-steady-k6.js`。场景请求 `/api/threads`，压测结果不能代表真实模型研究吞吐。

不要打印或导出令牌。成功或中止后都要核对资源归属并清理本轮容器、网络和卷，包括保存令牌的 `performance-data`。历史压测记录中的路径和准备步骤仅对应当时的版本。

两项系统场景每档至少需要一个 200，除 429、503 以外的错误必须为零。另看摘要中的实际执行量、限流和丢弃迭代。退出码不保证任何吞吐或延迟目标。

### 故障演练

使用 [组件验证](../scripts/verify_components.py) 的 `--drill` 路径检查 Worker 中断后恢复、Redis 拒绝写入和 Milvus 降级。先确认专用环境中没有同名 `dr-verify` 资源，脚本会回收该项目的数据卷。Milvus 停机时基础读取仍可用，向量检索能力应标为不可用。

## 手写源码格式

Vue 和 TypeScript 使用两空格缩进，Java 和 Python 使用四空格缩进；根目录的 [.editorconfig](../.editorconfig) 将设置限定在应用源码路径。Python 格式试点为 `backend/api/`，从仓库根目录运行 `uv run --frozen ruff format --check backend/api`；这是本地格式检查，CI 当前执行 Ruff lint。固定语料、安全证据和上游快照按 [.gitattributes](../.gitattributes) 保留原始字节。

## 历史评测材料

[2026-10-26 优化交接原件](https://github.com/WangJinyangX/DeepResearch/tree/b4bd48e0c98536f142c0c15243b377991700c2f5/docs/evidence/optimization-20261026)保留在 v1.0.1 对应提交。复核当时的报告、清单和生成器时使用该提交的完整目录，避免以当前部署文件改写旧结论。现行代码继续使用冻结用例、调用策略和盲评装包工具，并保留审核投影和 Grafana 引用的原始记录。

## 整理与验证

历史记录从 [交付索引](delivery-history.md) 查询。报告与截图只证明各自提交和场景下的结果，不能仅因日期较早就删除。

只调整文档和忽略规则时，检查 Git 差异、文档本地链接、私人文件的忽略状态及移动前后哈希；不需要为此启动服务。结构或入口发生变化时，再按影响范围选择离线检查。

真实模型评测是独立流程，可能产生供应商费用；不要把 `evaluate_*.py`、模型质量工作流或容器验证脚本当作普通清理检查批量执行。
