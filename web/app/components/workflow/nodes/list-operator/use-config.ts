import type { ValueSelector, Var } from '../../types'
import type { Condition, Limit, ListFilterNodeType, OrderBy } from './types'
import { useAtomValue } from 'jotai'
import { useCallback } from 'react'
import { isChatflowAtom } from '@/app/components/workflow/editor-resource/state'
import useNodeCrud from '@/app/components/workflow/nodes/_base/hooks/use-node-crud'
import { useNodesReadOnly, useWorkflowGraph } from '../../hooks/use-workflow'
import { useWorkflowVariables } from '../../hooks/use-workflow-variables'
import {
  canFilterVariable,
  getItemVarType,
  getItemVarTypeShowName,
  supportsSubVariable,
  updateExtractEnabled,
  updateExtractSerial,
  updateFilterCondition,
  updateFilterEnabled,
  updateLimit,
  updateListFilterVariable,
  updateOrderByEnabled,
  updateOrderByKey,
  updateOrderByType,
} from './use-config.helpers'

const useConfig = (id: string, payload: ListFilterNodeType) => {
  const { nodesReadOnly: readOnly } = useNodesReadOnly()
  const isChatflow = useAtomValue(isChatflowAtom)
  const { getNodeById, getBeforeNodesInSameBranch } = useWorkflowGraph()

  const currentNode = getNodeById(id)
  const parentNode = currentNode?.parentId ? getNodeById(currentNode.parentId) : undefined
  const isInIteration = payload.isInIteration
  const iterationNode = isInIteration ? parentNode : null
  const isInLoop = payload.isInLoop
  const loopNode = isInLoop ? parentNode : null
  const availableNodes = getBeforeNodesInSameBranch(id)

  const { inputs, setInputs } = useNodeCrud<ListFilterNodeType>(id, payload)

  const { getCurrentVariableType } = useWorkflowVariables()

  const getType = useCallback(
    (variable?: ValueSelector) => {
      const varType = getCurrentVariableType({
        parentNode: isInIteration ? iterationNode : loopNode,
        valueSelector: variable || inputs.variable || [],
        availableNodes,
        isChatflow,
        isConstant: false,
      })
      const itemVarType = getItemVarType(varType)
      return { varType, itemVarType }
    },
    [
      availableNodes,
      getCurrentVariableType,
      inputs.variable,
      isChatflow,
      isInIteration,
      iterationNode,
      loopNode,
    ],
  )

  const { varType, itemVarType } = getType()

  const itemVarTypeShowName = getItemVarTypeShowName(itemVarType, !!inputs.variable)

  const hasSubVariable = supportsSubVariable(varType)

  const handleVarChanges = (variable: ValueSelector | string) => {
    const nextType = getType(variable as ValueSelector)
    setInputs(
      updateListFilterVariable({
        inputs,
        variable: variable as ValueSelector,
        varType: nextType.varType,
        itemVarType: nextType.itemVarType,
      }),
    )
  }

  const filterVar = (varPayload: Var) => canFilterVariable(varPayload)

  const handleFilterEnabledChange = (enabled: boolean) => {
    setInputs(updateFilterEnabled(inputs, enabled))
  }

  const handleFilterChange = (condition: Condition) => {
    setInputs(updateFilterCondition(inputs, condition))
  }

  const handleLimitChange = (limit: Limit) => {
    setInputs(updateLimit(inputs, limit))
  }

  const handleExtractsEnabledChange = (enabled: boolean) => {
    setInputs(updateExtractEnabled(inputs, enabled))
  }

  const handleExtractsChange = (value: string) => {
    setInputs(updateExtractSerial(inputs, value))
  }

  const handleOrderByEnabledChange = (enabled: boolean) => {
    setInputs(updateOrderByEnabled(inputs, enabled, hasSubVariable))
  }

  const handleOrderByKeyChange = (key: string) => {
    setInputs(updateOrderByKey(inputs, key))
  }

  const handleOrderByTypeChange = (type: OrderBy) => {
    return () => {
      setInputs(updateOrderByType(inputs, type))
    }
  }

  return {
    readOnly,
    inputs,
    filterVar,
    varType,
    itemVarType,
    itemVarTypeShowName,
    hasSubVariable,
    handleVarChanges,
    handleFilterEnabledChange,
    handleFilterChange,
    handleLimitChange,
    handleOrderByEnabledChange,
    handleOrderByKeyChange,
    handleOrderByTypeChange,
    handleExtractsEnabledChange,
    handleExtractsChange,
  }
}

export default useConfig
