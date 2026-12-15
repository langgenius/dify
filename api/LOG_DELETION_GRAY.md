# 应用日志删除灰度测试

仅用于 `build/test-log-del`。优先在一次性容器里运行命令，无需向公网开放接口，也无需启动常驻 Worker。使用专门的测试工作区和应用。造数会写入实际业务表，可能影响日志列表、统计和定时任务。对共享数据库，先从少量数据开始，观察数据库 CPU、锁等待及业务请求延迟。

## 准备容器

使用 `langgenius/dify-api:build-test-log-del` 或相同构建的完整提交 SHA 标签。复测时固定 SHA 或镜像摘要。配置目标环境的 PostgreSQL、Redis 和应用依赖，设置 `MIGRATION_ENABLED=false`、`LOG_LEVEL=INFO`。不要运行 `flask db upgrade` 或启动 Beat。灰度镜像的入口会拒绝自动迁移。

以下示例在容器的 `/app/api` 下运行。使用 Kubernetes Job 时设置 `MODE=job`，将 `flask` 后面的参数交给镜像入口，例如 `args: ["log-deletion-test", "init-db"]`。每次 Job 的环境变量需单独设置。建议关闭自动重试，避免重复造数。

```bash
flask log-deletion-test init-db
flask log-deletion-test init-db --apply
```

第一条只检查灰度任务表及 External Agent 表组。第二条仅创建 `gray_app_log_deletion_tasks` 和配套索引，可重复运行。已有业务表、`apps` 字段和 Alembic 版本保持原样。External Agent 整组表缺失时跳过相关检查，部分缺失会报错。该检查不涵盖整套应用的版本兼容性，避免将其他业务流量转入测试镜像。

## 跑一轮

```bash
export LOG_DEL_TEST_TENANT_ID='<测试工作区 UUID>'
export LOG_DEL_TEST_APP_ID='<该工作区的测试应用 UUID>'

flask log-deletion-test seed --count 3 --with-files
flask log-deletion-test seed --count 3 --with-files --apply
export SESSION_ID='<复制 seed 输出的 session_id>'

flask log-deletion-test run --session-id "$SESSION_ID"
flask log-deletion-test run --session-id "$SESSION_ID" --apply
export TASK_ID='<复制输出的 task_id>'
flask log-deletion-test task "$TASK_ID"
flask log-deletion-test run --session-id "$SESSION_ID"
```

第一次预览应返回 3。执行后检查 `status=completed`、`deleted=3`、`skipped=0`、`remaining_test_uploads=0`，最后一次预览应返回 0。预览超时或结果为空时不会创建 CLI 任务。CLI 的 `actor_type` 为 `gray_cli`，`requested_by` 记录该组测试用户的 UUID。

- `seed` 默认生成 101 条两天前的日志。可指定 `--count 1..10000` 和 `--days-ago 1..365`。每次写入都会创建独立的测试用户。要验证分页和隔离，分别生成 101 条和 3 条，只删除第一组，再预览第二组。
- 按应用模式生成数据。Chat、Completion 和 Agent Chat 生成会话与消息，Chatflow 额外生成关联运行和节点，Workflow 生成运行、节点与发布日志，Agent 生成来自 Web App 的会话。不会调用模型。
- `--with-files` 为每条日志生成一个独占的上传记录。多条日志另共享一个上传记录。会执行文件引用检查，可能读取同租户的历史输入及外存数据。只回收本组模拟文件的元数据，不上传或删除对象存储中的文件，不派发 Agent 资源回收。
- 任务只接受一组造数标识。服务核对工作区、应用、测试用户 UUID、类型、名称和会话标识后，将条件固定为该 UUID 和造数时的精确时间，执行时再次检查。命令行跳过套餐与开关校验。Service API 仍校验密钥、应用开关和套餐。只有 Owner 可操作开关，授权保存在 Redis，一小时后过期。调用时 `end_user_session_ids` 仅传一个造数标识，`account_ids` 传空数组，时间范围覆盖造数时间。

## 排查和恢复

```bash
flask log-deletion-test task "$TASK_ID"
flask log-deletion-test task "$TASK_ID" --action cancel --apply
# 仅在任务仍处于 pending 或原 Worker 租约已过期时单独运行
flask log-deletion-test task "$TASK_ID" --action resume --apply
```

取消和恢复是不同场景。取消会保留已提交的删除进度，终态任务不能恢复。Worker 中断后按任务 ID 查看 `attempt`、`lease_expires_at`、`error_code` 和进度。灰度默认不运行定时恢复。队首才会执行，恢复会沿用已有进度，仍受 120 秒租约和最多 3 次尝试限制。已失败或取消时可重新预览该组剩余日志，再决定是否新建任务。

如需验证异步分发，用相同镜像和配置启动 `MODE=worker`，再给执行命令加 `--enqueue`。镜像入口限定队列为 `log_deletion_gray`、并发为 1。Redis 队列与调度键使用 `gray_log_deletion_` 前缀。同一工作区后续任务及临时错误后的重试可能进入该队列。无 Worker 时可通过上面的恢复命令处理队首。

按 `task=<任务 UUID>` 检索日志，检查以下内容。

- `Log deletion batch committed` 显示每批的耗时、删除数、跳过数和文件候选数。批次间隔为 100 毫秒。
- `Log deletion files checked` 显示每组的检查数、释放数、耗时和时间预算。最多合并 5 批或 100 个文件。遇到超时会暂停本轮后续文件回收。
- 出现 `failed`、`skipped`、`unprocessed` 时，按文件 UUID 和 `sqlstate` 排查。任务完成只代表日志流程完成。即使 Worker 被强杀、候选日志不完整，仍可用 `remaining_test_uploads` 检查该测试用户的模拟附件余量。恢复只处理未提交的日志，不保证补回之前遗漏的文件。

完成后确认各组预览和附件余量为零，停止一次性容器及专用 Worker。测试用户和灰度任务记录保留供核对。无需回滚业务表或迁移版本。此分支只用于灰度验证，请勿合入发布分支。
