import type { CallLogSummary } from '@dify/contracts/api/console/apps/types.gen'
import type { Ref } from 'react'
import type { WorkflowLogRun } from './context'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { skipToken, useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { consoleQuery } from '@/service/console'
import {
  tracingItemClassName,
  tracingItemHeaderClassName,
  TracingItemStatus,
  tracingItemTitleClassName,
} from '../tracing-item'
import { SubagentCallDetail } from './call-detail'

const workflowNodeCallLogs =
  consoleQuery.apps.byAppId.workflowAppLogs.byWorkflowRunId.nodeExecutions.byNodeExecutionId
    .agentCalls.get

type CallLogParams = {
  app_id: string
  workflow_run_id: string
  node_execution_id: string
}

function CallLogLoadError({ onRetry }: { onRetry: () => void }) {
  const { t } = useTranslation(['agentV2', 'common'])

  return (
    <div className="flex items-center justify-between gap-2 px-3 py-1 system-xs-regular text-text-tertiary">
      <span role="status">{t(($) => $['agentDetail.logs.loadFailed'])}</span>
      <Button variant="ghost" size="small" onClick={onRetry}>
        {t(($) => $['operation.retry'], { ns: 'common' })}
      </Button>
    </div>
  )
}

function CallStatus({ call }: { call: CallLogSummary }) {
  const { t, i18n } = useTranslation(['workflow', 'agentV2', 'agentRoster', 'difyBuilder'])
  const { status } = call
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

function SubagentCallRow({
  call,
  params,
  open,
  onOpenChange,
  onOpenPreviousCall,
  triggerRef,
}: {
  call: CallLogSummary
  params: CallLogParams
  open: boolean
  onOpenChange: (open: boolean) => void
  onOpenPreviousCall?: (callId: string) => void
  triggerRef: Ref<HTMLButtonElement>
}) {
  const { t } = useTranslation(['agentV2', 'agentRoster'])
  const { target_id: agentId, target_kind: kind } = call
  const { data: nativeAgent } = useQuery(
    consoleQuery.agent.byAgentId.get.queryOptions({
      input: kind === 'dify' ? { params: { agent_id: agentId } } : skipToken,
      meta: { errorToast: false },
      retry: false,
    }),
  )
  const { data: externalAgent } = useQuery(
    consoleQuery.externalAgents.byAgentId.get.queryOptions({
      input: kind === 'external' ? { params: { agent_id: agentId } } : skipToken,
      select: ({ asset }) => asset,
      meta: { errorToast: false },
      retry: false,
    }),
  )
  const detailPages = useInfiniteQuery(
    workflowNodeCallLogs.infiniteOptions({
      input: (afterSequence: number | null) => ({
        params,
        query: {
          call_id: call.call_id,
          ...(afterSequence === null ? {} : { after_sequence: afterSequence }),
        },
      }),
      initialPageParam: null as number | null,
      getNextPageParam: (response) =>
        response.detail?.has_more ? response.detail.next_sequence : undefined,
      enabled: open,
      meta: { errorToast: false },
    }),
  )
  const latestDetail = detailPages.data?.pages.at(-1)?.detail
  const detail = latestDetail && {
    ...latestDetail,
    messages: detailPages.data?.pages.flatMap((page) => page.detail?.messages ?? []),
  }
  const agent = nativeAgent ?? externalAgent
  const agentName =
    kind === 'temporary'
      ? t(($) => $['agentDetail.configure.answer.call.temporaryAgent'])
      : agent?.name || t(($) => $['agentDetail.configure.callAgents.unknownAgent'])

  return (
    <Collapsible
      className={cn(tracingItemClassName, open && 'bg-components-panel-on-panel-item-bg-hover')}
      data-open={open ? '' : undefined}
      open={open}
      onOpenChange={onOpenChange}
    >
      <CollapsibleTrigger
        ref={triggerRef}
        className={cn(tracingItemHeaderClassName, 'group/subagent-call gap-1 rounded-[10px]')}
      >
        <span
          aria-hidden
          className="i-ri-arrow-right-s-line size-4 shrink-0 text-text-quaternary group-data-panel-open/subagent-call:rotate-90"
        />
        <span className="flex min-w-0 grow items-center gap-1.5">
          {kind === 'temporary' ? (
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
          )}
          <span className={cn(tracingItemTitleClassName, 'grow-0')}>{agentName}</span>
          {kind === 'external' && (
            <Badge>
              <span className="uppercase">
                {t(($) => $['roster.nodeSelector.source.external'], { ns: 'agentRoster' })}
              </span>
            </Badge>
          )}
        </span>
        <CallStatus call={detail ?? call} />
      </CollapsibleTrigger>
      <CollapsiblePanel>
        <div>
          {detailPages.isPending && <CallLogLoading />}
          {detail && (
            <SubagentCallDetail
              detail={detail}
              onOpenPreviousCall={onOpenPreviousCall}
              onLoadMoreMessages={
                detailPages.hasNextPage ? () => void detailPages.fetchNextPage() : undefined
              }
              isLoadingMoreMessages={detailPages.isFetchingNextPage}
            />
          )}
          {!detailPages.isPending && !detail && (
            <CallLogLoadError onRetry={() => void detailPages.refetch()} />
          )}
        </div>
      </CollapsiblePanel>
    </Collapsible>
  )
}

function CallLogLoading() {
  const { t } = useTranslation(['common'])

  return (
    <div
      role="status"
      className="flex h-8 items-center gap-1.5 px-3 system-xs-regular text-text-tertiary"
    >
      <span
        aria-hidden
        className="i-ri-loader-2-line size-3.5 animate-spin motion-reduce:animate-none"
      />
      {t(($) => $.loading)}
    </div>
  )
}

export function SubagentCallsSection({
  appId,
  workflowRunId,
  nodeExecutionId,
}: WorkflowLogRun & { nodeExecutionId: string }) {
  const { t } = useTranslation(['agentV2', 'agentRoster'])
  const [expandedCallId, setExpandedCallId] = useState<string>()
  const callTriggersRef = useRef(new Map<string, HTMLButtonElement>())
  const params = {
    app_id: appId,
    workflow_run_id: workflowRunId,
    node_execution_id: nodeExecutionId,
  }
  const logs = useInfiniteQuery(
    workflowNodeCallLogs.infiniteOptions({
      input: (afterCallId: string | null) => ({
        params,
        query: {
          historical: false,
          limit: 100,
          ...(afterCallId ? { after_call_id: afterCallId } : {}),
        },
      }),
      initialPageParam: null as string | null,
      getNextPageParam: (response) => response.page?.next_call_id ?? undefined,
      meta: { errorToast: false },
    }),
  )
  if (logs.isPending) return <CallLogLoading />
  if (!logs.data) return <CallLogLoadError onRetry={() => void logs.refetch()} />

  const calls = logs.data.pages.flatMap((response) => response.page?.items ?? [])
  if (!calls.length) return null
  const availableCallIds = new Set(calls.map((call) => call.call_id))
  const count = `${calls.length}${logs.hasNextPage ? '+' : ''}`

  return (
    <Collapsible
      className={({ open }) =>
        cn(
          open &&
            'rounded-xl border-[0.5px] border-components-panel-border-subtle bg-linear-to-r from-workflow-workflow-progress-bg-1 to-workflow-workflow-progress-bg-2',
        )
      }
    >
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
      <CollapsiblePanel>
        <div className="flex flex-col gap-1 px-1 pb-1">
          {calls.map((call) => (
            <SubagentCallRow
              key={call.call_id}
              call={call}
              params={params}
              open={expandedCallId === call.call_id}
              triggerRef={(element) => {
                if (element) callTriggersRef.current.set(call.call_id, element)
                else callTriggersRef.current.delete(call.call_id)
              }}
              onOpenChange={(open) => setExpandedCallId(open ? call.call_id : undefined)}
              onOpenPreviousCall={
                call.previous_call_id && availableCallIds.has(call.previous_call_id)
                  ? (callId) => {
                      setExpandedCallId(callId)
                      callTriggersRef.current.get(callId)?.focus()
                    }
                  : undefined
              }
            />
          ))}
          {logs.hasNextPage && (
            <Button
              variant="ghost"
              size="small"
              loading={logs.isFetchingNextPage}
              onClick={() => void logs.fetchNextPage()}
            >
              {t(($) => $['roster.loadMore'], { ns: 'agentRoster' })}
            </Button>
          )}
        </div>
      </CollapsiblePanel>
    </Collapsible>
  )
}
