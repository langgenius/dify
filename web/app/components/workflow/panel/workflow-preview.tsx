import type { Shape } from '../store/workflow'
import type { HumanInputFormSubmitData } from '@/app/components/base/chat/chat/answer/human-input-content/type'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import copy from 'copy-to-clipboard'
import { useAtomValue } from 'jotai'
import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useStore as useReactFlowStore } from 'reactflow'
import ReasoningPanel from '@/app/components/base/chat/chat/answer/reasoning-panel'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import ResizeHandle from '@/app/components/base/resize-handle'
import { TestRunGuidanceCard } from '@/app/components/evaluation/test-run-guidance-card'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import { ENABLE_FEATURE_PREVIEW, ENABLE_HITL_IM } from '@/config'
import { submitHumanInputForm } from '@/service/workflow'
import { editorAppIdAtom, editorResourceAtom } from '../editor-resource/state'
import { usePreviewCallStatuses } from '../hooks/use-preview-call-statuses'
import { useWorkflowInteractions } from '../hooks/use-workflow-panel-interactions'
import { AgentInputTruncationCanvasScope } from '../run/agent-input-truncation-canvas-scope'
import { EmptyTracing } from '../run/empty-tracing'
import ResultPanel from '../run/result-panel'
import ResultText from '../run/result-text'
import TracingPanel from '../run/tracing-panel'
import { useStore } from '../store/workflow'
import { NodeRunningStatus, WorkflowRunningStatus } from '../types'
import { formatWorkflowRunIdentifier } from '../utils/common'
import { isTriggerWorkflow } from '../utils/workflow-entry'
import { useWorkflowGeneratorStore } from '../workflow-generator/store'
import HumanInputFilledFormList from './human-input-filled-form-list'
import HumanInputFormList from './human-input-form-list'
import InputsPanel from './inputs-panel'
import { getPreviewPanelMaxWidth } from './panel-width'
import TestConnections, { TestConnectionSetup } from './test-connections'
import { useTestConnections } from './test-connections/use-test-connections'

type WorkflowPreviewProps = {
  evaluationHref?: string
}
type WorkflowRunningData = Shape['workflowRunningData']

function resolveAutoTabForRunningData(workflowRunningData: WorkflowRunningData) {
  if (!workflowRunningData) return undefined
  const status = workflowRunningData.result.status
  if (
    (status === WorkflowRunningStatus.Succeeded || status === WorkflowRunningStatus.Failed) &&
    !workflowRunningData.resultText &&
    !workflowRunningData.result.files?.length
  )
    return 'DETAIL'
  if (status === WorkflowRunningStatus.Paused) return 'RESULT'
  return undefined
}

