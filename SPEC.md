# Spec: Agent V2 Minimal Transcript（config_note 回退 + FreeHand transcript.json）

> 状态：已批准（2026-12-08）；实现计划见 `tasks/plan.md` 的 “Plan v2”
> 本规格**覆写**上一版 minimal-harness 规格；已实现的 minimal-harness 能力（profile、shell_run-only、关闭压缩、receipt）保留。新决策：minimal 与 standard 对齐知识库/工具能力，minimal 仍保留 shell/config 指令裁剪、compaction off 与 receipt。
> 参考：论文《Freehand: The Bitter Lesson Comes to Agent Harnesses》(arXiv:2612.02442) Appendix B / §3 / §5.4，以及 `microsoft/FreeHand` 源码中的 `transcript.json` 采纳机制。
> 决策（2026-12-08 澄清）：config_note **完整回退到 upstream 初始 AgentV2 行为**；transcript **每次模型请求前**采纳；格式使用 **Pydantic AI `ModelMessage` 原生 JSON**；覆写根 `SPEC.md`；验收为 **单测 + E2E + 真实 qwen**。
> 决策（2026-12-08 确认）：文件名 `./.dify_transcript.json`；**不设字节上限**（忠实 FreeHand；上下文失控依赖现有上下文窗口、工具输出上限、模型自我管理与可选 compaction）；错误提示使用 **持久 notice message**；保存时机为 **工具执行完之后**采纳编辑、追加 tail 与状态行、再保存；其余按 FreeHand。

## Objective

两个目标，按顺序执行：

1. **回退 `config_note`**：把本分支为“模型自管记忆”增加的正常 run 读写、snapshot 写入、审计、CLI 路径限制全部移除，恢复到 upstream 初始 AgentV2 行为——`config_note` 仅 Build-Draft 可写，正常 Agent App run 不暴露写入口。
2. **在 Agent App + minimal 模式复制 FreeHand 的 `transcript.json`**：把当前会话的活动消息数组序列化到会话 workspace 的固定文件；模型可通过 shell 编辑该文件；运行时在每次模型请求前检测、校验、采纳编辑，非法则回退。它是**单会话工作记忆**，不跨会话继承。

**为什么**：FreeHand 的 editable transcript 是“让模型自己管理上下文”的核心机制，而不是提示词约定。Dify 当前没有 transcript 读写/采纳代码，历史只由 `history` layer 的 Pydantic AI 消息状态管理；仅靠提示词无法让文件成为下一轮上下文。

**目标用户**：使用 Agent App + minimal 档、且需要模型主动裁剪/重排长上下文的开发者。

**非目标**：

- 不改变 workflow `agent_v2` 节点表面；transcript 仅 Agent App + minimal。
- 不改变 standard 档行为；standard 仍使用现有 history/compaction。
- 不做跨会话记忆；新会话 workspace 不复制旧 transcript。
- 不引入 provider 原生 schema，不做多 provider 消息格式转换。
- 不恢复或新增任何 `config_note` 的正常 run 写入口。

## 能力地图（Capability Map）

| Module id | 职责 | 依赖 |
|---|---|---|
| `config-note-baseline` | 移除本分支 config_note 的正常 run 读写/审计/CLI 限制改动，恢复 upstream Build-Draft-only 行为，并回退对应测试与文档 | — |
| `minimal-transcript` | 新增 transcript layer/capability：序列化、编辑检测、校验采纳、非法回退、prompt 暴露；仅 minimal Agent App 组合启用 | — |

构建顺序：`config-note-baseline` → `minimal-transcript`。

## Scope

### A. config_note 回退（完整回退到 upstream）

回退以下本分支改动：

