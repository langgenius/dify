import type {
  CallLogMessage,
  ConsoleCallLogDetail,
  GetAgentByAgentIdLogsByConversationIdMessagesByMessageIdAgentCallsData,
} from '@dify/contracts/api/console/agent/types.gen'
import type { ReactElement, ReactNode } from 'react'
import type { AppIconProps } from '@/app/components/base/app-icon'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { useQuery } from '@tanstack/react-query'
import { isEqual } from 'es-toolkit/predicate'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { AgentCallFiles } from '@/app/components/base/file-uploader/agent-call-files'
import { consoleQuery } from '@/service/console'
import styles from './agent-activity.module.css'
import { AgentCallAuthorization } from './agent-call-authorization'
import { renderExchangeMarkdown } from './agent-call-exchange-markdown'
import { AgentCallInputGap } from './agent-call-input-gap'
import { AgentCallNotice } from './agent-call-notice'
import { callIcon, readTextField } from './agent-call-presentation'
import { useAgentCallStatusMessage } from './use-agent-call-status-message'

type AgentMessageSource =
  GetAgentByAgentIdLogsByConversationIdMessagesByMessageIdAgentCallsData['path']

type AgentCallActivityProps = {
  messageSource?: AgentMessageSource
  children?: ReactNode
  calls: ConsoleCallLogDetail[]
  name?: string
  icon?: AppIconProps['icon']
  responding?: boolean
}

function exchangeText(value: unknown) {
  if (value == null) return ''
  return typeof value === 'string' ? value : JSON.stringify(value, null, 2)
}

function fieldOrText(value: unknown, key: string) {
  const text = readTextField(value, key)
  return text !== undefined && Object.keys(value as object).length === 1
    ? text
    : exchangeText(value)
}

// A streamed JSON reply may have different formatting from the final structured output.
// Only the explicit gap marker allows replacing that reply with the gap explanation.
function repeatsGap(text: string, gap: object) {
  try {
    const value: unknown = JSON.parse(text)
    return isEqual(Array.isArray(value) && value.length === 1 ? value[0] : value, gap)
  } catch {
    return false
  }
}

function getExchangeMessages(call: ConsoleCallLogDetail, output: string, gap?: object) {
  const messages = call.messages ?? []
  if (call.target_kind === 'external') return messages

  // Native and temporary Agents send deltas before returning the complete reply.
  const entries: CallLogMessage[] = []
  for (const message of messages) {
    const chunk = message.type === 'progress' ? readTextField(message.payload, 'text') : undefined
    const previous = entries.at(-1)
    if (
      chunk !== undefined &&
      previous?.type === 'progress' &&
      typeof previous.payload === 'string'
    ) {
      entries[entries.length - 1] = { ...previous, payload: previous.payload + chunk }
    } else {
      entries.push(chunk === undefined ? message : { ...message, payload: chunk })
    }
  }

  const last = entries.at(-1)
  if (
    last?.type === 'progress' &&
    typeof last.payload === 'string' &&
    (output.trim() === last.payload.trim() || (gap && repeatsGap(last.payload, gap)))
  )
    entries.pop()

  return entries
}

function ExchangeText({
  text,
  label,
  className,
}: {
  text: string | ReactElement | undefined
  label?: string
  className?: string
}) {
  if (!label && !(typeof text === 'string' ? text.trim() : text)) return null

  return (
    <div className={cn('system-xs-regular wrap-break-word text-text-secondary', className)}>
      {!!label && (
        <span className="float-start me-1.5 system-xs-medium text-text-tertiary">{label}</span>
      )}
      {typeof text === 'string' ? <span className="whitespace-pre-wrap">{text}</span> : text}
    </div>
  )
}

function AgentCallMessage({
  message,
  call,
}: {
  message: CallLogMessage
  call: ConsoleCallLogDetail
}) {
  const { t } = useTranslation(['agentV2'])
  if (message.type === 'authorization_required')
    return <AgentCallAuthorization message={message} call={call} />

  if (message.role === 'parent') {
    return (
      <ExchangeText
        label={t(($) => $['agentDetail.configure.answer.call.followUp'])}
        text={renderExchangeMarkdown(fieldOrText(message.payload, 'text'))}
      />
    )
  }

  if (message.type === 'progress' && typeof message.payload === 'string')
    return <ExchangeText text={renderExchangeMarkdown(message.payload)} />

  const label =
    message.type === 'input_unavailable'
      ? t(($) => $['agentDetail.configure.answer.call.inputUnavailable'])
      : message.type === 'input_required' || message.type === 'needs_input'
        ? t(($) => $['agentDetail.configure.answer.call.inputRequired'])
        : undefined

  return (
    <ExchangeText
      label={label}
      text={readTextField(message.payload, 'question') ?? exchangeText(message.payload)}
    />
  )
}

