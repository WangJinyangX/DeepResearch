# 参与开发

先阅读[项目首页](README.md)、[源码导航](docs/project-structure.md)和[Java／Python 职责](docs/java-python-ownership.md)，在独立分支上完成一个明确问题的修改。

## 开发环境

Python 使用 3.11.5 至 3.13 和 `uv`，Java 使用 JDK 21 与 Maven，前端使用与 [CI](.github/workflows/ci.yml) 一致的 Node.js 22。运行集成测试需要 Docker Linux 容器环境。测试使用独立项目和 Testcontainers 依赖。

同步 Python 环境前准备 Rust 1.95 或更高版本、Cargo 和兼容的 C 编译工具链。项目通过 [uv 配置](pyproject.toml) 固定构建工具 `maturin==1.17.3` 和仓内的 `meteorjson` 回移源码。另用同一套 C 工具链编译 [Pillow 的 ImageMath 回移](deployment/vendors/pillow-13.0.0/README.md)。请勿用 PyPI 同版本包替代。Windows 工具链与验证范围见[原生依赖](docs/source-release.md#原生依赖)。

```powershell
uv sync --all-groups --frozen
npm ci --prefix frontend
```

完整应用开发可先在独立克隆和私密配置中沿用 Docker 编排。`main` 是开发分支，已发布源码 Tag 和镜像分发 Tag 的来源见[版本表](README.md#版本镜像与安全状态)。Python 容器热更新使用已有覆盖：

```powershell
git clone --config core.autocrlf=false --branch main https://github.com/WangJinyangX/DeepResearch.git DeepResearch-dev
cd DeepResearch-dev
python scripts/local.py init
# 填写该独立目录的私密 .env，再按机器实际选择端口覆盖。
python scripts/local.py check --project-name deepresearch-dev --compose-file deployment/compose/compose.development.yaml
uv run --frozen --no-dev python scripts/local.py start --project-name deepresearch-dev --compose-file deployment/compose/compose.development.yaml
# 暂停时保留相同参数与数据。
python scripts/local.py stop --project-name deepresearch-dev --compose-file deployment/compose/compose.development.yaml
```

覆盖文件只把 Python `backend/` 只读挂入 Agent／Worker，并让 Agent 使用 `--reload`；Java 和 Web 仍按正常 Docker 配方构建。新项目名不能避免宿主端口冲突，端口覆盖需显式追加，启动与停止保持同一顺序。

需要观测组件时，启动和停止都追加 `--observability`。源码启动器准备 MinIO 和 Milvus，观测栈还会构建本地镜像 `deepresearch-grafana-source:20270102`。从旧版升级时先备份 Grafana 数据卷，重新构建并检查仪表板与 CSV 导出。新配方更新网页资源、源码映射及完整性摘要，旧标签不能代替新镜像。使用 `--no-build` 仍要校验已有镜像和构建收据。Grafana 没有作为公开第三方 Packages 分发，具体依赖与命令见[源码启动](docs/source-release.md#运行依赖如何获取)。

前端联调时先启动独立开发栈，再执行 `npm run dev --prefix frontend`，使用 `http://localhost:5173` 登录。Vite 默认通过 `http://127.0.0.1:8080` 访问 Java 业务入口。网关使用其他端口时，在运行前将环境变量 `DEEPRESEARCH_DEV_PROXY_TARGET` 设为网关的 HTTP(S) 源地址。直接连接 Python 会缺少研究预检、成员管理和审核接口。不要将开发进程指向日常数据库。

本地凭据使用 Git 忽略的私密配置。提交日志、截图或复现材料前移除访问令牌、密钥、真实资料与账号信息。新增依赖应说明官方来源、许可、维护情况和集成成本；第三方源码与资产保留原版权及许可证。

Trail of Bits 承诺将 [meteorjson 的安全维护](https://blog.trailofbits.com/2026/12/10/unpatched-critical-vulnerabilities-in-orjson/)持续到 2027-05-31。请在此之前复核维护状态与替代方案。更新回移包时同步核对[对应源码和许可](THIRD_PARTY_NOTICES.md#meteorjson-回移构建)，并运行 `uv run --frozen pytest -q tests/test_meteorjson_distribution.py`。

## 修改与验证

复用现有鉴权、事务、异常和任务状态机。先验证可复现问题，再测试真实实现与直接调用方。仅修改文档时检查链接、命令与格式；业务改动选择关联测试，例如：

```powershell
uv run ruff check backend tests scripts main.py
uv run pytest -q tests/test_consistency.py

# 提交前核对文档、迁移输入和核心模块依赖
uv run --frozen pytest -q tests/test_project_guides.py tests/test_migrations.py tests/test_core_dependencies.py

# 提交后核对 CodeQL 证据并在隔离视图运行完整 Python 测试
uv run --frozen python scripts/run_history_aware_quality.py

# Java 改动；集成测试会使用独立 PostgreSQL 容器
mvn -B test -f business-backend/pom.xml

# 前端改动
npm test --prefix frontend -- --run
npm run build --prefix frontend
```

`scripts/run_history_aware_quality.py` 需要完整 Git 历史及已提交的干净源码。它先核对当前 CodeQL 证据，再在隔离的历史证据视图运行完整 Python 套件。直接在工作目录运行依赖原始历史字节的测试会读到公开归档中的投影文件，不能替代该流程。

Python、Java 和前端由三个独立作业执行。完整自动检查由 [CI](.github/workflows/ci.yml)、[Security](.github/workflows/security.yml) 和[告警规则工作流](.github/workflows/observability.yml)执行。提交后检查对应提交的结果，记录条件跳过和仍需目标环境验证的项目。

Go 依赖锁审查和下方 Grafana 重放命令使用仓库外的系统临时目录。运行前请检查 `TMPDIR`、`TEMP` 或 `TMP` 的有效路径。两个入口均从固定提交读取快照，核对 Git 树和工作文件后只在当前进程内复用，正常退出会释放临时目录，不登记持久工作树。异常中断后若有残留，先确认进程已退出及目录归属。

构建 Grafana 时，使用 `scripts/ci_reviewed_image_cache.py` 的 `run --artifact grafana --output-dir .cache/grafana-donor` 入口准备供体镜像，每次使用新的输出目录。缓存键包含供体使用的 28 份插件锁。冷构建分别从对应 Git 树提取 20261112 和 20261114 的构建输入，在输出目录中保存各自的 `input-manifest.json`。两代插件锁不同，复核时请按清单核对文件与摘要。缓存命中后仍需验证镜像实际内容和运行配置。

Grafana 旧版第三方源码和许可映射保存在[原始审核提交](https://github.com/WangJinyangX/DeepResearch/tree/78a19df9dfa6f072af6ebe40ff99cf164d0c4ff8/deployment/security/grafana-source-20261110-evidence/extra22)。可在仓库根目录运行以下命令，重新核验原始源码、依赖及全部编译目标。

```bash
uv run --frozen python -B -m scripts.review_snapshot
```

历史镜像测试使用完整 Git 历史回放对应审查提交。修改 Dockerfile、原生补丁或应用代码后，须用当前检出和新镜像执行 Security 工作流中的制品核验。若绑定的输入发生变化，保留原始报告并重新审查。不要将历史测试快照用作新制品的放行依据。

历史正式 `v0.1.3` 工程提交 `78a19df9dfa6f072af6ebe40ff99cf164d0c4ff8` 的 [CI](https://github.com/WangJinyangX/DeepResearch/actions/runs/42968387539)4 项与 [Security](https://github.com/WangJinyangX/DeepResearch/actions/runs/42968387608)22 项成功，[三个 Packages](https://github.com/WangJinyangX/DeepResearch/actions/runs/42977626649)发布、实际匿名拉取和日常验收均完成。四个隔离浏览器用例及资料研究引用检查通过，模型使用固定夹具；其 Windows TCP relay 与日常普通端口验收分别记录。另复用 2026-11-10 从同一未变化 Agent 制品执行的两次官方 API 契约探针（JSON、3072 维嵌入，0 重试、原预算上限 1 USD）；本次没有追加调用，不为文档或重测重置账本。版本与组件来源见[镜像说明](docs/container-packages.md)。

正式版安装步骤和镜像来源见 [README 版本表](README.md#版本镜像与安全状态)。历史验收和豁免只适用于对应提交。

真实模型、嵌入、搜索和重排评测有单独的付费入口与累计账本。执行前确定调用类别、次数和预算；已有账本及失败记录随结果保留。常规回归使用受控替身，详见[模型验证](docs/production-readiness.md#openai-配置与四次真实验证)。

修改评测用例时说明原判定为何不符合预期，并补充正反回归；同义表达修正不放宽无依据事实、引用或拒答约束。保留修改前的原始结果，区分历史输出重新判分与新的真实调用。

### 真实联网浏览器验收

[联网用例](frontend/e2e/enterprise.e2e.ts)会调用模型和搜索服务。获得费用授权后，在独立终端准备 Playwright Chromium，确认测试库、卷和身份服务均与日常环境分离。

1. 用 `E2E_COMPOSE_PROJECT` 指定隔离项目，`E2E_COMPOSE_FILES` 按加载顺序列出编排文件，用分号分隔。将 `E2E_BASE_URL`、`E2E_KEYCLOAK_BASE_URL` 分别设为该项目 Web 和 Keycloak 的 HTTP 回环地址，核对端口与 OIDC 回调。通过私密环境变量提供隔离项目的 `E2E_KEYCLOAK_ADMIN_PASSWORD`。[启动脚本](scripts/e2e-enterprise.mjs)会创建临时账号并清理测试数据。中断后先核对残留。
2. 保持 `CI` 和 `E2E_PREVIEW` 未设置，避免自动重试和预览站点。仅在本轮设置 `E2E_LIVE=1`，将 `E2E_GREP` 设为 `live research workflow`，为 `E2E_LIVE_ROUND` 选用新名称（如 `run-01`）。从仓库根目录运行 `npm run test:e2e:enterprise --prefix frontend`，在 `.cache/eval/live-browser/<轮次>/` 核对[三道题](eval/live_research_cases.json)的结果和失败记录。`partial` 只计为部分回答。
3. 独立评分也会调用真实模型。确认评分费用获授权且三份结果齐全后，在根目录运行 `uv run --frozen python scripts/evaluate_research.py --live --cases eval/live_research_cases.json --external-results .cache/eval/live-browser/run-01 --output .cache/eval/run-01-review.json`。将两处 `run-01` 换成本轮名称，确保评分文件尚不存在。分别记录研究与评分用量。原始结果和浏览器跟踪文件留在本机。

## 接口、数据和部署材料

数据库改动新增 Alembic 迁移，保留已执行版本；同步角色授权白名单与旧数据升级验证。共享表新增字段时明确 Java、Python 的写入方。账号、资料与报告变更覆盖权限、并发和重复请求场景。

写入式浏览器、容量、迁移和恢复验证使用独立项目、凭据、端口和数据卷。恢复工具、告警与外部服务配置见[运维手册](docs/deployment-security-operations.md)和[接入手册](docs/cloud-integration.md)。

镜像归档、上游锁和原始安全材料按精确制品身份管理。变更相关源码或构建输入后，按[镜像加载与门禁](docs/approved-image-artifacts.md)重新构建、扫描和审查，保留原始报告及原授权记录。生成文件应修改生成器后重新生成。

## 提交说明

说明触发条件、修改后的行为、验证命令及结果。接口或部署参数变化时同步调用方和文档；证据注明提交 SHA、工作区状态及实际服务版本。安全漏洞通过 [SECURITY.md](SECURITY.md) 中的私有渠道报告。

## 发布前核对

应用交付采用 Docker/OCI 镜像；Maven 保留源码编译、测试和镜像内 JAR，不执行 `mvn deploy`。源码版本按[源码流程](docs/source-release.md)核对归档、检查和 CI，应用镜像按[Packages 流程](docs/container-packages.md)完成实际候选、许可材料、匿名拉取、运行与适用日常验收。产品版本集中说明源码与镜像对应关系；测试轮次不新建版本，不覆盖公开 Tag／附件／镜像。现有应用制品和独立第三方 `artifact-*` 保留其实际来源与材料职责，不能只因名称删去获取入口。常规应用发版不自动上传 Packages 或部署生产；显式手动工作流的输入和权限须先核对。未完成检查、条件跳过和许可缺口分别记录。

Docker 构建从按 LF 检出的纯源码或已核验的源码归档开始。使用独立的测试配置，检查未跟踪文件、命名上下文和实际 COPY 范围。Git 忽略规则不控制构建输入。默认上下文排除 `.cache/` 和各级 `.local/`，配方专属的忽略文件可能覆盖默认规则。构建目录内不要存放凭据、私密日志、恢复包或本机验收记录。修改根 `.dockerignore` 时，重新核对受影响的镜像、缓存和当前审核绑定，保留历史审核原件。