const WorkflowPreview = ({ evaluationHref }: WorkflowPreviewProps) => {
  const { t } = useTranslation(['common', 'runLog', 'workflow', 'agentV2', 'workflowGenerator'])
  const panelId = useId()
  const panelRef = useRef<HTMLDivElement>(null)
  const appId = useAtomValue(editorAppIdAtom)
  const connections = useTestConnections()
  const { handleCancelDebugAndPreviewPanel } = useWorkflowInteractions()
  const workflowRunningData = useStore((s) => s.workflowRunningData)
  const editorResource = useAtomValue(editorResourceAtom)
  const openGenerator = useWorkflowGeneratorStore((s) => s.openGenerator)
  const generatorMode = editorResource.kind === 'app' ? editorResource.mode : null
  const failedTrace =
    workflowRunningData?.result.status === WorkflowRunningStatus.Failed
      ? workflowRunningData.tracing?.find(
          (trace) =>
            trace.status === NodeRunningStatus.Failed &&
            /\bvariable(?:\s+key)?\b.+\b(?:not found|does not exist)\b/i.test(trace.error ?? ''),
        )
      : undefined
  const generatorModeLabel =
    generatorMode === 'workflow'
      ? t(($) => $['workflowGenerator.modes.workflow'], { ns: 'workflowGenerator' })
      : t(($) => $['workflowGenerator.modes.chatflow'], { ns: 'workflowGenerator' })
  const refineLabel = t(($) => $['workflowGenerator.refineTitle'], {
    ns: 'workflowGenerator',
    mode: generatorModeLabel,
  })
  usePreviewCallStatuses({
    appId,
    runId: workflowRunningData?.result.id,
    status: workflowRunningData?.result.status,
    tracing: workflowRunningData?.tracing,
  })
  const isRunActive =
    workflowRunningData?.result.status === WorkflowRunningStatus.Running ||
    workflowRunningData?.result.status === WorkflowRunningStatus.Paused
  const stopLabel =
    workflowRunningData?.result.status === WorkflowRunningStatus.Stopped
      ? t(($) => $['tracing.status.stopped'], { ns: 'workflow' })
      : workflowRunningData?.result.status === WorkflowRunningStatus.StopUnconfirmed
        ? t(($) => $['toolCalls.stopUnconfirmed'], { ns: 'agentV2' })
        : undefined
  const isListening = useStore((s) => s.isListening)
  const showInputsPanel = useStore((s) => s.showInputsPanel)
  const workflowCanvasWidth = useStore((s) => s.workflowCanvasWidth)
  const panelWidth = useStore((s) => s.previewPanelWidth)
  const setPreviewPanelWidth = useStore((s) => s.setPreviewPanelWidth)
  const hasSelectedNode = useReactFlowStore((s) => s.getNodes().some((node) => node.data.selected))
  const isTriggerMode = useReactFlowStore((s) => isTriggerWorkflow(s.getNodes()))
  // Evaluation rejects trigger-started workflows, so do not send them there.
  const evaluationGuidanceHref =
    !isTriggerMode && workflowRunningData?.result.status === WorkflowRunningStatus.Succeeded
      ? evaluationHref
      : undefined
  const maxPanelWidth = getPreviewPanelMaxWidth(workflowCanvasWidth, hasSelectedNode)
  const showDebugAndPreviewPanel = useStore((s) => s.showDebugAndPreviewPanel)
  const humanInputFormDataList = useStore((s) => s.workflowRunningData?.humanInputFormDataList)
  const humanInputFilledFormDataList = useStore(
    (s) => s.workflowRunningData?.humanInputFilledFormDataList,
  )
  const showInputTrigger = Boolean(showDebugAndPreviewPanel && showInputsPanel)
  const [currentTab, setCurrentTab] = useState<string>(() => {
    let initial = showInputsPanel ? 'INPUT' : 'TRACING'
    if (showInputTrigger) initial = 'INPUT'
    if (isListening) initial = 'DETAIL'
    return resolveAutoTabForRunningData(workflowRunningData) ?? initial
  })
  const [prevTabTriggers, setPrevTabTriggers] = useState({
    showInputTrigger,
    isListening,
    workflowRunningData,
  })

  if (
    prevTabTriggers.showInputTrigger !== showInputTrigger ||
    prevTabTriggers.isListening !== isListening ||
    !Object.is(prevTabTriggers.workflowRunningData, workflowRunningData)
  ) {
    let nextTab: string | undefined
    if (showInputTrigger && prevTabTriggers.showInputTrigger !== showInputTrigger) nextTab = 'INPUT'
    if (isListening && prevTabTriggers.isListening !== isListening) nextTab = 'DETAIL'
    if (!Object.is(prevTabTriggers.workflowRunningData, workflowRunningData))
      nextTab = resolveAutoTabForRunningData(workflowRunningData) ?? nextTab
    setPrevTabTriggers({ showInputTrigger, isListening, workflowRunningData })
    if (nextTab) setCurrentTab(nextTab)
  }

  const switchTab = (tab: string) => {
    setCurrentTab(tab)
  }

  const [isResizing, setIsResizing] = useState(false)

  const startResizing = (e: React.MouseEvent) => {
    e.preventDefault()
    setIsResizing(true)
  }

  const stopResizing = useCallback(() => {
    setIsResizing(false)
  }, [])

  const resize = useCallback(
    (e: MouseEvent) => {
      if (isResizing && panelRef.current) {
        const newWidth = panelRef.current.getBoundingClientRect().right - e.clientX
        if (newWidth >= 400 && newWidth <= maxPanelWidth) setPreviewPanelWidth(newWidth)
      }
    },
    [isResizing, maxPanelWidth, setPreviewPanelWidth],
  )

  useEffect(() => {
    window.addEventListener('mousemove', resize)
    window.addEventListener('mouseup', stopResizing)
    return () => {
      window.removeEventListener('mousemove', resize)
      window.removeEventListener('mouseup', stopResizing)
    }
  }, [resize, stopResizing])

  const handleSubmitHumanInputForm = async (
    formToken: string,
    formData: HumanInputFormSubmitData,
  ) => {
    const form = humanInputFormDataList?.find((item) => item.form_token === formToken)
    try {
      await submitHumanInputForm(formToken, formData, form?.form_version)
    } catch (error) {
      // HITL IM forms leave request failures unreported, as before.
      if (!ENABLE_HITL_IM) reportRequestError(error)
      throw error
    }
  }

  const handleOpenTracingTab = () => {
    setCurrentTab('TRACING')
  }

  return (
    <div
      ref={panelRef}
      id={panelId}
      className="relative flex h-full flex-col rounded-s-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-xl"
      style={{ width: `${panelWidth}px` }}
    >
      <ResizeHandle
        side="left"
        value={panelWidth}
        min={400}
        max={maxPanelWidth}
        controls={panelId}
        label={t(($) => $['singleRun.testRun'], { ns: 'workflow' })}
        onResize={setPreviewPanelWidth}
        className="absolute inset-s-0.75 top-1/2 bottom-0 z-50 h-6 w-0.75 cursor-col-resize bg-state-base-handle"
        onMouseDown={startResizing}
      />
      <div className="flex items-center justify-between p-4 pb-1 text-base font-semibold text-text-primary">
        {`Test Run${workflowRunningData ? formatWorkflowRunIdentifier(workflowRunningData.result.finished_at, workflowRunningData.result.status) : ''}`}
        <div className="flex items-center gap-1">
          {ENABLE_FEATURE_PREVIEW && appId && generatorMode && failedTrace ? (
            <Button
              onClick={() =>
                openGenerator({
                  intent: 'refine',
                  mode: generatorMode,
                  currentAppId: appId,
                  currentAppMode: generatorMode,
                  initialInstruction: `${refineLabel}: ${failedTrace.title} (${failedTrace.node_id}): ${(failedTrace.error ?? '').slice(0, 2000)}`,
                })
              }
            >
              {refineLabel}
            </Button>
          ) : null}
          <TestConnections
            connections={connections}
            isResponding={isRunActive}
            showTrigger={currentTab !== 'INPUT'}
          />
          <button
            type="button"
            aria-label={t(($) => $['operation.close'], { ns: 'common' })}
            className="border-none bg-transparent p-1 focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid"
            onClick={() => handleCancelDebugAndPreviewPanel()}
          >
            <span className="i-ri-close-line size-4 text-text-tertiary" aria-hidden="true" />
          </button>
        </div>
      </div>
      <div className="relative flex grow flex-col">
        <div className="flex shrink-0 items-center border-b-[0.5px] border-divider-subtle px-4">
          {showInputsPanel && (
            <button
              type="button"
              aria-pressed={currentTab === 'INPUT'}
              className={cn(
                'me-6 border-b-2 border-transparent py-3 text-[13px] leading-4.5 font-semibold text-text-tertiary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
                currentTab === 'INPUT' && 'border-[rgb(21,94,239)]! text-text-secondary',
              )}
              onClick={() => switchTab('INPUT')}
            >
              {t(($) => $.input, { ns: 'runLog' })}
            </button>
          )}
          <button
            type="button"
            aria-pressed={currentTab === 'RESULT'}
            disabled={!workflowRunningData}
            className={cn(
              'me-6 border-b-2 border-transparent py-3 text-[13px] leading-4.5 font-semibold text-text-tertiary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
              currentTab === 'RESULT' && 'border-[rgb(21,94,239)]! text-text-secondary',
              !workflowRunningData && 'cursor-not-allowed! opacity-30',
            )}
            onClick={() => switchTab('RESULT')}
          >
            {t(($) => $.result, { ns: 'runLog' })}
          </button>
          <button
            type="button"
            aria-pressed={currentTab === 'DETAIL'}
            disabled={!workflowRunningData}
            className={cn(
              'me-6 border-b-2 border-transparent py-3 text-[13px] leading-4.5 font-semibold text-text-tertiary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
              currentTab === 'DETAIL' && 'border-[rgb(21,94,239)]! text-text-secondary',
              !workflowRunningData && 'cursor-not-allowed! opacity-30',
            )}
            onClick={() => switchTab('DETAIL')}
          >
            {t(($) => $.detail, { ns: 'runLog' })}
          </button>
          <button
            type="button"
            aria-pressed={currentTab === 'TRACING'}
            disabled={!workflowRunningData}
            className={cn(
              'me-6 border-b-2 border-transparent py-3 text-[13px] leading-4.5 font-semibold text-text-tertiary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
              currentTab === 'TRACING' && 'border-[rgb(21,94,239)]! text-text-secondary',
              !workflowRunningData && 'cursor-not-allowed! opacity-30',
            )}
            onClick={() => switchTab('TRACING')}
          >
            {t(($) => $.tracing, { ns: 'runLog' })}
          </button>
        </div>
        <div
          className={cn(
            'h-0 grow overflow-y-auto rounded-b-2xl bg-components-panel-bg',
            (currentTab === 'RESULT' || currentTab === 'TRACING') && 'bg-background-section-burn!',
          )}
        >
          {currentTab === 'INPUT' && showInputsPanel && (
            <>
              {connections.nodes.length > 0 && (
                <div className="px-4 pt-4">
                  <TestConnectionSetup connections={connections} isResponding={isRunActive} />
                </div>
              )}
              <InputsPanel
                onRun={() => switchTab('RESULT')}
                beforeRun={
                  connections.nodes.length
                    ? () => connections.beforeRun({ openOnFailure: false })
                    : undefined
                }
                preparingRun={connections.checking}
                disabled={
                  connections.nodes.length > 0 &&
                  (connections.warningCount > 0 || connections.error || isRunActive)
                }
              />
            </>
          )}
          {(currentTab === 'RESULT' || currentTab === 'TRACING') && stopLabel && (
            <p
              role="status"
              className="px-4 pt-3 pb-1 system-sm-medium text-text-warning-secondary"
            >
              {stopLabel}
            </p>
          )}
          {currentTab === 'RESULT' && (
            <div className="p-2">
              {humanInputFormDataList && humanInputFormDataList.length > 0 && (
                <HumanInputFormList
                  humanInputFormDataList={humanInputFormDataList}
                  onHumanInputFormSubmit={handleSubmitHumanInputForm}
                />
              )}
              {humanInputFilledFormDataList && humanInputFilledFormDataList.length > 0 && (
                <HumanInputFilledFormList
                  humanInputFilledFormDataList={humanInputFilledFormDataList}
                />
              )}
              {workflowRunningData?.reasoningContent &&
                Object.values(workflowRunningData.reasoningContent).some(Boolean) && (
                  <ReasoningPanel
                    content={workflowRunningData.reasoningContent}
                    // freeze the timer once the answer starts streaming — reasoningFinished and status only flip at run end
                    done={
                      !!workflowRunningData?.resultText?.trim() ||
                      !!workflowRunningData?.reasoningFinished ||
                      workflowRunningData?.result?.status !== WorkflowRunningStatus.Running
                    }
                  />
                )}
              {(!stopLabel ||
                workflowRunningData?.resultText ||
                !!workflowRunningData?.result.files?.length) && (
                <ResultText
                  isRunning={
                    workflowRunningData?.result?.status === WorkflowRunningStatus.Running ||
                    !workflowRunningData?.result
                  }
                  isPaused={
                    workflowRunningData?.result?.status === WorkflowRunningStatus.Paused &&
                    !workflowRunningData?.result?.external_wait
                  }
                  isExternalWaiting={
                    workflowRunningData?.result?.status === WorkflowRunningStatus.Paused &&
                    workflowRunningData?.result?.external_wait
                  }
                  outputs={workflowRunningData?.resultText}
                  allFiles={workflowRunningData?.result?.files}
                  error={stopLabel ? undefined : workflowRunningData?.result?.error}
                  onClick={() => switchTab('DETAIL')}
                />
              )}
              {workflowRunningData?.result.status === WorkflowRunningStatus.Succeeded &&
                workflowRunningData?.resultText &&
                typeof workflowRunningData?.resultText === 'string' && (
                  <Button
                    className={cn('ms-4 mb-4')}
                    onClick={() => {
                      const content = workflowRunningData?.resultText
                      if (typeof content === 'string') copy(content)
                      else copy(JSON.stringify(content))
                      toast.success(t(($) => $['actionMsg.copySuccessfully'], { ns: 'common' }))
                    }}
                  >
                    <span className="i-ri-clipboard-line size-3.5" />
                    <div>{t(($) => $['operation.copy'], { ns: 'common' })}</div>
                  </Button>
                )}
              {evaluationGuidanceHref && (
                <TestRunGuidanceCard href={evaluationGuidanceHref} className="mx-4 mt-2 mb-4" />
              )}
            </div>
          )}
          {currentTab === 'DETAIL' && (
            <ResultPanel
              inputs={workflowRunningData?.result?.inputs}
              inputs_truncated={workflowRunningData?.result?.inputs_truncated}
              process_data={workflowRunningData?.result?.process_data}
              process_data_truncated={workflowRunningData?.result?.process_data_truncated}
              outputs={workflowRunningData?.result?.outputs}
              outputs_truncated={workflowRunningData?.result?.outputs_truncated}
              outputs_full_content={workflowRunningData?.result?.outputs_full_content}
              status={workflowRunningData?.result?.status || ''}
              workflowRunId={workflowRunningData?.result?.id}
              external_wait={workflowRunningData?.result?.external_wait}
              human_input_wait={workflowRunningData?.result?.human_input_wait}
              error={workflowRunningData?.result?.error}
              elapsed_time={workflowRunningData?.result?.elapsed_time}
              total_tokens={workflowRunningData?.result?.total_tokens}
              created_at={workflowRunningData?.result?.created_at}
              created_by={(workflowRunningData?.result?.created_by as any)?.name}
              steps={workflowRunningData?.result?.total_steps}
              exceptionCounts={workflowRunningData?.result?.exceptions_count}
              externalTrace={
                appId && workflowRunningData?.result?.id
                  ? { appId, kind: 'workflow', workflowRunId: workflowRunningData.result.id }
                  : undefined
              }
              onOpenTracingTab={handleOpenTracingTab}
            />
          )}
          {currentTab === 'DETAIL' && evaluationGuidanceHref && (
            <div className="px-4 pb-4">
              <TestRunGuidanceCard href={evaluationGuidanceHref} />
            </div>
          )}
          {currentTab === 'DETAIL' && !workflowRunningData?.result && (
            <div className="flex h-full items-center justify-center bg-components-panel-bg">
              <LoadingPlaceholder />
            </div>
          )}
          {currentTab === 'TRACING' && (
            <AgentInputTruncationCanvasScope>
              <TracingPanel
                key={workflowRunningData?.result.id}
                workflowDraftAppId={appId || undefined}
                externalTraceRun={
                  appId && workflowRunningData?.result?.id
                    ? { appId, workflowRunId: workflowRunningData.result.id }
                    : undefined
                }
                className="bg-background-section-burn"
                list={workflowRunningData?.tracing || []}
                workflowRun={
                  appId && workflowRunningData?.result.id
                    ? {
                        appId,
                        runId: workflowRunningData.result.id,
                        status: workflowRunningData.result.status,
                      }
                    : undefined
                }
              />
            </AgentInputTruncationCanvasScope>
          )}
          {currentTab === 'TRACING' && !workflowRunningData?.tracing?.length && (
            <div className="flex h-full items-center justify-center bg-background-section-burn!">
              <EmptyTracing status={workflowRunningData?.result?.status} />
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

export default WorkflowPreview
