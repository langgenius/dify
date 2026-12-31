import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { memo, useMemo, useState } from 'react'

type SegmentKind =
  | 'system'
  | 'skills'
  | 'tools'
  | 'history'
  | 'user'
  | 'assistant'
  | 'tool'
  | 'tool_error'

export type PromptLayoutSystemSection = {
  kind: 'system' | 'sandbox' | 'skills'
  label: string
  content: string
  tokens: number
}

export type PromptLayoutToolItem = {
  name: string
  provider_type?: string
  provider_id?: string
  description?: string
  parameters?: Record<string, unknown>
  tokens?: number
}

export type PromptLayoutHistoryMessage = {
  id: string
  role: string
  name?: string | null
  toolCallId?: string | null
  isError?: boolean
  content: string
  toolCalls?: unknown[]
  tokens: number
}

export type PromptLayoutSegment = {
  id: string
  kind: SegmentKind
  zone: 'zone1' | 'history' | 'current'
  label: string
  shortLabel: string
  tokens: number
  stepIndex?: number
  toolName?: string | null
  toolCallId?: string | null
  content: string
  systemSections?: PromptLayoutSystemSection[]
  toolCalls?: unknown[]
  toolsList?: PromptLayoutToolItem[]
  historyMessages?: PromptLayoutHistoryMessage[]
  isCacheBreakpointAfter?: boolean
}

export type PromptLayoutModel = {
  segments: PromptLayoutSegment[]
  totalTokens: number
  maxContextTokens: number
  cacheControlEnabled: boolean
  epoch: number
  hasFullLayout: boolean
  historyTurnsCount: number
}

const SEGMENT_ORDER: SegmentKind[] = [
  'system',
  'skills',
  'tools',
  'history',
  'user',
  'assistant',
  'tool',
  'tool_error',
]

const SEGMENT_STYLES: Record<SegmentKind, { bar: string; dot: string; label: string }> = {
  system: {
    bar: 'bg-util-colors-indigo-indigo-500',
    dot: 'bg-util-colors-indigo-indigo-500',
    label: 'System Prompt',
  },
  skills: {
    bar: 'bg-util-colors-cyan-cyan-500',
    dot: 'bg-util-colors-cyan-cyan-500',
    label: 'Skills',
  },
  tools: {
    bar: 'bg-util-colors-purple-purple-500',
    dot: 'bg-util-colors-purple-purple-500',
    label: 'Tools',
  },
  history: {
    bar: 'bg-util-colors-gray-blue-gray-blue-500',
    dot: 'bg-util-colors-gray-blue-gray-blue-500',
    label: 'History',
  },
  user: {
    bar: 'bg-util-colors-blue-blue-500',
    dot: 'bg-util-colors-blue-blue-500',
    label: 'User',
  },
  assistant: {
    bar: 'bg-util-colors-teal-teal-500',
    dot: 'bg-util-colors-teal-teal-500',
    label: 'Assistant',
  },
  tool: {
    bar: 'bg-util-colors-warning-warning-500',
    dot: 'bg-util-colors-warning-warning-500',
    label: 'Tool',
  },
  tool_error: {
    bar: 'bg-util-colors-red-red-500',
    dot: 'bg-util-colors-red-red-500',
    label: 'Tool Error',
  },
}

function parseMaybeJsonObject(raw: unknown): Record<string, unknown> | undefined {
  if (!raw) return undefined
  if (typeof raw === 'object' && !Array.isArray(raw)) {
    return raw as Record<string, unknown>
  }
  if (typeof raw === 'string') {
    const trimmed = raw.trim()
    if (!trimmed.startsWith('{')) return undefined
    try {
      const parsed = JSON.parse(trimmed)
      return parsed && typeof parsed === 'object' && !Array.isArray(parsed)
        ? (parsed as Record<string, unknown>)
        : undefined
    } catch {
      return undefined
    }
  }
  return undefined
}

function estimateTokens(raw: unknown): number {
  const serialized = typeof raw === 'string' ? raw : JSON.stringify(raw ?? '')
  return Math.max(1, Math.round(serialized.length / 4))
}

