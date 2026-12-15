# 应用日志删除灰度测试

**此镜像能删除真实日志和文件。** 仅用于 `build/test-log-del`。建议使用内网独立实例和专门的测试应用。先预览，再提交。新任务不会回滚已提交的删除，附件回收可能影响其他已完成工作流或标注中的文件链接。

## 灰度版与正式版的区别

| 项目 | 灰度版 | 正式版设计 |
| --- | --- | --- |
| 任务表 | `gray_app_log_deletion_tasks` | `app_log_deletion_tasks` |
| 应用设置 | 不改 `apps`。日志删除开关固定开启，关闭请求返回 403 | 使用 `apps.enable_api_log_deletion`，默认关闭，Owner 管理 |
| Service API | 保留有效凭证、应用 API 总开关、工作区、应用归属和模式校验，跳过日志删除专用开关和付费套餐检查 | 额外校验专用开关及 Cloud 套餐 |
| 处理范围 | 按请求条件处理该应用的历史日志，可选真实用户、账号或全部用户 | 相同 |
| 运行方式 | 独立 Redis 键和 `log_deletion_gray` 队列，单 Worker 并发 1，默认无定时恢复 | 正式工作队列和定时恢复 |

灰度表记录筛选条件、申请人、状态、租约、游标、统计和错误。它不存放日志副本。连接同一数据库时，会话、消息、工作流、附件及对象存储仍为共享数据。任务互斥也仅在灰度队列和灰度任务表内生效。不要同时用两套删除服务处理同一批历史记录。

## 准备环境

使用同一提交的 `langgenius/dify-api` 镜像启动 API 和 Worker。分支标签为 `build-test-log-del`，复测时固定提交 SHA 或镜像摘要。配置目标 PostgreSQL、Redis、存储等依赖，设置 `MIGRATION_ENABLED=false`、`LOG_LEVEL=INFO`。不要启动 Beat 或运行全量数据库迁移。镜像入口拒绝自动迁移。Worker 使用 `MODE=worker`，入口固定队列与并发。后台回收 Agent 工作区也使用该灰度队列。

在镜像的 `/app/api` 下执行以下命令。使用一次性 Job 时设置 `MODE=job`，将 `flask` 后的参数作为容器参数传入。关闭自动重试可避免重复造数。

```bash
flask log-deletion-test init-db
flask log-deletion-test init-db --apply
```

第一条只看灰度表和 External Agent 表组。第二条仅创建灰度任务表及其索引，重复运行会检查已有结构，不改 Alembic 版本。应用和 Worker 需要相应读写权限。External Agent 表组全部缺失时跳过相关检查，部分缺失时中止。该检查不覆盖整个产品的版本兼容性。

## 用 Service API 测试历史数据

以下示例通过直连灰度 API 的 `/v1` 入口测试 Chatflow。设置 `API_BASE` 为端口转发后的地址，`APP_API_KEY` 为目标应用的密钥。示例只执行预览。请替换时间和用户标识。

```bash
API_BASE=http://127.0.0.1:5001/v1
RESOURCE=conversation-log-deletions
FILTER='{"start":"2026-05-01T00:00:00Z","end":"2026-05-02T00:00:00Z","annotation_status":"all","end_user_session_ids":["test-user"],"account_ids":[]}'
curl --fail-with-body -sS -H "Authorization: Bearer $APP_API_KEY" \
  -H 'Content-Type: application/json' -d "$FILTER" "$API_BASE/$RESOURCE/preview"
```

时间区间包含两端。两个身份数组都为空时，时间范围内所有符合条件的用户都可能被删除。两个数组都有值时按并集匹配。预览数量为 `null` 表示超时。预览不会锁定数据，提交时仍会按状态及时间边界检查。

| 应用 | RESOURCE | 必填条件（均需显式传两个身份数组） |
| --- | --- | --- |
| Chat、Completion、Agent Chat、Chatflow | `conversation-log-deletions` | `start`、`end`、`annotation_status` |
| Workflow | `workflow-log-deletions` | `created_at__after`、`created_at__before`、`status`，全部终态传 `null` |
| Agent | `agent-log-deletions` | `start`、`end` |

确认应用、条件和预览数量后，使用相同请求体提交。**以下第一条命令会真实删除数据。**

```bash
curl --fail-with-body -sS -H "Authorization: Bearer $APP_API_KEY" \
  -H 'Content-Type: application/json' -d "$FILTER" "$API_BASE/$RESOURCE"
TASK_ID='<返回的 task_id>'
curl --fail-with-body -sS -H "Authorization: Bearer $APP_API_KEY" "$API_BASE/$RESOURCE/$TASK_ID"
```

## 可选造数

