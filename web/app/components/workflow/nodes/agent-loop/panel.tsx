import type {
  AgentLoopNodeType,
  AgentSandboxConfig,
  AgentSkillRef,
  AgentToolBinding,
  AgentToolProviderType,
  SandboxLifecycleMode,
} from './types'
import type { ToolDefaultValue } from '@/app/components/workflow/block-selector/types'
import type { NodePanelProps } from '@/app/components/workflow/types'
import { Badge } from '@langgenius/dify-ui/badge'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Input } from '@langgenius/dify-ui/input'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { Switch } from '@langgenius/dify-ui/switch'
import { useQuery } from '@tanstack/react-query'
import { memo, useCallback, useState } from 'react'
import ToolPicker from '@/app/components/workflow/block-selector/tool-picker'
import { useNodeDataUpdate } from '@/app/components/workflow/hooks/use-node-data-update'
import { useNodesReadOnly } from '@/app/components/workflow/hooks/use-workflow'
import Field from '@/app/components/workflow/nodes/_base/components/field'
import InputNumberWithSlider from '@/app/components/workflow/nodes/_base/components/input-number-with-slider'
import Editor from '@/app/components/workflow/nodes/_base/components/prompt/editor'
import Split from '@/app/components/workflow/nodes/_base/components/split'
import useAvailableVarList from '@/app/components/workflow/nodes/_base/hooks/use-available-var-list'
import { consoleQuery } from '@/service/console'

const _JSON_TYPE_MAP: Record<string, string> = {
  string: 'string',
  number: 'number',
  boolean: 'boolean',
  select: 'string',
  secret_input: 'string',
  file: 'object',
  files: 'array',
  array: 'array',
  object: 'object',
}

const SANDBOX_MODE_OPTIONS: { value: SandboxLifecycleMode; label: string }[] = [
  { value: 'ephemeral', label: 'One-Time Ephemeral (Workflow)' },
  { value: 'persistent', label: 'Persistent + Idle Hibernate (Chatflow)' },
]

function _i18nText(raw: unknown): string {
  if (typeof raw === 'string') return raw
  if (raw && typeof raw === 'object') {
    const map = raw as Record<string, unknown>
    const candidate = map.en_US ?? map.zh_Hans ?? Object.values(map)[0]
    if (typeof candidate === 'string') return candidate
  }
  return ''
}

function _normalizeProviderType(raw: string): AgentToolProviderType {
  if (raw === 'builtin' || raw === 'plugin' || raw === 'api' || raw === 'mcp' || raw === 'workflow')
    return raw
  return 'builtin'
}

export function toolDefaultValueToBinding(tool: ToolDefaultValue): AgentToolBinding {
  const properties: Record<string, { type: string; description?: string }> = {}
  const required: string[] = []
  for (const rawSchema of tool.paramSchemas ?? []) {
    if (!rawSchema || typeof rawSchema !== 'object') continue
    const form = String(rawSchema.form ?? 'llm')
    if (form !== 'llm') continue
    const paramName = String(rawSchema.name ?? '').trim()
    if (!paramName) continue
    const rawType = String(rawSchema.type ?? 'string').toLowerCase()
    const desc =
      _i18nText(rawSchema.llm_description) ||
      _i18nText(rawSchema.human_description) ||
      _i18nText(rawSchema.label)
    properties[paramName] = {
      type: _JSON_TYPE_MAP[rawType] ?? 'string',
      ...(desc ? { description: desc } : {}),
    }
    if (rawSchema.required) required.push(paramName)
  }

  return {
    id: `tool_${tool.provider_id}_${tool.tool_name}_${Date.now()}`,
    name: tool.tool_name,
    description: tool.tool_description || tool.tool_label || `Invoke ${tool.tool_name}`,
    provider_type: _normalizeProviderType(String(tool.provider_type)),
    provider_id: tool.provider_id,
    tool_name: tool.tool_name,
    llm_parameters: {
      type: 'object',
      properties,
      required,
    },
    bound_parameters: {},
    requires_approval: false,
    max_output_chars: 16000,
  }
}

