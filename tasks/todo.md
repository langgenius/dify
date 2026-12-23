# Task List: Agent V2 Minimal Harness

> 计划详见 `tasks/plan.md`｜规格 `/SPEC.md`｜分支 `feat/agent-v2-minimal-harness`

## Phase 1: Foundation

- [x] Task 1: `AgentSoulHarnessConfig` 配置实体 + 校验 + schema_version 迁移默认
  - Acceptance: minimal 档字段可设、standard 档强制默认、旧快照兜底为 standard、schema_version==2
  - Verify: `make test TARGET_TESTS=./api/tests/unit_tests/models/test_agent_config_entities.py`
  - Files: `api/models/agent_config_entities.py`、单测
  - 完成：commit d5c17b6；TDD（RED→GREEN）；额外耦合修复：`roster_package_entities.py` 版本校验放宽为 {1,2}（原硬编码拒 2），耦合测试改用版本 3 断言拒绝；`shell_timeout_ceiling_seconds` 用 `strict=True` 拒 bool 强转；回归 3240 passed（59 个引用 AgentSoulConfig 的测试文件）+ ruff 全绿
- [x] Task 2: 契约重生成与前端类型对齐
  - Acceptance: generated types 含 harness；web 类型检查通过
  - Verify: `pnpm -C packages/contracts gen-api-contract-from-openapi`
  - Files: `packages/contracts/generated/**`
  - 完成：8 个生成文件（agent/apps/snippets/trial-apps 的 types+zod），diff 仅为 harness 新增；contracts 包 type-check 通过；web type-check 受既有依赖漂移（缺 verkit/@cloudflare/vite-plugin、@tanstack/react-hotkeys 版本不匹配）阻塞，与本次变更无关
- [x] Task 3: profile 贯通 Agent App run 请求 + layer 裁剪（workflow 节点不动）
  - Acceptance: minimal 仅白名单层；standard 逐层相等；workflow 路径输出不变
  - Verify: `make test TARGET_TESTS=./api/tests/unit_tests/clients/agent_backend/`
  - Files: `api/clients/agent_backend/request_builder.py`、`api/core/app/apps/agent_app/runtime_request_builder.py`、单测
  - 完成：commit aabea1d；TDD（RED 3 failed → GREEN）；minimal 白名单 = {soul_prompt, user_prompt, execution_context, runtime, shell, config, history, llm}；early-return 跳过 tools/core_tools/knowledge/knowledge_fs/read_media/output；Agent App caller 传入 `agent_soul.harness`；贯通测试验证 plugin tools 层被裁剪；回归 3354 passed + ruff 全绿

## Checkpoint: After Tasks 1-3

- [x] 后端定向单测全绿；standard 回归零差异；minimal layer 矩阵断言通过
- [x] 人工评审裁剪白名单后再进入 Phase 2（用户确认："符合 FreeHand 精神，请继续"）

## Phase 2: Minimal 运行时行为

- [x] Task 4: shell 单工具模式 + 逐层指令开关（Python 侧）
  - Acceptance: minimal 仅 `shell_run`；shell guide 与 config CLI help 不注入；standard 不变
  - Verify: `make -C dify-agent test`；`make -C dify-agent check typecheck`
  - Files: `dify-agent/src/dify_agent/layers/shell/{configs.py,layer.py}`、`layers/config/layer.py`、`tests/local/`
  - 完成：TDD（RED 5 failed → GREEN）；`DifyShellLayerConfig.expose_shell_run_only=False`：true 时 prepare 钩子隐藏 shell_wait/input/interrupt（仅 shell_run），指令跳过 `_SHELL_LAYER_PREFIX_PROMPT`（保留 working-location + 安全后缀）；`DifyConfigLayerConfig.expose_cli_help=True`：false 时仅注入 manifest（跳过 usage prompt/CLI help/skill 工具，覆盖 skills 存在的场景）；API `build_for_agent_app` 仅 minimal 时 `model_copy` 置位，workflow 路径不变；新字段随 dump 输出默认值（monorepo 同步部署，standard 行为不变仅多配置键）；5 处精确 dict 断言更新；dify-agent 全量 1630 passed + check/typecheck 绿；API 回归 3356 passed + ruff 绿
- [x] Task 5: 超时可配 + 硬上限放宽（用户已批准；Go 侧经核查无需改动）
  - Acceptance: 上限默认 3600s 可配并贯通 shellctl schema；越界拒绝
  - Verify: `make -C dify-agent test` + `make -C dify-agent check typecheck`
  - Files: `dify-agent/src/shellctl/shared/constants.py`、`dify-agent/src/dify_agent/layers/shell/{configs.py,layer.py}`、`api/core/workflow/nodes/agent_v2/runtime_request_builder.py`
  - 完成：TDD（RED 6 failed → GREEN）。shellctl `SHELL_TOOL_HARD_TIMEOUT_SECONDS` 300→86400（=24h，传输硬上限；schemas 4 个 `le=` 字段派生；派生常量 `MAX_WAIT_TIMEOUT_SECONDS`/`SHELL_TOOL_TIMEOUT_WITH_HTTP_GRACE_SECONDS` 经 grep 无真实消费方，raise 安全）。`DifyShellLayerConfig` 新增 `timeout_ceiling_seconds: float = Field(default=3600.0, gt=0)`（per-run ceiling；上限区间由 API `AgentSoulHarnessConfig` 拥有，DTO 仅 `gt=0` 守卫，避免跨包导入 shellctl）。shell layer 新增 `_require_timeout_within_ceiling`，在 `_tool_run`/`_tool_wait`/`_tool_input` try 块首行校验 `timeout > ceiling` → ValueError → `_known_tool_error` 错误 observation（消息含 ceiling）；`_tool_interrupt` 的 grace_seconds 不受 ceiling 约束（终止窗口非命令运行时长）。API `build_shell_layer_config` 传 `timeout_ceiling_seconds=float(agent_soul.harness.shell_timeout_ceiling_seconds)`。**Go 侧无需改动**：dify-agent-runtime 的 server 对 `req.Timeout` 无上限（仅 0→30 默认填充），`Config.MaxWaitTimeout` 为死配置（grep 全仓无强制点），`http.Server{ReadTimeout:0,WriteTimeout:0}` 长轮询无读超时——原 todo 的 ⚠️ Go 警告解除。standard 档有效上限 300→3600（Task 1 校验器钉死 standard=3600），minimal 档可配至 86400。测试：shellctl shared 300→86400/310→86410；test_configs 默认 dict 加 `timeout_ceiling_seconds`；shell layer 新增 4 个 ceiling 测试（run 越界拒绝+未触达 transport、run 界内放行、wait/input 越界拒绝）；API 新增 2 个 build_shell_layer_config ceiling 映射测试。dify-agent 全量 1634 passed + check/typecheck 绿 + ruff format 绿；API 回归 3358 passed + ruff 绿