在独立测试应用内先用少量数据做对照。造数会写入实际业务表，可能影响日志列表、统计和定时清理。每次 `seed --apply` 生成独立的用户和会话标识，不调用模型。

```bash
export LOG_DEL_TEST_TENANT_ID='<测试工作区 UUID>'
export LOG_DEL_TEST_APP_ID='<测试应用 UUID>'
flask log-deletion-test seed --count 101 --with-files
flask log-deletion-test seed --count 101 --with-files --apply
SESSION_ID='<复制 seed 输出的 session_id>'
flask log-deletion-test run --session-id "$SESSION_ID"
```

不加 `--apply` 只显示计划或预览。可将造数输出的时间范围和 `session_id` 填入 Service API 测试，或用下列命令单独清理一组。CLI 的 `run` 只认自己生成的用户 UUID，API 没有此限制。CLI 任务的 `actor_type` 为 `gray_cli`，`requested_by` 为测试用户 UUID。

```bash
flask log-deletion-test run --session-id "$SESSION_ID" --apply
```

默认在当前进程执行，增加 `--enqueue` 可测试异步 Worker。任一方式都应复查预览为 0，检查 `status=completed`、`deleted`、`skipped` 和 `remaining_test_uploads`。最后一项只统计 CLI 测试用户的模拟附件，API 任务返回 `null`。

| 参数 | 使用方法 |
| --- | --- |
| `--count` | 默认 101，每次最多 10,000 条会话或运行。含关联数据总计最多写入 100,000 行 |
| `--days-ago`、`--spread-hours` | 最新日志默认在两天前。向前均匀分布指定小时数，默认 0 表示时间相同 |
| `--messages-per-conversation` | 每个会话 1 至 100 条消息。每条 Chatflow 消息对应一次运行 |
| `--nodes-per-run` | Workflow 和 Chatflow 每次运行 1 至 100 个节点 |
| `--with-files` | 每条顶层日志有独占附件，多条另共享一个附件。仅生成元数据，回收会实际调用存储删除 |
| `--with-details` | 会话增加反馈和标注，Agent 及 Agent Chat 还会生成思考记录。标注会保留并解除日志关联 |

例如在 Chatflow 上先生成一组较早的背景日志，再生成较近的目标日志。只选第二组的时间和用户，执行后核对第一组预览数不变。逐步增量，关注数据库 CPU、锁等待和其他请求延迟。

```bash
flask log-deletion-test seed --count 500 --days-ago 30 --spread-hours 72 --messages-per-conversation 3 --nodes-per-run 4 --apply
flask log-deletion-test seed --count 101 --days-ago 2 --messages-per-conversation 2 --nodes-per-run 3 --with-details --with-files --apply
```

## 排查与恢复

```bash
flask log-deletion-test task "$TASK_ID"
flask log-deletion-test task "$TASK_ID" --action cancel --apply
# 恢复是独立场景，仅在 pending 或租约过期时使用
flask log-deletion-test task "$TASK_ID" --action resume --apply
```

取消不会撤销已提交的删除。Worker 中断后查看 `attempt`、`lease_expires_at`、`error_code`。仅队首任务可以恢复，保留已提交进度，租约 120 秒，最多尝试 3 次。失败和取消属于终态，重新预览剩余数据后再决定是否新建任务。

按 `task=<任务 UUID>` 检索 Worker 日志。

- `Log deletion finished` 显示从首次领取至完成的耗时、平均每秒删除日志数，以及本次尝试最慢的已提交批次。总耗时包含重试间隔，排队等待时间另计。
- `Log deletion batch committed` 显示各批删除、跳过、文件候选数和耗时。批次间隔为 100 毫秒。
- `Slow log deletion SQL` 记录超过 500 毫秒的 SQL 操作、主表和耗时，不输出 SQL 正文或参数。失败语句可能包含回滚时间。每次执行的 `Log deletion SQL totals` 按会话、消息、运行、节点、文件和其他查询汇总。文件回收事务的 SQL 计入文件组。诊断只覆盖 Worker 执行，不含 API 预览。
- `Log deletion input scans` 单列会话与消息输入的流式读取及解析耗时，扣除已统计的 SQL 执行时间。超过 500 毫秒另记 `Slow log deletion input scan`。
- `Log deletion files checked` 显示检查数、释放数、耗时及预算。最多合并 5 批或 100 个文件。超时暂停本轮后续检查。排查 `failed`、`skipped`、`unprocessed` 时查看文件 UUID 和 `sqlstate`。任务完成不保证所有附件已回收。强杀可能导致候选记录不完整，恢复不会重放已提交的批次。

完成后停止专用实例。灰度任务记录、测试用户及标注会保留，按测试记录核对。不要将灰度分支合入正式发布分支。
