import type { Node } from 'reactflow'
import { useWorkflowGraphSnapshot } from '../../../hooks/use-workflow'

const useNodeInfo = (nodeId: string) => {
  const { nodes } = useWorkflowGraphSnapshot()
  const node: Node | undefined = nodes.find(({ id }) => id === nodeId)
  return {
    node,
    isInIteration: !!node?.data.isInIteration,
    isInLoop: !!node?.data.isInLoop,
    parentNode: nodes.find(({ id }) => id === node?.parentId),
  }
}

export default useNodeInfo
