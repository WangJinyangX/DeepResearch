# DeepResearch 开发指引

研究工作台把公开网页或获授权的资料整理为可审核的报告。先读[项目结构](docs/project-structure.md)和[贡献指南](CONTRIBUTING.md)。

## 按请求路径修改

- `frontend/` 通过 Java 网关访问业务。更改工作空间、任务或报告操作时，验证切换空间、权限变化与请求失败后的页面状态。
- `business-backend/` 管理身份、准入、事务、Outbox 和审核。研究创建、取消与送审沿用现有幂等和权限边界。
- `backend/` 负责 LangGraph、检索、文档索引和 Worker。变更共享状态前对照[数据写入方](docs/java-python-ownership.md)，同步接口、事件和消费方。结构变化在 `migrations/` 追加迁移并验证存量数据与角色授权。
- 修改部署时对照根 Compose、`deployment/compose/` 覆盖文件和[运维手册](docs/deployment-security-operations.md)。Agent 服务共用仓库根构建上下文与 `backend/Dockerfile`，配方本身不得复制进运行镜像。恢复范围包含独立 Keycloak 数据库、对象存储、向量索引和配置挂载。

## 验证与交付

在仓库根目录按[贡献指南](CONTRIBUTING.md#修改与验证)准备环境并选择相关检查。Python 使用 `uv run --frozen pytest` 和 Ruff，Java 使用 `mvn -B test -f business-backend/pom.xml`，前端运行 `npm test --prefix frontend` 和 `npm run build --prefix frontend`。

写入式验证使用隔离的 Compose 项目、端口、账号及卷。研究链路变更需区分离线夹具、真实供应商、缓存和降级。分别核对任务终态、证据、引用和回答完整性。付费评测须明确范围并保留用量记录。

按[源码流程](docs/source-release.md)核验归档，按[镜像流程](docs/container-packages.md)核对实际制品。使用干净检出构建，排除本机配置、恢复包和私有记录。审查绑定的输入变化时保留原证据并重新验证。
