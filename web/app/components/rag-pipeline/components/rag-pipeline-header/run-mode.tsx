import { cn } from '@langgenius/dify-ui/cn'
import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
import { useFormatForDisplay, useHotkey } from '@tanstack/react-hotkeys'
import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { useHooksStore } from '@/app/components/workflow/hooks-store/store'
import { useWorkflowRun } from '@/app/components/workflow/hooks/use-workflow-run'
import { useWorkflowStartRun } from '@/app/components/workflow/hooks/use-workflow-start-run'
import { useStore, useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { WorkflowRunningStatus } from '@/app/components/workflow/types'
import { EVENT_WORKFLOW_STOP } from '@/app/components/workflow/variable-inspect/types'
import { useEventEmitterContextContext } from '@/context/event-emitter'
import { RAG_PIPELINE_RUN_HOTKEY } from './hotkeys'

type RunModeProps = {
  text?: string
}

export function RunMode({ text }: RunModeProps) {
  const formatForDisplay = useFormatForDisplay()
  const { t } = useTranslation(['common', 'pipeline', 'workflowDebug'])
  const { handleWorkflowStartRunInWorkflow } = useWorkflowStartRun()
  const { handleStopRun } = useWorkflowRun()
  const workflowStore = useWorkflowStore()
  const workflowRunningData = useStore((s) => s.workflowRunningData)
  const isPreparingDataSource = useStore((s) => s.isPreparingDataSource)
  const canRun = useHooksStore((s) => s.accessControl.canRun)

  const isRunning = workflowRunningData?.result.status === WorkflowRunningStatus.Running
  const isDisabled = isPreparingDataSource || isRunning || !canRun

  const handleStop = useCallback(() => {
    handleStopRun(workflowRunningData?.task_id || '')
  }, [handleStopRun, workflowRunningData?.task_id])

  const handleCancelPreparingDataSource = useCallback(() => {
    const { setIsPreparingDataSource, setShowDebugAndPreviewPanel } = workflowStore.getState()
    setIsPreparingDataSource?.(false)
    setShowDebugAndPreviewPanel(false)
  }, [workflowStore])

  const { eventEmitter } = useEventEmitterContextContext()
  eventEmitter?.useSubscription((v: any) => {
    if (v.type === EVENT_WORKFLOW_STOP) handleStop()
  })

  function handleRun() {
    if (isDisabled) return
    handleWorkflowStartRunInWorkflow()
  }

  useHotkey(
    RAG_PIPELINE_RUN_HOTKEY,
    (event) => {
      if (event.defaultPrevented) return
      event.preventDefault()
      event.stopPropagation()
      if (event.repeat) return
      handleRun()
    },
    {
      stopPropagation: false,
      enabled: !isDisabled,
      ignoreInputs: true,
      preventDefault: false,
    },
  )

  if (!canRun) return null

  return (
    <div className="nokey flex items-center gap-x-px">
      <button
        type="button"
        className={cn(
          'flex h-7 items-center gap-x-1 px-1.5 system-xs-medium text-text-accent hover:bg-state-accent-hover',
          isDisabled && 'cursor-not-allowed bg-state-accent-hover',
          isDisabled ? 'rounded-s-md' : 'rounded-md',
        )}
        onClick={handleRun}
        disabled={isDisabled}
      >
        {!isDisabled && (
          <>
            <span aria-hidden="true" className="me-1 i-ri-play-large-line size-4" />
            {workflowRunningData
              ? t(($) => $['common.reRun'], { ns: 'pipeline' })
              : (text ?? t(($) => $['common.testRun'], { ns: 'pipeline' }))}
          </>
        )}
        {isRunning && (
          <>
            <span aria-hidden="true" className="me-1 i-ri-loader-2-line size-4 animate-spin" />
            {t(($) => $['common.processing'], { ns: 'pipeline' })}
          </>
        )}
        {isPreparingDataSource && (
          <>
            <span aria-hidden="true" className="me-1 i-ri-database-2-line size-4" />
            {t(($) => $['common.preparingDataSource'], { ns: 'pipeline' })}
          </>
        )}
        {!isDisabled && (
          <KbdGroup>
            {formatForDisplay(RAG_PIPELINE_RUN_HOTKEY, { parts: true }).map((key) => (
              <Kbd key={key}>{key}</Kbd>
            ))}
          </KbdGroup>
        )}
      </button>
      {isRunning && (
        <button
          type="button"
          className={cn(
            'flex size-7 items-center justify-center rounded-e-md bg-state-accent-active focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          )}
          aria-label={t(($) => $['debug.variableInspect.trigger.stop'], { ns: 'workflowDebug' })}
          onClick={handleStop}
        >
          <span
            aria-hidden="true"
            className="i-custom-vender-line-mediaAndDevices-stop-circle size-4 text-text-accent"
          />
        </button>
      )}
      {isPreparingDataSource && (
        <button
          type="button"
          className={cn(
            'flex size-7 items-center justify-center rounded-e-md bg-state-accent-active focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          )}
          aria-label={t(($) => $['operation.cancel'], { ns: 'common' })}
          onClick={handleCancelPreparingDataSource}
        >
          <span aria-hidden="true" className="i-ri-close-line size-4 text-text-accent" />
        </button>
      )}
    </div>
  )
}
