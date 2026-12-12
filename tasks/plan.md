# Implementation Plan: Agent V2 Minimal Harness（FreeHand 风格配置档）

> 规格：`/SPEC.md`（已提交 b6058ce，待最终批准）｜分支：`feat/agent-v2-minimal-harness`
> 任务清单：`tasks/todo.md`｜状态：待人工评审（Phase 2 Plan 产物，未开始实现）

## Overview

为 Dify Agent V2 增加 opt-in 的 `minimal` harness 档：在 Agent App 表面，把外壳面向模型的表面收窄为"一份短提示 + 单 shell 工具（超时可配）+ 可编辑记忆（`config_note`）+ 每轮成本/上下文小票"，自动压缩可显式关闭（带警告+硬截断兜底）。`standard` 档行为零变化。实现本质是对现有 layer 组合做减法：运行时已是模块注册表（`dify-agent/src/dify_agent/runtime/modules.py` `REGISTRY`），一次 run = API 下发的一组 layer，唯一决策点是 `api/clients/agent_backend/request_builder.py`。

## Architecture Decisions

1. **配置载体**：`AgentSoulConfig` 新增 `harness: AgentSoulHarnessConfig`（`profile: "standard"|"minimal"`、`compaction: "auto"|"off"`、`shell_timeout_ceiling_seconds`）。`schema_version` 1→2；旧快照无该段时由 Pydantic 默认值兜底为 standard（无破坏性迁移）。改动后必须 `pnpm -C packages/contracts gen-api-contract-from-openapi` 重生成契约。
2. **裁剪唯一决策点**：profile 经 `AgentBackendAgentAppRunInput` 新增字段传入 `AgentBackendRunRequestBuilder.build_for_agent_app`；minimal 时丢弃 `tools / core_tools / knowledge / knowledge_fs / browser / read_media / output` 层。上游 `api/core/app/apps/agent_app/runtime_request_builder.py::build`（约 L203-259 组装 `AgentBackendAgentAppRunInput` 处）从 `AgentSoulConfig.harness` 读取并传入。workflow 节点路径（`api/core/workflow/nodes/agent_v2/runtime_request_builder.py`）不动。
3. **压缩开关**：`runner.py` L361 `build_compaction_capability(...)` 增加显式开关参数，由 run 配置携带（拟挂在 Dify-owned 的 runtime/llm 层配置上，实现时核实 `DifyRuntimeLayerConfig` vs `DifyPluginLLMLayerConfig` 归属后定）。关闭时不返回 TieredCompaction，改挂"兜底能力"：接近窗口上限（拟 90%）发警告事件，溢出时硬截断最老工具结果并发截断事件（二者均可观测，禁止静默）。
4. **shell 极简**：`DifyShellLayerConfig` 增加 minimal 相关字段（单工具模式、指令注入开关）；`layers/shell/layer.py` 的 `_SHELL_LAYER_PREFIX_PROMPT`（~920 tok）与 config 层 CLI help（~3.8K 字符）在 minimal 档不注入。超时上限目前双重硬编码：`shellctl/shared/constants.py::SHELL_TOOL_HARD_TIMEOUT_SECONDS=300`（Go schema `le=300`）——放宽属 Go/协议改动，**边界：先问**，拆为独立任务（Task 5）。
5. **记忆**：复用 `config_note`（`AgentSoulConfig.config_note`，CLI `config note pull/push` 已存在）。解除正常 run 的写锁：`api/services/agent/config_service.py::update_note`（L816-829）现经 `_lock_writable_target(surface=AGENT_STUB)` 只允许 Build Draft；方案为在 `_require_writable`（L889）语义内允许"本人当前 Agent 的 draft/snapshot 自有配置"写入 note，**不放宽**对他人/已发布配置的写权限。
6. **小票**：启用 vendored `pydantic_ai_harness` 现成符号 `compaction.ReportContextUsage` + `report_remaining_budget.ReportRemainingBudget`（当前全仓库仅 import 3 个 harness 符号，扩展面干净）。上下文占用率 = 每轮请求前 messages token 估算 / `context_window_tokens`。注入形式默认用 harness 的 system_reminders 通道（若与 `_order_system_messages_first` 的 vLLM/Qwen 首条约束冲突，降级为渲染进下轮 user 消息前缀）——**checkpoint C 前需定夺（Open Question 2）**。
7. **安全不动**：Landlock、沙箱后端、权限、预算全部保留。minimal 档不触碰 `dify-agent-runtime/internal/landlock/`、不触碰 egress 策略。

## Dependency Graph

```
T1 harness 配置实体 (api)
 ├─→ T2 契约重生成 + TS 类型
 ├─→ T3 profile 贯通 run 请求 + layer 裁剪 (api)
 │    ├─→ T4 shell 单工具 + 指令开关 (dify-agent, py)
 │    ├─→ T6 压缩开关 + 警告/截断兜底 (dify-agent, py)
 │    │    └─→ T7 上下文占用测量 ─→ T8 每轮小票注入
 │    └─→ T5 超时可配 + 上限放宽 (Go/协议) [独立，可并行；先问]
 ├─→ T9 config_note 正常 run 可写 (api) [独立，可并行]
 └─→ T10 UI 档位选择器 (web) [依赖 T2 契约]
      └─→ T11 e2e minimal 场景 + T12 validation A/B 脚本 [最后]
```

并行机会：T4/T5/T6/T9 互不依赖（分属 dify-agent py、Go、api services）；T2 与 T3 可同步做。必须串行：T1→T3（字段先行）、T6→T7→T8（测量先于展示）、T2→T10（契约先行）。

## Task List

### Phase 1: Foundation（harness-profile 模块）

- [ ] **Task 1**: `AgentSoulHarnessConfig` 配置实体 + 校验 + 迁移默认
  - Acceptance: `harness.profile="minimal"` 时 `compaction`/`shell_timeout_ceiling_seconds` 可设；`standard` 档下这些字段必须为默认（validator 强制）；旧快照（无 harness 段）加载后 `profile=="standard"`；`schema_version==2`
  - Verify: `make test TARGET_TESTS=./api/tests/unit_tests/models/test_agent_config_entities.py`（新增用例）；`uv run --project api ruff check api/`
  - Files: `api/models/agent_config_entities.py`、新增/扩展单测
  - Size: S
- [ ] **Task 2**: 契约重生成与前端类型对齐
  - Acceptance: `packages/contracts/generated/.../agent/types.gen.ts` 含 harness 类型；`pnpm -C web` 相关类型检查通过
  - Verify: `pnpm -C packages/contracts gen-api-contract-from-openapi`；`pnpm -C web lint`（或 tsc 定向）
  - Files: `packages/contracts/generated/**`（生成物）
  - Size: XS（依赖 T1）
- [ ] **Task 3**: profile 贯通 Agent App run 请求 + layer 裁剪
  - Acceptance: minimal 档 run 的 `RunComposition` 仅含白名单层（`llm/prompt/user_prompt/execution_context/runtime/config/shell/history`，无 tools/core_tools/knowledge/knowledge_fs/browser/read_media/output）；standard 档 layer 列表与改动前逐层相等（回归断言）；workflow 节点路径输出不变
  - Verify: `make test TARGET_TESTS=./api/tests/unit_tests/clients/agent_backend/`（裁剪矩阵全枚举：~11 层 × 2 档）
  - Files: `api/clients/agent_backend/request_builder.py`、`api/core/app/apps/agent_app/runtime_request_builder.py`、对应单测
  - Size: M（依赖 T1）

### Checkpoint A（Tasks 1-3）

- [ ] 后端定向单测全绿；standard 回归零差异；minimal layer 矩阵断言通过
- [ ] 人工评审：确认裁剪白名单与预期一致后再进入 Phase 2

