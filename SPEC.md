# Spec: Agent V2 Minimal Harness（FreeHand 风格配置档）

> 状态：待批准（Phase 1 Specify 产物）
> 来源灵感：论文《Freehand: The Bitter Lesson Comes to Agent Harnesses》(arXiv:2612.02442v1) 与本地直播脚本《Freehand 苦涩的教训降临智能体外壳》
> 决策记录（2026-12-07 澄清）：只写 SPEC.md（不生成 OpenSpec 工件）｜全量 6 模块｜仅 Agent App 表面｜压缩关闭用"警告+硬截断"兜底｜记忆载体复用并扩展 `config_note`

## Objective

给 Dify Agent V2 增加一个 **opt-in 的 "minimal harness" 配置档**：把"替模型做决定"的层一层层剥掉——单 shell 工具、模型自定超时、模型可编辑的记忆文件、可关闭的自动压缩、每轮 token/上下文小票——让前沿模型在 Dify 上变得更好、更便宜、更快。

**为什么**：论文在 11/11 设置上证明，剥掉预设置的前沿模型外壳比第一方全家桶平均高 5.1 pp、成本低 49%、速度最快。Dify Agent V2 的运行时本来就是模块注册表 + 层级组合架构，FreeHand 化是对现有层级图做减法，而非造新机器。

**目标用户**：在 Dify 上构建 Agent 的开发者/团队，尤其是使用前沿模型（GPT-6-astra、Opus 级、Gemini 级）且跑长时程任务的场景。

**成功画像**：
- 用户可在 Agent 配置中一键切换 `standard` / `minimal` 档，默认仍为 `standard`，存量应用行为零变化；
- `minimal` 档下：外壳面向模型的表面 ≈ 一份短提示 + 1 个 shell 工具（超时可配、上限放宽）+ 可编辑记忆 + 每轮状态小票；无自动压缩（带兜底）；
- 安全边界（Landlock/沙箱/权限/预算）完全不动。

**非目标**：
- 不改变 workflow `agent_v2` 节点表面（本次仅 Agent App）；
- 不做模型厂商 post-training 层面的事情；
- 不默认切换任何存量应用；不针对弱模型推荐该档（论文结论：弱模型上预设置仍是拐杖）。

## 能力地图（Capability Map）

| Module id | 职责 | 依赖 |
|---|---|---|
| `harness-profile` | `AgentSoulConfig` 新增 `harness` 配置段；`request_builder`（Agent App 路径）按 profile 裁剪 layers；schema_version 迁移 + contracts 重生成 | — |
| `shell-minimal` | minimal 档只暴露 `shell_run`；超时可配且上限放宽；逐层指令开关（shell guide / config CLI help / knowledgeFS 预算文本不注入） | harness-profile |
| `self-managed-memory` | 解除 `config_note` 的 Build-Draft-only 写锁，使正常 run 中模型可 pull/push 编辑记忆 | harness-profile |
| `compaction-control` | 自动压缩可被 profile 显式关闭；关闭后提供"警告 + 硬截断"兜底 | harness-profile |
| `usage-dashboard` | 上下文占用率测量；启用 vendored `ReportContextUsage` / `ReportRemainingBudget`，把每轮"轮次/上下文占用/累计 token/耗时"小票回喂模型 | compaction-control |
| `validation` | A/B 评测复刻论文消融：同一模型 × {standard, minimal}，验证收益与档位边界 | 全部 |

构建顺序：`harness-profile` → (`shell-minimal` ∥ `self-managed-memory` ∥ `compaction-control`) → `usage-dashboard` → `validation`

## Tech Stack

- 后端 API：Python 3.12 / Flask / SQLAlchemy（`api/`，经 `uv` 管理）
- Agent 运行时：Python + Pydantic-AI + vendored `pydantic_ai_harness`（`dify-agent/`）
- 沙箱运行时：Go（`dify-agent-runtime/`：shellctl、Landlock）
- 前端：Next.js / React / TypeScript（`web/features/agent-v2/`）；契约类型由 OpenAPI 生成（`packages/contracts`）
- 配置实体：`AgentSoulConfig`（Pydantic，`extra="forbid"`，`schema_version: int`）

## Commands

