import { cn } from '@langgenius/dify-ui/cn'
import debounce from 'es-toolkit/compat/debounce'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import ResizeHandle from '@/app/components/base/resize-handle'
import { useStorageValue } from '@/utils/storage'
import { useResizePanel } from '../nodes/_base/hooks/use-resize-panel'
import { variableInspectPanelHeightStorage } from '../persistence/local-storage-options'
import { useStore } from '../store/workflow'
import Panel from './panel'

const VariableInspectPanel = () => {
  const { t } = useTranslation(['workflowDebug'])
  const panelId = useId()
  const showVariableInspectPanel = useStore((s) => s.showVariableInspectPanel)
  const workflowCanvasHeight = useStore((s) => s.workflowCanvasHeight)
  const preferredHeight = useStorageValue(variableInspectPanelHeightStorage)
  const maxHeight = workflowCanvasHeight ? Math.max(120, workflowCanvasHeight - 60) : 480
  const height = Math.max(120, Math.min(preferredHeight, maxHeight))

  const { triggerRef, containerRef } = useResizePanel({
    direction: 'vertical',
    triggerDirection: 'top',
    minHeight: 120,
    maxHeight,
    onResize: debounce((_width: number, height: number) =>
      variableInspectPanelHeightStorage.set(height),
    ),
  })

  if (!showVariableInspectPanel) return null

  return (
    <div className={cn('pointer-events-auto relative pb-1')}>
      <ResizeHandle
        ref={triggerRef}
        side="top"
        value={height}
        min={120}
        max={maxHeight}
        controls={panelId}
        label={t(($) => $['debug.variableInspect.title'], { ns: 'workflowDebug' })}
        onResize={variableInspectPanelHeightStorage.set}
        className="absolute inset-s-0 -top-1 flex h-1 w-full cursor-row-resize items-center justify-center"
      >
        <div className="h-0.5 w-10 rounded-xs bg-state-base-handle group-focus-visible/resize:w-full group-focus-visible/resize:bg-state-accent-solid hover:w-full hover:bg-state-accent-solid active:w-full active:bg-state-accent-solid"></div>
      </ResizeHandle>
      <div
        id={panelId}
        ref={containerRef}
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
