import type { Var } from '../../types'
import type {
  CaseItem,
  HandleAddCondition,
  HandleAddSubVariableCondition,
  HandleRemoveCondition,
  HandleToggleConditionLogicalOperator,
  HandleToggleSubVariableConditionLogicalOperator,
  HandleUpdateCondition,
  HandleUpdateSubVariableCondition,
  IfElseNodeType,
} from './types'
import { useRef } from 'react'
import { useUpdateNodeInternals } from 'reactflow'
import useAvailableVarList from '@/app/components/workflow/nodes/_base/hooks/use-available-var-list'
import useNodeCrud from '@/app/components/workflow/nodes/_base/hooks/use-node-crud'
import { useEdgesInteractions } from '../../hooks/use-edges-interactions'
import { useNodesReadOnly } from '../../hooks/use-workflow'
import { withVariableTypes } from '../../utils/condition'
import {
  addCase,
  addCondition,
  addSubVariableCondition,
  filterAllVars,
  filterNumberVars,
  getVarsIsVarFileAttribute,
  removeCase,
  removeCondition,
  removeSubVariableCondition,
  sortCases,
  toggleConditionLogicalOperator,
  toggleSubVariableConditionLogicalOperator,
  updateCondition,
  updateSubVariableCondition,
} from './use-config.helpers'
import useIsVarFileAttribute from './use-is-var-file-attribute'

const useConfig = (id: string, payload: IfElseNodeType) => {
  const updateNodeInternals = useUpdateNodeInternals()
  const { nodesReadOnly: readOnly } = useNodesReadOnly()
  const { handleEdgeDeleteByDeleteBranch } = useEdgesInteractions()
  const { inputs, setInputs } = useNodeCrud<IfElseNodeType>(id, payload)
  const inputsRef = useRef(inputs)
  const handleInputsChange = (newInputs: IfElseNodeType) => {
    inputsRef.current = newInputs
    setInputs(newInputs)
  }

  const filterVar = () => filterAllVars()

  const { availableVars, availableNodesWithParent } = useAvailableVarList(id, {
    onlyLeafNodeVar: false,
    filterVar,
  })

  const filterNumberVar = (varPayload: Var) => filterNumberVars(varPayload)

  const { getIsVarFileAttribute, getVariableType } = useIsVarFileAttribute({
    nodeId: id,
    isInIteration: payload.isInIteration,
    isInLoop: payload.isInLoop,
  })

  const varsIsVarFileAttribute = getVarsIsVarFileAttribute(inputs.cases, getIsVarFileAttribute)

  const {
    availableVars: availableNumberVars,
    availableNodesWithParent: availableNumberNodesWithParent,
  } = useAvailableVarList(id, {
    onlyLeafNodeVar: false,
    filterVar: filterNumberVar,
  })

  const handleAddCase = () => {
    handleInputsChange(addCase(inputsRef.current))
  }

  const handleRemoveCase = (caseId: string) => {
    handleEdgeDeleteByDeleteBranch(id, caseId)
    handleInputsChange(removeCase(inputsRef.current, caseId))
  }

  const handleSortCase = (newCases: (CaseItem & { id: string })[]) => {
    handleInputsChange(sortCases(inputsRef.current, newCases))
    updateNodeInternals(id)
  }

  const handleAddCondition: HandleAddCondition = (caseId, valueSelector, varItem) => {
    handleInputsChange(
      addCondition({
        inputs: inputsRef.current,
        caseId,
        valueSelector,
        variable: varItem,
        isVarFileAttribute: !!getIsVarFileAttribute(valueSelector),
      }),
    )
  }

  const handleRemoveCondition: HandleRemoveCondition = (caseId, conditionId) => {
    handleInputsChange(removeCondition(inputsRef.current, caseId, conditionId))
  }

  const handleUpdateCondition: HandleUpdateCondition = (caseId, conditionId, newCondition) => {
    handleInputsChange(updateCondition(inputsRef.current, caseId, conditionId, newCondition))
  }

  const handleToggleConditionLogicalOperator: HandleToggleConditionLogicalOperator = (caseId) => {
    handleInputsChange(toggleConditionLogicalOperator(inputsRef.current, caseId))
  }

  const handleAddSubVariableCondition: HandleAddSubVariableCondition = (
    caseId: string,
    conditionId: string,
    key?: string,
  ) => {
    handleInputsChange(addSubVariableCondition(inputsRef.current, caseId, conditionId, key))
  }

  const handleRemoveSubVariableCondition = (
    caseId: string,
    conditionId: string,
    subConditionId: string,
  ) => {
    handleInputsChange(
      removeSubVariableCondition(inputsRef.current, caseId, conditionId, subConditionId),
    )
  }

  const handleUpdateSubVariableCondition: HandleUpdateSubVariableCondition = (
    caseId,
    conditionId,
    subConditionId,
    newSubCondition,
  ) => {
    handleInputsChange(
      updateSubVariableCondition(
        inputsRef.current,
        caseId,
        conditionId,
        subConditionId,
        newSubCondition,
      ),
    )
  }

  const handleToggleSubVariableConditionLogicalOperator: HandleToggleSubVariableConditionLogicalOperator =
    (caseId, conditionId) => {
      handleInputsChange(
        toggleSubVariableConditionLogicalOperator(inputsRef.current, caseId, conditionId),
      )
    }

  return {
    readOnly,
    inputs: {
      ...inputs,
      cases: inputs.cases.map((item) => ({
        ...item,
        conditions: withVariableTypes(item.conditions, getVariableType),
      })),
    },
    filterVar,
    filterNumberVar,
    handleAddCase,
    handleRemoveCase,
    handleSortCase,
    handleAddCondition,
    handleRemoveCondition,
    handleUpdateCondition,
    handleToggleConditionLogicalOperator,
    handleAddSubVariableCondition,
    handleUpdateSubVariableCondition,
    handleRemoveSubVariableCondition,
    handleToggleSubVariableConditionLogicalOperator,
    nodesOutputVars: availableVars,
    availableNodes: availableNodesWithParent,
    nodesOutputNumberVars: availableNumberVars,
    availableNumberNodes: availableNumberNodesWithParent,
    varsIsVarFileAttribute,
  }
}

export default useConfig