```bash
# 后端 API（一律经 uv，勿直接 pip/pytest）
uv run --project api pytest api/tests/unit_tests/<path>      # 定向单测
uv run --project api ruff check api/                          # lint
uv run --project api mypy api/                                # 类型（如项目已配置）

# dify-agent 运行时（在 dify-agent/ 下执行）
make check          # lint
make fix            # 修复 + lint
make typecheck      # 类型检查
make test           # 测试（本地测试位于 tests/local/，镜像 src/ 结构）

# 前端
pnpm -C web lint
pnpm -C web test <file>                                        # Vitest 定向
NODE_OPTIONS=--max-old-space-size=4096 pnpm -C web build       # 全量构建需用户批准或限资源

# 契约重生成（AgentSoulConfig 变更后）
pnpm -C packages/contracts gen-api-contract-from-openapi
```

## Project Structure

改动落点（均为现有文件，除标注外不新增顶层目录）：

```
api/models/agent_config_entities.py            → AgentSoulConfig.harness 配置段（schema_version bump）
api/clients/agent_backend/request_builder.py   → Agent App 路径按 profile 裁剪 layers（唯一决策点）
api/core/workflow/nodes/agent_v2/…             → 不动（本次不覆盖 workflow 节点）
dify-agent/src/dify_agent/layers/shell/…       → 单工具模式、超时上限、指令开关
dify-agent/src/dify_agent/layers/config/…      → config_note 写锁解除后的正常 run 支持；指令注入开关
dify-agent/src/dify_agent/runtime/compaction.py + runtime/runner.py → 压缩开关 + 兜底
dify-agent/src/dify_agent/…（启用 vendored harness 符号）           → ReportContextUsage / ReportRemainingBudget
dify-agent-runtime/…（shellctl 常量）          → SHELL_TOOL_HARD_TIMEOUT_SECONDS 可配
web/features/agent-v2/agent-editor/…           → harness 档选择 UI + 小票展示
packages/contracts/generated/…                 → 契约重生成产物
tests/local/（dify-agent）与 api/tests/unit_tests → 各模块单测
```

## Code Style

遵循各目录最近的 AGENTS.md。后端实体扩展示例（与 `AgentSoulConfig` 现有风格一致：Pydantic v2、显式默认值、`extra="forbid"` 兼容）：

```python
# api/models/agent_config_entities.py
class AgentSoulHarnessConfig(BaseModel):
    """Per-app harness profile. `standard` preserves all current behavior."""

    profile: Literal["standard", "minimal"] = "standard"
    compaction: Literal["auto", "off"] = "auto"
    # 仅 minimal 档生效；standard 档下这些字段必须保持默认（validator 强制）
    shell_timeout_ceiling_seconds: int = Field(
        default=300, gt=0, le=86400
    )
```

运行时层级裁剪示例（request_builder 是唯一决定"发哪些 layer"的地方，保持其单一职责）：

```python
# api/clients/agent_backend/request_builder.py（示意）
if harness.profile == "minimal":
    drop_layers = {"tools", "core_tools", "knowledge", "knowledge_fs",
                   "browser", "read_media", "output"}
```

约定：
- 命名：模块 id 用 kebab-case 且永不改名；配置字段用 snake_case；
- 默认值原则：`standard` 档行为与今天逐字节一致（回归即违约）；
- dify-agent 侧不引入通用工具函数绕过既有 layer owner（见 `dify-agent/AGENTS.md`）；
- 注释解释"为什么"，不解释"是什么"。

## Testing Strategy

- **单元**（主战场）：
  - `api/tests/unit_tests/`：harness 配置段校验（standard/minimal 互斥字段、默认值、旧快照迁移）、request_builder 的 layer 裁剪矩阵（11 种 layer × 2 档）；
  - `dify-agent/tests/local/`（镜像 `src/`）：shell 单工具模式 schema、超时上限校验、指令开关注入与否、压缩关闭 + 兜底截断、小票渲染；
- **集成**：Agent App run 全链路（standard 回归 + minimal 冒烟），使用 `AGENT_BACKEND_USE_FAKE` 假后端跑确定性断言；
- **契约**：`AgentSoulConfig` 变更后重生成 contracts 并跑 `pnpm -C web` 相关类型检查；
- **e2e**：`e2e/features/agent-v2/` 增加 minimal 档场景（tag `@agent-backend-runtime`，需 `E2E_START_AGENT_BACKEND=1`）；CI-only，本地不强制跑；
- **validation 模块**：离线评测脚本（非 CI），同一任务集 × {standard, minimal} × 至少 1 个前沿模型 + 1 个弱档模型，记录得分/成本/轮次，复刻论文"消融"表格。

