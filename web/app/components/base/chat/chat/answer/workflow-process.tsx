import type { ChatItem, WorkflowProcess } from '../../types'
import { Alert, AlertTitle } from '@langgenius/dify-ui/alert'
import { cn } from '@langgenius/dify-ui/cn'
import { useStore as useAtomStore } from 'jotai'
import { lazy, Suspense, use, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { editorAppIdAtom } from '@/app/components/workflow/editor-resource/state'
import { isExternalWaitOnly } from '@/app/components/workflow/nodes/agent-v2/execution'
import { localizeKnowledgeRetrievalV2Error } from '@/app/components/workflow/nodes/knowledge-retrieval-v2/error-message'
import { WorkflowPauseReasonsContext } from '@/app/components/workflow/run/pause-reasons-context'
import { WorkflowContext } from '@/app/components/workflow/store/workflow'
import { WorkflowRunningStatus } from '@/app/components/workflow/types'

// Only an expanded process needs it, and it imports ReactFlow.
const TracingPanel = lazy(() => import('@/app/components/workflow/run/tracing-panel'))

type WorkflowProcessProps = {
  data: WorkflowProcess
  item?: ChatItem
  expand?: boolean
  hideInfo?: boolean
  hideProcessDetail?: boolean
  readonly?: boolean
}
const noActivePauseReasons: NonNullable<WorkflowProcess['pauseReasons']> = []
const WorkflowProcessItem = ({
  data,
  item,
  expand = false,
  hideInfo = false,
  hideProcessDetail = false,
  readonly = false,
}: WorkflowProcessProps) => {
  const { t } = useTranslation(['workflow', 'agentV2'])
  const workflowStore = use(WorkflowContext)
  const atomStore = useAtomStore()
  const appId = workflowStore ? atomStore.get(editorAppIdAtom) : undefined
  const [collapse, setCollapse] = useState(!expand)
  const [prevExpand, setPrevExpand] = useState(expand)
  if (prevExpand !== expand) {
    setPrevExpand(expand)
    setCollapse(!expand)
  }
  const running =
    data.status === WorkflowRunningStatus.Running ||
    (data.status === WorkflowRunningStatus.Paused && isExternalWaitOnly(data.pauseReasons))
  const succeeded = data.status === WorkflowRunningStatus.Succeeded
  const failed = data.status === WorkflowRunningStatus.Failed
  const stopLabel =
    data.status === WorkflowRunningStatus.Stopped
      ? t(($) => $['tracing.status.stopped'], { ns: 'workflow' })
      : data.status === WorkflowRunningStatus.StopUnconfirmed
        ? t(($) => $['toolCalls.stopUnconfirmed'], { ns: 'agentV2' })
        : undefined
  const paused = data.status === WorkflowRunningStatus.Paused && !running
  const latestNode = data.tracing[data.tracing.length - 1]
  const localizeError = (error?: string) =>
    localizeKnowledgeRetrievalV2Error(error, (key) => t(($) => $[key], { ns: 'workflow' }))
  const localizedError = localizeError(data.error)
  const localizedLatestNodeError = localizeError(latestNode?.error)
  const fallbackTitle = t(($) => $['common.workflowProcess'], { ns: 'workflow' })
  const statusLabel = running
    ? t(($) => $['common.workflowProcessRunning'], { ns: 'workflow' })
    : succeeded
      ? t(($) => $['common.workflowProcessSucceeded'], { ns: 'workflow' })
      : failed
        ? t(($) => $['common.workflowProcessFailed'], { ns: 'workflow' })
        : paused
          ? t(($) => $['common.workflowProcessPaused'], { ns: 'workflow' })
          : undefined
  const collapsedTitle = failed
    ? localizedError || localizedLatestNodeError || latestNode?.title || fallbackTitle
    : latestNode?.title || fallbackTitle

  if (readonly)
    return stopLabel ? (
      <span className="system-xs-medium text-text-secondary">{stopLabel}</span>
    ) : null

  return (
    <div
      className={cn(
        '-mx-1 rounded-xl px-2.5',
        collapse
          ? 'border-s-[0.25px] border-components-panel-border py-1.75'
          : 'border-[0.5px] border-components-panel-border-subtle px-1 pt-1.75 pb-1',
        running && !collapse && 'bg-background-section-burn',
        succeeded && !collapse && 'bg-state-success-hover',
        failed && !collapse && 'bg-state-destructive-hover',
        paused && !collapse && 'bg-state-warning-hover',
        collapse && !failed && !paused && 'bg-workflow-process-bg',
        collapse && paused && 'bg-workflow-process-paused-bg',
        collapse && failed && 'bg-(--color-workflow-process-failed-bg)',
      )}
      data-testid="workflow-process-item"
    >
      <button
        type="button"
        className={cn(
          'flex w-full items-center border-0 bg-transparent p-0 text-start',
          !collapse && 'px-1.5',
        )}
        aria-expanded={!collapse}
        onClick={() => setCollapse(!collapse)}
      >
        {running && (
          <span
            role="img"
            aria-label={statusLabel}
            className="me-1 i-ri-loader-2-line size-3.5 shrink-0 animate-spin text-text-tertiary"
          />
        )}
        {succeeded && (
          <span
            role="img"
            aria-label={statusLabel}
            className="me-1 i-custom-vender-solid-general-check-circle size-3.5 shrink-0 text-text-success"
          />
        )}
        {stopLabel && (
          <span
            role="img"
            aria-label={stopLabel}
            className="me-1 i-ri-stop-circle-line size-3.5 shrink-0 text-text-tertiary"
          />
        )}
        {failed && (
          <span
            role="img"
            aria-label={statusLabel}
            className="me-1 i-ri-error-warning-fill size-3.5 shrink-0 text-text-destructive"
          />
        )}
        {paused && (
          <span
            role="img"
            aria-label={statusLabel}
            className="me-1 i-ri-pause-circle-fill size-3.5 shrink-0 text-text-warning-secondary"
          />
        )}
        <div
          className={cn(
            'min-w-0 grow truncate system-xs-medium',
            collapse && failed && data.error ? 'text-text-destructive' : 'text-text-secondary',
          )}
        >
          {!collapse ? fallbackTitle : collapsedTitle}
          {stopLabel && <span className="ms-1 text-text-tertiary">{stopLabel}</span>}
        </div>
        <span
          aria-hidden
          className={cn(
            'ms-1 i-ri-arrow-right-s-line size-4 shrink-0 text-text-tertiary',
            !collapse && 'rotate-90',
          )}
        />
      </button>
      {!collapse && (
        <div className="mt-1.5">
          {failed && data.error && (
            <Alert type="error" className="mb-1.5">
              <AlertTitle>{localizedError}</AlertTitle>
            </Alert>
          )}
          {data.tracing.length > 0 && (
            <WorkflowPauseReasonsContext
              value={running || paused ? data.pauseReasons : noActivePauseReasons}
            >
              <Suspense key={item?.workflow_run_id} fallback={null}>
                <TracingPanel
                  list={data.tracing}
                  previewTracing={appId ? data.tracing : undefined}
                  workflowRun={
                    appId && item?.workflow_run_id
                      ? { appId, runId: item.workflow_run_id, status: data.status }
                      : undefined
                  }
                  hideNodeInfo={hideInfo}
                  hideNodeProcessDetail={hideProcessDetail}
                />
              </Suspense>
            </WorkflowPauseReasonsContext>
          )}
        </div>
      )}
    </div>
  )
}

export default WorkflowProcessItem