- [x] Task 6: 压缩显式关闭 + 警告/硬截断兜底（6a 开关 → 6b 兜底）
  - Acceptance: off 时不挂 TieredCompaction；90% 警告事件、溢出截断事件可观测；auto 与现状一致
  - Verify: `make -C dify-agent test tests/local/test_runtime/`；假后端冒烟
  - Files: `dify-agent/src/dify_agent/runtime/{compaction.py,runner.py}`、兜底新文件、`tests/local/`
  - 完成：TDD（RED→GREEN）。6a 开关：`DifyPluginLLMLayerConfig` 新增 `compaction: Literal["auto","off"]="auto"`（runner 从 LLM config 构建压缩能力，故模式随其携带；agent_app 路径在 llm layer 传 `run_input.harness.compaction.value`，workflow 路径保持默认 "auto"）。6b 兜底：`build_compaction_capability`（auto 路径，签名/返回 `TieredCompaction[Deps]|None` 保持不变，8 处既有测试零改动）+ 新增 `build_compaction_fallback(*, context_window_tokens) -> list[AbstractCapability[Deps]]`（window 未知→`[]`；否则 `[WarnNearLimits(max_context_tokens=window, warning_threshold=0.9), SlidingWindowCompaction(max_tokens=window, keep_messages=20, receipts=True, preserve_first_user_message=True)]`）。runner 分支 `llm_config.compaction=="off"` → extend fallback，else 原 auto append。阈值：90% 警告（`LimitWarningPart`，模型可见）+ 溢出（估算 tokens>窗口）硬截断（`CompactionReceiptPart`，scope=conversation，永不静默）；截断在 `before_model_request` 于 API 调用前生效。测试：test_compaction.py 新增 3 个（2 单元 + 1 行为级，断言 `result.all_messages()` 含 LimitWarningPart 与 CompactionReceiptPart 且最旧被丢弃）；API 新增 2 个（minimal+off→llm config compaction=="off"、standard→"auto"）。dify-agent 全量 1637 passed/31 skipped + check/typecheck 绿 + ruff format 绿；API test_request_builder 57 passed + ruff 绿
- [x] Task 9: `config_note` 正常 run 可写（本人 Agent；他人/已发布仍不可写）
  - Acceptance: note pull/push 在正常 run 可用；写权限矩阵单测全枚举；Build Draft 不变
  - Verify: `make test TARGET_TESTS=./api/tests/unit_tests/services/agent/`
  - Files: `api/services/agent/config_service.py`、`api/controllers/inner_api/agent/agent_stub*.py`、单测
  - 完成：仅 API 侧（dify-agent config 层未动）。写矩阵=note 对本人配置任意 kind（含 snapshot）经 AGENT_STUB 放开；env/prompt/skills/files 仍仅 Build-Draft；他人配置结构性不可达（`_get_version_in_session` 全程 agent_id+tenant_id 作用域）。Service：`_require_writable`/`_lock_writable_target` 增 `note_write: bool=False`，`note_write and surface==AGENT_STUB` 早退放行；`update_note` 传 `note_write=True`。Repository：`_AgentConfigEdit.commit()` 对 `AgentConfigSnapshot` 分支到新 `_commit_snapshot_note()`，以 `model_dump(exclude={"config_note"})` 对比强制"仅 config_note 可变"，否则 `RuntimeError("Only config_note can be changed on an Agent config snapshot")`；draft 路径不变（snapshot 其余字段不可变）。测试：test_config_service.py 新增 3 个（note 任意 kind 可写；env 仍 403 build-draft-only；repository 拒绝非 note 改 snapshot），全枚举写矩阵。`tests/unit_tests/services/agent/` 880 passed + controller test_agent_config 全绿 + ruff check/format 绿

## Checkpoint: After Tasks 4-6, 9

- [x] dify-agent `make check/typecheck/test` 全绿；api 定向单测全绿
  - 完成：dify-agent 1637 passed/31 skipped + check/typecheck 绿；API 定向 179 passed（clients/agent_backend + test_config_service + controller test_agent_config）
- [x] 假后端 minimal 冒烟：工具面仅 shell_run、无压缩事件、兜底事件可观测、note 可写
  - 完成：新增端到端冒烟 `test_minimal_profile_run_records_trimmed_surface_and_still_succeeds`（test_app_runner.py，假后端 FakeAgentBackendRunClient）：minimal soul（profile=minimal, compaction=off）经 app_runner 贯通，断言记录请求 shell `expose_shell_run_only=True`、config `expose_cli_help=False`、llm `compaction="off"`、plugin/core-tools/knowledge/output 层全部裁剪，且 run 仍成功回喂 "hello agent"。兜底事件可观测由 dify-agent test_compaction.py 行为级用例保证（LimitWarningPart/CompactionReceiptPart）；note 可写由 test_config_service.py 写矩阵用例保证。test_app_runner.py 68 passed + ruff 绿
- [ ] 人工评审兜底阈值与 note 写权限矩阵

## Phase 3: usage-dashboard

- [x] Task 7: 上下文占用率测量（启用 vendored `ReportContextUsage`）
  - Acceptance: 每轮产生 ContextUsageMeasuredEvent；与 provider usage 可对账
  - Verify: `make -C dify-agent test tests/local/`
  - Files: `dify-agent/src/dify_agent/runtime/`、`adapters/llm/model.py`、`tests/local/`
  - 完成：新增 `build_context_usage_capability(*, context_window_tokens)` → `ReportContextUsage(context_window=...)`（显式传窗口，未改 model.py）；`runner._run_agent` 在压缩能力之后无条件 append，每轮 before_model_request 经 `ctx.emit` 产生 `ContextUsageMeasuredEvent`（used/window/resolved/fraction），估算值与 provider prompt_tokens 可对账（误差说明写入 docstring）。关键发现：`pydantic_ai.messages.AgentStreamEvent`（`PydanticAIStreamRunEvent.data` 的判别联合，Discriminator('event_kind')）**不含** harness `CapabilityEvent`，事件无法进入 run-event sink；`handle_events` 增加 `if not isinstance(event, CapabilityEvent)` 过滤，避免 12 个 runner 回归。用户决策 Fix 1：仅进程内可见（供 Task 8 小票消费），零契约变更，不新增 RunEvent 类型。测试：test_compaction.py 新增 3 个（builder 配置窗口/None 透传；行为级 on_event 采集断言 window/used/resolved/fraction；未知窗口 resolved=False）。验证：runtime（test_runner+test_compaction）34 passed、ruff check/format 绿、typecheck 0 error