- `api/core/app/apps/agent_app/runtime_request_builder.py`：移除 `expose_note=True`；`harness=agent_soul.harness` 保留（属于 minimal-harness，不属于 config_note）。
- `api/core/workflow/nodes/agent_v2/runtime_request_builder.py`：移除 `build_config_layer_config` 的 `expose_note` 参数与 `note_writable` 赋值；shell timeout ceiling 保留。
- `api/repositories/agent/agent_config_repository.py`：移除 `_commit_snapshot_note()` 与 snapshot note 写入例外；`commit()` 恢复“snapshots immutable”。
- `api/services/agent/config_service.py`：移除 `note_write` 旁路、审计 logger、`user_id` 审计字段；`update_note` 恢复 “Replace the caller's Build draft note”，仅 Build-Draft 可写。
- `api/core/logging/__init__.py` + `api/extensions/ext_logging.py`：若 `AGENT_AUDIT_LOGGER_NAME` 仅服务于 note 审计，则一并移除并删除对应测试。
- `dify-agent/src/dify_agent/layers/config/configs.py`：移除 `note_writable`；保留 `expose_cli_help`（minimal 功能）。
- `dify-agent/src/dify_agent/layers/config/layer.py`：移除 `_CONFIG_NOTE_HEADING`、`_NOTE_PUSH_HELP`、`_NOTE_PUSH_HINT`、专用 note 渲染、`_CONFIG_CONTEXT_EXCLUDE` 中的 note 项；恢复 manifest 中 note 作为只读数据。
- `dify-agent-runtime/internal/agentcli/config.go` + `config_test.go`：移除 `resolveConfigNotePath` 与 `./.dify_conf` 限制，恢复 upstream 的路径行为；删除对应测试。
- 相关测试与 `tasks/todo.md` 记录：删除/改写 `test_config_layer_exposes_note_for_every_agent_app_run`、note 审计测试、note 写矩阵、normal-run note 断言；tracker 增加“九次变更：config_note 回退”记录，不篡改历史条目。

**保留**：minimal harness 的 `harness` 配置、`expose_cli_help`、`shell_run-only`、compaction off、per-turn receipt、A/B 评测资产。

**对齐**：minimal 与 standard 使用相同的插件工具、核心工具、知识库、知识文件、read_media 与 output layer；差异仅限 shell/config 指令暴露、compaction 和 receipt。Web 配置面板不再在 minimal 下禁用工具/知识检索，也不再显示“不生效”提示。

### B. minimal-transcript

**文件**

- 路径：会话 workspace 根目录下的 `./.dify_transcript.json`（固定名；workspace 已是 per-session 隔离目录）。
- 内容：`{"items": [<Pydantic AI ModelMessage JSON>...]}`。
- 大小：**不设字节上限**（忠实 FreeHand）。运行时只做 JSON 解析与 `ModelMessage` 校验，不按字节截断；上下文失控依赖现有上下文窗口、工具输出上限（shell/config 既有 `max_output_bytes`）、模型自我管理与可选 compaction。若未来出现 OOM 风险，另开变更加 Dify 特有高水位保护，不混入本次 parity。
- 文件由模型通过 shell 直接读写；运行时通过 `ShellSession.run_remote_script_complete()` 在 workspace 读取/写回，兼容远程 sandbox。

**生命周期（忠实 FreeHand，按模型请求而非用户轮次）**

1. 每次模型响应后，把该响应的 assistant 消息与 tool calls 追加到持久消息数组；执行该响应的所有 tool calls，并把结果追加到持久消息数组。
2. 执行完 tool calls 后：
   - 检查 `./.dify_transcript.json` 是否自上次写入后被编辑；
   - 若已编辑：解析并校验为 `list[ModelMessage]`；通过则采纳，并保留 snapshot 之后新增的消息（模型输出/tool 结果等），避免丢失最新结果；
   - 解析失败或 schema 非法：不采纳，恢复最后一次合法内容，追加一条**持久 notice message**，并记录文件 hash 以避免反复重试同一个坏文件；
   - 采纳后追加本轮状态行（turn、context tokens、累计 in/out、耗时等），`save_transcript()`，再 `save_meta()`；
   - 未编辑：直接追加状态行并保存。
3. 下一次模型请求前：
   - 读取文件并比较 hash；未变化：正常发起请求；
   - 已变化：按步骤 2 的规则解析、校验、采纳；非法则回退并追加持久 notice；
   - `flush` 所有 pending notice 到历史后再发起请求。
