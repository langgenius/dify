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
