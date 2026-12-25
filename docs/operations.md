# 本地运行与维护

## 使用方式

默认Compose用于个人本地研究和团队功能验证。外部服务与多副本部署见[接入手册](cloud-integration.md)。个人功能交付已可进入按需维护阶段，当前验证基线和启动入口见[README](../README.md)。

升级前核对目标环境的备份计划、最近一次成功记录和可用恢复点。未启用自动备份时，先[手动冷备并验证恢复](deployment-security-operations.md#现有数据升级)。

## 启动与检查

1. 按 [README 启动指南](../README.md#选择启动方式) 选择版本并初始化独立配置。
2. 核心栈只需按对应版本的快速上手操作。若要验证下述完整观测链路，按[源码启动说明](source-release.md#运行依赖如何获取)准备依赖，使用 `uv run --frozen --no-dev python scripts/local.py start --observability`。
3. 完整观测栈启动后执行 `.\scripts\smoke-enterprise.ps1`。该检查不会调用模型或搜索服务，会验证 Web、Keycloak OIDC、Alembic、Redis、`/readyz`、Worker 指标、Prometheus、Grafana 与 OTel Collector。
4. 首次访问且尚未加入任何工作空间时，系统自动创建空间并授予管理员角色。管理员可管理成员、审计、导出和删除。researcher 可研究与上传，viewer 只读。
5. `migrate` 显示 `Exited (0)` 表示迁移成功。暂停源码环境使用 `python scripts/local.py stop`，带上启动时相同的项目名、覆盖文件和观测参数。已有部署继续使用原有配置和启动命令，保留容器和持久化卷。

## 本机启动排错

按 [README](../README.md#v101-快速上手) 取得并沿用同一版本、项目名和 Compose 参数（示例变量 `@composeFiles`）。下表的诊断均先核对目标环境，不启动或覆盖原本机其他实例。

| 现象 | 先检查 |
| --- | --- |
| 配置缺失或 Docker 不可用 | 所选源码版本、Linux/amd64 Engine、`python scripts/local.py check` 的明确错误；`check` 不验证 API 密钥有效性 |
| 下载断流或摘要不符 | 保留失败文件和日志，检查官方获取路径；不修改预期摘要接受错误页面 |
| 网页未就绪 | 用所选路线的同一套 Compose 参数执行 `ps`／`logs`，查看身份、数据库、迁移和 Worker；不要切换项目误查日常实例 |
| 无法调用模型或检索 | 检查对应官方端点、凭据、额度和嵌入配置；不要把官方密钥发给旧代理 |
| 首次构建或特征库下载失败 | `unexpected EOF` 时检查 Docker 引擎到源站的网络，从失败步骤继续。ClamAV 需主库和日更库，上传前用 `docker compose @composeFiles exec clamav clamdscan --version` 核对病毒库版本与日期 |
| Docker 地址池耗尽 | 用 `docker network ls` 和 `docker network inspect` 核对网段，为本项目配置未使用的网段 |
| 内部资料无法索引或研究 | 核对处理授权、扫描状态和文档权限。修改 `.env` 后用原编排参数更新相关服务，单纯重启旧容器不会应用新配置 |

## 资料扫描与索引

默认未授权内部模型处理，索引会被拒绝。按[配置说明](source-release.md#克隆后启动)核对处理范围并授权后再导入。

上传资料先进入隔离区并由 ClamAV 扫描。只有 `ready` 的资料可检索或引用；`quarantined` 和 `scan_failed` 不能建立索引、检索、研究或导出。资料索引由可恢复任务处理，服务重启后会重新处理仍处于 `indexing` 的已通过扫描资料。

## 备份、恢复与回滚工具

- Windows 包装脚本需要仓库的 `.venv/Scripts/python.exe`，可按[开发环境](../CONTRIBUTING.md#开发环境)准备。使用自定义项目名、多个 Compose 文件或冻结配置时，按[现有数据升级](deployment-security-operations.md#现有数据升级)显式指定备份来源。
- 仅在默认 Compose 解析结果与实际部署一致时，才在维护窗口等待在途任务结束后运行 `scripts/backup.ps1`。脚本短暂停止服务、归档数据和精确镜像、保存私有部署快照及哈希，最后恢复原先运行状态。历史验证见[生命周期说明](evidence-lifecycle.md)与[交付记录](lifecycle-delivery-20261020.md)。
- 在新的隔离项目恢复，禁止覆盖原卷。推荐执行备份包内的 `restore.py restore --path <备份绝对目录> --project dr-restore-<唯一名称> --subnet <未占用私网段>`。`scripts/restore.ps1 -BackupPath <目录>` 也只允许新项目，`-ReplaceVolumes` 会明确拒绝。
- 恢复检查账号、权限、正文/引用 SHA、检索及研究接单后取消；不会执行真实外部模型研究。保留本次结果与恢复卷，按对应版本核对。
- 发布前执行迁移；应用回滚可回退镜像。数据库回滚只在该迁移明确提供 downgrade 且已验证时进行。

## 容量与告警起点

个人演示默认每工作空间并发 2 个研究任务。Grafana 只聚合匿名指标：服务可用性、队列积压、成功率、失败类别、节点 P95 和 Token。阈值按真实运行校准；指标标签使用有限类别，用户、主题、文件名、URL和错误正文保留在受权限保护的业务记录中。