### Phase 2: Minimal 运行时行为（shell-minimal / self-managed-memory / compaction-control）

- [ ] **Task 4**: shell 单工具模式 + 逐层指令开关（Python 侧）
  - Acceptance: minimal 档下模型可见 shell 工具仅 `shell_run`；`_SHELL_LAYER_PREFIX_PROMPT` 与 config 层 CLI help 不注入；standard 档不变
  - Verify: `make -C dify-agent test tests/local/test_layers/test_shell/`（镜像结构新增）；`make -C dify-agent check typecheck`
  - Files: `dify-agent/src/dify_agent/layers/shell/configs.py`、`layer.py`、`layers/config/layer.py`（指令开关）、`tests/local/`
  - Size: M（依赖 T3）
- [ ] **Task 5**: 超时可配 + 硬上限放宽 ⚠️ 涉及 Go/协议，执行前需用户确认
  - Acceptance: minimal 档 `shell_timeout_ceiling_seconds`（默认 = run 级超时 3600s，见 Open Question 1）贯通至 shellctl schema 校验；`SHELL_TOOL_HARD_TIMEOUT_SECONDS` 不再硬编码 300；越界值被拒绝并返回明确错误
  - Verify: `make -C dify-agent-runtime test`（Go 侧）+ `make -C dify-agent test`（schema 镜像）
  - Files: `dify-agent-runtime/src/shellctl/shared/constants.py`、`schemas.py`、`internal/server/`（如需）、`dify-agent/src/dify_agent/layers/shell/layer.py`
  - Size: M（依赖 T3；与 T4 可并行但共享 layer.py，建议 T4 先行）
- [ ] **Task 6**: 压缩显式关闭 + 警告/硬截断兜底
  - Acceptance: `harness.compaction="off"` 时 `build_compaction_capability` 不挂载 TieredCompaction；接近窗口 90% 发出警告事件、溢出时截断最老工具结果并发截断事件（事件流可断言）；`"auto"` 行为与现状逐字节一致
  - Verify: `make -C dify-agent test tests/local/test_runtime/test_compaction*`；假后端集成冒烟（minimal run 无压缩事件、有兜底事件路径）
  - Files: `dify-agent/src/dify_agent/runtime/compaction.py`、`runtime/runner.py`（L361 附近）、兜底能力新文件、`tests/local/`
  - Size: L→拆两半：6a 开关贯通（S）、6b 兜底能力（M）；同一任务内顺序完成
  - Size: M（依赖 T3）
- [ ] **Task 9**: `config_note` 正常 run 可写（self-managed-memory 模块）
  - Acceptance: minimal 档正常 run 中模型可 `config note pull/push` 读写本人 Agent 的 note；他人/已发布配置仍不可写（`_require_writable` 语义保留）；Build Draft 行为不变
  - Verify: `make test TARGET_TESTS=./api/tests/unit_tests/services/agent/`（note 写权限矩阵）；`make test TARGET_TESTS=./api/tests/unit_tests/controllers/`（agent_stub 路由）
  - Files: `api/services/agent/config_service.py`（`update_note` L816、`_require_writable` L889）、`api/controllers/inner_api/agent/agent_stub*.py`、单测
  - Size: M（依赖 T1；可与 T4-T6 并行）

### Checkpoint B（Tasks 4-6, 9）

- [ ] dify-agent `make check/typecheck/test` 全绿；api 定向单测全绿
- [ ] 假后端 minimal run 冒烟：工具面仅 shell_run、无压缩事件、兜底事件可观测、note 可写
- [ ] 人工评审：兜底阈值（90%/截断策略）与 note 写权限矩阵确认

### Phase 3: usage-dashboard 模块

- [ ] **Task 7**: 上下文占用率测量（启用 vendored `ReportContextUsage`）
  - Acceptance: 每轮模型请求前计算 messages token 占用 / `context_window_tokens`，产生 `ContextUsageMeasuredEvent`；数值与 provider usage 字段可对账（误差说明写入 docstring）
  - Verify: `make -C dify-agent test tests/local/`（测量单测）；`make -C dify-agent typecheck`
  - Files: `dify-agent/src/dify_agent/runtime/`（新测量挂点）、`adapters/llm/model.py`（如需）、`tests/local/`
  - Size: M（依赖 T6）
- [ ] **Task 8**: 每轮"小票"回喂模型（轮次/上下文占用/累计成本/耗时）
  - Acceptance: 模型每轮收到一行状态小票（仅报状态、不给建议）；注入通道按 Decision 6（system_reminders，冲突则 user 消息前缀）；vLLM/Qwen 首条 system message 约束下不破坏请求合法性
  - Verify: 假后端断言小票出现在每轮模型输入；`make -C dify-agent test`；provider 兼容性用例（模拟首条 system 约束）
  - Files: `dify-agent/src/dify_agent/runtime/`、`layers/`（小票渲染）、`tests/local/`
  - Size: M（依赖 T7；Open Question 2 须在开工前定夺）

### Checkpoint C（Tasks 7-8）

- [ ] 小票数值与 `AgentRunUsage` 对账一致；e2e minimal 场景（Task 11 的前置）跑通
- [ ] 人工评审：小票文案（~1 行）与注入通道定稿

### Phase 4: UI 与验证

- [ ] **Task 10**: Agent 编辑器 harness 档位选择器（web）
  - Acceptance: 配置页可切换 standard/minimal；minimal 选择器旁显示"仅推荐前沿模型"警示（Open Question 5 默认采纳）；保存后 `config_snapshot` 含 harness 段；默认仍 standard
  - Verify: `pnpm -C web` 相关 Vitest（store-modules + configuration 组件）；手动检查编辑器
  - Files: `web/features/agent-v2/agent-editor/configuration/index.tsx`、`agent-composer/store-modules/`（新 harness module）、i18n 资源
  - Size: M（依赖 T2）
- [ ] **Task 11**: e2e minimal 档场景
  - Acceptance: `e2e/features/agent-v2/` 新增 minimal 场景（tag `@agent-backend-runtime`）：创建→切档→run→断言工具面与事件
  - Verify: `E2E_START_AGENT_BACKEND=1` 本地可跑或 CI 验证
  - Files: `e2e/features/agent-v2/`、`e2e/AGENTS.md` 约定的 support 代码
  - Size: S（依赖 T3-T8、T10）
- [ ] **Task 12**: validation A/B 评测脚本（validation 模块）
  - Acceptance: 离线脚本产出同一任务集 × {standard, minimal} × ≥1 前沿模型 + 1 弱档模型的对比报告（得分/成本/轮次/上下文峰值）；弱档模型上 minimal 不劣于 standard 超过约定阈值（SPEC Success Criteria 6）
  - Verify: 脚本本地运行产出报告文件；评测基准选择见 Open Question 4
  - Files: 拟 `api/core/evaluation/` 下新目录或 `tasks/` 旁独立脚本目录（实现时定）
  - Size: M（依赖全部）

### Checkpoint D（完成）

- [ ] SPEC.md Success Criteria 1-7 逐条核验
- [ ] 全量回归：现有 Agent App / agent_v2 节点测试全绿（限资源执行）
- [ ] 人工评审后合并

## Risks and Mitigations

