import type { ConsoleCallLogDetail } from '@dify/contracts/api/console/agent/types.gen'
import type { ReactNode } from 'react'
import type { ToolActivity } from './tool-activity-item'
import type { AgentResponsePart, ThoughtItem } from '@/app/components/base/chat/chat/type'
import type { ChatItem } from '@/app/components/base/chat/types'
import type { FileEntity } from '@/app/components/base/file-uploader/types'
import type { Locale } from '@/i18n/locale'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { Fragment, lazy, Suspense, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { FileList } from '@/app/components/base/file-uploader/file-uploader-in-chat-input/file-list'
import { Markdown } from '@/app/components/base/markdown'
import { getPluginLanguage, renderI18nObject } from '@/i18n/metadata'
import styles from './agent-activity.module.css'
import { resolveKnowledgeCitationLinks } from './knowledge-citation-links'
import { SHELL_TOOL_NAMES, ToolActivityItem } from './tool-activity-item'

const AgentCallActivity = lazy(async () => ({
  default: (await import('./agent-call-activity')).AgentCallActivity,
}))

type AgentCallGroup = [ConsoleCallLogDetail, ...ConsoleCallLogDetail[]]

type AgentRosterResponseContentProps = {
  item: ChatItem
  responding?: boolean
  content?: string
  showThoughts?: boolean
  additionalActivity?: ReactNode
  onThinkingOpen?: () => void
  renderAgentCall?: (calls: AgentCallGroup, responding?: boolean) => ReactNode
}

type AgentActivityEntry =
  | {
      type: 'message'
      content: string
      key: string
      createdAt?: number
    }
  | {
      type: 'thought'
      thought: ThoughtItem
      key: string
    }
  | {
      type: 'agent_call'
      calls: AgentCallGroup
      key: string
    }

function readIndexedValue(value: string, isArray: boolean, index: number) {
  if (!isArray) return value

  try {
    const parsed = JSON.parse(value) as unknown
    return Array.isArray(parsed) ? String(parsed[index] ?? '') : value
  } catch {
    return value
  }
}

function getToolActivities(
  thought: ThoughtItem,
  language: string,
  responding?: boolean,
): ToolActivity[] {
  const activity = thought.tool_activity
  if (activity) {
    const languageKey = getPluginLanguage(language as Locale)
    const active = activity.status === 'started' || activity.status === 'running'
    return [
      {
        kind: SHELL_TOOL_NAMES.has(activity.tool_name) ? 'shell' : 'tool',
        key: activity.id,
        name: activity.tool_name,
        label:
          renderI18nObject(thought.tool_labels?.[activity.tool_name] ?? {}, languageKey) ||
          activity.tool_name,
        input: thought.tool_input,
        output: thought.observation,
        isFinished: !active || !responding,
        status: active && !responding ? 'interrupted' : activity.status,
        error: activity.error,
        callLimit: activity.call_limit,
      },
    ]
  }

  let toolNames = [thought.tool]
  let isArray = false

  try {
    const parsed = JSON.parse(thought.tool) as unknown
    if (Array.isArray(parsed)) {
      toolNames = parsed.map((item) => String(item))
      isArray = true
    }
  } catch {}

  const labelLanguage = getPluginLanguage(language as Locale)

  return toolNames.filter(Boolean).map((name, index) => ({
    kind: SHELL_TOOL_NAMES.has(name) ? 'shell' : 'tool',
    key: `${name}-${index}`,
    name,
    label: renderI18nObject(thought.tool_labels?.[name] ?? {}, labelLanguage) || name,
    input: readIndexedValue(thought.tool_input, isArray, index),
    output: readIndexedValue(thought.observation, isArray, index),
    isFinished: !!thought.observation || !responding,
  }))
}

function formatDuration(seconds: number, t: ReturnType<typeof useTranslation<'agentV2'>>['t']) {
  const safeSeconds = Math.max(0, seconds)
  if (safeSeconds < 60) {
    return t(($) => $['agentDetail.configure.answer.duration.second'], {
      count: Number(safeSeconds.toFixed(2)),
    })
  }

  const minutes = Math.floor(safeSeconds / 60)
  const remainingSeconds = Math.floor(safeSeconds % 60)

  return [
    t(($) => $['agentDetail.configure.answer.duration.minute'], { count: minutes }),
    t(($) => $['agentDetail.configure.answer.duration.second'], { count: remainingSeconds }),
  ].join('')
}

function getThoughtKey(thought: ThoughtItem) {
  return thought.id || `${thought.message_id}-${thought.position}`
}

function hasVisibleActivity(thought: ThoughtItem, showThoughts: boolean) {
  return (
    (showThoughts && !!thought.thought?.trim()) || !!thought.tool || !!thought.message_files?.length
  )
}

function getAgentCallEntries(calls: ConsoleCallLogDetail[]) {
  const byCallId = new Map<string, AgentCallGroup>()
  const entries = new Map<string, Extract<AgentActivityEntry, { type: 'agent_call' }>>()

  for (const call of calls) {
    const previous = call.previous_call_id ? byCallId.get(call.previous_call_id) : undefined
    if (
      previous &&
      previous[0].target_id === call.target_id &&
      previous[0].target_kind === call.target_kind
    ) {
      previous.push(call)
      byCallId.set(call.call_id, previous)
      continue
    }

    const group: AgentCallGroup = [call]
    byCallId.set(call.call_id, group)
    entries.set(call.call_id, { type: 'agent_call', calls: group, key: `call-${call.call_id}` })
  }

  return entries
}

function getActivityTime(entry: AgentActivityEntry) {
  if (entry.type === 'agent_call') return Date.parse(entry.calls[0].created_at) || 0
  if (entry.type === 'thought') return (entry.thought.created_at ?? 0) * 1000
  return entry.createdAt ?? 0
}

// The answer is the last text, unless activity follows it. Hidden thinking counts as activity too.
function splitLiveParts(parts: AgentResponsePart[]): {
  activityParts: AgentResponsePart[]
  answer?: string
} {
  let activityCount = parts.length
  let answer: string | undefined

  for (const [index, part] of parts.entries()) {
    if (part.type === 'message') {
      activityCount = index
      answer = part.content
    } else if (part.type === 'agent_call' || hasVisibleActivity(part.thought, true)) {
      activityCount = parts.length
      answer = undefined
    }
  }

  return { activityParts: parts.slice(0, activityCount), answer }
}

function getAgentActivityEntries(
  item: ChatItem,
  activityParts: AgentResponsePart[] | undefined,
  showThoughts: boolean,
): AgentActivityEntry[] {
  const calls = getAgentCallEntries(item.agent_calls ?? [])
  if (activityParts) {
    const entries = activityParts.flatMap<AgentActivityEntry>((part, index) => {
      if (part.type === 'agent_call') {
        const entry = calls.get(part.callId)
        calls.delete(part.callId)
        return entry ? [entry] : []
      }

      // Parts are only ever appended, so the index identifies a part while its content grows.
      if (part.type === 'message')
        return part.content
          ? [{ type: 'message', content: part.content, key: `message-${index}` }]
          : []

      return hasVisibleActivity(part.thought, showThoughts)
        ? [
            {
              type: 'thought',
              thought: part.thought,
              key: `thought-${getThoughtKey(part.thought)}`,
            },
          ]
        : []
    })
    return calls.size ? entries.concat([...calls.values()]) : entries
  }

  const entries = [...(item.agent_thoughts ?? [])]
    .sort((left, right) => left.position - right.position)
    .flatMap((thought) => {
      const parts: AgentActivityEntry[] = []
      const key = getThoughtKey(thought)
      const answer = thought.answer
      if (answer?.trim()) {
        parts.push({
          type: 'message',
          content: answer,
          key: `message-${key}`,
          createdAt: (thought.created_at ?? 0) * 1000,
        })
      }

      if (hasVisibleActivity(thought, showThoughts))
        parts.push({ type: 'thought', thought, key: `thought-${key}` })

      return parts
    })
  if (!calls.size) return entries

  return entries
    .concat([...calls.values()])
    .sort((left, right) => getActivityTime(left) - getActivityTime(right))
}

function useWorkingDuration(enabled?: boolean) {
  const startedAtRef = useRef<number | null>(null)
  const [duration, setDuration] = useState(0)

  useEffect(() => {
    if (!enabled) return

    const startedAt = (startedAtRef.current ??= Date.now())
    const timer = window.setInterval(() => {
      setDuration(Math.max(0, Math.floor((Date.now() - startedAt) / 1000)))
    }, 1000)

    return () => window.clearInterval(timer)
  }, [enabled])

  return enabled ? duration : 0
}

function ResponseMessage({ content }: { content: string }) {
  return (
    <div
      className="max-w-full min-w-0 overflow-hidden px-1 body-md-regular text-text-primary"
      data-testid="agent-content-markdown"
    >
      <Markdown content={content} />
    </div>
  )
}

function AgentActivityItem({
  thought,
  responding,
  showThoughts,
}: {
  thought: ThoughtItem
  responding?: boolean
  showThoughts: boolean
}) {
  const locale = useLocale()
  const tools = getToolActivities(thought, locale, responding)

  return (
    <div className="flex w-full max-w-full min-w-0 flex-col py-0.5">
      {showThoughts && !!thought.thought?.trim() && (
        <div className="px-1 body-md-regular wrap-break-word whitespace-pre-wrap text-text-secondary">
          {thought.thought.trim()}
        </div>
      )}
      {tools.map((tool) => (
        <ToolActivityItem key={`${getThoughtKey(thought)}-${tool.key}`} tool={tool} />
      ))}
      {!!thought.message_files?.length && (
        <FileList
          className="py-1"
          // Defense in depth: message_files can still carry an unresolved id
          // string momentarily; never pass one into FileList, which expects
          // fully resolved FileEntity objects.
          files={thought.message_files.filter(
            (file): file is FileEntity => typeof file === 'object' && file !== null,
          )}
          showDeleteAction={false}
          showDownloadAction
          canPreview
        />
      )}
    </div>
  )
}

function AgentActivityDisclosure({
  item,
  entries,
  live,
  responding,
  showThoughts,
  renderAgentCall,
  additionalActivity,
  onThinkingOpen,
}: {
  item: ChatItem
  entries: AgentActivityEntry[]
  live: boolean
  responding?: boolean
  showThoughts: boolean
  renderAgentCall?: AgentRosterResponseContentProps['renderAgentCall']
  additionalActivity?: ReactNode
  onThinkingOpen?: () => void
}) {
  const { t } = useTranslation(['agentV2'])
  const defaultOpen = !!responding || (live && entries.length > 0)
  const [open, setOpen] = useState(defaultOpen)
  const [previousLive, setPreviousLive] = useState(live)
  if (previousLive !== live) {
    setPreviousLive(live)
    setOpen(defaultOpen)
  }
  const workingDuration = useWorkingDuration(responding)
  const latency = Number(item.more?.latency)
  const duration = responding
    ? formatDuration(workingDuration, t)
    : Number.isFinite(latency) && latency > 0
      ? formatDuration(latency, t)
      : undefined
  const thinking = t(($) => $['agentDetail.configure.answer.thinking'])
  const title = duration ? `${thinking} · ${duration}` : thinking

  return (
    <Collapsible
      className="w-full max-w-full items-start gap-1"
      open={open}
      onOpenChange={(nextOpen) => {
        setOpen(nextOpen)
        if (nextOpen) onThinkingOpen?.()
      }}
    >
      <CollapsibleTrigger
        aria-label={title}
        className={cn(
          'group/thinking flex h-6 min-h-0 max-w-full touch-manipulation items-center justify-start gap-1 rounded-md p-1 text-start system-xs-medium text-text-tertiary select-none hover:bg-state-base-hover hover:text-text-primary focus-visible:bg-state-base-hover',
          !additionalActivity && 'data-panel-open:text-text-primary',
        )}
      >
        <span>{thinking}</span>
        {duration && (
          <>
            <span className="system-xs-regular text-text-quaternary">·</span>
            <span>{duration}</span>
          </>
        )}
        <span
          className={cn(
            'i-ri-arrow-right-s-line size-4 transition-transform duration-100 ease-out group-data-panel-open/thinking:rotate-90 motion-reduce:transition-none',
            !!additionalActivity && 'text-text-quaternary',
          )}
          aria-hidden
        />
      </CollapsibleTrigger>
      <CollapsiblePanel className="w-full max-w-full">
        <div
          className={cn(
            styles.activityList,
            'flex w-full max-w-full min-w-0 flex-col overflow-hidden',
          )}
        >
          {entries.map((entry) => {
            if (entry.type === 'agent_call') {
              return (
                <Fragment key={entry.key}>
                  {renderAgentCall ? (
                    renderAgentCall(entry.calls, responding)
                  ) : (
                    <Suspense fallback={null}>
                      <AgentCallActivity calls={entry.calls} responding={responding} />
                    </Suspense>
                  )}
                </Fragment>
              )
            }
            if (entry.type === 'message')
              return (
                <ResponseMessage
                  key={entry.key}
                  content={resolveKnowledgeCitationLinks(entry.content, item.citation)}
                />
              )
            return (
              <AgentActivityItem
                key={entry.key}
                thought={entry.thought}
                responding={responding}
                showThoughts={showThoughts}
              />
            )
          })}
          {additionalActivity}
        </div>
      </CollapsiblePanel>
    </Collapsible>
  )
}

export function AgentRosterResponseContent({
  item,
  responding,
  content,
  showThoughts = false,
  renderAgentCall,
  additionalActivity,
  onThinkingOpen,
}: AgentRosterResponseContentProps) {
  if (item.annotation?.logAnnotation) {
    return (
      <Markdown
        content={item.annotation.logAnnotation.content || ''}
        data-testid="agent-content-markdown"
      />
    )
  }

  const liveResponse = item.agent_response_parts?.length
    ? splitLiveParts(item.agent_response_parts)
    : undefined
  const entries = getAgentActivityEntries(item, liveResponse?.activityParts, showThoughts)
  const answer = liveResponse ? liveResponse.answer : content
  const hasThinkingStatus =
    !answer &&
    entries.length === 0 &&
    !!liveResponse?.activityParts.some((part) => part.type === 'thought')
  const hasActivity = !!additionalActivity || hasThinkingStatus || entries.length > 0

  return (
    <div
      className="flex w-full max-w-full min-w-0 flex-col gap-1 overflow-hidden"
      data-testid="agent-roster-response-content"
    >
      {hasActivity && (
        <AgentActivityDisclosure
          item={item}
          entries={entries}
          live={!!liveResponse}
          responding={responding}
          showThoughts={showThoughts}
          renderAgentCall={renderAgentCall}
          additionalActivity={additionalActivity}
          onThinkingOpen={onThinkingOpen}
        />
      )}
      {answer && <ResponseMessage content={resolveKnowledgeCitationLinks(answer, item.citation)} />}
    </div>
  )
}
