import type { ValueSelector } from '../../types'
import { useAtomValue } from 'jotai'
import { useMemo } from 'react'
import { isChatflowAtom } from '@/app/components/workflow/editor-resource/state'
import { useWorkflowGraph } from '../../hooks/use-workflow'
import { useWorkflowVariables } from '../../hooks/use-workflow-variables'
import { VarType } from '../../types'

type Params = {
  nodeId: string
  isInIteration: boolean
  isInLoop: boolean
}
const useIsVarFileAttribute = ({ nodeId, isInIteration, isInLoop }: Params) => {
  const isChatflow = useAtomValue(isChatflowAtom)
  const { getNodeById, getBeforeNodesInSameBranch } = useWorkflowGraph()
  const currentNode = getNodeById(nodeId)
  const parentNode = currentNode?.parentId ? getNodeById(currentNode.parentId) : undefined
  const iterationNode = isInIteration ? parentNode : null
  const loopNode = isInLoop ? parentNode : null
  const availableNodes = useMemo(() => {
    return getBeforeNodesInSameBranch(nodeId)
  }, [getBeforeNodesInSameBranch, nodeId])
  const { getCurrentVariableType } = useWorkflowVariables()
  const getVariableType = (valueSelector: ValueSelector) =>
    getCurrentVariableType({
      parentNode: isInIteration ? iterationNode : loopNode,
      valueSelector,
      availableNodes,
      isChatflow,
      isConstant: false,
    })
  const getIsVarFileAttribute = (variable: ValueSelector) => {
    if (variable.length !== 3) return false
    return getVariableType(variable.slice(0, 2)) === VarType.file
  }
  return {
    getIsVarFileAttribute,
    getVariableType,
  }
}

export default useIsVarFileAttribute