| Risk                                               | Impact | Mitigation                                                          |
| -------------------------------------------------- | ------ | ------------------------------------------------------------------- |
| standard 档意外行为漂移（layer 顺序/指令注入变化） | High   | T3 回归断言"逐层相等"；Checkpoint A 人工比对                        |
| 压缩关闭后长任务溢出崩溃                           | High   | 兜底能力（T6b）先行于任何真实 minimal 放量；警告+截断事件可观测     |
| Go 侧超时上限改动破坏现有部署                      | High   | T5 独立任务 + 先问边界；默认值保守（300s→3600s 可配，不直接 86400） |
| note 写锁放宽误伤他人/已发布配置                   | Med    | 写权限矩阵单测全枚举；`_require_writable` 语义保留                  |
| 小票注入破坏 vLLM/Qwen 首条 system 约束            | Med    | Decision 6 降级路径（user 消息前缀）+ 兼容性用例                    |
| 契约重生成产生大量 diff                            | Low    | 仅生成物提交，PR 说明中标注来源                                     |
| 弱模型用户误用 minimal 档                          | Med    | UI 警示（T10）+ validation 弱档阈值（T12）+ 文档                    |

## Open Questions（继承 SPEC.md，附计划默认值）

1. 超时上限默认值 → **默认 = run 级超时 3600s**（T5），非论文 86400s；
2. 小票注入形式 → **默认 system_reminders 通道**，冲突则降级 user 消息前缀（T8 开工前定夺）;
3. `shell_wait/input/interrupt` 去留 → **默认保留为降级路径**（minimal 档不主动展示指南，但工具仍注册），比论文更稳；
4. validation 评测基准 → **默认仓库现有 evaluation judge**（零外部依赖），外部基准留作后续；
5. UI 警示文案 → **默认加**"仅推荐前沿模型"提示（T10）。

## Parallelization

- 可并行：T4 ∥ T5 ∥ T6 ∥ T9（不同子系统）；T2 ∥ T3；T10 与 Phase 2/3 并行（仅依赖 T2）
- 必须串行：T1→T3；T6→T7→T8；T2→T10；T11/T12 最后
- 多 agent 会话建议：T9（api note）与 T4-T6（dify-agent 运行时）天然分仓，可双会话并行

---

# Plan v2: config_note 回退 + minimal transcript（Phase 2 Plan）

> 对应 `SPEC.md`（已批准）与能力地图 `config-note-baseline` → `minimal-transcript`。
> 本计划追加在原 minimal-harness 计划之后；旧计划作为历史保留，不回写。
> 顺序硬约束：先完成 `config-note-baseline` 并验证，再开始 `minimal-transcript`。

## 目标与边界

- `config_note` 完全回到 upstream：仅 Build-Draft 可写，snapshot 不可变，正常 run 不暴露写入口，不保留 note 审计与 Go 路径限制。
- transcript 仅 Agent App + minimal：workspace 固定文件 `./.dify_transcript.json`，`{"items": [ModelMessage...]}`，无字节上限，轮内采纳，非法编辑持久 notice + last_good 回退。
- standard 与 workflow 零变化；不新增依赖；不改 shell 协议；不提交 `PLAN-autorefine.md` / `autorefine/`。

## Phase A：config-note-baseline

### Task A1：回退 API 配置面（request builders + repository）

- Files：`api/core/app/apps/agent_app/runtime_request_builder.py`、`api/core/workflow/nodes/agent_v2/runtime_request_builder.py`、`api/repositories/agent/agent_config_repository.py`
- 内容：移除 `expose_note` 参数/实参、`note=... if expose_note`、`note_writable` 赋值；删除 `_commit_snapshot_note()`，`commit()` 恢复 snapshot 一律拒绝；保留 `harness=agent_soul.harness`、shell timeout ceiling。
- Acceptance：正常 run / snapshot 的 note 写入路径不存在；`commit()` 对 snapshot（含仅改 note）抛 `RuntimeError`。
- Verify：`uv run --project . python -m pytest tests/unit_tests/core/app/apps/agent_app/test_runtime_request_builder.py tests/unit_tests/core/workflow/nodes/agent_v2/test_runtime_request_builder.py tests/unit_tests/repositories/agent -q --no-cov`
- Size：M

### Task A2：回退 service 写旁路与审计

- Files：`api/services/agent/config_service.py`、`api/core/logging/__init__.py`、`api/extensions/ext_logging.py`、`api/tests/unit_tests/services/agent/test_config_service.py`、`api/tests/unit_tests/extensions/test_ext_logging.py`
- 内容：删除 `note_write` 形参与 `_require_writable` 旁路；恢复 `update_note` 为 “Replace the caller's Build draft note” 并调用 `_lock_writable_target(edit, surface=AGENT_STUB)`；删除 `logging`/`logger`/`audit_logger`/`AGENT_AUDIT_LOGGER_NAME` 及 `_configure_agent_audit_logger()`（确认无其他引用后）；删除 note 审计测试，补“正常 run/snapshot 写 note 被拒、Build-Draft 成功”。
- Acceptance：`update_note` 只在 Build-Draft 成功；审计 logger 不再存在；无残留引用。
- Verify：`uv run --project . python -m pytest tests/unit_tests/services/agent/test_config_service.py tests/unit_tests/extensions/test_ext_logging.py -q --no-cov`；`ruff check` 改动文件
- Size：M

### Task A3：回退 dify-agent config 层 note 渲染

- Files：`dify-agent/src/dify_agent/layers/config/configs.py`、`.../config/layer.py`、`dify-agent/tests/local/dify_agent/layers/config/test_layer.py`
- 内容：删除 `note_writable`；删除 `_CONFIG_NOTE_HEADING`、`_NOTE_PUSH_HELP`、`_NOTE_PUSH_HINT`、`_format_note_section`、note 的 `_CONFIG_CONTEXT_EXCLUDE` 项与 push 提示分支；恢复 note 作为 manifest 只读字段；**保留** `expose_cli_help` 与 minimal 的 `hide_without_skills` 行为。
- Acceptance：正常 run 不再出现 note push 提示；manifest 恢复 note 数据；minimal 不注入 CLI 参考的既有测试仍通过。
- Verify：`uv run --project . --extra server python -m pytest tests/local/dify_agent/layers/config -q`；`make -C dify-agent typecheck`
- Size：M

### Task A4：回退 Go CLI note 路径限制

- Files：`dify-agent-runtime/internal/agentcli/config.go`、`.../config_test.go`、`dify-agent-runtime/cmd/dify-agent-cli/main.go`、`.../main_test.go`、`dify-agent/src/dify_agent/layers/_agent_cli_help.json`
- 内容：删除 `resolveConfigNotePath`/`resolveExistingPath` 与 `strings` 依赖；`RunConfigNotePush` 恢复 `filepath.Abs(targetPath)`；恢复 push 帮助文本（不再声明 `./.dify_conf` 限制），保留 pull `--to` 的“导出目的地”说明；删除 `TestResolveConfigNotePath*`，修正帮助断言并重新生成 CLI help。
- Acceptance：`config note push <任意路径>` 与 upstream 行为一致；帮助/生成物一致。
- Verify：`cd dify-agent-runtime && go test ./internal/agentcli ./cmd/dify-agent-cli`；`gofmt -l` clean；`make -C dify-agent-runtime gen-cli-help`
- Size：S/M

### Checkpoint A（人工/自动）

- [ ] SPEC Success Criteria 1 的每一项有对应测试
- [ ] API、dify-agent、Go 定向测试全绿；ruff/typecheck 绿
- [ ] 无残留 `expose_note|note_writable|AGENT_AUDIT_LOGGER_NAME|resolveConfigNotePath`
- [ ] 提交 `refactor(agent): restore baseline config_note behavior`，tracker 增加“九次变更：config_note 回退”

## Phase B：minimal-transcript

### Task B1：transcript 模块契约与注册

