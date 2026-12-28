import type { WorkflowProcess } from '@/app/components/base/chat/types'
import type { WorkflowRunDetailResponse } from '@/models/log'
import type { WorkflowRunOwner } from '@/service/log'
import type { NodeTracing } from '@/types/workflow'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { produce } from 'immer'
import { useCallback, useEffect, useEffectEvent, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { WorkflowRunningStatus } from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
import { fetchRunDetail, fetchTracingList, getRunOwnerId } from '@/service/log'
import { getErrorMessage } from '@/utils/error-message'
import { settleActiveTraces } from '@/utils/workflow-run-status'
import { getExternalAgentInvocationId } from '../nodes/agent-v2/execution'
import { useStore } from '../store/workflow'
import OutputPanel from './output-panel'
import ResultPanel from './result-panel'
import StatusPanel from './status'
import TracingPanel from './tracing-panel'

type RunProps = {
  appId?: string
  hideResult?: boolean
  subagentCalls?: 'published' | 'draft' | WorkflowProcess
  activeTab?: 'RESULT' | 'DETAIL' | 'TRACING'
  getResultCallback?: (result: WorkflowRunDetailResponse) => void
  // The run is loaded only when `runId` is set.
  runOwner: WorkflowRunOwner
  runId?: string
}
type RunTab = NonNullable<RunProps['activeTab']>
type RequestLifetime = {
  active: boolean
  detailRequest: number
  tracingRequest: number
  detailSettled: boolean
  tracingSettled: boolean
}

const RunPanel = ({
  appId,
  activeTab = 'RESULT',
  hideResult,
  subagentCalls,
  getResultCallback,
  runOwner,
  runId,
}: RunProps) => {
  const isListening = useStore((s) => s.isListening)
  const [currentTab, setCurrentTab] = useState<RunTab>(() => (isListening ? 'DETAIL' : activeTab))
  const [prevIsListening, setPrevIsListening] = useState(isListening)
  if (prevIsListening !== isListening) {
    setPrevIsListening(isListening)
    if (isListening) setCurrentTab('DETAIL')
  }

  return (
    <RunSession
      key={JSON.stringify([runOwner.kind, getRunOwnerId(runOwner), runId])}
      appId={appId}
      hideResult={hideResult}
      subagentCalls={subagentCalls}
      getResultCallback={getResultCallback}
      runOwner={runOwner}
      runId={runId}
      currentTab={currentTab}
      onTabChange={setCurrentTab}
      isListening={isListening}
    />
  )
}

type RunSessionProps = Omit<RunProps, 'activeTab'> & {
  currentTab: RunTab
  onTabChange: (tab: RunTab) => void
  isListening: boolean
}

function RunSession({
  appId,
  hideResult,
  subagentCalls,
  getResultCallback,
  runOwner,
  runId,
  currentTab,
  onTabChange,
  isListening,
}: RunSessionProps) {
  const { t } = useTranslation(['runLog'])
  const [loading, setLoading] = useState(true)
  const [runDetail, setRunDetail] = useState<WorkflowRunDetailResponse>()
  const [list, setList] = useState<NodeTracing[]>([])
  const preview = typeof subagentCalls === 'object' ? subagentCalls : undefined
  const status =
    runDetail?.status === 'running' &&
    (preview?.status === 'stopped' || preview?.status === 'stop_unconfirmed')
      ? preview.status
      : runDetail?.status
  const traces = useMemo(() => {
    if (status !== 'stopped' && status !== 'stop_unconfirmed') return list
    return produce(list, (draft) => settleActiveTraces(draft, status === 'stopped'))
  }, [list, status])
  const externalWait = traces.some(
    (execution) =>
      execution.status === 'paused' && Boolean(getExternalAgentInvocationId(execution)),
  )
  const humanInputWait = traces.some(
    (execution) => execution.status === 'paused' && execution.node_type === 'human-input',
  )
  const requestLifetimeRef = useRef<RequestLifetime | null>(null)

  const executor = useMemo(() => {
    if (runDetail?.created_by_role === 'account') return runDetail.created_by_account?.name || ''
    if (runDetail?.created_by_role === 'end_user')
      return runDetail.created_by_end_user?.session_id || ''
    return 'N/A'
  }, [runDetail])

  // RunSession is keyed by the owner and run; reconstruct the owner from primitive identity fields
  // so inline runOwner objects passed on parent rerenders do not invalidate active request lifetimes.
  const ownerKind = runOwner.kind
  const ownerId = getRunOwnerId(runOwner)
  const stableRunOwner = useMemo<WorkflowRunOwner>(() => {
    switch (ownerKind) {
      case 'app':
        return { kind: 'app', appId: ownerId }
      case 'knowledge-pipeline':
        return { kind: 'knowledge-pipeline', pipelineId: ownerId }
      case 'snippet':
        return { kind: 'snippet', snippetId: ownerId }
    }
  }, [ownerKind, ownerId])

  const runDetailRequest = useCallback(
    (
      lifetime: RequestLifetime,
      id: string,
      onDetail?: (result: WorkflowRunDetailResponse) => void,
    ) => {
      const request = ++lifetime.detailRequest
      return fetchRunDetail(stableRunOwner, id)
        .then((res) => {
          if (!lifetime.active || request !== lifetime.detailRequest) return
          setRunDetail(res)
          onDetail?.(res)
        })
        .catch((err: unknown) => {
          if (lifetime.active && request === lifetime.detailRequest)
            toast.error(getErrorMessage(err) ?? String(err))
        })
        .finally(() => {
          if (lifetime.active && request === lifetime.detailRequest) {
            lifetime.detailSettled = true
            if (lifetime.tracingSettled) setLoading(false)
          }
        })
    },
    [stableRunOwner],
  )

  const runTracingRequest = useCallback(
    (lifetime: RequestLifetime, id: string) => {
      const request = ++lifetime.tracingRequest
      return fetchTracingList(stableRunOwner, id)
        .then(({ data: nodeList }) => {
          if (lifetime.active && request === lifetime.tracingRequest) setList(nodeList)
        })
        .catch((err: unknown) => {
          if (lifetime.active && request === lifetime.tracingRequest)
            toast.error(getErrorMessage(err) ?? String(err))
        })
        .finally(() => {
          if (lifetime.active && request === lifetime.tracingRequest) {
            lifetime.tracingSettled = true
            if (lifetime.detailSettled) setLoading(false)
          }
        })
    },
    [stableRunOwner],
  )

  const notifyResult = useEffectEvent((result: WorkflowRunDetailResponse) => {
    getResultCallback?.(result)
  })

  const switchTab = (tab: RunTab) => {
    onTabChange(tab)
    const lifetime = requestLifetimeRef.current
    if (!lifetime?.active || !runId) return
    if (tab === 'RESULT') void runDetailRequest(lifetime, runId, getResultCallback)
    void runTracingRequest(lifetime, runId)
  }

  useEffect(() => {
    const lifetime: RequestLifetime = {
      active: true,
      detailRequest: 0,
      tracingRequest: 0,
      detailSettled: false,
      tracingSettled: false,
    }
    requestLifetimeRef.current = lifetime
    if (runId) {
      void runDetailRequest(lifetime, runId, notifyResult)
      void runTracingRequest(lifetime, runId)
    }
    return () => {
      lifetime.active = false
    }
  }, [runDetailRequest, runId, runTracingRequest])

  const [height, setHeight] = useState(0)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const panel = ref.current
    if (!panel) return
    const measure = () => setHeight(panel.clientHeight - 16 - 16 - 2 - 1)
    measure()
    const resizeObserver = new ResizeObserver(measure)
    resizeObserver.observe(panel)
    return () => resizeObserver.disconnect()
  }, [])

  return (
    <Tabs
      className="relative flex grow flex-col"
      value={currentTab}
      onValueChange={(value) => switchTab(value as RunTab)}
    >
      {/* tab */}
      <TabsList className="shrink-0 items-center gap-6 border-b-[0.5px] border-divider-subtle px-4">
        {!hideResult && (
          <TabsTab
            value="RESULT"
            className="py-3 system-sm-semibold-uppercase!"
            onClick={() => {
              if (currentTab === 'RESULT') switchTab('RESULT')
            }}
          >
            {t(($) => $.result, { ns: 'runLog' })}
          </TabsTab>
        )}
        <TabsTab
          value="DETAIL"
          className="py-3 system-sm-semibold-uppercase!"
          onClick={() => {
            if (currentTab === 'DETAIL') switchTab('DETAIL')
          }}
        >
          {t(($) => $.detail, { ns: 'runLog' })}
        </TabsTab>
        <TabsTab
          value="TRACING"
          className="py-3 system-sm-semibold-uppercase!"
          onClick={() => {
            if (currentTab === 'TRACING') switchTab('TRACING')
          }}
        >
          {t(($) => $.tracing, { ns: 'runLog' })}
        </TabsTab>
        <TabsIndicator />
      </TabsList>
      {/* panel detail */}
      <div
        ref={ref}
        className="relative h-0 grow overflow-y-auto rounded-b-xl bg-components-panel-bg"
      >
        {loading && (
          <div className="flex h-full items-center justify-center bg-components-panel-bg">
            <LoadingPlaceholder />
          </div>
        )}
        <TabsPanel value="RESULT">
          {!loading && runDetail && (
            <OutputPanel outputs={runDetail.outputs} error={runDetail.error} height={height} />
          )}
        </TabsPanel>
        <TabsPanel value="DETAIL">
          {!loading && runDetail && (
            <ResultPanel
              inputs={runDetail.inputs}
              inputs_truncated={runDetail.inputs_truncated}
              outputs={runDetail.outputs}
              outputs_truncated={runDetail.outputs_truncated}
              outputs_full_content={runDetail.outputs_full_content}
              status={status ?? runDetail.status}
              error={runDetail.error}
              elapsed_time={runDetail.elapsed_time}
              total_tokens={runDetail.total_tokens}
              created_at={runDetail.created_at}
              created_by={executor}
              steps={runDetail.total_steps}
              exceptionCounts={runDetail.exceptions_count}
              isListening={isListening}
              workflowRunId={runDetail.id}
              external_wait={externalWait}
              human_input_wait={humanInputWait}
              liveExternalWait={false}
              externalTrace={
                appId ? { appId, kind: 'workflow', workflowRunId: runDetail.id } : undefined
              }
              onOpenTracingTab={() => switchTab('TRACING')}
            />
          )}
          {!loading && !runDetail && isListening && (
            <StatusPanel status={WorkflowRunningStatus.Running} isListening={true} />
          )}
        </TabsPanel>
        <TabsPanel value="TRACING">
          {!loading && (
            <TracingPanel
              externalTraceRun={
                appId && runDetail ? { appId, workflowRunId: runDetail.id } : undefined
              }
              workflowLogRun={
                subagentCalls === 'published' &&
                runOwner.kind === 'app' &&
                runDetail &&
                runDetail.id === runId
                  ? { appId: runOwner.appId, workflowRunId: runDetail.id }
                  : undefined
              }
              key={runDetail?.id}
              className="bg-background-section-burn"
              list={traces}
              totalElapsedTime={runDetail?.elapsed_time}
              previewTracing={
                runOwner.kind === 'app' && runDetail?.id === runId ? preview?.tracing : undefined
              }
              workflowDraftAppId={
                subagentCalls === 'draft' &&
                runOwner.kind === 'app' &&
                runDetail?.version === 'draft'
                  ? runOwner.appId
                  : undefined
              }
              workflowRun={
                appId && runDetail
                  ? { appId, runId: runDetail.id, status: status ?? runDetail.status }
                  : undefined
              }
            />
          )}
        </TabsPanel>
      </div>
    </Tabs>
  )
}

export default RunPanel
