import type { TemplateTransformNodeType } from './types'
import type { NodeProps } from '@/app/components/workflow/types'

const Node = (_props: NodeProps<TemplateTransformNodeType>) => {
  return (
    // No summary content
    <div></div>
  )
}

export default Node