- Files：新增 `dify-agent/src/dify_agent/layers/transcript/{__init__.py,configs.py,layer.py}`；`dify-agent/src/dify_agent/runtime/modules.py`；`dify-agent/tests/local/dify_agent/layers/transcript/`
- 内容：`DifyTranscriptLayerConfig(path=".dify_transcript.json", shell: str | None)`（`extra="forbid"`）；`State` 保存 `last_saved_hash`、`last_saved_item_count`、`last_notified_hash`；Capability 引用 shell；`REGISTRY` 注册 `transcript`，`_REFERENCES` 声明依赖 `shell`；`get_instructions()` 输出 minimal 专用提示（固定路径、可编辑、下一次请求前生效、非法回退、不得写密钥）。
- Acceptance：模块可被 `load_modules` 校验；standard/workflow 组合不加载；`extra="forbid"`。
- Verify：新增模块测试 + `make -C dify-agent typecheck`
- Size：M

### Task B2：文件读写、校验与 last_good

- Files：`transcript/layer.py`（或 `storage.py`）、tests
- 内容：通过 `ShellSession.run_remote_script_complete()` 在 workspace 读写固定路径；写入用 base64/`printf` 避免引号问题；解析 `{"items": [...]}` 后用 `ModelMessagesTypeAdapter.validate_json`；维护 `./.dify_transcript.last_good.json`；sha256 记录；文件不存在时以当前 `ctx.messages` 初始化；只接受结构合法消息，不执行内容。
- Acceptance：往返保真；非法 JSON/schema 拒绝；last_good 可恢复；大 transcript 不因字节数被拒。
- Verify：`uv run --project . --extra server python -m pytest tests/local/dify_agent/layers/transcript -q`
- Size：M

### Task B3：采纳、tail 保留、持久 notice 与状态行

- Files：`transcript/layer.py`、tests
- 内容：
  - `before_model_request`：读取并比较 hash；变化且合法→`ctx.messages[:] = adopted + messages[last_saved_item_count:]`，追加成功 notice（简短）；非法→恢复 last_good、追加持久 `[harness]` notice、记录坏 hash 防重试；然后追加状态行并保存 transcript + meta。
  - `after_run`：无后续模型请求时保存最终回复与状态行。
  - 状态行内容：turn、context tokens、累计 in/out、耗时；写入 transcript，不进 receipt。
  - 不修改 `prepare_model_request`；receipt 保持 request-only，天然在采纳后渲染。
- Acceptance：轮内编辑在下一模型请求生效；tail 不丢；非法编辑回退且 run 不中断；notice 后续请求可见；文件被编辑时仍保存。
- Verify：单元 + fake model 多步集成测试；断言 `capture_run_messages`/`history.save_messages` 持久化采纳结果。
- Size：L（拆分提交：B3a 采纳/回退；B3b 状态行/after_run）

### Task B4：API 组合与 layer id

- Files：`api/clients/agent_backend/__init__.py`、`api/clients/agent_backend/request_builder.py`、`api/tests/unit_tests/clients/agent_backend/test_request_builder.py`
- 内容：新增 `DIFY_TRANSCRIPT_LAYER_ID = "transcript"`；导入 `DifyTranscriptLayerConfig`；仅在 minimal early-return 的 layers 中加入（位于 history 之后、model 之前），配置 `shell=DIFY_SHELL_LAYER_ID`；standard/workflow 不加入。
- Acceptance：minimal 请求含 transcript；standard/workflow 逐层不变；层引用合法。
- Verify：`uv run --project . python -m pytest tests/unit_tests/clients/agent_backend/test_request_builder.py -q --no-cov`
- Size：S

### Task B5：E2E 场景

- Files：`e2e/features/agent-v2/`（Gherkin + steps/support）、`openspec` 对应 spec（如项目要求）
- 内容：`@agent-v2 @fake-model @transcript`：minimal 首轮生成文件；模型编辑后下一模型请求使用裁剪上下文；非法编辑被回退并出现 notice。
- Acceptance：场景稳定通过；不与既有 harness 场景冲突。
- Verify：Node 24 + `DEPLOYMENT_EDITION=COMMUNITY` 的 `e2e:full --tags "@agent-v2 and @fake-model and @transcript"`
- Size：M（依赖 B1-B4）

### Task B6：真实 qwen 验证（临时脚本，不提交）

- 内容：本地 Docker + `qwen4-max`；验证文件生成、轮内编辑生效、非法回退、新会话不继承；记录 token/耗时。
- Verify：脚本输出与 API/agent 日志；清理临时 Agent。
- Size：S（依赖部署）

### Checkpoint B（人工/自动）

- [ ] SPEC Success Criteria 2-10 逐条有证据
- [ ] transcript 单测/集成/E2E 全绿；request builder 三路矩阵绿
- [ ] 全量定向回归：Agent App、agent_v2、config、runtime/history/receipt/compaction
- [ ] 提交拆分：B1-B2 契约与存储；B3 采纳；B4 组合；B5 E2E；B6 验证记录
- [ ] 更新 SPEC 状态、tasks/todo、PR #48022 描述与 issue #48023

## 关键风险与缓解

| 风险                                                  | 影响 | 缓解                                                                                                             |
| ----------------------------------------------------- | ---- | ---------------------------------------------------------------------------------------------------------------- |
| 采纳写入 `ctx.messages` 后被 runner 原始消息覆盖      | High | 用 `capture_run_messages`/`history.save_messages` 写回归测试；只走 `RunContext.messages` owner                   |
| `before_model_request` 时序与 receipt/compaction 冲突 | High | receipt 保持 `prepare_model_request`；采纳在更早的 `before_model_request`；集成测试断言 receipt 反映采纳后上下文 |
| 工具输出 tail 丢失                                    | High | 以 `last_saved_item_count` 为界保留 `messages[n:]`；用例覆盖多工具调用                                           |
| 非法编辑反复重试                                      | Med  | 记录坏文件 hash；同一 hash 只通知一次                                                                            |
| 无字节上限导致 OOM/超大文件                           | Med  | 忠实 FreeHand；依赖上下文窗口、工具输出上限、模型自管理；后续单独加高水位保护                                    |
| transcript 泄露敏感数据                               | Med  | 提示禁止密钥；固定路径；per-session workspace；不跨会话                                                          |
| config_note 回退漏改测试/文档                         | Med  | 全仓 grep `expose_note                                                                                           | note_writable | AGENT_AUDIT_LOGGER_NAME | resolveConfigNotePath`；定向测试 |

## 并行化

- Phase A 内：A1/A2（API）与 A3（dify-agent）可并行；A4（Go）独立。
- Phase B 内：B1→B2→B3 串行（同一模块）；B4 可在 B1 后并行；B5 依赖 B4；B6 依赖部署。
- 不建议 A/B 两阶段并行：config_note 回退会改变 request builder 与 config 层测试基线，先稳定 A 再开 B。

## 计划级开放决策（默认值）

1. transcript 的 last_good 存放：默认 workspace 伴生文件 `./.dify_transcript.last_good.json`（避免把大内容塞进 session state）。
2. 状态行格式：默认 `[harness] turn=<n> | context=<tokens> | total in <i> out <o> | <seconds>s`；与 receipt 文案区分。
3. 首次保存时机：首个模型请求前只初始化文件（不含状态行）；首个响应/工具执行后按 FreeHand 保存。
4. E2E 是否新增 OpenSpec requirement：按 `dify-openspec` 技能判断；若需要，先改 OpenSpec 再写 Gherkin。

---

# Phase C：Minimal Transcript 自动压缩（FreeHand 完全对齐，含 threshold_tokens）

## Overview

