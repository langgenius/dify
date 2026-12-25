import type {
  CallLogSummary,
  ConsoleCallLogDetail,
  PreviewCallStatus,
} from '@dify/contracts/api/console/apps/types.gen'
import type { ReactNode } from 'react'
import type { CallLogSource } from './use-call-logs'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { use, useState } from 'react'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { callIcon } from '@/app/components/base/chat/chat/answer/agent-call-presentation'
import { getHttpErrorStatus } from '@/service/http-error'
import { mergeCallStatus, normalizeId } from '../../hooks/preview-call-status'
import {
  tracingItemClassName,
  tracingItemHeaderClassName,
  TracingItemStatus,
  tracingItemTitleClassName,
} from '../tracing-item'
import { SubagentCallDetail } from './call-detail'
import { CallPanelFallbackContext, CallPanelTargetContext } from './context'
import { CallLogLoadError, CallLogLoading } from './load-state'
import { CallPanelEntry } from './navigation'
import { shouldShowCallRetry, useCallAgent, useCallDetail, useCallList } from './use-call-logs'

function CallStatus({
  call,
  stopRequested,
  preview,
}: {
  call: CallLogSummary
  stopRequested?: boolean
  preview: boolean
}) {
  const { t, i18n } = useTranslation(['workflow', 'agentV2', 'agentRoster'])
  const status =
    stopRequested &&
    (call.status === 'queued' ||
      call.status === 'dispatching' ||
      call.status === 'running' ||
      (preview && call.status === 'stopped' && !call.status_details.stop_confirmed_at))
      ? 'stop_unconfirmed'
      : call.status
  const running = status === 'dispatching' || status === 'running'
  const iconStatus = running
    ? 'running'
    : status === 'queued' || status === 'succeeded' || status === 'failed'
      ? status
      : 'stopped'
  const labels = {
    authorization_required: () => t(($) => $['nodes.tool.authorizationRequired']),
    failed: () => t(($) => $['tracing.status.failed']),
    input_required: () =>
      t(($) => $['agentDetail.configure.answer.call.inputRequired'], { ns: 'agentV2' }),
    not_executed: () => t(($) => $['toolCallLimit.notExecuted'], { ns: 'agentV2' }),
    outcome_unknown: () =>
      t(($) => $['agentDetail.configure.answer.call.outcomeUnknown'], { ns: 'agentV2' }),
    queued: () => t(($) => $['agentDetail.configure.answer.call.queued'], { ns: 'agentV2' }),
    stop_unconfirmed: () =>
      t(($) => $['agentDetail.configure.answer.call.stopUnconfirmed'], { ns: 'agentV2' }),
    stopped: () => t(($) => $['tracing.status.stopped']),
    succeeded: () => t(($) => $['tracing.status.succeeded']),
  }
  const label = running ? t(($) => $['common.running']) : labels[status]()
  const showLabel = status !== 'succeeded' && status !== 'failed'
  const elapsedMs = Date.parse(call.status_details.terminal_at ?? '') - Date.parse(call.created_at)
  const duration =
    status !== 'not_executed' && Number.isFinite(elapsedMs) && elapsedMs >= 0
      ? t(($) => $['external.overview.testRun.elapsedValue'], {
          ns: 'agentRoster',
          value: new Intl.NumberFormat(i18n.language, {
            minimumFractionDigits: 1,
            maximumFractionDigits: 1,
          }).format(elapsedMs / 1000),
        })
      : undefined

  return (
    <span className="ms-2 flex shrink-0 items-center gap-2 system-xs-regular text-text-tertiary">
      {(duration || showLabel) && (
        <span>{[duration, showLabel ? label : undefined].filter(Boolean).join(', ')}</span>
      )}
      <TracingItemStatus status={iconStatus} label={showLabel ? undefined : label} />
    </span>
  )
}

// Only keep the address of a mounted child panel through a recheck. A fresh
// opening, a denied request or a changed execution starts a new navigation path.
function ChildCalls({
  detail,
  callId,
  title,
  icon,
  checking,
}: {
  detail?: ConsoleCallLogDetail
  callId: string
  title: string
  icon: ReactNode
  checking: boolean
}) {
  const [previous, setPrevious] = useState(detail?.target_execution)
  const target = checking ? previous : detail?.target_execution
  if (target !== previous) setPrevious(target)
  if (!target) return null

  return (
    <SubagentCallsSection
      key={JSON.stringify([
        target.agent_id,
        target.conversation_id,
        target.message_id,
        target.execution_id,
      ])}
      caller={{ title, icon }}
      source={{ kind: 'native', params: { agent_id: target.agent_id, source_call_id: callId } }}
    />
  )
}