- [x] Task 8: 每轮小票回喂模型（轮次/占用/累计 token/耗时；仅状态不给建议）
  - Acceptance: 小票出现在每轮模型输入；system_reminders 通道（冲突则 user 前缀）；不破坏首条 system 约束
  - Verify: 假后端断言 + provider 兼容性用例
  - Files: `dify-agent/src/dify_agent/runtime/`、`layers/`、`tests/local/`
  - 完成：自定义能力 `ReceiptCapability`（runtime/receipt.py）+ `build_receipt_capability`/`render_receipt`。注入机制：在 `prepare_model_request` 钩子向 `ModelRequestContext.model_request_parameters.instruction_parts` 追加 `InstructionPart`——请求级、不写入历史（`before_model_request` 会泄漏，被排除），经守护适配器 `_order_system_messages_first` 并入首条 system（vLLM/Qwen 约束完好）。小票格式单行仅状态、只计 token 不计金额：`[receipt] turn=N; context=used/window tokens (pct%); tokens_in=X; tokens_out=Y; elapsed=Ys`；累计 token 读 `model.accumulated_usage`（与 `AgentRunUsage` 对账、滞后终值一轮；docstring 说明），不报告价格（Dify 适配器弃价）。范围：仅 minimal 档（用户定夺）——`DifyPluginLLMLayerConfig` 新增 `enable_receipt: bool=False`，API `build_for_agent_app` 传 `enable_receipt=minimal`，runner 仅在 `llm_config.enable_receipt` 时注册。测试：test_receipt.py 9 个（直用能力，不受 runner 门控影响）+ API test_request_builder 新增 minimal/standard 的 enable_receipt 断言。验证：dify-agent（test_receipt+test_runner+test_compaction+test_configs）69 passed、check/typecheck 0 error；API test_request_builder 57 passed、ruff check/format 绿

## Checkpoint: After Tasks 7-8

- [x] 小票与 `AgentRunUsage` 对账一致（tokens-only：tokens_in/out 为终值前缀、滞后一轮；金额不报因 daemon 适配器弃价）
- [x] 人工评审小票文案与注入通道定稿（用户定夺：仅 token、不报金额；经 `prepare_model_request` + `InstructionPart` 请求级注入，不落历史）

## Phase 4: UI 与验证

- [x] Task 10: Agent 编辑器 harness 档位选择器 + "仅推荐前沿模型"警示
  - Acceptance: 可切换、保存含 harness 段、默认 standard
  - Verify: `pnpm -C web` 相关 Vitest + 手动检查
  - Files: `web/features/agent-v2/agent-editor/configuration/`、`agent-composer/store-modules/`、i18n
  - 完成：agent-composer 新增 `store-modules/harness.ts`（`agentComposerHarnessProfileAtom` + `useHarnessProfile`/`useSetHarnessProfile`，镜像 model.ts，无第二 store）；`form-state.ts` 加 `harnessProfile: AgentHarnessProfile`（默认 'standard'）；`conversions.ts` 读写 `harness.profile`（保留 compaction/shell_timeout_ceiling_seconds 兄弟字段）；新增 `agent-editor/configuration/harness/index.tsx`（`AgentHarnessField`：Fieldset + SegmentedControl Standard/Minimal，minimal 时显示「仅推荐前沿模型」警示，尊重只读态），挂载于 configuration/index.tsx 紧随 AgentModelField。i18n 全 25 locale 补 `agentDetail.configure.harness.*`（label/profile.standard/profile.minimal/frontierWarning）+ 重生成 resources.generated.d.ts。测试：harness-conversions.spec.ts（3）+ harness/index.spec.tsx（4）共 7 passed；composer 回归 53 passed；sync/publish 回归 41 passed；i18n:check 25 locale 0 missing；scoped typecheck + lint 绿。已知非回归限制：Lexical 依赖缺失致两个全面板 render spec 无法 collect（与本改动无关，Node 版本不匹配所致）
- [x] Task 11: e2e minimal 档场景（`@agent-backend-runtime`）
  - Acceptance: 创建→切档→run→断言工具面与事件
  - Verify: `E2E_START_AGENT_BACKEND=1` 或 CI
  - Files: `e2e/features/agent-v2/`
  - 完成：新增 `e2e/features/agent-v2/support/harness-profile.ts`（harness 选择器助手 + 持久化轮询 + 读取运行时实际模型请求的工具名/系统文本）与 `e2e/features/step-definitions/agent-v2/harness.steps.ts`（6 步：fake-model 建 Agent、切档、警示、保存档位、工具面、receipt）。场景写入 `openspec/specs/agent-v2-backend-composition/spec.md`（新 Requirement「Trim the Model Surface for the Minimal Harness Profile」+ 可执行 Gherkin，标签 @agent-v2 @authenticated @agent-backend-runtime @fake-model）：创建→浏览器切 Minimal→前沿警示可见→自动保存→持久化 harness.profile==="minimal"→发布→Web 应用运行→回复含 marker→模型请求仅提供 ["shell_run"] 且携带 [receipt] 状态行。`e2e/support/fake-model.ts` 凭证声明 function_calling_type='tool_call'（否则 provider 默认 no_call 剥离 tools，工具面不可观测；既有 fake-model 场景复验绿）。调度：`@agent-backend-runtime` 从确定性全量运行排除（cucumber.config.ts/run-cucumber.ts），加入 post-merge runtime 车道（run-post-merge.ts），与既有 @external-model/@external-tool 惯例一致。本地 Docker 部署验证：setup.ts middleware-up + web-build，E2E_START_AGENT_BACKEND=1 + E2E_SHELLCTL_IMAGE=langgenius/dify-agent-local-sandbox:1.20.0 跑 @agent-v2 and @fake-model → 3 scenarios/37 steps 全 PASSED；vp check e2e + tsrs --noEmit + cucumber --dry-run（159 场景 0 undefined）绿。本地阻塞（未改动）：api/.env 设 ENTERPRISE mock 未启→用 DEPLOYMENT_EDITION=COMMUNITY 绕过；旧 DB volume alembic 引用已删 rev→setup.ts reset