const AgentLoopPanel = ({ id, data }: NodePanelProps<AgentLoopNodeType>) => {
  const { handleNodeDataUpdateWithSyncDraft } = useNodeDataUpdate()
  const { nodesReadOnly: readOnly } = useNodesReadOnly()
  const [toolPickerOpen, setToolPickerOpen] = useState(false)

  const { availableVars, availableNodesWithParent } = useAvailableVarList(id, {
    onlyLeafNodeVar: false,
    hideChatVar: false,
    hideEnv: false,
  })

  const { data: workspaceSkillsResponse } = useQuery(
    consoleQuery.workspaces.current.skills.get.queryOptions({
      input: { query: { page: 1, limit: 100 } },
      retry: false,
    }),
  )
  const workspaceSkills = workspaceSkillsResponse?.data ?? []

  const updateData = useCallback(
    (patch: Partial<AgentLoopNodeType>) => {
      handleNodeDataUpdateWithSyncDraft({ id, data: patch })
    },
    [handleNodeDataUpdateWithSyncDraft, id],
  )

  const handlePickTools = useCallback(
    (picked: ToolDefaultValue[]) => {
      const existing = data.tools ?? []
      const existingKeys = new Set(existing.map((t) => `${t.provider_id}:${t.tool_name}`))
      const additions = picked
        .filter((t) => !existingKeys.has(`${t.provider_id}:${t.tool_name}`))
        .map(toolDefaultValueToBinding)
      if (additions.length > 0) updateData({ tools: [...existing, ...additions] })
    },
    [data.tools, updateData],
  )

  const handleRemoveTool = useCallback(
    (bindingId: string) => {
      updateData({
        tools: (data.tools ?? []).filter((t) => t.id !== bindingId),
      })
    },
    [data.tools, updateData],
  )

  const handleSelectSkill = useCallback(
    (skillId: string | null) => {
      if (!skillId) return
      const existing = data.skills ?? []
      if (existing.some((s) => s.skill_id === skillId)) return
      const found = workspaceSkills.find((s) => s.id === skillId)
      if (!found) return
      const nextSkill: AgentSkillRef = {
        skill_id: found.id,
        name: found.name,
        display_name: found.display_name,
        description: found.description ?? '',
        version_id: found.latest_published_version_id ?? null,
      }
      const currentSandbox: AgentSandboxConfig = data.sandbox ?? {
        enabled: true,
        mode: data.persist_in_conversation ? 'persistent' : 'ephemeral',
        idle_hibernate_seconds: 300,
        command_timeout_seconds: 60,
        requires_approval: false,
      }
      updateData({
        skills: [...existing, nextSkill],
        sandbox: { ...currentSandbox, enabled: true },
      })
    },
    [data.persist_in_conversation, data.sandbox, data.skills, updateData, workspaceSkills],
  )

  const handleRemoveSkill = useCallback(
    (skillId: string) => {
      updateData({
        skills: (data.skills ?? []).filter((s) => s.skill_id !== skillId),
      })
    },
    [data.skills, updateData],
  )

  const sandboxConfig: AgentSandboxConfig = data.sandbox ?? {
    enabled: true,
    mode: data.persist_in_conversation ? 'persistent' : 'ephemeral',
    idle_hibernate_seconds: 300,
    command_timeout_seconds: 60,
    requires_approval: false,
  }
  const selectedSandboxMode = SANDBOX_MODE_OPTIONS.find((item) => item.value === sandboxConfig.mode)
  const attachedSkillIds = new Set((data.skills ?? []).map((s) => s.skill_id))
  const availableSkills = workspaceSkills.filter((s) => !attachedSkillIds.has(s.id))

  return (
    <div className="mt-2">
      <div className="space-y-4 px-4 pb-4">
        <Editor
          readOnly={readOnly}
          title="SYSTEM PROMPT"
          value={data.system_prompt ?? ''}
          onChange={(value) => updateData({ system_prompt: value })}
          nodesOutputVars={availableVars}
          availableNodes={availableNodesWithParent}
          placeholder="Static agent instructions kept immutable for prefix cache hits..."
          headerRight={
            data.cache_control_enabled !== false ? (
              <Badge size="xs" tone="accent">
                Cached Prefix
              </Badge>
            ) : undefined
          }
        />

        <Field title="Max Steps">
          <InputNumberWithSlider
            label="Max Steps"
            readonly={readOnly}
            min={1}
            max={100}
            value={data.max_steps ?? 15}
            onChange={(val) => {
              const rounded = Math.round(val)
              updateData({
                max_steps: Number.isNaN(rounded) ? 15 : Math.max(1, Math.min(100, rounded)),
              })
            }}
          />
        </Field>
      </div>

      <Split />

      <div className="px-4 py-3">
        <Field
          title="Tools"
          tooltip="Pinned tool definitions exposed to the enclosing Agent LLM in canonical sorted order."
          operations={
            <ToolPicker
              disabled={readOnly}
              isShow={toolPickerOpen}
              onShowChange={setToolPickerOpen}
              selectedTools={[]}
              onSelect={(tool) => handlePickTools([tool])}
              onSelectMultiple={handlePickTools}
              supportAddCustomTool={false}
              trigger={
                <button
                  type="button"
                  aria-label="Add Tool"
                  className="flex size-5 items-center justify-center rounded-md text-text-tertiary hover:bg-state-base-hover hover:text-text-secondary"
                >
                  <span aria-hidden className="i-ri-add-line size-4" />
                </button>
              }
            />
          }
        >
          {(data.tools ?? []).length === 0 ? (
            <div className="rounded-lg bg-workflow-block-parma-bg px-3 py-2 system-xs-regular text-text-tertiary">
              Click + to attach builtin, plugin, or MCP tools.
            </div>
          ) : (
            <div className="space-y-1">
              {(data.tools ?? []).map((tool) => (
                <div
                  key={tool.id}
                  className="group flex items-center justify-between gap-2 rounded-lg border border-components-panel-border-subtle bg-components-panel-on-panel-item-bg px-2.5 py-2 shadow-xs"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      <span className="truncate system-xs-medium text-text-primary">{tool.name}</span>
                      <Badge size="xs" tone="neutral">
                        {tool.provider_type}
                      </Badge>
                    </div>
                    <div className="truncate system-2xs-regular text-text-tertiary">
                      {tool.provider_id}
                    </div>
                  </div>
                  <IconButton
                    size="sm"
                    variant="default"
                    tone="destructive"
                    disabled={readOnly}
                    aria-label={`Remove ${tool.name}`}
                    onClick={() => handleRemoveTool(tool.id)}
                  >
                    <span aria-hidden className="i-ri-delete-bin-line size-3.5" />
                  </IconButton>
                </div>
              ))}
            </div>
          )}
        </Field>
      </div>

      <Split />

      <div className="px-4 py-3">
        <Field
          title="Sandbox Workspace"
          tooltip="Isolated Linux workspace (sandbox_exec, sandbox_read_file, sandbox_write_file) compatible with Local and Enterprise Sandbox Gateways."
          operations={
            <Switch
              disabled={readOnly}
              size="md"
              checked={Boolean(sandboxConfig.enabled)}
              onCheckedChange={(checked) =>
                updateData({ sandbox: { ...sandboxConfig, enabled: checked } })
              }
            />
          }
        >
          {sandboxConfig.enabled ? (
            <div className="space-y-2.5 pt-1">
              <Select<SandboxLifecycleMode>
                disabled={readOnly}
                value={sandboxConfig.mode}
                onValueChange={(nextMode) => {
                  if (!nextMode) return
                  updateData({ sandbox: { ...sandboxConfig, mode: nextMode } })
                }}
              >
                <SelectLabel className="sr-only">Sandbox Lifecycle Mode</SelectLabel>
                <SelectTrigger>
                  <SelectValue>{selectedSandboxMode?.label}</SelectValue>
                  <SelectIcon />
                </SelectTrigger>
                <SelectContent>
                  {SANDBOX_MODE_OPTIONS.map((opt) => (
                    <SelectItem key={opt.value} value={opt.value}>
                      <SelectItemText>{opt.label}</SelectItemText>
                      <SelectItemIndicator />
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>

              <div className="flex flex-wrap items-center gap-1">
                <Badge size="xs" tone="neutral">
                  sandbox_exec
                </Badge>
                <Badge size="xs" tone="neutral">
                  sandbox_read_file
                </Badge>
                <Badge size="xs" tone="neutral">
                  sandbox_write_file
                </Badge>
              </div>
            </div>
          ) : null}
        </Field>
      </div>

      <Split />

      <div className="px-4 py-3">
        <Field
          title="Managed Skills"
          tooltip="Workspace skills materialized into .skills/<name>/ inside the sandbox on start."
          operations={
            (data.skills ?? []).length > 0 ? (
              <Badge size="xs" tone="neutral">
                {data.skills?.length}
              </Badge>
            ) : undefined
          }
        >
          <div className="space-y-1.5">
            {(data.skills ?? []).map((skill) => (
              <div
                key={skill.skill_id}
                className="flex items-center justify-between gap-2 rounded-lg border border-components-panel-border-subtle bg-components-panel-on-panel-item-bg px-2.5 py-2 shadow-xs"
              >
                <div className="min-w-0 flex-1">
                  <div className="truncate system-xs-medium text-text-primary">
                    {skill.display_name || skill.name}
                  </div>
                  <div className="truncate system-2xs-regular text-text-tertiary">
                    .skills/{skill.name}/SKILL.md
                  </div>
                </div>
                <IconButton
                  size="sm"
                  variant="default"
                  tone="destructive"
                  disabled={readOnly}
                  aria-label={`Remove ${skill.display_name || skill.name}`}
                  onClick={() => handleRemoveSkill(skill.skill_id)}
                >
                  <span aria-hidden className="i-ri-delete-bin-line size-3.5" />
                </IconButton>
              </div>
            ))}

            {availableSkills.length > 0 ? (
              <Select<string> disabled={readOnly} value={null} onValueChange={handleSelectSkill}>
                <SelectLabel className="sr-only">Select Managed Skill</SelectLabel>
                <SelectTrigger aria-label="Select Managed Skill">
                  <SelectValue>Add workspace skill...</SelectValue>
                  <SelectIcon />
                </SelectTrigger>
                <SelectContent>
                  {availableSkills.map((skill) => (
                    <SelectItem key={skill.id} value={skill.id}>
                      <SelectItemText>
                        {skill.display_name || skill.name} ({skill.name})
                      </SelectItemText>
                      <SelectItemIndicator />
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            ) : (
              (data.skills ?? []).length === 0 && (
                <div className="rounded-lg bg-workflow-block-parma-bg px-3 py-2 system-xs-regular text-text-tertiary">
                  No workspace Managed Skills available yet.
                </div>
              )
            )}
          </div>
        </Field>
      </div>

      <Split />

      <div className="px-4 py-3">
        <Field
          title="Context & Prefix Cache"
          tooltip="Controls cross-turn context persistence and canonical KV-cache breakpoints."
          supportFold
        >
          <div className="space-y-3 pt-2">
            <Field
              title="Persist Across Turns"
              isSubTitle
              operations={
                <Switch
                  disabled={readOnly}
                  size="sm"
                  checked={Boolean(data.persist_in_conversation)}
                  onCheckedChange={(checked) => updateData({ persist_in_conversation: checked })}
                />
              }
            />

            <Field
              title="Prefix Cache Breakpoints"
              isSubTitle
              operations={
                <Switch
                  disabled={readOnly}
                  size="sm"
                  checked={data.cache_control_enabled !== false}
                  onCheckedChange={(checked) => updateData({ cache_control_enabled: checked })}
                />
              }
            />

            <Field title="Context Namespace" isSubTitle>
              <Input
                id={`agent-loop-ctx-${id}`}
                disabled={readOnly}
                size="sm"
                value={data.context_id ?? 'default'}
                onChange={(e) => updateData({ context_id: e.target.value || 'default' })}
              />
            </Field>
          </div>
        </Field>
      </div>
    </div>
  )
}

export default memo(AgentLoopPanel)