4. 若没有 tool calls，保存回复与状态行后返回。
5. 采纳后的历史由 `history.save_messages()` 持久化；**采纳结果必须写回 history 的持久状态，run 结束时不得用运行时原始消息覆盖它**。receipt 在采纳之后渲染，保证小票反映采纳后的上下文占用；receipt 仍为 request-only，不写入 transcript。
6. 若 minimal 的 compaction-off 兜底触发硬截断，截断发生在采纳之后，并按既有可观测事件上报。

**错误提示（FreeHand 式持久 notice）**

- 解析失败：`[harness] transcript.json was edited but could not be loaded (...); the previous transcript is used.`
- schema/API 拒绝：`[harness] the transcript edit was rejected (...); the last accepted transcript was restored.`
- notice 作为一条真实历史消息写入并保存，后续请求仍可见；**不使用 request-only instruction**。
- 成功采纳可追加一条简短 `[harness] loaded your edited transcript.json (...)`，便于模型确认。
- 状态行是持久历史记录；receipt 是当前请求的 request-only 提示。两者可并存；若内容重复明显，后续可单独关闭其一，不影响本规格的采纳语义。

**组合与暴露**

- 在 `api/clients/agent_backend/request_builder.py` 的 minimal 路径中加入 transcript layer；minimal 与 standard 共享工具/知识库/知识文件/read_media/output layer；workflow 路径不加入 transcript。
- 新增 layer id 常量（例如 `DIFY_TRANSCRIPT_LAYER_ID = "transcript"`），并在 `dify-agent` 模块注册表中注册。
- minimal 提示中增加一行：transcript 路径、可编辑、下一次模型请求前生效、非法编辑会被回退。
- transcript 不包含 request-only receipt；receipt 继续使用 `prepare_model_request`，transcript 使用 `before_model_request`（或等价的持久历史钩子）。

**安全与边界**

- 只允许 workspace 内固定路径；不接受模型指定其它路径。
- 只采纳结构合法的 `ModelMessage`；不执行文件中的任何指令。
- 不跨会话复制；新会话 workspace 无 transcript。
- 文件内容可能含用户数据，提示词要求不得写入密钥；不新增网络出口。
- 并发/重试：同一会话同时只允许一个 run 写 transcript；重试不得重复采纳旧编辑。

## Tech Stack

- 后端 API：Python 3.12 / Flask / SQLAlchemy（`api/`，`uv` 管理）
- Agent 运行时：Python + Pydantic AI + vendored `pydantic_ai_harness`（`dify-agent/`）
- 沙箱运行时：Go（`dify-agent-runtime/`）
- 前端：不改（transcript 无 UI）
- 配置实体：`DifyConfigLayerConfig`（Pydantic，`extra="forbid"`）

## Commands

```bash
# 后端 API
cd api
uv run --project . python -m pytest tests/unit_tests/clients/agent_backend/test_request_builder.py -q --no-cov
uv run --project . python -m pytest tests/unit_tests/services/agent/test_config_service.py -q --no-cov
uv run --project . ruff check <changed files>
uv run --project . ruff format --check <changed files>

# dify-agent
cd dify-agent
uv run --project . --extra server python -m pytest tests/local/dify_agent/layers/transcript -q
uv run --project . --extra server python -m pytest tests/local/dify_agent/layers/config tests/local/dify_agent/runtime/test_receipt.py -q
make typecheck
make check

# Go（config_note 回退后）
cd dify-agent-runtime
go test ./internal/agentcli -run 'ConfigNote'
gofmt -l internal/agentcli

# E2E（Node 24 + COMMUNITY）
PATH="$HOME/.nvm/versions/node/v24.23.0/bin:$PATH" \
DEPLOYMENT_EDITION=COMMUNITY \
E2E_START_AGENT_BACKEND=1 \
E2E_SHELLCTL_IMAGE=langgenius/dify-agent-local-sandbox:1.20.0 \
pnpm -C e2e e2e:full -- --tags "@agent-v2 and @fake-model and @transcript"

# 真实 qwen（临时脚本，不提交）
cd api
uv run --project . python <temp>/qwen_transcript_eval.py
```

