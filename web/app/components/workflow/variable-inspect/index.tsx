import { cn } from '@langgenius/dify-ui/cn'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import ResizeHandle from '@/app/components/base/resize-handle'
import { useStorageValue } from '@/utils/storage'
import { variableInspectPanelHeightStorage } from '../persistence/local-storage-options'
import { useStore } from '../store/workflow'
import Panel from './panel'

const VariableInspectPanel = () => {
  const { t } = useTranslation(['workflowDebug'])
  const panelId = useId()
  const showVariableInspectPanel = useStore((s) => s.showVariableInspectPanel)
  const workflowCanvasHeight = useStore((s) => s.workflowCanvasHeight)
  const preferredHeight = useStorageValue(variableInspectPanelHeightStorage)
  const [draftHeight, setDraftHeight] = useState<number>()
  const maxHeight = workflowCanvasHeight ? Math.max(120, workflowCanvasHeight - 60) : 480
  const height = Math.max(120, Math.min(draftHeight ?? preferredHeight, maxHeight))

  if (!showVariableInspectPanel) return null

  return (
    <div className={cn('pointer-events-auto relative pb-1')}>
      <ResizeHandle
        side="top"
        value={height}
        min={120}
        max={maxHeight}
        controls={panelId}
        label={t(($) => $['debug.variableInspect.title'], { ns: 'workflowDebug' })}
        onValueChange={setDraftHeight}
        onValueCommitted={(value) => {
          variableInspectPanelHeightStorage.set(value)
          setDraftHeight(undefined)
        }}
        className="absolute inset-s-0 -top-1 flex h-1 w-full cursor-row-resize items-center justify-center"
      >
        <div className="h-0.5 w-10 rounded-xs bg-state-base-handle group-focus-visible/resize:w-full group-focus-visible/resize:bg-state-accent-solid hover:w-full hover:bg-state-accent-solid active:w-full active:bg-state-accent-solid"></div>
      </ResizeHandle>
      <div
        id={panelId}
        className={cn(
          'overflow-hidden rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-xl',
        )}
        style={{ height: `${height}px` }}
      >
        <Panel />
      </div>
    </div>
  )
}

export default VariableInspectPanel