为 minimal Agent App 的 transcript 增加 FreeHand 风格自动压缩：四个 FreeHand 配置项（enabled / threshold_tokens / reserve_tokens / keep_recent_tokens）**全部由 Dify 统一环境变量控制**，不进入 Agent 配置、不在 Web UI 暴露；默认关闭。`threshold_tokens` 默认 100000；窗口已知时取 `min(threshold_tokens, context_window - reserve_tokens)`；窗口未知时**禁用主动压缩**并记录 warning，由 C5 的溢出恢复兜底（避免 100k 阈值在小于 100k 的模型上永远不触发）；开启后按 `reserve_tokens=16384` 保留输出空间，`keep_recent_tokens=20000` 在窗口已知时自适应收敛到 `min(keep_recent_tokens, max(1024, window // 4))`，用独立无工具摘要请求替换旧历史，并通过 `compact_if_smaller` 保证只接受更小的结果，同时实现安全切分、原文件归档、编辑并发保护、上下文溢出强制压缩一次后重试、绝不静默截断。上下文窗口由模型 runtime profile 注入，启用标志由 request builder 单点派生并在运行时校验，归档目录限制在 workspace 内，有效阈值与摘要输出上限都有下限保护。standard 与 workflow 行为不变。

## Architecture Decisions

1. **压缩归属 transcript 层**：transcript 层已经拥有 workspace 文件、hash、last_good、shell 通道。自动压缩放入 `layers/transcript/compaction.py`，由 transcript Capability 在 `before_model_request` 中按「采纳编辑 → 估算 → 压缩 → 保存」顺序执行，避免新增跨层文件读写。
2. **复用 pydantic harness 的 `SummarizingCompaction` 与 `compact_if_smaller`**：安全切分、保留首条用户消息、`keep_tokens`、结构化摘要请求使用现成实现；**必须通过 `compact_if_smaller`（或 `_compact_if_smaller`）调用**，不能直接调用 `SummarizingCompaction.compact()`，因为后者不做大小比较。Dify 包装层只负责触发、归档、并发检查、溢出重试与 transcript 持久化。
3. **`threshold_tokens` 默认 100000（FreeHand 语义）**：`threshold_tokens: int = 100000`。窗口已知时触发阈值为 `min(threshold_tokens, context_window_tokens - reserve_tokens)`；**窗口未知时禁用主动压缩并记录 warning**（若强行使用 100000，32k/64k 模型永远到不了阈值，只能等溢出失败；该行为与 FreeHand 的固定阈值有意不同，属于 Dify 安全兜底，溢出由 C5 恢复）。若模型 `max_tokens` 是正整数且大于 `reserve_tokens`，用 `window - max_tokens` 进一步收紧，避免输出预留不足；`max_tokens is None` 时跳过收紧。窗口已知时保留量自适应收敛为 `effective_keep_recent = min(keep_recent_tokens, max(1024, window // 4))`，guard 与 `SummarizingCompaction.keep_tokens` 都使用该值，避免 32k 等中等窗口因 `keep_recent_tokens=20000` 永久禁用压缩。触发条件统一为 `estimate_context_tokens(...) + RECEIPT_RESERVE_TOKENS > effective_threshold`；`RECEIPT_RESERVE_TOKENS=1024` 用于覆盖 request-only receipt/instructions 不进入 `estimate_context_tokens` 的偏差。有效阈值必须 `> 0` 且 `> effective_keep_recent + RECEIPT_RESERVE_TOKENS`；不满足时记录 warning 并禁用本次主动压缩（溢出恢复路径见 C5），避免立即/循环压缩。
4. **LLM compaction 增加 `transcript` 模式（启用标志单一来源）**：`DifyPluginLLMLayerConfig.compaction` 从 `auto|off` 扩展为 `auto|off|transcript`。request builder 用同一个 `transcript_compaction_enabled = minimal and AGENT_TRANSCRIPT_COMPACTION_ENABLED` 同时设置 transcript 配置与 LLM 模式：standard=`auto`；minimal+env off=`off`（保留现有 warn+hard-truncate fallback）；minimal+env on=`transcript`（runner 不注册标准 compaction，也不注册 fallback，由 transcript 层负责）。`load_modules`/runner 仅在 transcript 模块存在时校验 `transcript.compaction == (llm.compaction == "transcript")`，错配 fail closed，禁止 transcript 压缩与 fallback/标准压缩同时存在；standard/workflow 没有 transcript 层，不参与该校验。
5. **四个配置项全部走 Dify 统一环境变量**：在 `api/configs/extra/agent_backend_config.py` 的 `AgentBackendConfig` 增加 `AGENT_TRANSCRIPT_COMPACTION_ENABLED`、`AGENT_TRANSCRIPT_COMPACTION_THRESHOLD_TOKENS`、`AGENT_TRANSCRIPT_COMPACTION_RESERVE_TOKENS`、`AGENT_TRANSCRIPT_COMPACTION_KEEP_RECENT_TOKENS`；API request builder 读取后下发给 transcript layer。`AgentSoulHarnessConfig` 不新增字段，Web 不新增控件；minimal 是否压缩由部署级 env 决定。
6. **溢出只强制一次（使用 `compact_history`）**：不在 `on_model_request_error` 中手改 `request_context.messages`；pydantic-ai 每次 attempt 前会执行 `_AttemptBaseline.restore`（`pydantic_ai/_agent_graph.py:648/3972`），error hook 里的修改会被 baseline 覆盖，第二次请求仍发送旧历史。改为在 transcript Capability 实现 `compact_history(ctx, request)`：当 `request.reason == "context_overflow"`、开启压缩且本 run 未强制过时，执行一次压缩并返回 `CompactionResult`，由核心 `_retry_overflow`（`_agent_graph.py:5094`）用压缩后的消息重试。溢出路径可绕过 C2 的主动阈值 guard（错误恢复优先），但仍必须通过安全切分、收缩校验与归档；无法安全压缩时返回未压缩结果并抛出原始错误。若运行环境不支持 `compact_history`，退化为“在 `on_model_request_error` 设置 pending 标记、在每次 attempt 的 `prepare_model_request` 中消费”的方案，并补测试断言第二次请求 payload 已压缩。禁止回退到 `SlidingWindowCompaction` 静默截断。
7. **归档失败即放弃压缩**：压缩会破坏性替换历史，原 transcript 归档失败时保持原历史并记录日志，不继续摘要。

## Task List

### Phase C1：环境变量与配置贯通

