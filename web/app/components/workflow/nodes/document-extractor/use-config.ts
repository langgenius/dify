import type { ValueSelector, Var } from '../../types'
import type { DocExtractorNodeType } from './types'
import { produce } from 'immer'
import { useAtomValue } from 'jotai'
import { useCallback, useMemo } from 'react'
import { isChatflowAtom } from '@/app/components/workflow/editor-resource/state'
import useNodeCrud from '@/app/components/workflow/nodes/_base/hooks/use-node-crud'
import { useNodesReadOnly, useWorkflowGraph } from '../../hooks/use-workflow'
import { useWorkflowVariables } from '../../hooks/use-workflow-variables'
import { VarType } from '../../types'

const useConfig = (id: string, payload: DocExtractorNodeType) => {
  const { nodesReadOnly: readOnly } = useNodesReadOnly()
  const { inputs, setInputs } = useNodeCrud<DocExtractorNodeType>(id, payload)

  const filterVar = useCallback((varPayload: Var) => {
    return varPayload.type === VarType.file || varPayload.type === VarType.arrayFile
  }, [])

  const isChatflow = useAtomValue(isChatflowAtom)
  const { getNodeById, getBeforeNodesInSameBranch } = useWorkflowGraph()
  const currentNode = getNodeById(id)
  const parentNode = currentNode?.parentId ? getNodeById(currentNode.parentId) : undefined
  const isInIteration = payload.isInIteration
  const iterationNode = isInIteration ? parentNode : null
  const isInLoop = payload.isInLoop
  const loopNode = isInLoop ? parentNode : null
  const availableNodes = useMemo(() => {
    return getBeforeNodesInSameBranch(id)
  }, [getBeforeNodesInSameBranch, id])

  const { getCurrentVariableType } = useWorkflowVariables()
  const getType = useCallback(
    (variable?: ValueSelector) => {
      const varType = getCurrentVariableType({
        parentNode: isInIteration ? iterationNode : loopNode,
        valueSelector: variable || [],
        availableNodes,
        isChatflow,
        isConstant: false,
      })
      return varType
    },
    [getCurrentVariableType, isInIteration, availableNodes, isChatflow, iterationNode, loopNode],
  )

  const handleVarChanges = useCallback(
    (variable: ValueSelector | string) => {
      const newInputs = produce(inputs, (draft) => {
        draft.variable_selector = variable as ValueSelector
        draft.is_array_file = getType(draft.variable_selector) === VarType.arrayFile
      })
      setInputs(newInputs)
    },
    [getType, inputs, setInputs],
  )

  return {
    readOnly,
    inputs,
    filterVar,
    handleVarChanges,
  }
}

export default useConfig