覆盖期望：新增/修改代码行 ≥ 80%；request_builder 裁剪矩阵必须全枚举覆盖。

## Boundaries

**Always（总是）**：
- 后端命令一律 `uv run --project api <command>`；dify-agent 命令在 `dify-agent/` 下用 `make`；
- `standard` 档行为零变化——每个 PR 附回归验证；
- 安全边界（Landlock、沙箱后端选择、权限、总预算）一律不放宽；minimal 档只交还"墙内怎么走"的决定权；
- 改 `AgentSoulConfig` 必须同步 bump `schema_version`、提供旧快照默认值迁移、重生成 contracts；
- 本地优先定向测试；全量 Vitest / `next build` / 全量后端测试需用户批准或限资源（`--maxWorkers=2`、`NODE_OPTIONS=--max-old-space-size=4096`、`nice -n 10`）。

**Ask first（先问）**：
- 修改 `dify-agent-runtime`（Go）的常量或协议（如超时上限的实现方式）；
- 启用/替换 vendored `pydantic_ai_harness` 符号之外的新依赖；
- 数据库 schema 变更（若 harness 段需要持久化列）；
- 把 minimal 档暴露到 workflow `agent_v2` 节点（超出本次范围）；
- 任何默认行为切换（minimal 永远 opt-in）。

**Never（绝不）**：
- 删除或跳过现有失败测试而不获批准；
- 在 minimal 档下绕过或削弱沙箱/权限/预算执行；
- 让压缩兜底的"硬截断"静默发生——截断必须产生可观测事件；
- 改动 `docker/.env.example` 加入无需用户配置的默认项（遵守仓库规约）；
- 提交密钥或把 provider SDK 引入 dify-agent（网关模式不变）。

## Success Criteria

1. `AgentSoulConfig.harness` 落库并通过契约生成；旧配置快照（无 harness 段）加载后行为等同 `standard`，无迁移报错；
2. Agent App 创建/编辑 UI 可切换 standard/minimal；minimal 档保存后，后端下发的 layer 列表经单测证实只剩白名单层；
3. minimal 档 run 中：模型可见工具仅 `shell_run`（+ 记忆/小票机制）；`shell_run` 超时可设至配置上限；无自动压缩事件，但接近窗口上限时出现警告事件、溢出时出现截断事件（二者均可在日志/事件流中断言）；
4. 模型可通过既有 `config note pull/push` 在正常 run 中读写 `config_note`（写锁仅对非 Build-Draft 的他人配置保留）；
5. 每轮反馈中出现一行小票：轮次、上下文占用（tokens/窗口 %）、累计 token、耗时；上下文占用率数值与 provider usage 字段对得上；
6. validation 脚本产出 standard vs minimal 对比报告（得分、成本、轮次、上下文峰值），且弱档模型上 minimal 不劣于 standard 超过约定阈值（防止误用扩散）；
7. 全量回归：现有 Agent App / agent_v2 节点测试全绿。

## Open Questions

1. **超时上限默认值**：shellctl 硬上限从 300s 放宽到多少作为 minimal 档默认？论文用 86400s（24h），但 Dify 的 run 级超时默认 1h（`DEFAULT_AGENT_RUN_TIMEOUT_SECONDS`）——建议 minimal 档默认上限 = run 级超时，是否认可？
2. **小票的注入形式**：每轮小票是作为 system-reminder 式追加消息、还是渲染进下一轮 user 消息前缀？前者与仓库现有 system message 合并逻辑（vLLM/Qwen 首条约束）需协调；
3. **`shell_wait/input/interrupt` 的去留**：minimal 档完全移除，还是保留为"降级路径"（模型主动调用时仍可用）？移除更贴近论文，保留更稳；
4. **validation 的评测基准**：用仓库现有 evaluation judge（`api/core/evaluation/agent/`）还是接外部基准（Terminal-Bench 类）？前者零外部依赖，后者更有说服力；
5. **UI 文案与警示**：minimal 档选择器旁是否需要"仅推荐前沿模型"的显式提示（论文：弱模型上该档是负优化）？