function formatTokens(n: number): string {
  if (n >= 1000) return `${(n / 1000).toFixed(1)}k`
  return String(n)
}

function stringifyContent(content: unknown): string {
  if (typeof content === 'string') return content
  if (content == null) return ''
  try {
    return JSON.stringify(content, null, 2)
  } catch {
    return String(content)
  }
}

function formatPrettyContent(raw: string): string {
  const trimmed = raw.trim()
  if (
    (trimmed.startsWith('{') && trimmed.endsWith('}')) ||
    (trimmed.startsWith('[') && trimmed.endsWith(']'))
  ) {
    try {
      return JSON.stringify(JSON.parse(trimmed), null, 2)
    } catch {
      return raw
    }
  }
  return raw
}

function groupHistoryTurns(
  historyEntries: Record<string, unknown>[],
): PromptLayoutHistoryMessage[][] {
  if (historyEntries.length === 0) return []
  const turns: PromptLayoutHistoryMessage[][] = []
  let currentTurn: PromptLayoutHistoryMessage[] = []
  let currentTurnKey: string | null = null

  for (const [idx, entry] of historyEntries.entries()) {
    const role = String(entry.role ?? 'user').toLowerCase()
    const turnId = typeof entry.turn_id === 'string' && entry.turn_id ? entry.turn_id : null
    const shouldStartNewTurn =
      currentTurn.length > 0 &&
      ((turnId && currentTurnKey && turnId !== currentTurnKey) ||
        (!turnId && role === 'user'))

    if (shouldStartNewTurn) {
      turns.push(currentTurn)
      currentTurn = []
      currentTurnKey = null
    }

    if (turnId && !currentTurnKey) {
      currentTurnKey = turnId
    }

    const toolCalls = Array.isArray(entry.tool_calls) ? entry.tool_calls : []
    const tokens =
      typeof entry.estimated_tokens === 'number' && entry.estimated_tokens > 0
        ? entry.estimated_tokens
        : estimateTokens({ content: entry.content, tool_calls: toolCalls })
    currentTurn.push({
      id: typeof entry.entry_id === 'string' && entry.entry_id ? entry.entry_id : `hist_${idx}`,
      role,
      name: typeof entry.name === 'string' && entry.name ? entry.name : null,
      toolCallId:
        typeof entry.tool_call_id === 'string' && entry.tool_call_id ? entry.tool_call_id : null,
      isError: Boolean(entry.is_error),
      content: stringifyContent(entry.content),
      toolCalls,
      tokens,
    })
  }

  if (currentTurn.length > 0) {
    turns.push(currentTurn)
  }
  return turns
}

