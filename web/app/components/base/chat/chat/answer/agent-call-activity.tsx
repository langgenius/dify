import type {
  CallLogMessage,
  ConsoleCallLogDetail,
  ConsoleCallLogFile,
} from '@dify/contracts/api/console/agent/types.gen'
import type { AppIconProps } from '@/app/components/base/app-icon'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { formatFileSize } from '@/utils/format'

type AgentCallActivityProps = {
  calls: ConsoleCallLogDetail[]
  name?: string
  icon?: AppIconProps['icon']
  responding?: boolean
}

function exchangeText(value: unknown) {
  if (value == null) return ''
  return typeof value === 'string' ? value : JSON.stringify(value, null, 2)
}

function readTextField(value: unknown, key: string) {
  if (!value || typeof value !== 'object' || !(key in value)) return undefined
  const field = (value as Record<string, unknown>)[key]
  return typeof field === 'string' ? field : undefined
}

function requestText(value: unknown, key: string) {
  const text = readTextField(value, key)
  return text !== undefined && Object.keys(value as object).length === 1
    ? text
    : exchangeText(value)
}

function getExchangeMessages(call: ConsoleCallLogDetail) {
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
    typeof call.output === 'string' &&
    call.output.trim() === last.payload.trim()
  )
    entries.pop()

  return entries
}

function AgentCallFiles({ files }: { files: ConsoleCallLogFile[] }) {
  const { t } = useTranslation(['common'])

  return (
    <ul className="flex flex-col gap-1">
      {files.map((file) => {
        const href = file.download_url || file.source_url
        return (
          <li
            key={file.reference}
            className="flex min-h-7 items-center gap-1 rounded-lg bg-background-default px-2 py-1 system-xs-regular text-text-secondary shadow-xs"
          >
            <span aria-hidden className="i-ri-file-text-line size-3.5 shrink-0" />
            <span className="min-w-0 flex-1 system-xs-medium wrap-break-word">{file.name}</span>
            {href ? (
              <a
                href={href}
                download={file.download_url ? file.name : undefined}
                target={file.download_url ? undefined : '_blank'}
                rel="noreferrer"
                aria-label={`${t(($) => $['operation.download'])} ${file.name}`}
                className="flex size-4 shrink-0 items-center justify-center rounded-sm text-text-tertiary outline-state-accent-solid hover:text-text-primary focus-visible:outline-2 focus-visible:outline-solid"
              >
                <span aria-hidden className="i-ri-download-line size-3.5" />
              </a>
            ) : (
              <span className="shrink-0 text-text-tertiary">{formatFileSize(file.size)}</span>
            )}
          </li>
        )
      })}
    </ul>
  )
}

function ExchangeText({
  text,
  label,
  className,
}: {
  text: string | undefined
  label?: string
  className?: string
}) {
  if (!text?.trim() && !label) return null

  return (
    <p
      className={cn(
        'system-xs-regular wrap-break-word whitespace-pre-wrap text-text-secondary',
        className,
      )}
    >
      {!!label && (
        <>
          <span className="system-xs-medium text-text-tertiary">{label}</span>
          {'  '}
        </>
      )}
      {!!text && <span>{text}</span>}
    </p>
  )
}

function AgentCallMessage({ message }: { message: CallLogMessage }) {
  const { t } = useTranslation(['agentV2', 'workflow'])
  if (message.role === 'parent') {
    return (
      <ExchangeText
        label={t(($) => $['agentDetail.configure.answer.call.followUp'])}
        text={requestText(message.payload, 'text')}
      />
    )
  }

  const label =
    message.type === 'authorization_required'
      ? t(($) => $['nodes.tool.authorizationRequired'], { ns: 'workflow' })
      : message.type === 'input_unavailable'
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

function AgentCallExchange({
  call,
  isFollowUp,
}: {
  call: ConsoleCallLogDetail
  isFollowUp: boolean
}) {
  const { t } = useTranslation(['agentV2', 'agentRoster'])
  const input = requestText(call.input, 'task')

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
          text={input}
        />
      )}
      {getExchangeMessages(call).map((message) => (
        <div
          key={message.sequence}
          className={cn(message.role === 'parent' && 'mt-1.5 border-t border-divider-subtle pt-2')}
        >
          <AgentCallMessage message={message} />
        </div>
      ))}
      <ExchangeText text={exchangeText(call.output)} />
      {!!call.files?.length && <AgentCallFiles files={call.files} />}
    </div>
  )
}

export function AgentCallActivity({ calls, name, icon, responding }: AgentCallActivityProps) {
  const { t } = useTranslation(['agentV2', 'agentRoster', 'workflow', 'difyBuilder'])
  const firstCall = calls[0]
  const latestCall = calls.at(-1)

  if (!firstCall || !latestCall) return null

  const isTemporary = firstCall.target_kind === 'temporary'
  const isExternal = firstCall.target_kind === 'external'
  const displayName = isTemporary
    ? t(($) => $['agentDetail.configure.answer.call.temporaryAgent'])
    : name || t(($) => $['agentDetail.configure.callAgents.unknownAgent'])
  const status = latestCall.status
  const isRunning = status === 'queued' || status === 'dispatching' || status === 'running'
  const runningLabel = () => t(($) => $['common.running'], { ns: 'workflow' })
  const statusLabels = {
    authorization_required: () =>
      t(($) => $['nodes.tool.authorizationRequired'], { ns: 'workflow' }),
    failed: () => t(($) => $['tracing.status.failed'], { ns: 'workflow' }),
    input_required: () => t(($) => $['agentDetail.configure.answer.call.inputRequired']),
    not_executed: () => t(($) => $['toolCallLimit.notExecuted']),
    outcome_unknown: () => t(($) => $['testResult.executionUnknown'], { ns: 'difyBuilder' }),
    stop_unconfirmed: () => t(($) => $['agentDetail.configure.answer.call.stopUnconfirmed']),
    stopped: () => t(($) => $['tracing.status.stopped'], { ns: 'workflow' }),
    dispatching: runningLabel,
    queued: runningLabel,
    running: runningLabel,
    succeeded: undefined,
  } satisfies Record<ConsoleCallLogDetail['status'], (() => string) | undefined>
  const statusLabel = responding ? statusLabels[status]?.() : undefined

  return (
    <Collapsible className="w-full items-start gap-1">
      <CollapsibleTrigger className="group/agent-call flex min-h-6 max-w-full items-center rounded-md px-1 text-start system-xs-medium text-text-tertiary select-none hover:bg-state-base-hover hover:text-text-primary focus-visible:bg-state-base-hover">
        <span className="flex min-w-0 items-center gap-2">
          <span className="flex min-w-0 items-center gap-1">
            {isTemporary ? (
              <span aria-hidden className="i-ri-robot-2-line size-4 shrink-0" />
            ) : (
              <AppIcon
                icon={icon}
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
            {!name && <span className="sr-only">{firstCall.target_id}</span>}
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
          {calls.map((call, index) => (
            <AgentCallExchange key={call.call_id} call={call} isFollowUp={index > 0} />
          ))}
        </div>
      </CollapsiblePanel>
    </Collapsible>
  )
}