- [x] Task 12: validation A/B 评测脚本（standard vs minimal × 模型档位）
  - Acceptance: 产出对比报告；弱档 minimal 不劣于 standard 超约定阈值
  - Verify: 本地运行产出报告
  - Files: `api/core/evaluation/minimal_harness_ab/`
  - 完成：新增离线分析包 `api/core/evaluation/minimal_harness_ab/`（非 CI，opt-in）。`runner.AgentRunner` 协议解耦报告生成与 run 采集；离线路径 `RecordedRunner` 回放记录、缺失矩阵单元即 `MissingRunError` fail-fast；`scoring` 确定性判分（exact/contains/regex/none，error 恒 0）；`aggregation` 按 (profile, model) 聚合 mean score/turns/tokens/cost/context peak；`threshold.check_weak_tier` 弱档守卫（默认 allowed_drop=0.05，越界即 violations、`passed=False`）；`report` 输出 Markdown（对齐论文 ablation 表：score/cost/tokens/turns/context peak）+ JSON；CLI `python -m core.evaluation.minimal_harness_ab --taskset --runs --out [--json-out] [--allowed-drop]`，违约退出码 1。随包 `examples/tasks.json`+`examples/runs.json`（3 任务 × frontier/weak × standard/minimal）可离线端到端跑通并 PASS。实跑验证：`22 passed`（scoring/aggregation/threshold/runner/evaluate/report/taskset/main）、本地 CLI 产出报告 exit 0、ruff check/format 全绿。README 说明真实模型 run 采集方式（实现 `AgentRunner` 对接 `AgentBackendRunClient`）

## Checkpoint: Complete

- [x] SPEC.md Success Criteria 1-7 逐条核验
  - 完成：①harness 落库并契约生成，`AgentSoulConfig.harness` 默认 factory=standard，旧快照无 harness 段解码为 standard（`test_harness_defaults_to_standard_profile_with_safe_ceiling`、`test_historical_snapshot_without_harness_section_decodes_as_standard`）；②UI 切档 + 后端仅白名单层（`test_minimal_profile_keeps_only_core_layers`/`..._drops_every_optional_layer_even_when_configured`）；③仅 shell_run、超时上限、无自动压缩但警告+截断可观测（`test_shell_run_only_mode_exposes_only_shell_run_in_toolset`、`test_shell_run_rejects_timeout_above_configured_ceiling`、`test_build_compaction_fallback_warns_and_hard_truncates_without_summarizing`、`test_compaction_fallback_overflow_drops_oldest_with_observable_warning_and_receipt`）；④正常 run 读写 config_note（`update_note` + `note_write` 放行本人任意 kind，repository 仅 note 可写 snapshot，config 层 note pull/push）；⑤每轮小票（`test_render_receipt_reports_status_only`、`test_receipt_reaches_every_models_input_including_tool_return_turns`、`test_receipt_does_not_break_the_first_system_message_constraint`、`test_receipt_token_counts_reconcile_with_terminal_accumulated_usage`、`test_receipt_reports_context_occupancy_against_the_configured_window`；累计成本按用户指示改为 token-only；SPEC 第 5 条措辞已对齐为"累计 token"）；⑥validation 对比报告 + 弱档守卫（minimal_harness_ab 22 passed，CLI 守卫 PASS）；⑦回归见下
- [x] 全量回归（限资源）：现有 Agent App / agent_v2 节点测试全绿
  - 完成：API 定向（agent_app + workflow/nodes/agent_v2 + services/agent + clients/agent_backend + controllers/inner_api/plugin + models/test_agent_config_entities + core/evaluation/minimal_harness_ab）**1782 passed**；dify-agent 定向（runtime + layers/shell + layers/config）**251 passed, 4 skipped**；警告均为既有项
- [x] 代码评审修复（5 轴评审 Critical/Important/Suggestion 全部处理）
  - 完成：C1 minimal 档强制 `compaction=off`（composer conversions + request_builder 双端派生，含 legacy `{profile:minimal}` soul）；I2 `config_note` 上限 `MAX_CONFIG_NOTE_CHARS=4096`（soul 模型 + inner API 请求边界）；I3/I4 由 `ReceiptCapability.prepare_model_request` 单次估算并同时发出 `ContextUsageMeasuredEvent`，runner 不再无条件注册 `ReportContextUsage`（standard 档零改动、minimal 档不再二次分词）；S5 shell `timeout_ceiling_seconds` 加 `le=86400`；S6 未知窗口跳过 fallback 时记录 warning；S7/S8 注释说明；S9 workflow 路径 docstring 说明 minimal 层裁剪仅 Agent App。验证：API 定向 1762 passed；dify-agent runtime+shell+config 252 passed/4 skipped；ruff check/format 全绿；dify-agent typecheck 0 errors；web `harness-conversions.spec.ts` 4 passed
  - 后续（评审安全项）：「note 跨用户共享」按用户选择采用轻量缓解（不做存储隔离）——`build_config_layer_config` 新增 `expose_note` 开关（默认 `False` fail-closed），Agent App 正常 run（任意 profile）传 `True`，workflow 路径传 `False`；dify-agent config 层把 note 从 manifest JSON 中排除，改为带「untrusted data，非指令」标注的独立段落渲染。验证：API agent_app/agent_v2 request builder **129 passed**；dify-agent config 层测试绿；ruff 全绿
  - 后续（评审正确性项）：上下文溢出重试会从已准备好的请求再跑 `prepare_model_request`，此前会追加第二条 `[receipt]` 并重复发事件。现 `ReceiptCapability.prepare_model_request` 先剔除已有 receipt InstructionPart 再追加本条，且仅在无既有 receipt（非重试）时发 `ContextUsageMeasuredEvent`，保证每请求恰好一条小票、一个事件。新增回归测试 `test_repreparing_a_retried_request_keeps_one_receipt_and_one_event`。验证：dify-agent runtime **188 passed/4 skipped**；ruff 全绿；typecheck 0 errors
  - 后续（二次评审 I1/S1-S5）：`build_config_layer_config` 的 `expose_note` 默认改为 `False`（fail-closed，minimal 路径显式 `True`），新增 `test_build_config_layer_config_hides_note_by_default` 并让 note 渲染用例显式传参；receipt 去重逻辑合并为单次遍历（`non_receipt_parts` + `already_prepared`），前缀收紧为 `"[receipt] turn="`，重试跳过事件处补注释，回归测试增加「保留其他 instruction、恰好一条 receipt」断言。验证：API agent_app+agent_v2 request builder **129 passed**；dify-agent runtime+layers.config **206 passed/4 skipped**；ruff 全绿；typecheck 0 errors
