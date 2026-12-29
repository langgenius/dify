import type { TestRunMenuRef, TriggerOption } from './test-run-menu.types'
import type { EventEmitterValue } from '@/context/event-emitter'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useHotkey } from '@tanstack/react-hotkeys'
import { useId, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import { useHooksStore } from '@/app/components/workflow/hooks-store/store'
import { ShortcutKbd } from '@/app/components/workflow/shortcuts/shortcut-kbd'
import { useStore, useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { WorkflowRunningStatus } from '@/app/components/workflow/types'
import { EVENT_WORKFLOW_STOP } from '@/app/components/workflow/variable-inspect/types'
import { useEventEmitterSubscription } from '@/context/event-emitter'
import { useWorkflowRunValidation } from '../hooks/use-checklist'
import { useDynamicTestRunOptions } from '../hooks/use-dynamic-test-run-options'
import { useWorkflowRun } from '../hooks/use-workflow-run'
import { useWorkflowStartRun } from '../hooks/use-workflow-start-run'
import { TEST_RUN_MENU_HOTKEY } from '../hotkeys'
import TestRunMenu from './test-run-menu'
import { TriggerType } from './test-run-menu.types'

type RunModeProps = {
  text?: string
  disabled?: boolean
}

const isWorkflowStopEvent = (value: EventEmitterValue) =>
  typeof value !== 'string' && value.type === EVENT_WORKFLOW_STOP

const RunMode = ({ text, disabled = false }: RunModeProps) => {
  const { t } = useTranslation(['common', 'workflow', 'workflowDebug'])
  const {
    handleWorkflowStartRunInWorkflow,
    handleWorkflowTriggerScheduleRunInWorkflow,
    handleWorkflowTriggerWebhookRunInWorkflow,
    handleWorkflowTriggerPluginRunInWorkflow,
    handleWorkflowRunAllTriggersInWorkflow,
  } = useWorkflowStartRun()
  const { handleStopRun } = useWorkflowRun()
  const workflowStore = useWorkflowStore()
  const {
    hasValidationErrors,
    isValidationPending = false,
    hasValidationLoadError = false,
    retryValidation,
    warningNodes,
  } = useWorkflowRunValidation()
  const status = useStore((s) => s.workflowRunningData?.result.status)
  const isWaitingForExternalAgent = useStore((s) => {
    const run = s.workflowRunningData
    return (
      run?.result.status === WorkflowRunningStatus.Paused &&
      Boolean(run.task_id && run.result.external_wait)
    )
  })
  const isListening = useStore((s) => s.isListening)
  const canRun = useHooksStore((s) => s.accessControl.canRun)
  const isRunUnavailable = disabled || !canRun
  const isRunBlocked = hasValidationErrors || isValidationPending || hasValidationLoadError
  const isRunDisabled = isRunUnavailable || isRunBlocked

  const isRunning =
    status === WorkflowRunningStatus.Running || isListening || isWaitingForExternalAgent

  const dynamicOptions = useDynamicTestRunOptions()
  const testRunMenuRef = useRef<TestRunMenuRef>(null)
  const runButtonRef = useRef<HTMLButtonElement>(null)
  const retryFocusedRef = useRef(false)
  const [tooltipOpen, setTooltipOpen] = useState(false)
  const [retryPhase, setRetryPhase] = useState<'idle' | 'requested' | 'pending'>('idle')
  const validationHintId = useId()

  if (retryPhase === 'requested' && isValidationPending) setRetryPhase('pending')
  else if (retryPhase === 'pending' && !isValidationPending) setRetryPhase('idle')

  const handleRetryValidation = () => {
    if (isValidationPending || !retryValidation) return
    setRetryPhase('requested')
    retryValidation()
  }

  const handleToggleTestRunMenu = () => {
    if (isRunDisabled) return

    testRunMenuRef.current?.toggle()
  }

  useHotkey(
    TEST_RUN_MENU_HOTKEY,
    (event) => {
      if (event.defaultPrevented) return
      event.preventDefault()
      event.stopPropagation()
      if (event.repeat) return
      handleToggleTestRunMenu()
    },
    {
      enabled: !isRunDisabled,
      preventDefault: false,
      stopPropagation: false,
      ignoreInputs: true,
    },
  )

  const handleStop = () => {
    handleStopRun(workflowStore.getState().workflowRunningData?.task_id || '')
  }

  const handleTriggerSelect = (option: TriggerOption) => {
    if (isRunDisabled) return

    if (option.type === TriggerType.UserInput) {
      handleWorkflowStartRunInWorkflow()
      trackEvent('app_start_action_time', { action_type: 'user_input' })
    } else if (option.type === TriggerType.Schedule) {
      handleWorkflowTriggerScheduleRunInWorkflow(option.nodeId)
      trackEvent('app_start_action_time', { action_type: 'schedule' })
    } else if (option.type === TriggerType.Webhook) {
      if (option.nodeId) handleWorkflowTriggerWebhookRunInWorkflow({ nodeId: option.nodeId })
      trackEvent('app_start_action_time', { action_type: 'webhook' })
    } else if (option.type === TriggerType.Plugin) {
      if (option.nodeId) handleWorkflowTriggerPluginRunInWorkflow(option.nodeId)
      trackEvent('app_start_action_time', { action_type: 'plugin' })
    } else if (option.type === TriggerType.All) {
      const targetNodeIds = option.relatedNodeIds?.filter(Boolean)
      if (targetNodeIds && targetNodeIds.length > 0)
        handleWorkflowRunAllTriggersInWorkflow(targetNodeIds)
      trackEvent('app_start_action_time', { action_type: 'all' })
    }
  }

  useEventEmitterSubscription((v: EventEmitterValue) => {
    if (isWorkflowStopEvent(v)) handleStop()
  })

  const runLabel = (
    <>
      <span aria-hidden className="i-ri-play-large-line size-4" />
      {text ?? t(($) => $['common.run'], { ns: 'workflow' })}
      <ShortcutKbd hotkey={TEST_RUN_MENU_HOTKEY} />
    </>
  )
  const showValidationTooltip = isRunBlocked && !isRunUnavailable
  const showRetryButton =
    !isRunning &&
    !isRunUnavailable &&
    Boolean(retryValidation) &&
    (hasValidationLoadError || retryPhase !== 'idle')

  useLayoutEffect(() => {
    if (showRetryButton) return
    if (retryFocusedRef.current) {
      retryFocusedRef.current = false
      runButtonRef.current?.focus({ preventScroll: true })
    }
  }, [showRetryButton])
  const runButton = (
    <Button
      ref={runButtonRef}
      size="sm"
      variant="ghost-accent"
      className="h-7 px-1.5 system-xs-medium select-none"
      disabled={isRunDisabled}
      focusableWhenDisabled={!isRunUnavailable}
      aria-describedby={showValidationTooltip ? validationHintId : undefined}
    >
      {runLabel}
    </Button>
  )
  const firstWarning = warningNodes[0]

  return (
    <div className="flex items-center gap-x-px">
      {isRunning && !isRunUnavailable ? (
        <button
          type="button"
          className={cn(
            'flex h-7 cursor-not-allowed items-center gap-x-1 rounded-s-md bg-state-accent-hover px-1.5 system-xs-medium text-text-accent',
          )}
          disabled={true}
        >
          <span className="me-1 i-ri-loader-2-line size-4 animate-spin" />
          {isListening
            ? t(($) => $['common.listening'], { ns: 'workflow' })
            : t(($) => $['common.running'], { ns: 'workflow' })}
        </button>
      ) : (
        <Tooltip
          open={showValidationTooltip && tooltipOpen}
          onOpenChange={(nextOpen) => {
            setTooltipOpen(showValidationTooltip && nextOpen)
          }}
        >
          <TestRunMenu
            ref={testRunMenuRef}
            options={dynamicOptions}
            onSelect={handleTriggerSelect}
            disabled={isRunDisabled}
          >
            <TooltipTrigger render={runButton} />
          </TestRunMenu>
          {showValidationTooltip && (
            <TooltipContent id={validationHintId} role="tooltip">
              {hasValidationErrors ? (
                <>
                  {firstWarning?.title && (
                    <div className="system-xs-semibold">{firstWarning.title}</div>
                  )}
                  {firstWarning?.errorMessages[0] ??
                    t(($) => $['common.needConnectTip'], { ns: 'workflow' })}
                </>
              ) : isValidationPending ? (
                t(($) => $.loading, { ns: 'common' })
              ) : (
                t(($) => $['operation.retry'], { ns: 'common' })
              )}
            </TooltipContent>
          )}
        </Tooltip>
      )}
      {showRetryButton && (
        <Button
          size="sm"
          variant="ghost-accent"
          aria-label={t(($) => $['operation.retry'], { ns: 'common' })}
          className="size-7 px-0"
          disabled={isValidationPending}
          focusableWhenDisabled
          onFocus={() => {
            retryFocusedRef.current = true
          }}
          onBlur={() => {
            retryFocusedRef.current = false
          }}
          onClick={handleRetryValidation}
        >
          <span
            aria-hidden
            className={cn(
              'size-4 text-text-accent',
              isValidationPending ? 'i-ri-loader-2-line animate-spin' : 'i-ri-refresh-line',
            )}
          />
        </Button>
      )}
      {isRunning && !isRunUnavailable && (
        <button
          type="button"
          aria-label={t(($) => $['debug.variableInspect.trigger.stop'], { ns: 'workflowDebug' })}
          className={cn(
            'flex size-7 items-center justify-center rounded-e-md bg-state-accent-active',
          )}
          onClick={handleStop}
        >
          <span aria-hidden className="i-ri-stop-circle-line size-4 text-text-accent" />
        </button>
      )}
    </div>
  )
}

export default RunMode