- [ ] **Task C1：env 配置、transcript/LLM 配置贯通**
  - 内容：
    - `api/configs/extra/agent_backend_config.py` `AgentBackendConfig` 增加四个部署级 env（默认关闭/默认 100000）：
      - `AGENT_TRANSCRIPT_COMPACTION_ENABLED: bool = False`
      - `AGENT_TRANSCRIPT_COMPACTION_THRESHOLD_TOKENS: PositiveInt = 100000`
      - `AGENT_TRANSCRIPT_COMPACTION_RESERVE_TOKENS: NonNegativeInt = 16384`
      - `AGENT_TRANSCRIPT_COMPACTION_KEEP_RECENT_TOKENS: PositiveInt = 20000`
    - `api/models/agent_config_entities.py` `AgentSoulHarnessConfig` **不新增字段**；standard 仍只接受 `auto` + 默认 ceiling；minimal 的 per-agent compaction 配置不参与这四个开关。
    - `dify-agent/.../layers/transcript/configs.py` `DifyTranscriptLayerConfig` 增加 `compaction: bool = False`、`context_window_tokens: int | None`（Pydantic `gt=0`）、`threshold_tokens: int = 100000`、`reserve_tokens: int = 16384`、`keep_recent_tokens: int = 20000`、`archive_dir`（固定相对路径，默认 `.dify_transcript.archive`）。数值字段用 Pydantic 约束（`threshold_tokens`/`keep_recent_tokens` 正整数，`reserve_tokens` 非负）并在 config 层拒绝非法值；`archive_dir` **复用与 `path` 相同的校验逻辑**（非空、必须是相对路径、不含 `..`、不含 NUL）。workspace 内路径与 symlink 逃逸校验在 C3 运行时完成。
    - `dify-agent/.../layers/dify_plugin/configs.py` `compaction` 增加 `transcript`；`runner.py` 三路分支：`off` fallback、`auto` 标准压缩、`transcript` 不注册压缩 capability。`load_modules`/runner 仅在 transcript 模块存在时校验 transcript 与 LLM 两个 compaction 配置一致，错配 fail closed；standard/workflow 跳过校验。
    - `api/clients/agent_backend/request_builder.py` 读取 `dify_config` 的四个 env，并**从模型 runtime profile / `AgentBackendModelConfig.context_window_tokens` 填充 transcript config 的 `context_window_tokens`**（`None` 表示窗口未知）；用同一个 `transcript_compaction_enabled = minimal and env ENABLED` 单点派生 transcript `compaction` 与 LLM `off|transcript`，standard 始终 `auto`。
  - Acceptance：env 默认关闭；四个 env 解析/校验正确；`threshold` 默认 `100000` 且必须为正整数；`context_window_tokens` 已知时来自模型 runtime profile、未知时为 `None`，且已知值必须 `> 0`；minimal+env off 走 fallback；minimal+env on 走 `transcript`；standard 不受 env 影响；transcript/LLM compaction 错配会被拒绝，standard/workflow 无 transcript 层时跳过校验；`archive_dir` 在 config 层复用 `path` 校验并拒绝绝对路径/`..`/NUL，workspace/symlink 逃逸由 C3 运行时拒绝；`extra="forbid"` 不破坏旧配置。
  - Verify：API config/request builder 测试（已知窗口、未知窗口、env off/on、错配 fail closed、standard 跳过校验）；dify-agent config/runner 测试（含归档路径 config 层校验）；`make -C dify-agent typecheck`。
  - Size：M（5-6 文件）

### Phase C2：压缩引擎核心

- [ ] **Task C2：FreeHand 阈值、估算、安全切分与摘要**
  - 内容：新增 `dify-agent/.../layers/transcript/compaction.py`：
    - 用 `estimate_context_tokens(ctx.messages, model_request_parameters=...)` 估算；有效阈值窗口已知时为 `min(threshold_tokens, window - reserve_tokens)`；**窗口未知时直接禁用主动压缩**并记录 warning，不调用摘要。再叠加 `max_tokens` 收紧：仅当 `max_tokens` 是正整数且 `> reserve_tokens` 时，用 `window - max_tokens` 取更小值；`max_tokens is None` 时跳过。触发判断使用 `estimate + RECEIPT_RESERVE_TOKENS`（默认 1024）以覆盖 receipt/instructions 不进入估算的偏差；低于阈值直接返回。
    - 阈值 guard：窗口已知时先算 `effective_keep_recent = min(keep_recent_tokens, max(1024, window // 4))`；有效阈值必须 `> 0` 且 `> effective_keep_recent + RECEIPT_RESERVE_TOKENS`。若 `window <= reserve_tokens`、计算结果非正、或 `threshold_tokens <= effective_keep_recent + RECEIPT_RESERVE_TOKENS`，记录 warning 并禁用本次主动压缩，不调用摘要，避免立即压缩或每轮空转。`SummarizingCompaction.keep_tokens` 使用同一个 `effective_keep_recent`。
    - 构造 `SummarizingCompaction(keep_tokens=effective_keep_recent, preserve_first_user_message=True, incremental=True, tool_return_max_chars=2000, model_settings=<摘要输出上限>, summary_prompt=<FreeHand 结构化标题>)`；**通过 `compact_if_smaller(ctx, strategy=..., messages=messages, compact=lambda: summarizer.compact(messages, context_for_request(ctx, request_context)), skip_on=(UnexpectedModelBehavior, ModelAPIError, ModelContextWindowExceededError))` 调用**；返回 `None` 表示结果未变小或摘要被跳过，必须保留原历史；禁止直接使用 `compact()` 返回值。
    - 摘要请求必须无工具（`summarization_capabilities=()`），结构化标题包含 Goal / Constraints & Preferences / Progress / Key Decisions / Next Steps / Critical Context，保留路径、函数名、错误原文与用户要求；`summary_prompt` 必须包含唯一 `{messages}` 占位符（其他字面量花括号需转义），否则构造/摘要失败。
    - 摘要输出上限分三支：窗口未知 → 不设置摘要 `max_tokens`，使用模型默认；计算值 `window - 估算输入 - prompt - 1024 >= 256` → 作为 `model_settings.max_tokens`；计算值 `< 256` → clamp 到 256 并记录日志。`prompt` 指摘要 instructions + 模板格式化后的 token 估算；实现需提供独立 helper 并有边界测试。
    - **摘要失败必须就地兜底**：摘要发生在 `before_model_request` 内，异常不会进入 `on_model_request_error`/C5，因此必须通过 `compact_if_smaller` 的 `skip_on`（或等价 try/except）捕获 `UnexpectedModelBehavior`、`ModelAPIError`、`ModelContextWindowExceededError` 等预期异常，保留原历史并记录日志；不得让整个 run 因摘要失败而中止。若后续真实请求仍溢出，再由 C5 处理。
  - Acceptance：低于阈值不调用摘要；超过阈值压缩；`threshold_tokens` 默认 100000；窗口已知取 `min(threshold, window - reserve)`；**窗口未知时禁用主动压缩并记录 warning**；`max_tokens` 为 `None` 时不收紧；有效阈值 <=0 或 <= `effective_keep_recent + RECEIPT_RESERVE_TOKENS` 时安全禁用；32k 窗口使用自适应 `effective_keep_recent` 后仍可压缩；摘要输出上限按三支规则处理，`prompt` token 估算有边界测试；摘要失败（含窗口过小溢出）时保留原历史且 run 继续；不拆分工具调用/结果；保留首条用户消息与近期 token；摘要无工具；`summary_prompt` 含 `{messages}`；**只接受 `compact_if_smaller` 判定的更小结果，不收缩时保留原历史**。
  - Verify：`tests/local/dify_agent/layers/transcript` 新增阈值/切分/摘要/收缩测试，覆盖 `window <= reserve`、`threshold <= effective_keep_recent + RECEIPT_RESERVE_TOKENS`、32k 窗口自适应 keep、`max_tokens=None`、窗口未知禁用、输出上限低于 256、摘要请求溢出保留原历史、摘要抛错保留原历史、非收缩结果保留原历史、`summary_prompt` 占位符校验。
  - Size：M（2 文件）

### Phase C3：归档、并发与持久化