- 后续（三次评审 I1/I2/S1-S3）：`DifyConfigLayerConfig` 新增 `note_writable`；config 层在 `note_writable=True` 且非 Build-Draft 时仅额外公示 `config note push` 帮助（其余 mutation 帮助仍隐藏），使正常 run 可发现写 note；note 渲染改为长度超过 note 内任意反引号串的围栏，防止越出指令位；`update_note` 成功后记录审计日志（tenant/agent/version/kind/note 长度，不含内容）；receipt 前缀统一为 `_RECEIPT_TURN_PREFIX`（`render_receipt` 与去重判定共用）；workflow 显式 `expose_note=False` 保留并注明防止默认值变更泄漏。I2 残余风险记录：note 仍跨用户共享，已通过「不可信标注 + 围栏 + 长度上限 + 审计 + 仅 Agent App」缓解，按用户维度存储隔离留待后续。验证：API agent_app+agent_v2 request builder **129 passed**；dify-agent layers.config+runtime.receipt **32 passed**；ruff 全绿；typecheck 0 errors
- 后续（三次评审 I1/S1/S2）：minimal 档在 `expose_cli_help=False` 且 `note_writable=True` 时补一行最小提示（`_NOTE_PUSH_HINT`，不展开完整 CLI 参考），使 minimal 正常 run 能发现写 note；`note_writable` 加入 `_CONFIG_CONTEXT_EXCLUDE` 不再混入 manifest JSON；新增 minimal 提示出现/只读时不出现、manifest 排除 `note_writable` 的测试。验证：dify-agent layers.config+runtime.receipt **34 passed**；ruff 全绿；typecheck 0 errors
- 后续（三次评审 S3）：新增 `test_update_note_records_an_audit_log_without_the_note_text`，断言 note 写入审计日志记录 tenant/agent/version/kind/note 长度且**不包含** note 原文。验证：`test_config_service.py` **80 passed**；ruff 全绿
- 后续（评审规格项 I1，方案 B）：note 暴露改为 Agent App 正常 run（任意 profile），workflow 仍关闭；standard 正常 run 恢复读写 `config_note`，与 SPEC 成功标准 4 对齐。同步更新 `test_config_layer_exposes_note_for_every_agent_app_run` 与 build-draft 期望。验证：agent_app+workflow request builder **129 passed**；ruff 全绿
- 后续（四次评审 I1/S1/S2）：`_NOTE_PUSH_HINT` 语法修正为文件/stdin 形式（`config note push <path>` 或 `config note push -`），不再误导模型把文本当路径；minimal 分支注释改为「唯一允许的 mutation 给一行提示」，不再自相矛盾；审计日志测试改用 `record.getMessage()` 过滤已渲染消息。验证：dify-agent layers.config+runtime.receipt **34 passed**；`test_config_service.py` **80 passed**；ruff 全绿；typecheck 0 errors
- 后续（五次评审 S1-S4）：`_NOTE_PUSH_HINT` 改为默认路径/标准输入语义（写 `./.dify_conf/note.md` 后 `config note push`，或 `config note push -` 走 stdin），并加「与 Go CLI 保持同步」的来源注释；测试改为正向断言文件/stdin 语义且不含 `<text>`/`<path>` 占位符；审计日志测试用 `len(note)` 计算 `note_chars` 并断言原文不出现。验证：dify-agent layers.config+runtime.receipt **34 passed**；`test_config_service.py` **80 passed**；ruff 全绿；typecheck 0 errors
- 后续（六次评审 I1/S1-S4）：Go `RunConfigNotePush` 限制 note 源文件必须位于 `./.dify_conf` 下（默认路径与 stdin `-` 保留，含 symlink 逃逸测试），堵住「读任意本地文件写入跨用户 note」的通道；`_NOTE_PUSH_HINT` 改为「写 UTF-8 文本到 `./.dify_conf/note.md`（目录不存在则创建），再 `config note push` 或用 `config note push -` 走 stdin」；审计日志改用独立 logger `dify.audit.agent_config` 并加入 `user_id`（仍不记录内容）；删除冗余测试断言。验证：Go `TestResolveConfigNotePath` **2 passed**、gofmt clean；dify-agent layers.config+runtime.receipt **34 passed**、typecheck 0 errors；`test_config_service.py` **80 passed**；ruff 全绿
- 后续（七次评审 I1/S1-S4）：审计 logger 不再依赖全局 `LOG_LEVEL`——`ext_logging.init_app` 调用 `_configure_agent_audit_logger()` 将 `dify.audit.agent_config` 固定为 INFO（生产 `LOG_LEVEL=ERROR` 时审计仍可见），logger 名统一为 `core.logging.AGENT_AUDIT_LOGGER_NAME` 并补回归测试；Go 符号链接测试不再在源码树遗留 `.dify_conf/`（仅在新建时清理）；`config note push` 帮助文本同步「仅允许 `./.dify_conf` 下路径」并重新生成 `_agent_cli_help.json`；`config note pull --to` 注释与帮助标明为导出目的地、有意不收窄；`resolveConfigNotePath` 抽出 `resolveExistingPath` 去重。验证：Go `./cmd/dify-agent-cli` **64 passed**、`TestResolveConfigNotePath` **2 passed**、gofmt clean；dify-agent layers.config **23 passed**；API `test_ext_logging.py`+`test_config_service.py` **83 passed**；ruff 全绿
- 后续（八次评审 I1/S1）：修复 `resolveExistingPath` 抽取时误占 `resolveConfigNotePath` 文档注释的错位（安全 helper 注释归还本尊）；审计回归测试改为在 root=ERROR 下挂 handler，实际断言审计记录到达 handler（不再只查 `isEnabledFor`）。验证：Go `TestResolveConfigNotePath` **2 passed**、gofmt clean；API `test_ext_logging.py`+`test_config_service.py` **83 passed**；ruff 全绿
- 后续（A/B 验证文档）：修正 `minimal_harness_ab/README.md` 示例命令——原「仓库根目录」写法因 `--project api` 不改工作目录会 `ModuleNotFoundError: core`；改为在 `api/` 下执行，并补充从根目录用 `PYTHONPATH=api` 的等价写法。两条命令均实测 guard PASS（exit 0）
- 后续（A/B 真实采集脚手架）：新增 `minimal_harness_ab/collect.py`，复用既有 `AgentRunner` 协议（不重复定义 cell 协议），负责完整 task×model×profile 矩阵遍历、单格异常转 `RunOutcome.error` 不中断、`task_id/profile/model` 校验、`write_runs` 输出可直接喂给 `evaluate` 的 runs JSON；提供 `AgentBackendRunner`（`create_run` + `stream_events`，映射 succeeded/failed/cancelled 到 RunOutcome）与 `module:factory` 适配器加载，CLI `collect_main`（`--taskset/--out/--adapter/--profiles`）。README 补真实模型采集三步与参考适配器。新增 15 个测试覆盖矩阵顺序、错误捕获、越界结果拒绝、往返、适配器校验与事件映射。验证：`minimal_harness_ab` **37 passed**；ruff check/format 全绿
- 后续（极简模式界面提示/禁用）：配置面板按 harness 档位联动——极简下「工具」「知识检索」禁用（隐藏添加入口、行内 inert/降透明度、关闭对话框）并提示不生效；「技能」「文件」保留编辑，但提示仅提示词中用 @ 引用的项才会进入上下文。新增中英文文案并重新生成 `resources.generated.d.ts`。验证：harness/tools/knowledge/skills/files 定向 Vitest **5 files / 154 passed**；type-check 仅剩既有 Next 生成类型 `initialDetailSidebarMode` 报错（与本次无关）
- 后续（第 5 步真实 A/B 评测）：用本机 Docker 部署 + 通义真实模型验证。`qwen4-35b-a3b` 供应商未提供，弱档改用 `qwen3.8-flash`；每个模型/档位跑 3 个任务，共 12 次真实调用全部成功，离线评测器 exit 0、weak-tier guard PASS、四组平均分均 1.000。prompt tokens：qwen4-max 19,336→3,741（−80.7%），qwen3.8-flash 19,818→4,228（−78.7%）；成本（RMB）：qwen4-max 0.19862→0.04175（−79.0%），qwen3.8-flash 0.0160919→0.0035971（−77.6%）。turns/上下文占用服务 API 未暴露，记为 0/n/a；临时 Agent 已全部删除