// The Agent App stream carries file metadata only. Resolve the viewer's access
// from the recorded message when the user expands the call.
function AgentMessageFiles({
  source,
  call,
}: {
  source: AgentMessageSource
  call: ConsoleCallLogDetail
}) {
  const { data: files } = useQuery(
    consoleQuery.agent.byAgentId.logs.byConversationId.messages.byMessageId.agentCalls.get.queryOptions(
      {
        input: { params: source, query: { call_id: call.call_id } },
        select: ({ detail }) => detail?.files,
        retry: false,
        staleTime: 0,
        gcTime: 0,
        meta: { errorToast: false },
      },
    ),
  )
  return <AgentCallFiles files={files ?? call.files ?? []} compact />
}

export function AgentCallExchange({
  call,
  isFollowUp,
  recorded = false,
  visibleName,
  messageSource,
}: {
  call: ConsoleCallLogDetail
  isFollowUp: boolean
  recorded?: boolean
  visibleName?: string
  messageSource?: AgentMessageSource
}) {
  const { t } = useTranslation(['agentV2', 'agentRoster'])
  const statusMessage = useAgentCallStatusMessage(call, visibleName)
  const gap =
    'input_gap' in call && call.input_gap && typeof call.input_gap === 'object'
      ? call.input_gap
      : undefined
  const input = fieldOrText(call.input, 'task')
  const outputText = recorded ? fieldOrText(call.output, 'text') : exchangeText(call.output)

  const output = gap ? undefined : renderExchangeMarkdown(outputText)
  const messages = getExchangeMessages(call, outputText, gap)
  return (
    <div className="flex flex-col gap-1">
      {!!input?.trim() && (
        <ExchangeText
          className={isFollowUp ? undefined : 'text-text-tertiary'}
          label={
            isFollowUp
              ? t(($) => $['agentDetail.configure.answer.call.followUp'])
              : t(($) => $['external.overview.testRequest'], { ns: 'agentRoster' })
          }
          text={renderExchangeMarkdown(input)}
        />
      )}
      {messages.map((message) => (
        <div
          key={message.sequence}
          className={cn(message.role === 'parent' && 'mt-1.5 border-t border-divider-subtle pt-2')}
        >
          <AgentCallMessage message={message} call={call} />
        </div>
      ))}
      <AgentCallAuthorization call={call} />
      {!gap && <ExchangeText text={output} />}
      {!!call.files?.length &&
        (messageSource ? (
          <AgentMessageFiles source={messageSource} call={call} />
        ) : (
          <AgentCallFiles files={call.files} compact />
        ))}
      {gap && <AgentCallInputGap gap={gap} />}
      {!!statusMessage?.trim() && <AgentCallNotice>{statusMessage}</AgentCallNotice>}
    </div>
  )
}