export function extractPromptLayout(
  runResult: Record<string, unknown> | undefined,
): PromptLayoutModel | null {
  if (!runResult || typeof runResult !== 'object') return null
  const processData = parseMaybeJsonObject(runResult.process_data)
  const outputs = parseMaybeJsonObject(runResult.outputs)
  const layout = parseMaybeJsonObject(processData?.prompt_layout ?? outputs?.prompt_layout)

  const hasFullLayout = Boolean(layout)
  const rawEntries = Array.isArray(layout?.entries)
    ? (layout.entries as Record<string, unknown>[])
    : Array.isArray(outputs?.messages)
      ? (outputs.messages as Record<string, unknown>[])
      : null

  const systemPrompt = typeof layout?.system_prompt === 'string' ? layout.system_prompt : ''
  const rawSystemSections = Array.isArray(layout?.system_sections)
    ? (layout.system_sections as PromptLayoutSystemSection[])
    : []
  const rawTools = Array.isArray(layout?.tools) ? (layout.tools as PromptLayoutToolItem[]) : []

  if (!rawEntries?.length && !systemPrompt && !rawSystemSections.length && !rawTools.length) {
    return null
  }

  const cacheControlEnabled = layout?.cache_control_enabled !== false
  const maxContextTokens =
    typeof layout?.max_context_tokens === 'number' && layout.max_context_tokens > 0
      ? layout.max_context_tokens
      : 128000
  const epoch =
    typeof layout?.epoch === 'number'
      ? layout.epoch
      : typeof outputs?.context_epoch === 'number'
        ? outputs.context_epoch
        : 0

  const segments: PromptLayoutSegment[] = []

  // Zone 1a: System Prompt (user prompt + sandbox workspace) and optional Skills catalog
  const skillsSection = rawSystemSections.find((s) => s.kind === 'skills' && s.content)
  const coreSystemSections = rawSystemSections.filter((s) => s.kind !== 'skills' && s.content)

  if (coreSystemSections.length > 0) {
    const tokens = coreSystemSections.reduce(
      (sum, sec) => sum + (sec.tokens > 0 ? sec.tokens : estimateTokens(sec.content)),
      0,
    )
    const combinedText = coreSystemSections.map((sec) => sec.content).join('\n\n')
    segments.push({
      id: 'zone1_system',
      kind: 'system',
      zone: 'zone1',
      label: 'System Prompt',
      shortLabel: 'System',
      tokens,
      content: combinedText,
      systemSections: coreSystemSections,
      isCacheBreakpointAfter: cacheControlEnabled && !skillsSection && rawTools.length === 0,
    })
  } else if (systemPrompt) {
    const tokens =
      typeof layout?.system_prompt_tokens === 'number' && layout.system_prompt_tokens > 0
        ? layout.system_prompt_tokens
        : estimateTokens(systemPrompt)
    segments.push({
      id: 'zone1_system',
      kind: 'system',
      zone: 'zone1',
      label: 'System Prompt',
      shortLabel: 'System',
      tokens,
      content: systemPrompt,
      isCacheBreakpointAfter: cacheControlEnabled && !skillsSection && rawTools.length === 0,
    })
  }

  if (skillsSection) {
    const tokens =
      skillsSection.tokens > 0 ? skillsSection.tokens : estimateTokens(skillsSection.content)
    segments.push({
      id: 'zone1_skills',
      kind: 'skills',
      zone: 'zone1',
      label: skillsSection.label || 'Managed Skills',
      shortLabel: 'Skills',
      tokens,
      content: skillsSection.content,
      isCacheBreakpointAfter: cacheControlEnabled && rawTools.length === 0,
    })
  }

  // Zone 1b: Tool Definitions
  if (rawTools.length > 0) {
    const tokens =
      typeof layout?.tools_tokens === 'number' && layout.tools_tokens > 0
        ? layout.tools_tokens
        : estimateTokens(rawTools)
    segments.push({
      id: 'zone1_tools',
      kind: 'tools',
      zone: 'zone1',
      label: `Tools Definition (${rawTools.length})`,
      shortLabel: `Tools (${rawTools.length})`,
      tokens,
      content: JSON.stringify(rawTools, null, 2),
      toolsList: rawTools,
      isCacheBreakpointAfter: cacheControlEnabled,
    })
  }

  // Zone 2: Separate prior conversation History from Current Turn trajectory
  const entriesList = rawEntries ?? []
  const explicitHistoryCount =
    typeof layout?.history_entry_count === 'number' && layout.history_entry_count > 0
      ? Math.min(layout.history_entry_count, entriesList.length)
      : 0

  const historyEntries: Record<string, unknown>[] = []
  const currentEntries: Record<string, unknown>[] = []
  for (const [idx, entry] of entriesList.entries()) {
    const isHist =
      typeof entry.is_history === 'boolean' ? entry.is_history : idx < explicitHistoryCount
    if (isHist) {
      historyEntries.push(entry)
    } else {
      currentEntries.push(entry)
    }
  }

  const historyTurns = groupHistoryTurns(historyEntries)
  for (const [turnIdx, messages] of historyTurns.entries()) {
    const turnTokens = messages.reduce((sum, m) => sum + m.tokens, 0)
    const msgWord = messages.length === 1 ? 'msg' : 'msgs'
    segments.push({
      id: `zone2_history_turn_${turnIdx}`,
      kind: 'history',
      zone: 'history',
      label: `History · Turn ${turnIdx + 1} (${messages.length} ${msgWord})`,
      shortLabel: `Turn ${turnIdx + 1}`,
      tokens: Math.max(1, turnTokens),
      content: messages.map((m) => `[${m.role}] ${m.content}`).join('\n\n'),
      historyMessages: messages,
      isCacheBreakpointAfter:
        cacheControlEnabled && currentEntries.length === 0 && turnIdx === historyTurns.length - 1,
    })
  }

  for (const [idx, entry] of currentEntries.entries()) {
    const role = String(entry.role ?? 'user').toLowerCase()
    const isError = Boolean(entry.is_error)
    const kind: SegmentKind =
      role === 'user'
        ? 'user'
        : role === 'assistant'
          ? 'assistant'
          : role === 'tool'
            ? isError
              ? 'tool_error'
              : 'tool'
            : 'system'
    const stepIndex = typeof entry.step_index === 'number' ? entry.step_index : undefined
    const toolName = typeof entry.name === 'string' && entry.name ? entry.name : null
    const toolCallId =
      typeof entry.tool_call_id === 'string' && entry.tool_call_id ? entry.tool_call_id : null
    const toolCalls = Array.isArray(entry.tool_calls) ? entry.tool_calls : []
    const contentText = stringifyContent(entry.content)
    const tokens =
      typeof entry.estimated_tokens === 'number' && entry.estimated_tokens > 0
        ? entry.estimated_tokens
        : estimateTokens({ content: entry.content, tool_calls: toolCalls })
    const entryId =
      typeof entry.entry_id === 'string' && entry.entry_id ? entry.entry_id : `msg_${idx}`
    const roleTitle =
      role === 'user'
        ? 'User'
        : role === 'assistant'
          ? toolCalls.length > 0
            ? `Assistant (${toolCalls.length} tool ${toolCalls.length === 1 ? 'call' : 'calls'})`
            : 'Assistant'
          : role === 'tool'
            ? toolName
              ? `Tool · ${toolName}`
              : 'Tool Result'
            : 'System'
    const prefix = stepIndex !== undefined ? `Step ${stepIndex} · ` : ''
    segments.push({
      id: entryId,
      kind,
      zone: 'current',
      label: `${prefix}${roleTitle}`,
      shortLabel: toolName || SEGMENT_STYLES[kind].label,
      tokens,
      stepIndex,
      toolName,
      toolCallId,
      content: contentText,
      toolCalls,
      isCacheBreakpointAfter: cacheControlEnabled && idx === currentEntries.length - 1,
    })
  }

  const totalTokens = segments.reduce((sum, s) => sum + s.tokens, 0)
  return {
    segments,
    totalTokens,
    maxContextTokens,
    cacheControlEnabled,
    epoch,
    hasFullLayout,
    historyTurnsCount: historyTurns.length,
  }
}