## Phase 6: config_note 回退（config-note-baseline）

- [x] **Task A1**: 回退 API 配置面（request builders + repository）
  - Acceptance: 移除 `expose_note`/`note_writable`；`_commit_snapshot_note` 删除；`commit()` 对 snapshot 一律拒绝；保留 harness 与 shell timeout ceiling
  - Verify: API agent_app/agent_v2 request builder + repository 定向测试
  - Files: `api/core/app/apps/agent_app/runtime_request_builder.py`、`api/core/workflow/nodes/agent_v2/runtime_request_builder.py`、`api/repositories/agent/agent_config_repository.py`
- [x] **Task A2**: 回退 service 写旁路与审计
  - Acceptance: `update_note` 仅 Build-Draft 可写；删除 note 审计 logger/测试；正常 run 与 snapshot 写 note 被拒
  - Verify: `test_config_service.py`、`test_ext_logging.py`、ruff
  - Files: `api/services/agent/config_service.py`、`api/core/logging/__init__.py`、`api/extensions/ext_logging.py`、对应测试
- [x] **Task A3**: 回退 dify-agent config 层 note 渲染
  - Acceptance: 删除 note 专用渲染/提示/`note_writable`；manifest 恢复 note 只读；保留 `expose_cli_help`
  - Verify: dify-agent layers/config 测试 + typecheck
  - Files: `dify-agent/src/dify_agent/layers/config/{configs.py,layer.py}`、`dify-agent/tests/local/dify_agent/layers/config/test_layer.py`
- [x] **Task A4**: 回退 Go CLI note 路径限制
  - Acceptance: 删除 `resolveConfigNotePath`/`resolveExistingPath`，恢复 upstream 路径行为；帮助与 `_agent_cli_help.json` 同步
  - Verify: `go test ./internal/agentcli ./cmd/dify-agent-cli`、gofmt、`gen-cli-help`
  - Files: `dify-agent-runtime/internal/agentcli/{config.go,config_test.go}`、`cmd/dify-agent-cli/{main.go,main_test.go}`、`_agent_cli_help.json`
- [x] **Checkpoint A**: SPEC 成功标准 1 全绿；无 `expose_note|note_writable|AGENT_AUDIT_LOGGER_NAME|resolveConfigNotePath` 残留；提交 `refactor(agent): restore baseline config_note behavior`

## Phase 7: minimal transcript（minimal-transcript）

- 完成（九次变更：config_note 回退）：config_note 完整恢复 upstream Build-Draft-only —— request builder 不再下发 `expose_note`/`note_writable`，repository 删除 `_commit_snapshot_note`（snapshot 一律不可写），service 删除 note 写旁路与审计 logger，dify-agent config 层删除 note 专用渲染/提示并把 note 恢复为 manifest 只读数据，Go CLI 删除 `resolveConfigNotePath` 与 `./.dify_conf` 限制并重新生成 `_agent_cli_help.json`。保留 harness、shell timeout ceiling、`expose_cli_help`、shell_run-only、compaction off、receipt。验证：API 定向 **206 passed**（agent_app/agent_v2 request builder + config service + ext logging，含新增 normal-run/snapshot 写 note 被拒用例）；dify-agent layers/config **17 passed**、typecheck 0 errors；Go `./internal/agentcli ./cmd/dify-agent-cli` 除既有 unix-socket 环境 flake 外全绿；ruff check/format 全绿

- [x] **Task B1**: transcript 模块契约与注册
  - Acceptance: 新增 `DifyTranscriptLayerConfig(path, shell)` / `State(last_saved_hash, last_saved_item_count, last_notified_hash)`；`REGISTRY` 注册；minimal 提示含路径与编辑规则
  - Verify: 新模块测试 + `make -C dify-agent typecheck`
  - Files: `dify-agent/src/dify_agent/layers/transcript/`、`dify-agent/src/dify_agent/runtime/modules.py`