export function AgentCallActivity({
  calls,
  name,
  icon,
  responding,
  messageSource,
  children,
}: AgentCallActivityProps) {
  const { t } = useTranslation(['agentV2', 'agentRoster', 'workflow'])
  const firstCall = calls[0]
  const latestCall = calls.at(-1)

  if (!firstCall || !latestCall) return null

  const isTemporary = firstCall.target_kind === 'temporary'
  const isExternal = firstCall.target_kind === 'external'
  const unstarted = firstCall.status === 'not_executed'
  const forbidden =
    latestCall.status === 'not_executed' && latestCall.status_details.reason === 'forbidden'
  const visibleName = forbidden ? undefined : name?.trim()
  // A denied follow-up cannot supply a directory fallback or revoke the first call's snapshot.
  const hasSnapshot = !unstarted && firstCall.target_kind === 'dify'
  const targetName = hasSnapshot && readTextField(firstCall, 'target_name')?.trim()
  const targetIcon = hasSnapshot ? callIcon(firstCall) : undefined
  const displayName = isTemporary
    ? firstCall.task_name?.trim() ||
      firstCall.task_title?.trim() ||
      t(($) => $['agentDetail.configure.answer.call.temporaryAgent'])
    : targetName || visibleName || t(($) => $['agentDetail.configure.callAgents.unknownAgent'])
  const status = latestCall.status
  const isRunning = status === 'dispatching' || status === 'running'
  const isPending = status === 'queued' || isRunning
  const runningLabel = () => t(($) => $['common.running'], { ns: 'workflow' })
  const statusLabels = {
    authorization_required: () =>
      t(($) => $['nodes.tool.authorizationRequired'], { ns: 'workflow' }),
    failed: () => t(($) => $['tracing.status.failed'], { ns: 'workflow' }),
    input_required: () => t(($) => $['agentDetail.configure.answer.call.inputRequired']),
    not_executed: () => t(($) => $['toolCallLimit.notExecuted']),
    outcome_unknown: () => t(($) => $['agentDetail.configure.answer.call.outcomeUnknown']),
    stop_unconfirmed: () => t(($) => $['agentDetail.configure.answer.call.stopUnconfirmed']),
    stopped: () => t(($) => $['tracing.status.stopped'], { ns: 'workflow' }),
    dispatching: runningLabel,
    queued: () => t(($) => $['agentDetail.configure.answer.call.queued']),
    running: runningLabel,
    succeeded: undefined,
  } satisfies Record<ConsoleCallLogDetail['status'], (() => string) | undefined>
  const statusLabel = !isPending || responding ? statusLabels[status]?.() : undefined

  return (
    <Collapsible className={cn(styles.agentCall, 'w-full items-start gap-1')}>
      <CollapsibleTrigger className="group/agent-call flex min-h-6 max-w-full items-center rounded-md px-1 text-start system-xs-medium text-text-tertiary select-none hover:bg-state-base-hover hover:text-text-primary focus-visible:bg-state-base-hover">
        <span className="flex min-w-0 items-center gap-2">
          <span className="flex min-w-0 items-center gap-1">
            {isTemporary ? (
              <span aria-hidden className="i-ri-robot-2-line size-4 shrink-0" />
            ) : (
              <AppIcon
                icon={targetIcon ?? (forbidden ? undefined : icon)}
                shape="circle"
                size="xs"
                className="shrink-0"
                fallback={
                  isExternal
                    ? { content: '🔗', background: 'var(--color-components-icon-bg-midnight-soft)' }
                    : { content: '🤖', background: 'var(--color-components-icon-bg-violet-soft)' }
                }
              />
            )}
            <span className="min-w-0 wrap-break-word">{displayName}</span>
            {!unstarted && !forbidden && !targetName && !visibleName && !isTemporary && (
              <span className="sr-only">{firstCall.target_id}</span>
            )}
            {isExternal && (
              <Badge>
                <span className="uppercase">
                  {t(($) => $['roster.nodeSelector.source.external'], { ns: 'agentRoster' })}
                </span>
              </Badge>
            )}
          </span>
          {statusLabel && (
            <span
              className={cn(
                'flex shrink-0 items-center gap-0.75 system-xs-regular',
                status === 'failed' ? 'text-text-destructive' : 'text-text-tertiary',
              )}
            >
              {isRunning && (
                <span
                  aria-hidden
                  className="i-ri-loader-2-line size-3 shrink-0 animate-spin motion-reduce:animate-none"
                />
              )}
              {statusLabel}
            </span>
          )}
        </span>
        <span
          aria-hidden
          className="i-ri-arrow-right-s-line size-4 shrink-0 text-text-quaternary transition-transform duration-100 ease-out group-data-panel-open/agent-call:rotate-90 motion-reduce:transition-none"
        />
      </CollapsibleTrigger>
      <CollapsiblePanel className="w-full ps-3">
        <div className="flex flex-col border-s-[1.5px] border-divider-regular ps-2.5 pe-3 pt-1 pb-2 [&>*+*]:mt-2.5 [&>*+*]:border-t [&>*+*]:border-divider-subtle [&>*+*]:pt-2">
          {children ??
            calls.map((call, index) => (
              <AgentCallExchange
                key={call.call_id}
                call={call}
                visibleName={visibleName}
                messageSource={messageSource}
                isFollowUp={index > 0}
              />
            ))}
        </div>
      </CollapsiblePanel>
    </Collapsible>
  )
}