type PromptLayoutBarProps = {
  runResult: Record<string, unknown> | undefined
}

const PromptLayoutBar = ({ runResult }: PromptLayoutBarProps) => {
  const layout = useMemo(() => extractPromptLayout(runResult), [runResult])
  const [selectedId, setSelectedId] = useState<string | null>(null)

  if (!layout || layout.segments.length === 0) return null

  const selectedIndex = selectedId ? layout.segments.findIndex((s) => s.id === selectedId) : -1
  const selectedSegment = selectedIndex >= 0 ? layout.segments[selectedIndex] : null
  const utilizationPct = Math.min(100, (layout.totalTokens / layout.maxContextTokens) * 100)

  const categoryTotals = layout.segments.reduce<Partial<Record<SegmentKind, number>>>((acc, seg) => {
    acc[seg.kind] = (acc[seg.kind] ?? 0) + seg.tokens
    return acc
  }, {})

  const orderedCategories = SEGMENT_ORDER.filter((kind) => categoryTotals[kind] !== undefined)

  const handleSelectCategory = (kind: SegmentKind) => {
    const matches = layout.segments.filter((seg) => seg.kind === kind)
    if (matches.length === 0) return
    const currentIdx = matches.findIndex((seg) => seg.id === selectedId)
    const next = matches[(currentIdx + 1) % matches.length]
    if (next) setSelectedId(next.id)
  }

  const zoneBadgeText = (zone: PromptLayoutSegment['zone']) => {
    if (zone === 'zone1') return 'Zone 1 · Static Prefix'
    if (zone === 'history') return 'Zone 2 · History'
    return 'Zone 2 · Current Turn'
  }

  return (
    <div className="mb-3 rounded-xl border border-components-panel-border-subtle bg-components-panel-bg-blur p-3">
      <div className="mb-2 flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <span className="system-xs-semibold-uppercase text-text-secondary">Prompt Layout</span>
          {layout.cacheControlEnabled && (
            <Badge size="xs" tone="accent">
              Prefix Cache
            </Badge>
          )}
          {layout.historyTurnsCount > 0 && (
            <Badge size="xs" tone="neutral">
              {layout.historyTurnsCount} {layout.historyTurnsCount === 1 ? 'prev turn' : 'prev turns'}
            </Badge>
          )}
        </div>
        <span className="system-2xs-medium tabular-nums text-text-tertiary">
          ~{formatTokens(layout.totalTokens)} / {formatTokens(layout.maxContextTokens)} tokens (
          {utilizationPct.toFixed(1)}%)
        </span>
      </div>

      {/* Horizontal stacked proportional bar */}
      <div
        role="group"
        aria-label="Prompt layout segments"
        className="flex h-7 w-full items-stretch gap-0.5 overflow-x-auto rounded-lg border border-components-panel-border-subtle bg-components-panel-bg p-0.5"
      >
        {layout.segments.map((seg) => {
          const isSelected = seg.id === selectedId
          const pct =
            layout.totalTokens > 0 ? ((seg.tokens / layout.totalTokens) * 100).toFixed(1) : '0'
          const style = SEGMENT_STYLES[seg.kind]
          return (
            <div
              key={seg.id}
              className="flex items-stretch"
              style={{ flexGrow: seg.tokens, flexBasis: 0, minWidth: 12 }}
            >
              <button
                type="button"
                aria-pressed={isSelected}
                aria-label={`${seg.label} (~${seg.tokens} tokens, ${pct}%)`}
                title={`${seg.label} — ~${seg.tokens} tokens (${pct}%)`}
                onClick={() => setSelectedId((prev) => (prev === seg.id ? null : seg.id))}
                className={cn(
                  'h-full w-full cursor-pointer rounded-[4px] transition-opacity focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-state-accent-solid',
                  style.bar,
                  selectedId && !isSelected
                    ? 'opacity-40 hover:opacity-85'
                    : 'opacity-90 hover:opacity-100',
                  isSelected &&
                    'opacity-100 ring-2 ring-text-primary ring-offset-1 ring-offset-components-panel-bg',
                )}
              />
              {seg.isCacheBreakpointAfter && (
                <span
                  aria-hidden
                  title="KV Prefix Cache Breakpoint"
                  className="mx-0.5 my-0.5 w-0.5 shrink-0 rounded-full bg-text-accent"
                />
              )}
            </div>
          )
        })}
      </div>

      {/* Interactive category legend */}
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          {orderedCategories.map((kind) => {
            const tokens = categoryTotals[kind] ?? 0
            const pct =
              layout.totalTokens > 0 ? ((tokens / layout.totalTokens) * 100).toFixed(0) : '0'
            const isActive = selectedSegment?.kind === kind
            return (
              <button
                key={kind}
                type="button"
                onClick={() => handleSelectCategory(kind)}
                className={cn(
                  'inline-flex cursor-pointer items-center gap-1 rounded-md border px-1.5 py-0.5 system-2xs-regular transition-colors focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-state-accent-solid',
                  isActive
                    ? 'border-components-panel-border bg-state-base-active text-text-primary'
                    : 'border-transparent bg-transparent text-text-tertiary hover:bg-state-base-hover hover:text-text-secondary',
                )}
              >
                <span aria-hidden className={cn('size-2 rounded-xs', SEGMENT_STYLES[kind].dot)} />
                <span className="text-text-secondary">{SEGMENT_STYLES[kind].label}</span>
                <span className="tabular-nums text-text-tertiary">
                  {formatTokens(tokens)} ({pct}%)
                </span>
              </button>
            )
          })}
        </div>
        <span className="system-2xs-regular text-text-quaternary">
          {layout.hasFullLayout
            ? `${layout.segments.length} segments · click to inspect`
            : 'Re-run to include System Prompt & Tools'}
        </span>
      </div>

      {/* Click-to-inspect detail panel */}
      {selectedSegment && (
        <div className="mt-2.5 rounded-lg border border-components-panel-border-subtle bg-components-panel-bg p-2.5">
          <div className="mb-2 flex items-center justify-between gap-2">
            <div className="flex min-w-0 items-center gap-1.5">
              <span
                aria-hidden
                className={cn('size-2 shrink-0 rounded-xs', SEGMENT_STYLES[selectedSegment.kind].dot)}
              />
              <span className="truncate system-xs-semibold text-text-primary">
                {selectedSegment.label}
              </span>
              <Badge size="xs" tone={selectedSegment.zone === 'zone1' ? 'accent' : 'neutral'}>
                {zoneBadgeText(selectedSegment.zone)}
              </Badge>
              <span className="shrink-0 system-2xs-medium tabular-nums text-text-tertiary">
                ~{formatTokens(selectedSegment.tokens)} tok (
                {layout.totalTokens > 0
                  ? ((selectedSegment.tokens / layout.totalTokens) * 100).toFixed(1)
                  : '0'}
                %)
              </span>
            </div>
            <div className="flex shrink-0 items-center gap-0.5">
              <IconButton
                size="sm"
                variant="default"
                aria-label="Previous segment"
                disabled={selectedIndex <= 0}
                onClick={() => {
                  const prev = layout.segments[selectedIndex - 1]
                  if (prev) setSelectedId(prev.id)
                }}
              >
                <span aria-hidden className="i-ri-arrow-left-s-line size-3.5" />
              </IconButton>
              <IconButton
                size="sm"
                variant="default"
                aria-label="Next segment"
                disabled={selectedIndex >= layout.segments.length - 1}
                onClick={() => {
                  const next = layout.segments[selectedIndex + 1]
                  if (next) setSelectedId(next.id)
                }}
              >
                <span aria-hidden className="i-ri-arrow-right-s-line size-3.5" />
              </IconButton>
              <IconButton
                size="sm"
                variant="default"
                aria-label="Close segment inspector"
                onClick={() => setSelectedId(null)}
              >
                <span aria-hidden className="i-ri-close-line size-3.5" />
              </IconButton>
            </div>
          </div>

          {selectedSegment.toolCallId && (
            <div className="mb-1.5 system-2xs-regular text-text-tertiary">
              tool_call_id: <code className="text-text-secondary">{selectedSegment.toolCallId}</code>
            </div>
          )}

          {selectedSegment.systemSections && selectedSegment.systemSections.length > 0 ? (
            <div className="max-h-72 space-y-2 overflow-y-auto">
              {selectedSegment.systemSections.map((sec) => (
                <div
                  key={`${sec.kind}_${sec.label}`}
                  className="rounded-md bg-workflow-block-parma-bg p-2.5"
                >
                  <div className="mb-1 flex items-center justify-between gap-2">
                    <span className="system-2xs-semibold-uppercase text-text-secondary">
                      {sec.label}
                    </span>
                    <span className="system-2xs-regular tabular-nums text-text-tertiary">
                      ~{formatTokens(sec.tokens)} tok
                    </span>
                  </div>
                  <pre className="font-mono text-[11px]/relaxed whitespace-pre-wrap break-words text-text-primary">
                    {sec.content}
                  </pre>
                </div>
              ))}
            </div>
          ) : selectedSegment.toolsList ? (
            <div className="max-h-72 space-y-2 overflow-y-auto">
              {selectedSegment.toolsList.map((tool) => (
                <div
                  key={tool.name}
                  className="rounded-md bg-workflow-block-parma-bg px-2.5 py-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono system-xs-semibold text-text-primary">
                        {tool.name}
                      </span>
                      {tool.provider_type && (
                        <Badge size="xs" tone="neutral">
                          {tool.provider_type}
                        </Badge>
                      )}
                    </div>
                    {typeof tool.tokens === 'number' && tool.tokens > 0 && (
                      <span className="system-2xs-regular tabular-nums text-text-tertiary">
                        ~{formatTokens(tool.tokens)} tok
                      </span>
                    )}
                  </div>
                  {tool.description && (
                    <p className="mt-1 system-2xs-regular text-text-secondary">
                      {tool.description}
                    </p>
                  )}
                  {tool.parameters && Object.keys(tool.parameters).length > 0 && (
                    <pre className="mt-1.5 max-h-40 overflow-auto rounded bg-components-panel-bg p-2 font-mono text-[11px]/relaxed whitespace-pre-wrap break-words text-text-tertiary">
                      {JSON.stringify(tool.parameters, null, 2)}
                    </pre>
                  )}
                </div>
              ))}
            </div>
          ) : selectedSegment.historyMessages ? (
            <div className="max-h-72 space-y-2 overflow-y-auto">
              {selectedSegment.historyMessages.map((msg) => (
                <div
                  key={msg.id}
                  className="rounded-md bg-workflow-block-parma-bg p-2.5"
                >
                  <div className="mb-1 flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5">
                      <Badge size="xs" tone={msg.isError ? 'danger' : 'neutral'}>
                        {msg.role === 'tool' && msg.name ? `tool · ${msg.name}` : msg.role}
                      </Badge>
                      {msg.toolCalls && msg.toolCalls.length > 0 && (
                        <span className="system-2xs-regular text-text-tertiary">
                          {msg.toolCalls.length} tool {msg.toolCalls.length === 1 ? 'call' : 'calls'}
                        </span>
                      )}
                    </div>
                    <span className="system-2xs-regular tabular-nums text-text-tertiary">
                      ~{formatTokens(msg.tokens)} tok
                    </span>
                  </div>
                  {msg.content && (
                    <pre className="max-h-40 overflow-auto font-mono text-[11px]/relaxed whitespace-pre-wrap break-words text-text-primary">
                      {formatPrettyContent(msg.content)}
                    </pre>
                  )}
                  {msg.toolCalls && msg.toolCalls.length > 0 && (
                    <pre className="mt-1.5 max-h-32 overflow-auto rounded bg-components-panel-bg p-2 font-mono text-[11px]/relaxed whitespace-pre-wrap break-words text-text-secondary">
                      {JSON.stringify(msg.toolCalls, null, 2)}
                    </pre>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <div className="space-y-2">
              {selectedSegment.content && (
                <pre className="max-h-60 overflow-auto rounded-md bg-workflow-block-parma-bg p-2.5 font-mono text-[11px]/relaxed whitespace-pre-wrap break-words text-text-primary">
                  {formatPrettyContent(selectedSegment.content)}
                </pre>
              )}
              {selectedSegment.toolCalls && selectedSegment.toolCalls.length > 0 && (
                <div>
                  <div className="mb-1 system-2xs-medium-uppercase text-text-tertiary">
                    Tool Calls ({selectedSegment.toolCalls.length})
                  </div>
                  <pre className="max-h-48 overflow-auto rounded-md bg-workflow-block-parma-bg p-2.5 font-mono text-[11px]/relaxed whitespace-pre-wrap break-words text-text-secondary">
                    {JSON.stringify(selectedSegment.toolCalls, null, 2)}
                  </pre>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export default memo(PromptLayoutBar)
