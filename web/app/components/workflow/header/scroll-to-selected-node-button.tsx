import type { FC } from 'react'
import type { CommonNodeType } from '../types'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { useStore } from 'reactflow'
import { scrollToWorkflowNode } from '../utils/node-navigation'

const ScrollToSelectedNodeButton: FC = () => {
  const { t } = useTranslation(['workflow'])
  const selectedNodeId = useStore((state) => {
    for (const node of state.nodeInternals.values()) {
      if ((node.data as CommonNodeType).selected) return node.id
    }
    return undefined
  })

  if (!selectedNodeId) return null

  return (
    <button
      type="button"
      className={cn(
        'flex h-6 appearance-none items-center justify-center rounded-md border-[0.5px] border-effects-highlight bg-components-actionbar-bg px-3 system-xs-medium whitespace-nowrap text-text-tertiary shadow-lg backdrop-blur-xs transition-colors duration-200 hover:text-text-accent focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
      )}
      onClick={() => scrollToWorkflowNode(selectedNodeId)}
    >
      {t(($) => $['panel.scrollToSelectedNode'], { ns: 'workflow' })}
    </button>
  )
}

export default ScrollToSelectedNodeButton
