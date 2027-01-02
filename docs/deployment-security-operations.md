# 本地部署、最小权限与维护

本页说明本地Compose部署、升级、分权、备份与恢复。外部服务和多副本接入见[云平台手册](cloud-integration.md)，历次执行结果见[证据索引](evidence/production-20261107/README.md)。

## 固定镜像与安全判定

新安装按 [README 启动指南](../README.md#选择启动方式)操作。镜像摘要、发布检查和适用范围见[版本表](../README.md#版本镜像与安全状态)。完整观测栈的依赖准备见[源码启动说明](source-release.md#运行依赖如何获取)。

### 历史镜像基线

历史基线 `b8153f5` 的[CI](https://github.com/WangJinyangX/DeepResearch/actions/runs/42370035398)、[Security 22个作业](https://github.com/WangJinyangX/DeepResearch/actions/runs/42370035403)及[告警规则检查](https://github.com/WangJinyangX/DeepResearch/actions/runs/42370035381)均通过。运行镜像分别验证OS、应用依赖、解释器／JVM和原生组件。

Python采用签名CPython 3.11.18源码构建与锁定的SQLite、zlib运行库；Java 后端当前源码采用签名索引锁定的 Wolfi OpenJDK 21.0.13.1-r3 无头运行时，实际镜像必须再次核验安装库、JRE 文件、ELF 来源与完整包清单；前端构建使用固定摘要的 Node.js 22.24.0 和经 SHA-256 校验的 npm 11.21.3，运行层为锁定来源自行构建的 Wolfi/Nginx。Grafana 的 CSV 构建使用同一 Node.js 基础镜像，直接执行脚本，不调用 npm。实际正式应用镜像身份与兼容性仍以对应版本验收为准。运行时信任数据、JVM和Milvus的维护说明分别见[运行层打包](runtime-trust-packaging.md)、[JVM门禁](native-jvm-security-gate.md)与[Milvus打包](milvus-image-packaging.md)。

该历史基线使用以下归档加载命令。

```powershell
python scripts/fetch_approved_image.py
python scripts/fetch_grafana_fixed_20261107.py
```

MinIO 当时使用独立请求与发布。该阶段的 Grafana 标签为 `deepresearch-approved-grafana:20261107`，完整归档有14个分片，绑定14个ELF和13个重编插件。请求、授权、摘要、加载与更新步骤见[镜像归档手册](approved-image-artifacts.md)。当前核心配置也关闭可选观测栈。

安全判定保留完整原始扫描、独立审查与逐项结论。现有精确授权按制品及绑定输入生效；镜像、源码、配方、扫描条目或严重级别变化后重新复核。历史日历修订和旧制品材料留在原路径，当前使用的标签由Compose及运行清单明确选择。

## 自动 CI 与付费质量评测

普通 `CI` 和 `Security` 继续在提交时自动运行。普通 CI 包含免费离线回归、固定资料验证、Java/前端检查及隔离组件和企业栈验证；真实模型评测使用独立的 `Answer Quality (manual, paid)` 工作流，仅在 GitHub Actions 中手动选择该工作流和 `main` 后运行。

手动入口保留原四项评测、评分门槛、运行时校验、同提交 CI/Security 前置条件和跨重跑累计账本。手动触发不会增加获批额度；余额不足时在构建镜像和调用模型前失败，未执行结果不会记为通过。自动检查与真实模型评测分别记录；历史付费结果保留原供应商、用例和调用账本。

截至 2026-10-29，提交 `ae65c828c7dd54bb57b3e3c37d7593dd6d518523` 的[付费尝试](https://github.com/WangJinyangX/DeepResearch/actions/runs/40725847694)已使用全部获批的 296 次新增调用，生命周期累计 1565 次，余额为 0。答案评测 10/10 通过；研究评测 29/30 通过，最后一题因 `evaluation_budget` 未完成；稳定性和扩展评测未运行。该次完整质量验收未完成。

`RAG Quality (manual)` 也是独立手动入口，默认 `prepare_only=true`：先验证固定制品的祖先源码绑定，加载批准的 MinIO 归档，构建评测镜像，在禁网容器中检查两个评测命令及输出写入权限，再构建并启动隔离的 etcd/MinIO/Milvus，结束后清理该临时项目。此模式不读取供应商密钥，不调用模型、嵌入或重排服务；通过只证明准备流程可用。容器使用 runner 的 UID/GID 写入挂载的评测目录，避免运行镜像用户无权写入结果。

只有已有明确的供应商调用与费用授权时才可取消 `prepare_only`，执行原有检索及问答门槛。该入口不会增加 Answer Quality 的获批额度，也不能以准备流程通过代替真实 RAG 质量结果。本次入口与文档修正仅验证准备模式，不执行付费评测。

2026-10-31，入口修正提交的首次 Security 扫描发现 `pypdf 6.21.2` 新增 7 条 HIGH（CVE-2026-119203 至 CVE-2026-119209）。依照上游 [6.21.3](https://github.com/py-pdf/pypdf/releases/tag/6.21.3) 和 [6.21.4](https://github.com/py-pdf/pypdf/releases/tag/6.21.4) 的修复记录，将最低版本与锁文件更新到 6.21.4；这些告警不继承任何旧制品豁免，最终源码及应用镜像仍须通过新提交的 Security。RAG 工作流的文件指纹同时按原有制品选择与安全门槛重新核对，不改变 Grafana/MinIO 授权、原始报告或高危阻断条件。依赖更新后的静态预算下界证明单独复核：研究及评分调用路径、用例、门槛和其他依赖均不变，只更新依赖指纹；不增加调用额度，不修改累计账本，也不产生新的付费质量结果。

## 现有数据升级

### 冻结原部署

先停止 Grafana 和其他客户端发起新的追踪查询，等在途查询结束。旧版 Tempo 2.10.10 未配置停机延迟时，最后一次查询结束后至少留出 35 秒，再停止 Tempo。其查询前端每 30 秒清理一次空队列，过早停止清理器可能使进程一直等待，最终被强制终止。新版在收到停止信号后保留 35 秒清理时间，Compose 给 Tempo 60 秒退出。覆盖配置应保留这两个时间设置。

确认 Tempo 在期限内以 0 退出且 `OOMKilled=false`。日志中的 `Tempo stopped` 可辅助核对，正常退出时也可能缺少这一行。若退出码为 137，保留原卷和恢复材料，检查是否超时或内存耗尽。升级或恢复后，按已记录的追踪 ID 验证原数据可查，再写入一条测试追踪并在重启后复查。

升级前暂停新写入，确认研究队列、文档扫描与索引任务已排空。即使容器已停止，也要检查库中是否仍有待执行任务，避免恢复或启动时触发外部调用。记录项目名、Docker 上下文、原服务状态、实际镜像、挂载、端口和网络，以及私密配置的加载顺序。所有快照、冷备和恢复日志均保存在受限目录，禁止提交或随构建上下文外发。

对默认 `deepresearch` 单机项目，以下示例使用已安装项目依赖的本机 Python 环境。将 `$RunningCommit` 替换为旧部署对应的源码提交，选择新的输出目录。按原加载顺序用重复的 `--override` 指定需要的覆盖文件。已有完整冻结配置时跳过下面的冻结命令，直接核对其解析结果，再按原顺序将配置文件传给冷备命令。

```powershell
$RunningCommit = 'REPLACE_WITH_RUNNING_COMMIT_SHA'
.venv/Scripts/python.exe scripts/freeze_deployment.py --baseline $RunningCommit --output .cache/pre-upgrade-deployment
```

逐项核对 `rollback-frozen.private.compose.json` 的解析结果与既有容器。对每个挂载都要比较类型、容器路径、读写模式及实际卷名或宿主源路径。尤其检查 `postgres-data` 和 `keycloak-postgres-data`，相同的容器路径可能指向另一份同名数据库。发现错配时先纠正冻结配置，禁止新建空卷代替旧数据。核对环境变量、命令和镜像标识时留意 Compose 对 `$` 的插值，结果只记录差异项和数量。

### 冷备与恢复演练

确保本地已有 `python:3.13-alpine` 辅助镜像和足够空间。在维护窗口按已核对的原配置执行冷备，服务可能短暂停止。下面的目录必须尚未存在。

```powershell
python scripts/recovery.py backup --source-project deepresearch --compose-file .cache/pre-upgrade-deployment/rollback-frozen.private.compose.json --path .cache/pre-upgrade-backup
```

核验 `manifest.json`、镜像归档、命名卷与匿名卷、ClamAV 数据、只读绑定文件，以及业务库和身份库各自的逻辑备份。使用独立的 `dr-restore-*` 项目、空卷和未占用的内部子网验证恢复。先检查冷备逐文件摘要，再比对恢复前后双库的结构版本、行数及关键数据摘要。

下面的完整演练会读取向量、已发布报告和文档片段，在恢复副本创建临时账号、授予访问权限并发起再取消研究。仅对已备齐这些数据的合成环境或获准处理相应内容的备份运行。受限数据可在隔离环境仅还原卷和双库，保持工作进程停止，使用库内统计和摘要核对恢复情况。单独记录业务演练范围。

```powershell
python scripts/recovery.py restore --path .cache/pre-upgrade-backup --project dr-restore-upgrade --subnet 10.254.245.0/24
```

恢复完成后核对 `restore-<项目名>.json`。默认清理恢复容器和网络，恢复卷仍保留。按清单核实归属和恢复依赖后再处理临时资源。

### 更新应用与复验

v1.0.2 到 v1.0.3 的维护范围为本地 Milvus legacy 中间构建软件包锁及正式分发入口；不更改原业务或身份库的迁移与权限规则。[新的固定包和对应源](../deployment/vendors/milvus/jammy-curl-20261228/source.lock.json)仍用原构建/扫描门验证，不能复用与新配方不匹配的本地 Milvus 镜像。旧 v1.0.2 正式应用的真实验收保作历史，不代替新版本的实际启动及正常已有部署升级。

从 v1.0.1 升级到 v1.0.2 时，沿用原 Compose 项目名、私有环境文件和业务卷。在目标版本的配置中，将原有 `keycloak/` 和 `observability/` 公共配置挂载分别指向 `deployment/keycloak/` 和 `deployment/observability/`。保留私有覆盖内容，核对最终挂载的来源、文件摘要和容器内目标。原有恢复点仍按旧路径重放。Agent 源码构建以仓库根为上下文并使用 `backend/Dockerfile`。

从 v1.0.0 跨版本升级时，还需准备好[首次安装](../README.md)所用的工具和依赖构建输入。除三个应用镜像外，核心部署需要核对本地构建的数据库、身份服务、对象存储、向量索引、扫描与初始化角色等依赖。完整观测栈还要核对 Grafana。保留原有数据卷和挂载路径。本版已独立验证隔离恢复与匿名新装，现役环境的日常升级验收仍待完成。不能将隔离副本中的恢复结果当作原环境已处理。

| 依赖 | 核对项 |
| --- | --- |
| MinIO 和 Redis | 沿用了原标签。MinIO 更新了 Silo 的 Go 依赖和 BusyBox r35 构建，Redis 的 BusyBox、busybox-binsh 和 ssl_client 更新至 1.37.0-r24。仅当实际镜像与本版构建记录和运行包清单一致时才可复用。 |
| etcd、Milvus 和 Keycloak | 两个 Go 服务更新了共用的网关依赖，身份服务升级到 Keycloak 26.8.4。保持独立身份库和原账号/权限，检查原覆盖文件没有把新标签改回旧镜像。 |
| PostgreSQL（业务与身份库）、storage-init、ClamAV、alert-token-init | 按目标版本构建记录核对本地配方与软件包清单；同名旧标签不是复用依据。保留独立数据卷、挂载和原告警配置。 |
| Grafana（完整观测栈） | 使用本地构建的 `deepresearch-grafana-source:20270102`，在 13.2.9 上重建 CSV 模块。保留原镜像和 `grafana-data` 卷的恢复点。 |

1. 将原 `--project-directory`、`--env-file`、`-p` 和所有 `-f` 参数按顺序放入 PowerShell 数组 `$deployment`。若使用[生产覆盖](#配置档与资源边界)，将本次启动路径改为 `deployment/compose/compose.production.yaml`，不要修改已冻结的回退配置。保持原项目名、环境文件、身份域、账号权限、数据库、对象存储和索引。缺少独立服务凭据时，先完成[旧版服务凭据迁移](#旧版服务凭据迁移)。使用原文件顺序，在最后的镜像覆盖中按[角色映射](container-packages.md#v103-启动入口)统一固定目标版本的三个平台摘要。不要用新安装的默认配置覆盖存量参数。
2. 根据升级前各容器的实际镜像 ID 为旧镜像保留独立的本机回退标签，保存旧标签与 ID 的对照。尤其要在构建前保护 MinIO 和 Redis 同名标签指向的旧内容。核实 MinIO 的业务挂载和镜像声明的 `/data` 卷，记录并保留原匿名卷的实际名称。依赖没有匹配的构建记录时，先准备 MinIO，再构建 Milvus。新版本要求两个镜像使用同一份 curl 8.24.0。旧镜像即使标签相同，也要核对[二进制摘要](../deployment/security/milvus-noble-20261225-shared-curl-identity.json)。

   在目标版本的完整 Git 检出中，先设置 PowerShell 数组 `$prepareArgs`。将上述项目名和环境文件分别传给 `--project-name` 和 `--env-file`，其余覆盖文件按顺序逐一传给 `--compose-file`。省略启动器已包含的根编排和核心栈文件。启用完整观测时追加 `--observability`，一次准备 Grafana 和核心依赖。分别核对启动器与原编排参数解析出的服务。

   ```powershell
   uv run --frozen --no-dev python scripts/local.py prepare @prepareArgs
   docker compose --parallel 1 @deployment build postgres keycloak-postgres etcd milvus keycloak redis storage-init clamav alert-token-init
   ```

   准备完成后，核对实际镜像和挂载。启用 [Grafana](container-packages.md#完整观测栈) 时确认有效配置没有指回旧标签。

3. 在隔离副本上确认 Redis 持久数据、队列、对象存储、etcd 键空间、Milvus 集合和索引、Keycloak 身份库和原有角色映射，验证旧镜像能读取演练后的数据。单独核对过期键与服务运行产生的元数据。
4. 确认依赖镜像就绪，执行 `docker compose @deployment config --quiet` 和 `docker compose @deployment pull agent backend web`，核对拉取的镜像与目标摘要。执行 `docker compose @deployment up -d --no-build --pull never --wait --wait-timeout 600`，再以 `docker compose @deployment ps -a` 检查一次性作业和常驻服务。启用 Grafana 时，对照构建收据检查实际运行的镜像 ID，打开原有仪表板并验证 CSV 导出。
5. 对照升级前的业务库与身份库，核实研究任务及状态、报告和引用、成员关系、授权、资料与向量索引、身份账号及角色映射。区分迁移、会话、审计及新业务引起的变化。无法解释的差异先保留证据并暂停开放写入。已有身份域需要合法的管理入口完成身份与权限复验，不以隔离新账号或另一个环境的登录结果替代。
6. 使用隔离合成数据检查登录、权限、索引、检索、研究与报告。真实服务调用另按授权验证，分别记录调用、缓存、降级、费用和回答质量。`partial` 只计为部分回答。保留维护窗口需要的恢复材料，清理后复核服务可以独立启动，恢复约定的启停状态。

### 旧版服务凭据迁移

仅在原部署缺少独立服务凭据时执行。冻结旧环境并验证恢复条件后、更新应用前，按实际配置文件路径和部署参数执行以下命令。

```powershell
.venv/Scripts/python.exe scripts/prepare_service_credentials.py --env .env
docker compose @deployment config --quiet
```

凭据准备工具只补充缺失的独立随机密码，保留已有值，首次变更前创建私密的 `.env.before-service-roles`。两者都不得提交或公开。全新部署可在复制 `.env.example` 后执行同一工具，另行填写原有供应商和基础服务密码。

全新部署不安装本机 Python 时，可以手动填写所有独立密码，或用只运行标准库的容器生成它们：

```powershell
docker run --rm --network none -v "${PWD}:/workspace" -w /workspace python:3.13-alpine python scripts/prepare_service_credentials.py --env .env
```

此命令只准备私密配置，不启动业务或访问供应商；已有部署仍应先冻结旧拓扑再生成新凭据。

`bootstrap-db` 是唯一持有旧 `deepresearch` 管理密码的应用数据库部署作业。它在当前数据库原地创建角色，转移 public 下应用关系的所有权，不碰系统目录、不清空表、不替换卷。`migrate` 随后用非超级用户 `dr_migrator` 执行 Alembic、LangGraph 检查点准备和权限收敛。迁移失败时应用不启动。不要用 `REASSIGN OWNED` 对初始化超级用户做全局所有权重分配。

| 角色 | 数据权限与限制 |
| --- | --- |
| 保留的 `deepresearch` | 管理引导和恢复；不传入 Java/Python/监控容器 |
| `dr_migrator` | 应用 schema 所有者，负责版本化 DDL；非超级用户 |
| `dr_java` | 业务控制表写入；runs 仅更新控制状态、更新时间、送审标记，不能写研究正文；审计只追加 |
| `dr_python` | 执行、资料、检索、预算和检查点写入；不能写成员、额度控制、Outbox 或报告发布状态；只能更新快照时效标记；文档策略只可插入继承默认值 |
| `dr_monitor` | 只读容量查询及指定状态列，不能读取研究主题、正文或成员表 |

`scripts/migrate_services.py` 是新表授权的共同入口；Java/Python 写入均用显式表白名单，新权限表不会自动变成执行数据。Python 对会话只可执行清理删除，对修订作业只可更新执行计划和时间，事件不可覆盖更新。运行账号均无 CREATE、CREATEROLE、CREATEDB、SUPERUSER 或 BYPASSRLS。用户、空间和集合边界由业务访问层执行，数据库角色限制各服务的数据写入范围。

生产 Python 配置 `CHECKPOINT_SCHEMA_MANAGED=true`；运行时不执行检查点 DDL。离线 SQLite/开发夹具保留显式开发初始化。

## 文件存储、令牌与网络

`storage-init` 用官方 MinIO SDK 的受限单次程序准备两个身份，不向应用交付 root 凭据：

- `dr-objects`：仅 `deepresearch-documents` 的 `uploads/`、`quarantine/` 对象读写及必要 bucket 查询。
- `dr-milvus`：仅现有默认 `a-bucket` 的对象/分段上传操作。现有 Milvus bucket/prefix 若曾自定义，先核实实际配置并更新策略，不能迁移到空 bucket 冒充数据保留。

两者都不能访问对方的 bucket。MinIO 可能将 ListBuckets 返回为按权限过滤的清单，而不是直接拒绝；验证应检查清单不包含无关 bucket，并实际请求无关对象。

告警令牌和内部业务调度令牌分别保存在两个卷；新版告警使用 `alert-relay-token-v2`，不会重新挂载含旧混合令牌的历史卷。旧混合卷仅为回滚保留，新业务令牌在独立卷生成。Alertmanager/告警转发组件不挂载业务令牌，两个 Worker 也不需要调度令牌。业务、数据库、索引存储、身份持久化、入口和遥测采用必要网络关系；没有挂 Docker socket。远程部署通过TLS入口、身份服务hostname／redirect URI和访问策略保护网络连接。

## 配置档与资源边界

升级前将启动命令、调度任务和私有 COMPOSE_FILE 中的根级 compose.production.yaml 改为 deployment/compose/compose.production.yaml，文件顺序不变。显式构建数据库镜像时使用仓库根上下文和 deployment/docker/Dockerfile.postgres。回退旧版本时同步恢复旧路径。已冻结的历史配置、恢复清单和校验材料按原版保留。

```powershell
# 完整单机环境，含可观测组件
docker compose -f compose.yaml -f deployment/compose/compose.production.yaml config --quiet
# 本地开发源代码挂载，保留 OIDC、扫描、额度和服务角色
docker compose -f compose.yaml -f deployment/compose/compose.development.yaml config --quiet
# 显式不运行可选的完整观测栈
docker compose -f compose.yaml -f deployment/compose/compose.core.yaml config --quiet
```

发布时选择相应配置并在授权维护窗口启动。`deployment/compose/compose.core.yaml` 是有意关闭外部遥测的资源受限模式，不应将该模式写成完整生产监控已启用。完整部署直接使用基本编排；生产覆盖为业务进程增加只读根文件系统、必要 tmpfs 和能力收敛。

所有服务有 CPU/内存/PID 上限和 Docker 日志轮转。默认资源值用于本地运行，容量实测见[本地验收](evidence/production-20261107/README.md)。Prometheus 保留最长15天且最多2GB；日志保留7天、追踪保留3天；这些观测数据与业务正式证据的保留规则分开。历史匿名 Prometheus 卷仍需在重建前核对并按恢复清单保留，不因没有业务引用删除。

## 备份、异机目标与恢复目标

### 核对恢复点

历史恢复报告只说明当时的结果。当前可用恢复点取决于实际保留并核验过的归档、配置、镜像、密钥和对应的校验材料。备份调度、容量探测和告警分别核对。启用自动备份时，先验证恢复集和调度结果，再检查 `DeepResearchBackupStale` 的实际表达式与告警路径。若仍为 `vector(0) > 0`，该规则不会发出备份过期告警。

### 配置调度

现有 `scripts/recovery.py` 继续负责完整冷备和独立项目恢复，备份包含私密数据库、配置、认证材料及镜像。新增调度入口复用该机制，不用只导出一个表的“备份”替代它。

1. 将 `deployment/backup-schedule.example.json` 复制到被忽略的私密维护位置，将示例中的绝对路径换成本机备份目录、状态文件和磁盘位置，核对实际 Compose 覆盖顺序与维护时段。
2. 只有明确启用 `enabled` 和 `maintenance_window_acknowledged` 才允许调度执行。冷备会短暂停止当前服务，检测到活跃研究/索引时拒绝执行；不会为赶上计划强制清空任务。
3. 指定 `remote_target` 时，管理员必须确认它确实位于另一主机，且已落实访问控制和静态加密。复制对整个版本3嵌套清单逐文件核对，不覆盖已有目标。工具无法仅凭盘符证明异机或验证底层加密，这些保留为外部证据。
4. 在已选定维护时段安装任务：

```powershell
./scripts/install_backup_task.ps1 -Configuration <私密配置路径> -DailyAt 03:30
```

安装不会立即执行备份，也不保存 Windows 密码；Docker Desktop 必须在该用户会话中可用。默认维护窗口是上海时间03:15–04:30；机器未开机时没有成功记录，补运行如果已超出维护窗口会拒绝冷备并记录原因，不会在白天突然停服务。安装器要求本机UTC+08，其他时区主机必须先明确换算并核对原生触发器。任务使用互斥锁防止重叠，结果写 `scheduler-status.json`；活跃任务、异常、跳过和过期都不会推进完整备份校验时点。备份不会自动删除。历史恢复包需要按明确清单和回滚需求人工审核保留。

Windows 任务动作强制使用本工作区的 `pythonw.exe`，缺少时拒绝安装，不能回退为可弹出控制台的任务入口。两个任务显式使用当前用户的 `Interactive` / `Limited` principal，不保存密码、不提权；只在该用户登录且 Docker Desktop 可用时执行。无控制台入口通过 `host_task.py` 给实际操作提供隐藏子进程及有效日志句柄；恢复工具全部 Windows 子进程使用 `CREATE_NO_WINDOW` 和隐藏启动标记，不额外启动 PowerShell/cmd。原始任务退出码继续传给计划程序，失败恢复的 `finally` 不变。

备份和探针的 stdout/stderr 以 UTF-8 追加保存到被 Git 忽略的 `.cache/ops/logs/backup.log` 与 `probe.log`，带开始/完成和退出码。可能含凭据的 Docker 原始结果仍按原规则隐藏，失败日志只增加执行程序名称和子进程退出码。日志不自动删除；按当前用户权限保护并人工审核保留。没有可写日志路径时不能产生伪成功。入口静态检查和小型子进程验证不代表已安装任务、已验证桌面调度或已完成日常备份。

核对和撤销计划（撤销只移除计划，不删除备份或私密配置）：

```powershell
Get-ScheduledTaskInfo -TaskName DeepResearch-Verified-Cold-Backup
Get-ScheduledTaskInfo -TaskName DeepResearch-Host-Probe
Unregister-ScheduledTask -TaskName DeepResearch-Verified-Cold-Backup -Confirm:$false
Unregister-ScheduledTask -TaskName DeepResearch-Host-Probe -Confirm:$false
```

证据必须分别记录安装前后任务定义、下次运行时间、`LastTaskResult`、最近成功备份清单和主机探针时点。工具存在不表示已安装、已成功执行或已送达异机；本轮安装和首次完整备份须由日常部署窗口阶段单独完成。

默认RPO目标24小时、RTO目标15分钟，可按部署调整。每次演练记录备份时点、完整恢复耗时、业务校验和实际数据缺口；机外路径、通知收件人、异机恢复及SMTP／MFA分别验证。

## 容量、备份新鲜度与受控告警

`ops-exporter` 使用列级只读监控角色读取数据库体积、连接占用和资料积压；不读 Docker socket、用户正文或私密备份目录。宿主机通过下列命令生成脱敏容量与完整备份校验时点：

```powershell
.venv/Scripts/pythonw.exe scripts/ops_probe.py --backup-root .cache/backup --disk workspace=C:/apps/deepresearch --disk docker_storage=D:/docker-data
```

上述备份安装器同时准备 `DeepResearch-Host-Probe`，默认每5分钟运行一次只读容量采样。快速采样保留最近一次完整备份校验时点，不重新散列所有镜像归档，也不把当前采样时间当成新的备份成功；从未完整校验时保留 0。新鲜度告警需先启用有效的备份规则。每日冷备完成或上面的完整探针命令才逐文件校验恢复包。两种写入使用同一状态锁，避免快速采样覆盖刚完成的备份结果。安装器会拒绝覆盖执行入口不属于本仓库的同名任务。

单次只读快速采样：

```powershell
.venv/Scripts/pythonw.exe scripts/ops_probe.py --config <私密配置路径> --capacity-only
```

手工启动 `pythonw` 时不向终端打印结果；应核对对应日志的 `host_task_finished.returncode` 和状态文件时点。终端重新出现提示符不能代替操作完成或成功证明。

路径必须按当前主机核对；容器内 `/data` 的剩余空间不能替代宿主机、Docker VHDX 和数据库容量。探针缺失或过期、数据库连接占用、容量和文档积压均有告警规则。备份超出 RPO 的告警须另行启用并验证。监控阈值需要随实际容量和业务时段校准。

告警转发对重复状态串行去重，持久化安全指纹/状态，重启后不清空去重历史；不持久化 webhook 地址或原始告警载荷。先用 `deployment/compose/compose.test.yaml` 的受控接收端验证触发、重复抑制与恢复通知，再由管理员配置真实接收端。网络不确定性仍可能产生重复外部通知，不宣称 Exactly Once。未配置 webhook 时返回未启用，不伪装送达成功。

账号恢复需要真实 SMTP 的可达性、发信授权和投递验收；MFA 需要在目标 Keycloak realm 配置并用独立测试账号验证新注册、已有账号、恢复码与会话失效。未进行这些真实外部设施配置时保留 `blocked_external`。

只读核查入口（管理密码从进程环境读取，不作为命令参数）：

```powershell
.venv/Scripts/python.exe scripts/check_identity_readiness.py --base-url <实际身份入口> --realm deepresearch --output <私密或脱敏核查文件>
```

该工具仅请求管理员令牌并读取 realm/required-action 配置，不发邮件、不注册 OTP、不更新用户。`resetPasswordAllowed=true` 只表示开放重置入口，不能代替 SMTP 投递；支持 `CONFIGURE_TOTP` 不表示所有已有用户已强制启用 MFA。

防爆破升级先在隔离 realm 验证，再在维护窗口进入 Keycloak 的 Realm settings → Security defenses → Brute force detection：启用保护、使用临时锁定，建议从5次失败、60秒递增等待、最大900秒开始，结合实际用户行为调整。升级前记录这些设置的旧值；不要删除用户、重导整个 realm 或清除全部会话来达到配置效果。已有部署的 realm import 不会自动更新既存 realm，必须通过受控管理配置并重新读取核对；本轮未静默修改日常 realm，也未声称已实测公网身份防护。

## 观测数据卷的维护窗口迁移

新版显式挂载 `prometheus-data:/prometheus` 与 `alertmanager-data:/alertmanager`，均以 UID/GID65534 使用数据。Alertmanager 明确设置 `--storage.path=/alertmanager`，关闭不需要的集群监听。2026-10-26 的只读核查发现，旧日常这两个目录均来自匿名卷，不能把新命名卷默认为空，也不能删除旧匿名卷。

先冻结旧部署并用冻结配置完成冷备。下列检查可以在运行中执行，不写源数据：

```powershell
python scripts/migrate_monitoring_storage.py inspect --container deepresearch-prometheus-1 --project deepresearch --service prometheus
python scripts/migrate_monitoring_storage.py inspect --container deepresearch-alertmanager-1 --project deepresearch --service alertmanager
```

以下命令只在已经授权的窗口、相关旧容器已停止且完整冷备验证完成之后执行，必须早于新 Compose 创建目标卷。工具本身不会停止、启动、删除或替换源容器。目录示例须改成此次窗口的新目录；已经存在的目录或目标卷会拒绝覆盖。

```powershell
python scripts/migrate_monitoring_storage.py snapshot --container deepresearch-prometheus-1 --project deepresearch --service prometheus --directory .cache/upgrade-monitoring/prometheus
python scripts/migrate_monitoring_storage.py apply --container deepresearch-prometheus-1 --project deepresearch --service prometheus --directory .cache/upgrade-monitoring/prometheus --target-volume deepresearch_prometheus-data --retain-temporary-resources
python scripts/migrate_monitoring_storage.py snapshot --container deepresearch-alertmanager-1 --project deepresearch --service alertmanager --directory .cache/upgrade-monitoring/alertmanager
python scripts/migrate_monitoring_storage.py apply --container deepresearch-alertmanager-1 --project deepresearch --service alertmanager --directory .cache/upgrade-monitoring/alertmanager --target-volume deepresearch_alertmanager-data --retain-temporary-resources
```

工具要求精确 Compose project/service/config-hash 身份、固定源路径和停止状态；有其他运行写入者的源卷会被拒绝。它通过只读 `docker cp` 流保存原数据，核对安全归档路径和逐文件 SHA256/大小/UID/GID/模式，apply 前重新读取源防止旧快照覆盖后来变化。目标只能是该 project 的对应新命名卷。所有拷贝与核验均不连接外网，归档保留在忽略的私密 `.cache`。根目录设为65534:65534/0750，文件保留原权限与所有者；核验失败保留双方数据并停止，不自动重试覆盖。

本次不含清理许可的窗口，apply 必须带 `--retain-temporary-resources`：仅复制和核验两个新 helper 取消 `--rm`，分配唯一名称以及 project/operation/source/invocation 标签；CID、创建命令、实际镜像/创建时间/状态/挂载身份写入私密目录的 `migration-receipt.json`，失败时也保留已创建资源的记录。标签只辅助发现，不能单独作为日后删除依据；helper 与源容器/卷均等待后续独立清理审查。省略该参数仍沿用原 helper 自动移除行为，inspect/snapshot 不受影响。

迁移凭据、旧匿名卷名、原容器和冻结旧配置必须保留到窗口验收与回滚责任人明确放行；后续重建旧容器的替换安排由窗口统一执行。Prometheus 查询历史、Alertmanager silence状态、Grafana dashboard/datasource和只读角色分别核对，不能只用“容器健康”代替数据完整性。两个新命名卷也必须纳入新版冷备。已完成的隔离 synthetic fixture覆盖匿名卷和容器可写层、运行源拒绝、错误 project拒绝、文件一致性和65534读写；这不代表日常迁移已经执行。

## 回滚

回退前用升级前的记录逐一核对旧镜像 ID。对 MinIO 和 Redis 等复用标签的服务，使用独立回退标签作镜像覆盖，按原部署顺序加载，核对最终挂载、配置和镜像，使用 `--no-build --pull never` 防止再次替换。仅检出旧标签不能恢复相同名称下的旧镜像。

先暂停写入并保护升级后的数据，核对旧应用能否读取现有数据库结构及新增字段。兼容时，沿用原项目、挂载、私密配置和已核实的旧镜像，按原角色成组回切。保留新增字段与权限元数据，避免自动执行破坏性 schema downgrade。旧版本如仍依赖旧超级用户，仅在受控回滚窗口使用原私密配置。

结构不兼容或数据异常时，按[冷备与恢复演练](#冷备与恢复演练)在新项目、新卷内成组还原业务库、身份库和关联存储。先核对恢复点以来的新增数据和可接受缺口，再决定是否切换。不要覆盖当前数据或将带演练写入的副本直接作为日常环境。回切后复核镜像、账号与权限、存量研究、引用、索引及审计记录。


## 历史证据与当前安全复核的边界

历史的扫描、独立复核和维护记录中曾包含工作站相关的位置。当前公开树中的历史证据采用脱敏投影或摘要；其不可变原 Git 提交、blob、SHA-256 和当前投影摘要由 [历史证据清单](../deployment/security/historical-evidence-projections.json) 记录。脱敏摘要不是原始扫描结果，也不构成新的风险接受或版本发布许可。

普通源码归档包含正常应用构建与安装所需的源码、配置、部署配方及原许可材料。实际 Java/Python/Web 应用构建和运行使用当前源码，不在历史证据复核目录构建镜像。完整的历史安全证据复核与企业源构建验证需要保留完整 Git 历史的正常仓库 clone；原证据从固定 Git 对象校验，当前源码/真实扫描仍由当前完整门禁核实。缺少所需 Git 历史、原摘要不符或出现未审阅的新发现时，复核应失败，不能用脱敏摘要、旧镜像或跳过检查替代。

CI 的全量 Python质量测试保留原有收集范围；只在隔离的已验证当前源码视图中恢复明确列出的历史原证据，原证据不进入当前源码工作区、构建上下文或公开制品。当前 CodeQL 两个真实扫描门禁继续检查当前提交。

当前公开历史清单也包含压缩证据摘要与已退役的生成式 Python 缓存。原压缩字节和解压内容均须按固定历史 Git 对象复核，公开摘要不等同原始扫描结果。退役缓存不属于当前源码，只用于独立历史字节校验；历史测试的 Python 缓存查找另行隔离。应用源码归档和常规运行时构建不使用历史证据复核目录。正式历史安全及完整质量复核应使用具有完整 Git 历史的检出。