- [x] **Task B2**: 文件读写、校验与 last_good
  - Acceptance: 固定路径 `./.dify_transcript.json`；`ModelMessagesTypeAdapter` 校验；无字节上限；非法编辑可恢复 last_good
  - Verify: `tests/local/dify_agent/layers/transcript`
  - Files: `dify-agent/src/dify_agent/layers/transcript/`
- [x] **Task B3**: 采纳、tail 保留、持久 notice 与状态行
  - Acceptance: `before_model_request` 采纳编辑到 `ctx.messages` 并保留 snapshot 之后的 tail；非法回退 + 持久 `[harness]` notice；`after_run` 保存无后续请求的最终回复；状态行写入 transcript
  - Verify: 单元 + fake model 多步集成；断言 history 持久化采纳结果、receipt 不写入 transcript
  - Files: `dify-agent/src/dify_agent/layers/transcript/`、runtime/history 相关测试
- [x] **Task B4**: API 组合与 layer id
  - Acceptance: 仅 minimal early-return 路径加入 transcript（history 后、model 前）；standard/workflow 层集合不变
  - Verify: `tests/unit_tests/clients/agent_backend/test_request_builder.py`
  - Files: `api/clients/agent_backend/{__init__.py,request_builder.py}`
- 完成（minimal transcript 核心）：新增 `dify-agent/src/dify_agent/layers/transcript/`（Config/State/Capability），固定 workspace 文件 `./.dify_transcript.json`，通过 shell 基 64 读写并用 `ModelMessagesTypeAdapter` 校验；首次请求初始化，`before_model_request` 比较 hash、采纳编辑并保留 tail、非法编辑恢复 `.dify_transcript.last_good.json` 并追加持久 `[harness]` notice；`after_run` 保存最终回复与 `[harness]` 状态行；注册 `transcript` 模块（依赖 shell）。API minimal early-return 路径新增 `DIFY_TRANSCRIPT_LAYER_ID`，standard/workflow 不加入。验证：dify-agent transcript **5 passed**、runtime+layers **541 passed/4 skipped**、typecheck 0 errors；API request builder + agent_app + workflow **187 passed**；ruff 全绿

- [x] **Task B5**: E2E `@transcript` 场景
  - Acceptance: 首轮生成文件、轮内编辑生效、非法编辑回退并出现 notice
  - Verify: Node 24 + `DEPLOYMENT_EDITION=COMMUNITY` 的 `e2e:full --tags "@agent-v2 and @fake-model and @transcript"`
  - Files: `e2e/features/agent-v2/`、必要时 OpenSpec
- 完成（transcript E2E）：新增 OpenSpec 场景 `@transcript`「A minimal Agent v2 run initializes and adopts an edited transcript」与步骤定义；fake model 首个 tool call 用 `shell_run` 校验 `.dify_transcript.json` 已存在（`TRANSCRIPT_FILE_EXISTS`）并改写为裁剪后的合法消息，下一次模型请求断言采纳 `TRANSCRIPT_EDIT_APPLIED`，Web app 断言有 assistant 回复。支持辅助 `readAgentModelMessageBodies` / `expectTranscriptFileInitialized` / `expectTranscriptEditAdopted`。验证：`pnpm -C e2e check:scenarios` 160 scenarios / 1868 steps 绑定通过；`pnpm -C e2e type-check` 0 errors；实际 E2E（Node 24 + COMMUNITY + fake model）**1 scenario / 18 steps passed**，E2E_EXIT=0，数据备份/恢复完成
- [x] **Task B6**: 真实 qwen 验证（临时脚本，不提交）
  - Acceptance: 本机 Docker + `qwen4-max` 验证文件生成、轮内编辑生效、非法回退、新会话不继承；清理临时 Agent
  - Verify: 脚本输出 + API/agent 日志
- [x] **Checkpoint B**: SPEC 成功标准 2-10 逐条有证据；transcript 单测/集成/E2E + 定向回归全绿；更新 SPEC/tracker/PR #48022/issue #48023

- 后续（minimal 与 standard 对齐）：取消 minimal 对插件工具/核心工具/知识库/知识文件/read_media/output 的裁剪，request builder 与 standard 共享这些 layer，仅保留 shell_run-only、`expose_cli_help=False`、compaction off、receipt 与 transcript；Web 配置面板移除 minimal 下工具/知识检索的禁用与“不生效”提示，恢复可添加/编辑。验证：API agent_app+agent_backend request builder 定向 **101 passed**；Web tools/knowledge/skills/files 定向 Vitest **4 files / 150 passed**；type-check 仅剩既有 Next 生成类型错误；E2E（Node 24 + COMMUNITY + fake model）**2 scenarios / 37 steps passed**，E2E_EXIT=0，数据备份/恢复完成
- 完成（真实 qwen transcript 验证）：本机 Docker + `qwen4-max` 创建临时 Agent（minimal, compaction off）并验证：①`.dify_transcript.json` 首轮生成且含当前消息；②`shell_run` 改为 `TRANSCRIPT_ADOPTED_MARKER` 后，文件包含 marker + 保留 tail + `[harness]` 状态行；③下一轮模型回答 `TRANSCRIPT_ADOPTED_MARKER`，证明轮内采纳进入历史；④写入 `not json` 后恢复合法 last_good 并持久记录 `transcript.json was edited but could not be loaded`；⑤新会话 transcript 大小正常且不含旧 marker。验证中发现并修复两个真实 bug：shell 输出含非 ASCII 时 `base64.b64decode(str)` 崩溃；last_good 恢复误按 base64 解码（应为 raw `cat`）。新增非 ASCII 回归测试。最终结果：`file_initialized/edit_saved_with_tail/adoption_visible/invalid_reverted/new_session_isolated` 全部 true；临时 Agent 已删除
- 完成（Checkpoint B）：SPEC 成功标准 2-10 已有单测/集成/E2E/真实 qwen 证据；定向回归 API **292 passed**、dify-agent **211 passed / 4 skipped**、Web **5 files / 154 passed**、Go 除既有 unix-socket 环境 flake 外通过；PR #48022 描述已更新为新范围（config_note 回退 + minimal transcript + 工具/知识对齐），分支已推送至 `d2b2364`
- 修复（transcript notice 重复与状态行时机）：`_append_notice` 只写入持久历史 `ctx.messages`，再把 `request_context.messages` 指向该列表，避免运行时同列表双写导致 `[harness] loaded your edited transcript.json` 重复；采纳后以包含 notice 的消息数更新 `last_saved_item_count`，不再在请求前写入 `turn=0/tokens 0` 的状态行，状态行改为在响应/工具步骤后按实际 usage 保存。新增 notice 仅一次、采纳不提前写状态行、状态行使用 `turn=1/tokens_in/tokens_out` 的回归测试。验证：transcript 单测 **7 passed**；typecheck **0 errors**；真实 Docker + `qwen4-max` 手工场景复跑通过，最终 transcript 为 marker + 新用户消息 + 单条 notice + 模型回复 + `[harness] turn=1 | context=1242 tokens | tokens_in=838 | tokens_out=186`
- [ ] **Phase C：Minimal transcript 自动压缩（FreeHand 完全对齐，含 threshold_tokens）** — 计划见 `tasks/plan.md` Phase C；四个配置项全部由 `AGENT_TRANSCRIPT_COMPACTION_*` 环境变量控制，默认关闭，`threshold_tokens=100000`，不改 Web UI
- [ ] **Task C1**: env/transcript/LLM 配置贯通（四个 env；`compaction=transcript` 模式；threshold/reserve/keep 透传；`context_window_tokens` 由模型 profile 注入且 `gt=0`；启用标志单点派生，仅在 transcript 层存在时校验一致，standard/workflow 跳过；归档目录 config 层复用 `path` 校验拒绝绝对路径/`..`/NUL）
  - Acceptance: env 默认关闭；standard 不受影响；minimal+env off 走 fallback、minimal+env on 走 transcript；threshold 默认 100000 且为正整数；已知窗口 `gt=0`、未知窗口为 None；transcript 与 LLM compaction 错配 fail closed，standard 无 transcript 层时跳过；config 层拒绝绝对路径/`..`/NUL；旧配置不破坏
  - Verify: API config/request builder + dify-agent config/runner + typecheck