function SubagentCallRow({
  call,
  liveDetail: live,
  update,
  stopRequested,
  source,
  open,
  onOpenChange,
}: {
  call: CallLogSummary
  stopRequested?: boolean
  liveDetail?: ConsoleCallLogDetail
  update?: PreviewCallStatus
  source?: CallLogSource
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const { t } = useTranslation(['agentV2', 'agentRoster'])
  const kind = call.target_kind
  const liveDetail =
    live?.target_kind === kind && live.target_id === call.target_id ? live : undefined
  const { detailPages, detail: response } = useCallDetail(source, call.call_id, open)
  // A draft log read may finish after the stop check. Keep its authorized
  // content, but don't let a pending status replace a confirmed result.
  const savedDetail =
    response?.call_id === call.call_id &&
    response.target_kind === kind &&
    response.target_id === call.target_id
      ? mergeCallStatus(response, update)
      : undefined
  const parentFallback = use(CallPanelFallbackContext)
  const detail = savedDetail ?? liveDetail
  const displayedCall = savedDetail ?? mergeCallStatus(call, update)
  const forbidden =
    displayedCall.status === 'not_executed' && displayedCall.status_details.reason === 'forbidden'
  const hasSnapshot = kind === 'dify' && displayedCall.status !== 'not_executed'
  const targetName =
    hasSnapshot && (savedDetail?.target_name?.trim() || liveDetail?.target_name?.trim())
  const targetIcon = hasSnapshot
    ? ((savedDetail && callIcon(savedDetail)) ?? (liveDetail && callIcon(liveDetail)))
    : undefined
  const agent = useCallAgent(forbidden || (targetName && targetIcon) ? undefined : call)
  const loadingDetail = detailPages.isPending || detailPages.isRefetching
  const checking = Boolean(source && loadingDetail && !detail)
  const fallback = parentFallback ?? (checking ? <CallLogLoading /> : null)
  const taskName =
    savedDetail?.task_name?.trim() ||
    call.task_name?.trim() ||
    liveDetail?.task_name?.trim() ||
    savedDetail?.task_title?.trim() ||
    call.task_title?.trim() ||
    liveDetail?.task_title?.trim()
  const agentName =
    kind === 'temporary'
      ? taskName
        ? t(($) => $['subagentCalls.temporaryAgentTask'], { taskName })
        : t(($) => $['agentDetail.configure.answer.call.temporaryAgent'])
      : targetName || agent?.name || t(($) => $['agentDetail.configure.callAgents.unknownAgent'])

  const icon =
    kind === 'temporary' ? (
      <span aria-hidden className="i-ri-robot-2-line size-5 shrink-0 text-text-tertiary" />
    ) : (
      <AppIcon
        icon={targetIcon ?? agent}
        shape="circle"
        size="xs"
        className="size-5 shrink-0 text-sm"
        fallback={
          kind === 'external'
            ? { content: '🔗', background: 'var(--color-components-icon-bg-midnight-soft)' }
            : { content: '🤖', background: 'var(--color-components-icon-bg-violet-soft)' }
        }
      />
    )

  return (
    <Collapsible
      className={cn(tracingItemClassName, open && 'bg-components-panel-on-panel-item-bg-hover')}
      data-open={open ? '' : undefined}
      open={open}
      onOpenChange={onOpenChange}
    >
      <CollapsibleTrigger
        className={cn(tracingItemHeaderClassName, 'group/subagent-call gap-1 rounded-[10px]')}
      >
        <span
          aria-hidden
          className="i-ri-arrow-right-s-line size-4 shrink-0 text-text-quaternary group-data-panel-open/subagent-call:rotate-90"
        />
        <span className="flex min-w-0 grow items-center gap-1.5">
          {icon}
          <span
            className={cn(
              tracingItemTitleClassName,
              'grow-0',
              kind === 'temporary' && 'normal-case',
            )}
          >
            {agentName}
          </span>
          {kind === 'external' && (
            <Badge>
              <span className="uppercase">
                {t(($) => $['roster.nodeSelector.source.external'], { ns: 'agentRoster' })}
              </span>
            </Badge>
          )}
        </span>
        <CallStatus
          call={displayedCall}
          preview={!source || source.kind === 'draft'}
          stopRequested={stopRequested}
        />
      </CollapsibleTrigger>
      <CollapsiblePanel>
        <div className="flex flex-col gap-1 px-1 pb-1">
          {checking && <CallLogLoading />}
          <CallPanelFallbackContext value={fallback}>
            <ChildCalls
              callId={call.call_id}
              detail={detail}
              title={agentName}
              icon={icon}
              checking={checking}
            />
          </CallPanelFallbackContext>
          {detail && !parentFallback && (
            <SubagentCallDetail
              detail={detail}
              onLoadMoreMessages={
                detailPages.hasNextPage ? () => void detailPages.fetchNextPage() : undefined
              }
              isLoadingMoreMessages={detailPages.isFetchingNextPage}
            />
          )}
          {source && !loadingDetail && !detail && (
            <CallLogLoadError onRetry={() => void detailPages.refetch()} />
          )}
        </div>
      </CollapsiblePanel>
    </Collapsible>
  )
}

export function SubagentCallsSection({
  caller,
  source,
  liveCalls,
  previewStatuses,
  stopRequested,
}: {
  caller?: { title: string; icon: ReactNode }
  source?: CallLogSource
  liveCalls?: ConsoleCallLogDetail[]
  previewStatuses?: Record<string, PreviewCallStatus>
  stopRequested?: boolean
}) {
  const { t } = useTranslation(['agentV2', 'agentRoster'])
  const [expandedCallId, setExpandedCallId] = useState<string>()
  const target = use(CallPanelTargetContext)
  const logs = useCallList(source)
  const nested = source?.kind === 'native'
  const recorded = nested || source?.kind === 'workflow'
  if (recorded && logs.isError) {
    const status = getHttpErrorStatus(logs.error)
    if (status === 403 || status === 404 || status === 410) return null
  }
  if (!logs.data && !liveCalls?.length && (shouldShowCallRetry(logs) || (recorded && logs.isError)))
    return <CallLogLoadError loading={logs.isFetching} onRetry={() => void logs.refetch()} />
  if (source?.kind === 'workflow' && logs.isPending) return <CallLogLoading />

  // A live draft row gains its log source when the node finishes. Keep its open state.
  const callKey = !source || source.kind === 'draft' ? normalizeId : (id: string) => id
  const liveById = new Map(liveCalls?.map((call) => [callKey(call.call_id), call]))
  const callsById = new Map<string, CallLogSummary>(liveById)
  for (const response of logs.data?.pages ?? []) {
    for (const call of response.page?.items ?? []) callsById.set(callKey(call.call_id), call)
  }
  if (!callsById.size) return null
  const count = `${callsById.size}${logs.hasNextPage ? '+' : ''}`

  const rows = (
    <>
      {[...callsById].map(([id, call]) => (
        <SubagentCallRow
          key={JSON.stringify([id, call.target_kind, call.target_id])}
          call={call}
          source={source}
          liveDetail={liveById.get(id)}
          update={previewStatuses?.[id]}
          stopRequested={stopRequested}
          open={expandedCallId === id}
          onOpenChange={(open) => setExpandedCallId(open ? id : undefined)}
        />
      ))}
      {logs.hasNextPage && (
        <Button
          variant="ghost"
          size="sm"
          loading={logs.isFetchingNextPage}
          onClick={() => void logs.fetchNextPage()}
        >
          {t(($) => $['roster.loadMore'], { ns: 'agentRoster' })}
        </Button>
      )}
    </>
  )

  const entryClassName =
    'w-full justify-start ps-3 pe-2 text-start system-sm-medium text-text-secondary'
  const entry = (
    <>
      <span aria-hidden className="me-0.5 i-ri-node-tree size-4 shrink-0" />
      {t(($) => $['subagentCalls.title'])}
      <Badge size="xs">{count}</Badge>
      <span
        aria-hidden
        className="ms-auto i-ri-arrow-right-line size-4 shrink-0 text-text-tertiary group-data-panel-open/nested-calls:i-ri-arrow-down-s-line rtl:rotate-180"
      />
    </>
  )

  if (target && caller && (source?.kind === 'workflow' || nested)) {
    return (
      <CallPanelEntry target={target} {...caller} className={entryClassName} trigger={entry}>
        {rows}
      </CallPanelEntry>
    )
  }

  return (
    <Collapsible
      className={({ open }) =>
        cn(
          nested && 'rounded-[10px]',
          !nested &&
            open &&
            'rounded-xl border-[0.5px] border-components-panel-border-subtle bg-linear-to-r from-workflow-workflow-progress-bg-1 to-workflow-workflow-progress-bg-2',
        )
      }
    >
      {nested ? (
        <CollapsibleTrigger
          className="group/nested-calls"
          render={<Button variant="tertiary" className={entryClassName} />}
        >
          {entry}
        </CollapsibleTrigger>
      ) : (
        <CollapsibleTrigger
          className={({ open }) =>
            cn(
              'group/subagent-calls flex w-full items-center gap-1 rounded-lg text-start text-text-secondary',
              open
                ? 'px-2.5 pt-2 pb-1.5 system-xs-medium hover:bg-state-base-hover'
                : 'min-h-8 bg-components-button-tertiary-bg py-1.5 ps-3 pe-2 system-sm-medium hover:bg-components-button-tertiary-bg-hover',
            )
          }
        >
          <span
            aria-hidden
            className="me-0.5 i-ri-node-tree size-4 shrink-0 group-data-panel-open/subagent-calls:hidden"
          />
          {t(($) => $['subagentCalls.title'])}
          <span className="group-data-panel-open/subagent-calls:hidden">
            <Badge size="xs">{count}</Badge>
          </span>
          <span className="hidden system-xs-regular text-text-tertiary group-data-panel-open/subagent-calls:block">
            {count}
          </span>
          <span
            aria-hidden
            className="ms-auto i-ri-arrow-right-line size-4 shrink-0 text-text-tertiary group-data-panel-open/subagent-calls:hidden"
          />
          <span
            aria-hidden
            className="ms-auto i-ri-arrow-down-s-line hidden size-4 shrink-0 text-text-quaternary group-data-panel-open/subagent-calls:block"
          />
        </CollapsibleTrigger>
      )}
      <CollapsiblePanel>
        <div className="flex flex-col gap-1 px-1 pb-1">{rows}</div>
      </CollapsiblePanel>
    </Collapsible>
  )
}
