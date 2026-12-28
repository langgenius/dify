import type { ValueSelector, Var } from '../../types'
import type { AssignerNodeOperation, AssignerNodeType } from './types'
import { useAtomValue } from 'jotai'
import { isChatflowAtom } from '@/app/components/workflow/editor-resource/state'
import useNodeCrud from '@/app/components/workflow/nodes/_base/hooks/use-node-crud'
import { useNodesReadOnly, useWorkflowGraph } from '../../hooks/use-workflow'
import { useWorkflowVariables } from '../../hooks/use-workflow-variables'
import { useGetAvailableVars } from './hooks'
import { WriteMode, writeModeTypesNum } from './types'
import {
  canAssignToVar,
  canAssignVar,
  ensureAssignerVersion,
  filterVarByType,
  normalizeAssignedVarType,
  updateOperationItems,
} from './use-config.helpers'
import { convertV1ToV2 } from './utils'

const useConfig = (id: string, rawPayload: AssignerNodeType) => {
  const payload = convertV1ToV2(rawPayload)
  const { nodesReadOnly: readOnly } = useNodesReadOnly()
  const isChatflow = useAtomValue(isChatflowAtom)
  const getAvailableVars = useGetAvailableVars()
  const { getNodeById, getBeforeNodesInSameBranchIncludeParent } = useWorkflowGraph()

  const currentNode = getNodeById(id)
  const parentNode = currentNode?.parentId ? getNodeById(currentNode.parentId) : undefined
  const isInIteration = payload.isInIteration
  const iterationNode = isInIteration ? parentNode : null
  const availableNodes = getBeforeNodesInSameBranchIncludeParent(id)
  const { inputs, setInputs } = useNodeCrud<AssignerNodeType>(id, payload)
  const newSetInputs = (newInputs: AssignerNodeType) => {
    setInputs(ensureAssignerVersion(newInputs))
  }

  const { getCurrentVariableType } = useWorkflowVariables()
  const getAssignedVarType = (valueSelector: ValueSelector) => {
    return getCurrentVariableType({
      parentNode: isInIteration ? iterationNode : null,
      valueSelector: valueSelector || [],
      availableNodes,
      isChatflow,
      isConstant: false,
    })
  }

  const handleOperationListChanges = (items: AssignerNodeOperation[]) => {
    newSetInputs(updateOperationItems(inputs, items))
  }

  const writeModeTypesArr = [
    WriteMode.overwrite,
    WriteMode.clear,
    WriteMode.append,
    WriteMode.extend,
    WriteMode.removeFirst,
    WriteMode.removeLast,
  ]
  const writeModeTypes = [WriteMode.overwrite, WriteMode.clear, WriteMode.set]

  const getToAssignedVarType = normalizeAssignedVarType

  const filterAssignedVar = (varPayload: Var, selector: ValueSelector) => {
    if (varPayload.isLoopVariable) return true
    return canAssignVar(varPayload, selector)
  }

  const filterToAssignedVar = canAssignToVar

  return {
    readOnly,
    inputs,
    handleOperationListChanges,
    getAssignedVarType,
    getToAssignedVarType,
    writeModeTypes,
    writeModeTypesArr,
    writeModeTypesNum,
    filterAssignedVar,
    filterToAssignedVar,
    getAvailableVars,
    filterVar: filterVarByType,
  }
}

export default useConfig
