import type { WorkflowChecklistProps } from './checklist'
import type { ViewHistoryProps } from './view-history'
import { Button } from '@langgenius/dify-ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { memo, useId } from 'react'
import { useTranslation } from 'react-i18next'
import { useHooksStore } from '../hooks-store/store'
import { useNodesReadOnly } from '../hooks/use-workflow'
import { useWorkflowStartRun } from '../hooks/use-workflow-start-run'
import { useStore } from '../store/workflow'
import Checklist from './checklist'
import RunMode from './run-mode'
import ViewHistory from './view-history'

const PreviewMode = memo(({ disabled }: { disabled: boolean }) => {
  const { t } = useTranslation(['workflow'])
  const { handleWorkflowStartRunInChatflow } = useWorkflowStartRun()
  const warning = useStore((s) => (s.showDebugAndPreviewPanel ? undefined : s.checklistItems[0]))
  const validationHintId = useId()
  const showValidationHint = !disabled && !!warning

  const previewButton = (
    <Button
      size="small"
      variant="ghost-accent"
      className="h-7 px-2.5 system-sm-medium select-none"
      disabled={disabled || showValidationHint}
      focusableWhenDisabled={showValidationHint}
      aria-describedby={showValidationHint ? validationHintId : undefined}
      onClick={handleWorkflowStartRunInChatflow}
    >
      <span aria-hidden className="i-ri-play-large-line size-4" />
      {t(($) => $['common.debugAndPreview'], { ns: 'workflow' })}
    </Button>
  )

  if (!showValidationHint) return previewButton

  return (
    <Tooltip>
      <TooltipTrigger render={previewButton} />
      <TooltipContent id={validationHintId} role="tooltip">
        {warning.title && <div className="system-xs-semibold">{warning.title}</div>}
        {warning.errorMessages[0] ?? t(($) => $['common.needConnectTip'], { ns: 'workflow' })}
      </TooltipContent>
    </Tooltip>
  )
})

export type RunAndHistoryProps = {
  showRunButton?: boolean
  runButtonText?: string
  isRunning?: boolean
  showPreviewButton?: boolean
  viewHistoryProps?: ViewHistoryProps
  components?: {
    Checklist?: React.ComponentType<WorkflowChecklistProps>
    RunMode?: React.ComponentType<{
      text?: string
      disabled?: boolean
    }>
  }
}
const RunAndHistory = ({
  showRunButton,
  runButtonText,
  showPreviewButton,
  viewHistoryProps,
  components,
}: RunAndHistoryProps) => {
  const { nodesReadOnly } = useNodesReadOnly()
  const canRun = useHooksStore((s) => s.accessControl.canRun)
  const { RunMode: CustomRunMode } = components || {}
  const ChecklistComponent = components?.Checklist ?? Checklist

  return (
    <div className="flex h-8 items-center rounded-lg border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg px-0.5 shadow-xs">
      {showRunButton &&
        (CustomRunMode ? (
          <CustomRunMode text={runButtonText} disabled={!canRun} />
        ) : (
          <RunMode text={runButtonText} disabled={!canRun} />
        ))}
      {showPreviewButton && <PreviewMode disabled={!canRun} />}
      <div className="mx-0.5 h-3.5 w-px bg-divider-regular"></div>
      <ViewHistory {...viewHistoryProps} />
      <ChecklistComponent disabled={nodesReadOnly} />
    </div>
  )
}

export default memo(RunAndHistory)