- [ ] **Task C3：归档原始 transcript、编辑并发保护、压缩后落盘**
  - 内容：
    - 压缩前读取原始 raw 与 hash，写入 `./.dify_transcript.archive/compaction-<turn>-<uuid>.json`；目录不存在则创建；归档失败则放弃压缩并记录日志。归档路径必须是 workspace 内的相对路径，规范化并解析 symlink 后校验；拒绝绝对路径、`..` 逃逸与 symlink 逃逸，文件权限与 transcript 一致。
    - 归档文件是 transcript 的完整副本，可能含用户输入、工具输出与路径等敏感内容：显式设置与 transcript 一致的权限（不依赖 shell 默认 umask），不通过静态文件/HTTP 暴露，随 workspace 生命周期清理；**限制保留数量**（默认保留最近 20 个 `compaction-*.json`，超出按修改时间删除）并提供环境变量/常量覆盖；文档提示不要在其中存放 secret。
    - 摘要完成后重新读取 transcript hash；若与压缩前不同，说明用户/模型在摘要期间编辑了文件，放弃本次压缩、保留用户编辑，不覆盖。
    - 成功时用压缩后的消息替换 `ctx.messages` 并立即写回 transcript + last_good，更新 `last_saved_hash`/`last_saved_item_count`；状态行仍在响应/工具执行后保存。
    - 压缩后的 transcript 仍为合法 `{"items": [...]}`。
  - Acceptance：归档内容等于压缩前原文；归档路径不逃出 workspace，绝对路径/`..`/symlink 逃逸被拒绝；归档文件权限与 transcript 一致且不经静态文件暴露；归档保留数量受限且旧文件按策略清理；并发编辑不被覆盖；成功压缩后文件与内存一致；last_good 可用。
  - Verify：transcript 单元测试 + shell fake；断言归档文件、hash、last_good、并发 abort、归档路径逃逸拒绝。
  - Size：M（2 文件）

### Phase C4：接入 transcript 请求生命周期

- [ ] **Task C4：采纳 → 压缩 → 请求 → 保存顺序**
  - 内容：
    - `layer.py` `before_model_request`：先执行现有编辑采纳/回退，再判断是否压缩；压缩后更新 `request_context.messages`；notice 只写持久历史一次；receipt 仍在 `prepare_model_request`，反映压缩后上下文。
    - `after_run` 与 `_save_with_status` 保持现状：响应/工具后追加状态行并保存。
    - 压缩成功后追加一条持久 `[harness] auto-compacted transcript: old -> new messages/tokens` notice（主动与溢出路径共用，同一压缩只写一次），供 C7 的模型提示识别；notice 不得导致重复压缩或重复状态行。
    - transcript state 增加 `last_compaction_turn`（或 `compacted_since_user_turn`）：同一用户轮次内主动压缩最多一次；溢出恢复单独计数，不受该节流限制。压缩后更新 item count，避免提前写状态行。
  - Acceptance：轮内编辑先采纳再压缩；压缩后 receipt/状态行数值来自压缩后上下文；同一轮内主动压缩只发生一次；压缩 notice 恰好一条；不重复 notice。
  - Verify：fake model 多步集成测试；断言 history 持久化压缩结果、同一轮多步只主动压缩一次、压缩 notice 恰好一条；transcript 测试全绿。
  - Size：M（2 文件）

### Phase C5：溢出强制压缩与不静默截断

- [ ] **Task C5：context overflow 强制压缩一次（`compact_history`）**
  - 内容：在 transcript Capability 实现 `compact_history(ctx, request)`：当 `request.reason == "context_overflow"`、开启压缩且本 run 未强制过时，执行一次压缩并返回 `CompactionResult`，由 pydantic-ai 核心 `_retry_overflow` 使用压缩后的消息重试；不得在 `on_model_request_error` 中直接修改 `request_context.messages`（会被 `_AttemptBaseline.restore` 覆盖）。溢出识别优先用 `ModelContextWindowExceededError`，字符串 413/`context length`/`too many tokens`/`maximum context` 仅作 provider 兜底；429/限流按异常类型排除。再次失败或未开启时返回未压缩结果并原样抛出。若框架版本不支持 `compact_history`，退化为 `on_model_request_error` 设置 pending 标记、`prepare_model_request` 消费；必须测试第二次请求 payload 已压缩。溢出路径允许绕过 C2 的主动阈值 guard（错误恢复优先），但仍必须通过安全切分、收缩校验与归档；无法安全压缩时不替换历史并抛出原始错误。禁止注册/触发 `SlidingWindowCompaction`。
  - Acceptance：溢出触发一次压缩后重试，且**第二次模型请求实际收到压缩后的 messages**；第二次失败直接抛出；429 不触发；`window <= reserve` 与 `threshold <= effective_keep_recent + RECEIPT_RESERVE_TOKENS` 时溢出仍可恢复；无安全切分/无法收缩时不替换历史并抛出原错误；不注册/不触发 `SlidingWindowCompaction`；没有静默截断。
  - Verify：fake model 抛 `ModelContextWindowExceededError`/413 的单元测试，断言第二次请求 payload；两次溢出的测试；429 不触发的测试；`window <= reserve` 与 `threshold <= effective_keep_recent + RECEIPT_RESERVE_TOKENS` 的溢出恢复路径测试；`compact_history` 不可用时的 pending 标记回退测试。
  - Size：S（2 文件）

### Phase C6：环境变量文档与回归

- [ ] **Task C6a：env 样例与文档（无 Web 改动）**
  - 内容：在 `api/.env.example` 的 Agent 配置区加入四个 `AGENT_TRANSCRIPT_COMPACTION_*` 及注释（默认值、threshold=100000、仅 minimal 生效）；同步检查 `docker/envs/*.env.example` 是否需要对应条目，并遵循仓库约定（可选配置放 service-specific env 示例）。在 `tasks/plan.md`/`SPEC.md` 记录部署级全局影响；**不修改** Web harness UI、form state、conversions、i18n 或生成类型。
  - Acceptance：env 样例可直接复制使用；文档说明默认关闭、`threshold_tokens=100000`、窗口已知时实际阈值取 `min(threshold, window - reserve)`。明确 env 由 API/worker 进程读取，修改后至少重启 API 与 worker；agent backend 每次 run 接收配置，单独重启 agent backend 不生效。明确 standard 不受影响。
  - Verify：人工检查样例与文档；`git diff` 确认无 `web/` 改动。
  - Size：S（2-3 文件）
- [ ] **Task C6b：API 契约与 request builder 回归**
  - 内容：确认 minimal+env off 仍走 fallback，minimal+env on 传 `transcript` 模式与 threshold/reserve/keep，standard 不变。
  - Acceptance：请求快照正确；threshold 默认 `100000`、显式值原样透传；env 默认关闭。
  - Verify：`api/tests/unit_tests/clients/agent_backend/test_request_builder.py`、`api/tests/unit_tests/core/app/apps/agent_app/test_runtime_request_builder.py`。
  - Size：S（2-3 文件）

### Phase C7：提示词自管理策略

- [x] **Task C7：transcript 提示增加上下文自管理**
  - 内容：在 `_TRANSCRIPT_HINT` 增加：关注 receipt 的 context 百分比；如果本轮**没有**收到 C4 的 `[harness] auto-compacted transcript` notice，在 context 使用率较高或 URGENT 警告时，由模型自行判断是否精简 transcript（不写死固定百分比，也不等到 100%）；框架可能已自动压缩，看到 notice 后不要重复压缩；保留首条用户消息、当前目标、关键发现、路径、ID、未完成步骤；丢弃冗长工具输出、重复尝试、已完成中间结果；保持合法 `{"items": [...]}`。
  - Acceptance：minimal 所有 app 自动获得该提示；standard/workflow 不出现；提示使用泛化的“context 使用率较高/URGENT”表述，不写死固定百分比阈值，把是否压缩交还模型判断；提示明确引用 `[harness] auto-compacted` notice，不与自动压缩重复；提示不泄露 secret。
  - Verify：transcript 指令测试。
  - Size：S（2 文件）

### Phase C8：验证与文档

