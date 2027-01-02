import type { NodeProps } from 'reactflow'
import { Button } from '@langgenius/dify-ui/button'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import ErrorBoundary from '@/app/components/base/error-boundary'
import BaseNode from './_base/node'
import { NodeComponentMap } from './components'

const NodeErrorFallback = ({ onRetry }: { onRetry: () => void }) => {
  const { t } = useTranslation(['common'])

  return (
    <div
      role="alert"
      className="flex w-60 flex-col gap-2 rounded-[15px] border border-components-panel-border bg-workflow-block-bg p-3 shadow-xs"
    >
      <div className="flex items-center gap-1.5 text-text-destructive">
        <span aria-hidden className="i-ri-error-warning-line size-4 shrink-0" />
        <span className="truncate system-sm-semibold text-text-primary">
          {t(($) => $['errorBoundary.title'], { ns: 'common' })}
        </span>
      </div>
      <div className="flex justify-end">
        <Button variant="secondary" size="sm" onClick={onRetry}>
          {t(($) => $['errorBoundary.tryAgain'], { ns: 'common' })}
        </Button>
      </div>
    </div>
  )
}

const NodeContent = (props: NodeProps) => {
  const nodeData = props.data
  const NodeComponent = NodeComponentMap[nodeData.type]!

  return (
    <BaseNode id={props.id} data={props.data}>
      <NodeComponent id={props.id} data={nodeData} />
    </BaseNode>
  )
}

const CustomNode = (props: NodeProps) => {
  const nodeType = typeof props.data?.type === 'string' ? props.data.type : ''

  return (
    <ErrorBoundary
      resetKeys={[props.id, nodeType]}
      fallback={(_error, reset) => <NodeErrorFallback onRetry={reset} />}
    >
      <NodeContent {...props} />
    </ErrorBoundary>
  )
}
CustomNode.displayName = 'CustomNode'

export default memo(CustomNode)
