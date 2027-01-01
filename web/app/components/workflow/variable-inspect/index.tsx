import { cn } from '@langgenius/dify-ui/cn'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { ResizeHandle } from '@/app/components/base/resize-handle'
import { variableInspectPanelHeightStorage } from '../persistence/local-storage-options'
import { usePreferredSize } from '../persistence/use-preferred-size'
import { useStore } from '../store/workflow'
import Panel from './panel'

const VariableInspectPanel = () => {
  const { t } = useTranslation(['workflowDebug'])
  const panelId = useId()
  const showVariableInspectPanel = useStore((s) => s.showVariableInspectPanel)
  const workflowCanvasHeight = useStore((s) => s.workflowCanvasHeight)
  const panelHeight = usePreferredSize(variableInspectPanelHeightStorage, {
    min: 120,
    max: workflowCanvasHeight ? Math.max(120, workflowCanvasHeight - 60) : 480,
  })

  if (!showVariableInspectPanel) return null

  return (
    <div className={cn('pointer-events-auto relative pb-1')}>
      <div
        id={panelId}
        className={cn(
          'overflow-hidden rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-xl',
        )}
        style={{ height: `${panelHeight.value}px` }}
      >
        <Panel />
      </div>
      <ResizeHandle
        side="top"
        {...panelHeight}
        aria-controls={panelId}
        aria-label={t(($) => $['debug.variableInspect.title'], { ns: 'workflowDebug' })}
      />
    </div>
  )
}

export default VariableInspectPanel
