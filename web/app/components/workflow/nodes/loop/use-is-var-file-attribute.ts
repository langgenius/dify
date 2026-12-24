import type { ValueSelector } from '../../types'
import { useAtomValue } from 'jotai'
import { useMemo } from 'react'
import { isChatflowAtom } from '@/app/components/workflow/editor-resource/state'
import { useWorkflowGraph } from '../../hooks/use-workflow'
import { useWorkflowVariables } from '../../hooks/use-workflow-variables'
import { VarType } from '../../types'

type Params = {
  nodeId: string
}
const useIsVarFileAttribute = ({ nodeId }: Params) => {
  const isChatflow = useAtomValue(isChatflowAtom)
  const { getBeforeNodesInSameBranch, getLoopNodeChildren, getNodeById } = useWorkflowGraph()
  const availableNodes = useMemo(() => {
    const loop = getNodeById(nodeId)
    const inside = loop ? [loop, ...getLoopNodeChildren(nodeId)] : []
    return [...getBeforeNodesInSameBranch(nodeId), ...inside]
  }, [getBeforeNodesInSameBranch, getLoopNodeChildren, getNodeById, nodeId])
  const { getCurrentVariableType } = useWorkflowVariables()
  const getVariableType = (valueSelector: ValueSelector) =>
    getCurrentVariableType({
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
