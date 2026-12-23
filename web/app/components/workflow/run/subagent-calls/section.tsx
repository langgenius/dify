import type {
  CallLogSummary,
  ConsoleCallLogDetail,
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
import { getHttpErrorStatus } from '@/service/http-error'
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
import { useCallAgent, useCallDetail, useCallList } from './use-call-logs'

function CallStatus({ call, stopRequested }: { call: CallLogSummary; stopRequested?: boolean }) {
  const { t, i18n } = useTranslation(['workflow', 'agentV2', 'agentRoster', 'difyBuilder'])
  const status =
    stopRequested &&
    (call.status === 'queued' || call.status === 'dispatching' || call.status === 'running')
      ? 'stop_unconfirmed'
      : call.status
  const running = status === 'queued' || status === 'dispatching' || status === 'running'
  const iconStatus = running
    ? 'running'
    : status === 'succeeded' || status === 'failed'
      ? status
      : 'stopped'
  const labels = {
    authorization_required: () => t(($) => $['nodes.tool.authorizationRequired']),
    failed: () => t(($) => $['tracing.status.failed']),
    input_required: () =>
      t(($) => $['agentDetail.configure.answer.call.inputRequired'], { ns: 'agentV2' }),
    not_executed: () => t(($) => $['toolCallLimit.notExecuted'], { ns: 'agentV2' }),
    outcome_unknown: () => t(($) => $['testResult.executionUnknown'], { ns: 'difyBuilder' }),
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
  liveDetail,
  stopRequested,
  source,
  open,
  onOpenChange,
}: {
  call: CallLogSummary
  stopRequested?: boolean
  liveDetail?: ConsoleCallLogDetail
  source?: CallLogSource
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const { t } = useTranslation(['agentV2', 'agentRoster'])
  const kind = call.target_kind
  const agent = useCallAgent(call)
  const { detailPages, detail: response } = useCallDetail(source, call.call_id, open)
  const savedDetail =
    response?.call_id === call.call_id &&
    response.target_kind === kind &&
    response.target_id === call.target_id
      ? response
      : undefined
  const parentFallback = use(CallPanelFallbackContext)
  const detail = savedDetail ?? liveDetail
  const loadingDetail = detailPages.isPending || detailPages.isRefetching
  const checking = Boolean(source && loadingDetail && !detail)
  const fallback = parentFallback ?? (checking ? <CallLogLoading /> : null)
  const taskName =
    savedDetail?.task_name?.trim() || call.task_name?.trim() || liveDetail?.task_name?.trim()
  const agentName =
    kind === 'temporary'
      ? taskName
        ? t(($) => $['subagentCalls.temporaryAgentTask'], { taskName })
        : t(($) => $['agentDetail.configure.answer.call.temporaryAgent'])
      : agent?.name || t(($) => $['agentDetail.configure.callAgents.unknownAgent'])

  const icon =
    kind === 'temporary' ? (
      <span aria-hidden className="i-ri-robot-2-line size-5 shrink-0 text-text-tertiary" />
    ) : (
      <AppIcon
        icon={agent}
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
        <CallStatus call={savedDetail ?? call} stopRequested={stopRequested} />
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
  stopRequested,
}: {
  caller?: { title: string; icon: ReactNode }
  source?: CallLogSource
  liveCalls?: ConsoleCallLogDetail[]
  stopRequested?: boolean
}) {
  const { t } = useTranslation(['agentV2', 'agentRoster'])
  const [expandedCallId, setExpandedCallId] = useState<string>()
  const target = use(CallPanelTargetContext)
  const logs = useCallList(source)
  const nested = source?.kind === 'native'
  if ((nested || source?.kind === 'workflow') && logs.isError) {
    const status = getHttpErrorStatus(logs.error)
    if (status === 403 || status === 404 || status === 410) return null
  }
  if (source?.kind === 'workflow' && logs.isPending) return <CallLogLoading />
  if ((source?.kind === 'workflow' || nested) && logs.isError && !logs.data)
    return <CallLogLoadError onRetry={() => void logs.refetch()} />

  const liveById = new Map(liveCalls?.map((call) => [call.call_id, call]))
  const callsById = new Map<string, CallLogSummary>(liveById)
  for (const response of logs.data?.pages ?? []) {
    for (const call of response.page?.items ?? []) callsById.set(call.call_id, call)
  }
  if (!callsById.size) return null
  const count = `${callsById.size}${logs.hasNextPage ? '+' : ''}`

  const rows = (
    <>
      {[...callsById.values()].map((call) => (
        <SubagentCallRow
          key={JSON.stringify([call.call_id, call.target_kind, call.target_id])}
          call={call}
          source={source}
          liveDetail={liveById.get(call.call_id)}
          stopRequested={stopRequested}
          open={expandedCallId === call.call_id}
          onOpenChange={(open) => setExpandedCallId(open ? call.call_id : undefined)}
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

  if (target && caller && (source?.kind === 'workflow' || nested)) {
    return (
      <CallPanelEntry
        target={target}
        {...caller}
        className={cn(
          'w-full justify-start gap-1 text-start text-text-secondary',
          nested
            ? 'rounded-[10px] px-3 py-2 system-xs-semibold-uppercase'
            : 'rounded-lg bg-components-button-tertiary-bg py-1.5 ps-3 pe-2 system-sm-medium hover:bg-components-button-tertiary-bg-hover',
        )}
        trigger={
          <>
            {!nested && <span aria-hidden className="me-0.5 i-ri-node-tree size-4 shrink-0" />}
            {t(($) => $['subagentCalls.title'])}
            {nested ? (
              <span className="system-xs-regular text-text-tertiary">{count}</span>
            ) : (
              <Badge size="xs">{count}</Badge>
            )}
            <span
              aria-hidden
              className="ms-auto i-ri-arrow-right-line size-4 shrink-0 text-text-tertiary rtl:rotate-180"
            />
          </>
        }
      >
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
        <CollapsibleTrigger className="group/nested-calls flex w-full items-center gap-1 rounded-[10px] px-3 py-2 text-start system-xs-semibold-uppercase text-text-secondary hover:bg-state-base-hover focus-visible:-outline-offset-2">
          {t(($) => $['subagentCalls.title'])}
          <span className="system-xs-regular text-text-tertiary">{count}</span>
          <span
            aria-hidden
            className="ms-auto i-ri-arrow-right-line size-4 shrink-0 text-text-quaternary group-data-panel-open/nested-calls:i-ri-arrow-down-s-line"
          />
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
