'use client'

import { cn } from '@langgenius/dify-ui/cn'
import * as React from 'react'
import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { useWorkflowRun } from '@/app/components/workflow/hooks/use-workflow-run'
import { useWorkflowStartRun } from '@/app/components/workflow/hooks/use-workflow-start-run'
import { TEST_RUN_MENU_HOTKEY } from '@/app/components/workflow/hotkeys'
import { ShortcutKbd } from '@/app/components/workflow/shortcuts/shortcut-kbd'
import { useStore } from '@/app/components/workflow/store/workflow'
import { WorkflowRunningStatus } from '@/app/components/workflow/types'
import { EVENT_WORKFLOW_STOP } from '@/app/components/workflow/variable-inspect/types'
import { useEventEmitterContextContext } from '@/context/event-emitter'

type RunModeProps = {
  text?: string
}

const RunMode = ({ text }: RunModeProps) => {
  const { t } = useTranslation(['snippet', 'workflow', 'workflowDebug'])
  const { handleWorkflowStartRunInWorkflow } = useWorkflowStartRun()
  const { handleStopRun } = useWorkflowRun()
  const workflowRunningData = useStore((s) => s.workflowRunningData)

  const isRunning = workflowRunningData?.result.status === WorkflowRunningStatus.Running

  const handleStop = useCallback(() => {
    handleStopRun(workflowRunningData?.task_id || '')
  }, [handleStopRun, workflowRunningData?.task_id])

  const { eventEmitter } = useEventEmitterContextContext()
  eventEmitter?.useSubscription((v) => {
    if (typeof v !== 'string' && v.type === EVENT_WORKFLOW_STOP) handleStop()
  })

  return (
    <div className="flex items-center gap-x-px">
      <button
        type="button"
        className={cn(
          'flex h-7 items-center gap-x-1 rounded-md px-1.5 system-xs-medium text-components-button-secondary-accent-text hover:bg-state-accent-hover',
          isRunning && 'cursor-not-allowed rounded-s-md bg-state-accent-hover',
        )}
        onClick={handleWorkflowStartRunInWorkflow}
        disabled={isRunning}
      >
        {isRunning ? (
          <>
            <span aria-hidden className="me-1 i-ri-loader-2-line size-4 animate-spin" />
            {t(($) => $['common.running'], { ns: 'workflow' })}
          </>
        ) : (
          <>
            <span aria-hidden className="me-1 i-ri-play-large-line size-4" />
            {text ?? t(($) => $['common.run'], { ns: 'workflow' })}
            <ShortcutKbd hotkey={TEST_RUN_MENU_HOTKEY} textColor="secondary" />
          </>
        )}
      </button>

      {isRunning && (
        <button
          type="button"
          aria-label={t(($) => $['debug.variableInspect.trigger.stop'], { ns: 'workflowDebug' })}
          className="flex size-7 items-center justify-center rounded-e-md bg-state-accent-active"
          onClick={handleStop}
        >
          <span aria-hidden className="i-ri-stop-circle-line size-4 text-text-accent" />
        </button>
      )}
    </div>
  )
}

export default React.memo(RunMode)