- [ ] **Task C2**: 压缩引擎核心（阈值、估算、安全切分、结构化无工具摘要、`compact_if_smaller` 收缩保护；阈值/输出上限边界 guard；窗口已知时自适应 `effective_keep_recent = min(keep_recent, max(1024, window//4))`；窗口未知禁用主动压缩；摘要失败就地保留原历史）
  - Acceptance: 低于阈值不压缩；窗口已知取 `min(threshold, window - reserve)`、窗口未知安全禁用并 warning；`max_tokens=None` 不收紧；有效阈值 <=0 或 <= `effective_keep_recent + RECEIPT_RESERVE_TOKENS` 时安全禁用；32k 窗口经自适应 keep 仍可压缩；保留首条用户与近期 token；不拆分工具调用；只接受 `compact_if_smaller` 判定的更小结果，不收缩则保留原历史；`summary_prompt` 含 `{messages}`；摘要输出上限按窗口未知/>=256/<256 三支处理，摘要失败/溢出时保留原历史且 run 继续
  - Verify: `tests/local/dify_agent/layers/transcript`（含摘要抛错、非收缩、占位符、窗口未知禁用）
- [ ] **Task C3**: 归档、并发保护、压缩后落盘
  - Acceptance: 原文件归档且路径不逃出 workspace；归档权限与 transcript 一致且不经静态文件暴露；保留最近 20 个归档并清理旧文件；摘要期间编辑不被覆盖；last_good/状态行正确
  - Verify: transcript 单元测试（含归档路径逃逸、权限与保留数量）
- [ ] **Task C4**: transcript 生命周期接入（采纳 → 压缩 → 请求 → 保存）
  - Acceptance: 先采纳再压缩；receipt/状态行反映压缩后上下文；同一轮只主动压缩一次；压缩成功后恰好一条 `[harness] auto-compacted transcript` notice；不重复 notice
  - Verify: fake model 多步集成测试（含节流与 notice）
- [ ] **Task C5**: context overflow 强制压缩一次（`compact_history`），不静默截断
  - Acceptance: 通过 `compact_history`/`_retry_overflow` 重试且第二次请求收到压缩后 messages；只强制一次；第二次抛出；429 不触发；溢出可绕过主动阈值 guard，但无安全切分/无法收缩时抛出原错误；不注册 SlidingWindow；`compact_history` 不可用时有 pending 标记回退
  - Verify: fake model `ModelContextWindowExceededError`/413 测试（含 window<=reserve、threshold<=keep、第二次 payload 断言）
- [ ] **Task C6a**: env 样例与文档（无 Web 改动）
  - Acceptance: `api/.env.example` 含四个变量与注释；文档说明默认值、threshold=100000、窗口已知取 min(window-reserve)、窗口未知禁用主动压缩、仅 minimal 生效、standard 不变；修改 env 后需重启 API/worker
  - Verify: 人工检查 + `git diff` 确认无 `web/` 改动
- [ ] **Task C6b**: API 契约与 request builder 回归
  - Acceptance: 三路组合请求正确；threshold 默认 100000/显式值透传；env 默认关闭
  - Verify: agent backend + agent app request builder 测试
- [x] **Task C7**: transcript 提示增加上下文自管理策略
  - Acceptance: 未收到 `[harness] auto-compacted transcript` notice 时，提示模型在 context 使用率较高/URGENT 时自行判断是否压缩，不写死百分比；看到 notice 不重复；仅 minimal
  - Verify: transcript 指令测试
- [ ] **Task C8**: E2E/真实模型验证与 SPEC/PR 文档
  - Acceptance: `@compaction` 场景通过（默认关闭、默认 100000、min(window-reserve)、32k 自适应 keep、显式 threshold、窗口 <= reserve 安全禁用、窗口未知安全禁用、溢出第二次请求收到压缩历史、同一轮只压缩一次、归档保留数量）；fake model 有摘要响应与长历史 fixture；真实 run 有摘要 usage、归档、单条 auto-compacted notice 证据；文档记录 env 默认关闭与四个变量语义
  - Verify: E2E + 本地 Docker 手工验证
- [ ] **Checkpoint C**: 三路行为矩阵（standard / minimal+env off / minimal+env on）+ 全量定向回归 + 人工评审（含自适应 keep、窗口未知禁用、overflow `compact_history` 第二次 payload、摘要失败保留原历史、归档权限/保留数量、同一轮节流）
- [ ] 人工评审后合并