## Project Structure

```
api/clients/agent_backend/request_builder.py          → minimal 路径加入 transcript layer
api/clients/agent_backend/__init__.py                 → transcript layer id 常量
api/services/agent/config_service.py                  → config_note 回退
api/repositories/agent/agent_config_repository.py     → snapshot note 写入回退
api/core/app/apps/agent_app/runtime_request_builder.py→ 移除 expose_note
api/core/workflow/nodes/agent_v2/runtime_request_builder.py → 移除 expose_note 参数
api/core/logging/__init__.py + extensions/ext_logging.py → 移除 note 审计 logger（若仅此用途）
dify-agent/src/dify_agent/layers/transcript/          → 新增 Config/State/Capability
dify-agent/src/dify_agent/layers/config/…             → config_note 回退，保留 expose_cli_help
dify-agent/src/dify_agent/runtime/…                   → 注册 transcript 模块；必要时接钩子
dify-agent/tests/local/dify_agent/layers/transcript/  → 新增单测
dify-agent-runtime/internal/agentcli/config.go        → 移除 note 路径限制
e2e/features/agent-v2/…                               → transcript minimal 场景
SPEC.md                                               → 本文件
tasks/todo.md                                         → 回退记录 + transcript 任务
```

## Code Style

遵循各目录最近的 `AGENTS.md`。transcript 模块示例（与现有 layer 风格一致：显式 Config/State、单一 Capability、`extra="forbid"`）：

```python
# dify-agent/src/dify_agent/layers/transcript/configs.py
class DifyTranscriptLayerConfig(BaseModel):
    """Session-scoped editable transcript. Only mounted for minimal Agent App runs."""

    model_config = ConfigDict(extra="forbid")

    path: str = ".dify_transcript.json"
```

```python
# 采纳前校验：非法编辑不进入历史
messages = ModelMessagesTypeAdapter.validate_json(raw)
```

约定：

- 只在 minimal Agent App 组合中启用；standard/workflow 零变化。
- transcript 的持久历史改动必须通过运行时既有 `RunContext.messages` / history owner，不新增旁路状态。
- 不引入通用兼容层；不复制 FreeHand 的 provider-native 代码。
- 注释解释“为什么”，不解释“是什么”。

## Testing Strategy

- **config_note 回退单测**：
  - 正常 run / snapshot 调 `update_note` 抛 `config_not_writable`；Build-Draft 成功。
  - `commit()` 拒绝任何 snapshot 编辑（包括仅改 note）。
  - request builder 不再下发 `note_writable`/`expose_note`；config layer 不再出现 note push 提示。
  - Go CLI 恢复 upstream 路径行为；删除的测试不再引用。
- **transcript 单测**（`tests/local/`，镜像 `src/`）：
  - 序列化/反序列化 `ModelMessage`；文件不存在时初始化。
  - hash 未变不采纳；hash 变化且合法则采纳并保留最新工具输出。
  - 非法 JSON、非法 schema：不采纳、恢复文件、追加持久 notice message；后续请求仍能看到该 notice。
  - 不设字节上限：合法的较大 transcript 不会因文件大小被拒绝；是否超上下文由现有 compaction/溢出路径处理。
  - 只注册于 minimal；standard 组合不含 transcript。
  - receipt 在采纳后渲染；receipt 不进入 transcript。
- **集成**：fake model 多步工具循环，第一步 bash 编辑 transcript，第二步断言模型收到的消息已变化；同一用户轮次内生效。
- **E2E**：新增 `@transcript` 场景——minimal Agent App 首轮生成文件，模型编辑后下一模型请求使用裁剪后的上下文，非法编辑被回退。
- **真实 qwen**：本地 Docker + `qwen4-max`，至少验证：文件生成、轮内编辑生效、非法编辑回退、新会话不继承。
- 覆盖期望：transcript 模块新增代码 ≥ 80%；request_builder 组合矩阵覆盖 minimal/standard/workflow 三路。

## Boundaries

**Always**