- [ ] **Task C8：E2E/真实模型验证与文档**
  - 内容：新增/扩展 `@compaction` fake-model 场景（env 默认关闭不压缩、默认 threshold=100000 触发、已知窗口小于 100000 时按 `window - reserve` 触发、32k 中等窗口按自适应 `effective_keep_recent` 仍可压缩、显式 threshold 覆盖、`window <= reserve` 安全禁用、**窗口未知安全禁用**、溢出路径绕过主动 guard 且第二次请求收到压缩历史、同一轮只压缩一次、归档与保留数量、并发编辑保护至少覆盖 mock）；fake model 增加可区分的**摘要请求响应**与长历史 fixture，避免只验证“请求发生”而没验证“历史被替换”；真实 Docker + qwen 手工验证（可用小窗口/构造长历史/显式 threshold 触发，记录摘要 usage 与 `[harness] auto-compacted` notice；另验证默认 100000 与 `min(window-reserve)` 两条路径）；更新 `SPEC.md`、`tasks/todo.md`、PR #48022 描述。
  - Acceptance：E2E 通过；真实 run 观察到摘要请求、摘要 usage、归档文件、压缩后上下文、单条 auto-compacted notice、无静默截断；覆盖默认关闭、默认 100000、min(window-reserve)、窗口未知禁用与安全禁用；文档记录 env 默认关闭、四个变量含义与开启方式，以及窗口未知/小窗口的行为。
  - Verify：Node 24 + COMMUNITY E2E；本地 Docker 手工脚本；定向回归。
  - Size：M（4-6 文件）

### Checkpoint C（人工评审）

- [ ] C1-C5 单测/集成全绿；C6 API/env 定向绿；C8 E2E/真实验证有证据
- [ ] 三路行为矩阵：standard 不变、minimal+env off fallback 不变、minimal+env on transcript 压缩生效
- [ ] 确认 `threshold_tokens` 语义：默认 100000，窗口已知时与 `window - reserve` 取较小值；窗口未知时主动压缩安全禁用；默认 minimal 关闭；有效阈值 <=0 或 <= `effective_keep_recent + RECEIPT_RESERVE_TOKENS` 时安全禁用；32k 等中等窗口经自适应 keep 后仍可压缩
- [ ] 确认 transcript 与 LLM compaction 配置错配会 fail closed（standard/workflow 无 transcript 层时跳过）；归档路径不逃出 workspace 且保留数量受限；摘要输出上限三支规则有测试；摘要失败保留原历史；`compact_if_smaller` 非收缩保护有测试；溢出通过 `compact_history` 重试且第二次请求 payload 已压缩，不能静默截断；同一轮只主动压缩一次
- [ ] 人工评审后再合并

## 关键风险与缓解

| 风险                                                                                   | 影响 | 缓解                                                                                                                  |
| -------------------------------------------------------------------------------------- | ---- | --------------------------------------------------------------------------------------------------------------------- |
| 压缩与 transcript 编辑互相覆盖                                                         | High | 压缩前后 hash 比对；变化则放弃压缩并保留用户编辑                                                                      |
| 压缩后 receipt/状态行仍显示旧上下文                                                    | High | 压缩在 `before_model_request`，receipt 在 `prepare_model_request`；集成测试断言                                       |
| `SummarizingCompaction` 与标准 compaction 双重执行                                     | High | 启用标志单点派生 + `load_modules`/runner 校验两者一致，错配 fail closed                                               |
| 有效阈值非正或小于 `effective_keep_recent + RECEIPT_RESERVE_TOKENS`，导致立即/循环压缩 | High | 阈值 guard：不满足时记录 warning 并禁用本次主动压缩；窗口已知时自适应 keep，覆盖 32k 等边界测试；同一轮只主动压缩一次 |
| 窗口未知时使用 100000 导致小窗口模型永不触发                                           | High | 窗口未知直接禁用主动压缩并记录 warning，溢出由 C5 恢复；C8 覆盖                                                       |
| 摘要请求在极小窗口仍溢出或失败                                                         | High | C2 就地捕获摘要异常、保留原历史并记录日志，run 继续；后续真实请求溢出再由 C5 处理，不静默截断                         |
| 归档 transcript 含敏感内容 / 无限增长                                                  | Med  | 权限与 transcript 一致、不经静态文件/HTTP 暴露、随 workspace 生命周期清理；保留最近 20 个归档并文档提示               |
| 摘要请求过大或输出过长                                                                 | Med  | 输入切分 + 输出上限三分支（窗口未知用模型默认；>=256 使用计算值；<256 clamp 到 256）；`prompt` token 估算有边界测试   |
| `summary_prompt` 缺少 `{messages}` 导致摘要为空/格式化失败                             | High | C2 Acceptance 明确占位符要求并加构造/摘要测试                                                                         |
| 归档失败导致数据丢失                                                                   | High | 归档失败即放弃压缩，原 transcript/last_good 不动                                                                      |
| 归档路径逃出 workspace                                                                 | High | `archive_dir` config 层复用 `path` 校验；C3 运行时规范化 + symlink 解析后校验，拒绝绝对路径与 `..`                    |
| 溢出重试未生效：error hook 修改被 baseline 覆盖                                        | High | 使用 `compact_history` / `_retry_overflow`，或 pending 标记在 `prepare_model_request` 消费；测试第二次请求 payload    |
| 溢出重试循环                                                                           | High | 每 run 只强制一次；第二次直接抛出；排除 429                                                                           |
| 默认 threshold=100000 使大窗口模型提前压缩                                             | Med  | 这是用户选定默认值；env 注释与文档明确“窗口已知时实际阈值取 min(100000, window - reserve)”，并在 C8 验证              |
| 旧 minimal 配置意外开启压缩                                                            | Med  | env `AGENT_TRANSCRIPT_COMPACTION_ENABLED` 默认 `False`；C6 回归测试                                                   |
| 摘要 usage 未计入                                                                      | Med  | 复用 harness 摘要调用；测试断言 usage 累加                                                                            |

## 开放决策（默认值，可评审调整）

1. 四个配置项均由 env 控制，Web 不提供任何控件；默认 `enabled=False`、`threshold=100000`、`reserve=16384`、`keep_recent=20000`。
2. 归档目录固定 `./.dify_transcript.archive`，不暴露 UI；每次压缩一个文件，默认保留最近 20 个；仅允许 workspace 内相对路径，拒绝绝对路径、`..` 与 symlink 逃逸；归档含 transcript 全文，权限与 transcript 一致，随 workspace 生命周期清理，文档提示可能含敏感内容。
3. 摘要输出上限：窗口未知时不设置 `max_tokens`；窗口已知时用 `window - 估算输入 - prompt - 1024`，结果 `>=256` 则使用，`<256` 则 clamp 到 256 并记录日志；摘要调用失败（含溢出）时保留原历史并记录日志，run 继续；后续真实请求溢出再由 C5 处理。
4. 并发编辑保护采用「放弃本次压缩」，不追加 notice（下一次请求自然采纳编辑）。
5. 真实模型验证若窗口过大难以触发，允许临时调低测试配置的 `context_window_tokens` 或构造长历史，不改变生产默认。
6. `threshold_tokens`、`reserve_tokens`、`keep_recent_tokens` 由 env 全局控制，对所有 minimal Agent 生效；文档需注明这是部署级行为，不是单 Agent 配置。
7. 窗口已知时 `effective_keep_recent = min(keep_recent_tokens, max(1024, window // 4))`；**窗口未知时禁用主动压缩**并记录 warning。溢出路径可绕过主动阈值 guard，但仍须通过安全切分、收缩校验与归档。
8. 溢出恢复使用 `compact_history` / `_retry_overflow`，不在 `on_model_request_error` 中直接修改请求消息；每次 run 只强制一次。
9. 主动压缩与溢出压缩成功后都追加一条持久 `[harness] auto-compacted transcript` notice；同一逻辑压缩只写一次，供 C7 判断是否还需模型手动压缩。
10. 同一用户轮次内主动压缩最多一次（`last_compaction_turn`），溢出恢复单独计数；避免多步工具调用内重复摘要产生额外费用。