- config_note 保持 upstream 语义：仅 Build-Draft 可写，snapshot 不可变。
- transcript 仅 Agent App + minimal；standard/workflow 零变化。
- transcript 文件固定 workspace 路径，per-session 隔离，不跨会话继承。
- 非法编辑必须可观测地回退，不静默采纳。
- 改运行时模块必须同步 `REGISTRY`、Config/State 校验、单测与文档。
- 本地优先定向测试；全量测试/构建需用户批准或限资源。

**Ask first**

- 修改 `dify-agent-runtime` 的 shell 协议或新增 Go 依赖。
- 新增 Python 依赖或替换 Pydantic AI 消息 API。
- 改动 history/receipt/compaction 的所有权边界。
- 把 transcript 暴露到 workflow 或 standard。
- 修改 E2E 共享夹具或 CI 配置。

**Never**

- 恢复 config_note 的正常 run 写入或 snapshot note 例外。
- 让 transcript 读取 workspace 之外的路径，或执行文件内容。
- 静默丢弃非法编辑而不给模型反馈。
- 把 request-only receipt 写入 transcript。
- 提交密钥、`PLAN-autorefine.md`、`autorefine/`。

## Success Criteria（验收）

1. **config_note 回退**：正常 Agent App run 与 snapshot 均不能写 `config_note`；Build-Draft 仍可写；`commit()` 拒绝 snapshot 编辑；request builder 不再下发 note 写标记；config layer 不再渲染/提示 note push；Go CLI 恢复 upstream 路径行为；相关回退测试全绿。
2. **minimal 组合**：Agent App + minimal 的请求包含 transcript layer，并与 standard 一样包含已配置的工具、知识库、知识文件、read_media 与 output layer；standard 与 workflow 不包含 transcript；现有 minimal harness 能力（shell_run-only、compaction off、receipt）回归通过。
3. **文件契约**：minimal run 在会话 workspace 生成 `./.dify_transcript.json`，内容为合法 Pydantic AI `ModelMessage` 数组；**不设字节上限**，合法 transcript 不因文件大小被拒绝。
4. **轮内采纳**：同一用户轮次的多步工具循环中，模型编辑 transcript 后，**下一次模型请求**即使用编辑后的消息（不是等到下一次用户消息）。
5. **非法回退**：非法 JSON/schema 编辑不进入历史；文件恢复为最后一次合法内容；模型收到**持久 notice message**；run 不中断。
6. **无丢失与保存时机**：保存发生在所有 tool calls 执行完之后；采纳编辑后，snapshot 之后新增的模型输出/工具结果被保留；文件被编辑时不会跳过保存。
7. **小票与状态行**：receipt 在 transcript 采纳之后渲染，反映采纳后的上下文；receipt 不写入 transcript；FreeHand 式持久状态行写入 transcript。
8. **会话隔离**：新会话不继承旧 transcript；transcript 不写入 `config_note`，也不跨用户/跨会话共享。
9. **提示暴露**：仅 minimal 提示中出现 transcript 路径与编辑规则；standard 提示不变。
10. **验证**：transcript 单测 + config_note 回退单测 + 集成测试 + E2E 场景全绿；本地 Docker + `qwen4-max` 真实 run 验证文件生成、轮内编辑生效、非法回退、新会话不继承（已通过；同时修复非 ASCII shell 输出与 last_good raw 恢复两个缺陷）。
11. **全量回归**：现有 Agent App / agent_v2 / config 测试全绿；PR 描述与 issue 更新为“config_note 回退 + transcript”新范围。

## Open Questions

已解决（2026-12-08）：

1. **文件名**：`./.dify_transcript.json`。
2. **大小上限**：不设字节上限，忠实 FreeHand；不按字节截断，上下文失控由现有窗口/工具输出上限/模型自我管理/可选 compaction 处理。
3. **错误反馈形式**：FreeHand 式持久 notice message（写入历史并保存），不是 request-only instruction。
4. **保存时机**：所有 tool calls 执行完之后，采纳编辑、追加 tail 与状态行，再 `save_transcript()`；文件被编辑时不跳过保存。