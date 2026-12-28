import type { CodeNodeType, OutputVar } from '../../code/types'
import type { ValueSelector } from '@/app/components/workflow/types'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { isEqual } from 'es-toolkit/predicate'
import { produce } from 'immer'
import { useRef, useState } from 'react'
import { ErrorHandleTypeEnum } from '@/app/components/workflow/nodes/_base/components/error-handle/types'
import { mergeDefaultValue } from '@/app/components/workflow/nodes/_base/components/error-handle/utils'
import { BlockEnum, VarType } from '@/app/components/workflow/types'
import useInspectVarsCrud from '../../../hooks/use-inspect-vars-crud'
import { useWorkflow } from '../../../hooks/use-workflow'

type Params<T> = {
  id: string
  inputs: T
  setInputs: (newInputs: T) => void
  varKey?: string
  outputKeyOrders: string[]
  onOutputKeyOrdersChange: (newOutputKeyOrders: string[]) => void
}
function useOutputVarList<T>({
  id,
  inputs,
  setInputs,
  varKey = 'outputs',
  outputKeyOrders = [],
  onOutputKeyOrdersChange,
}: Params<T>) {
  const { renameInspectVarName, deleteInspectVar, nodesWithInspectVars } = useInspectVarsCrud()

  const { handleOutVarRenameChange, isVarUsedInNodes, removeUsedVarInNodes } = useWorkflow()

  // record the first old name value
  const oldNamesRef = useRef<Record<string, string>>({})

  const renameTimeout = useTimeout()

  const renameInspectNameWithDebounce = (nodeId: string, newName: string) => {
    renameTimeout.start(500, () => {
      const oldName = oldNamesRef.current[nodeId]
      renameInspectVarName(nodeId, oldName!, newName)
      delete oldNamesRef.current[nodeId]
    })
  }
  const handleVarsChange = (newVars: OutputVar, changedIndex?: number, newKey?: string) => {
    const oldKey = changedIndex === undefined ? undefined : outputKeyOrders[changedIndex]
    // A legacy duplicate can still use the old output and its references.
    const renamedKey =
      oldKey !== undefined && newKey && !Object.hasOwn(newVars, oldKey)
        ? { from: oldKey, to: newKey }
        : undefined

    const newInputs = produce(inputs, (draft: any) => {
      draft[varKey] = newVars

      if (
        (inputs as CodeNodeType).type === BlockEnum.Code &&
        (inputs as CodeNodeType).error_strategy === ErrorHandleTypeEnum.defaultValue &&
        varKey === 'outputs'
      )
        draft.default_value = mergeDefaultValue(
          draft,
          (inputs as CodeNodeType).default_value,
          renamedKey,
        )
    })
    setInputs(newInputs)

    if (changedIndex !== undefined) {
      const newOutputKeyOrders = produce(outputKeyOrders, (draft) => {
        draft[changedIndex] = newKey!
      })
      onOutputKeyOrdersChange(newOutputKeyOrders)
    }

    if (renamedKey) {
      handleOutVarRenameChange(id, [id, renamedKey.from], [id, renamedKey.to])
      if (!(id in oldNamesRef.current)) oldNamesRef.current[id] = renamedKey.from
      renameInspectNameWithDebounce(id, renamedKey.to)
    } else if (changedIndex === undefined) {
      const previousVars = (inputs as Record<string, OutputVar>)[varKey]
      const inspectVars = nodesWithInspectVars.find((node) => node.nodeId === id)?.vars ?? []
      for (const [name, output] of Object.entries(newVars)) {
        if (isEqual(previousVars?.[name], output)) continue
        const inspectVar = inspectVars.find((variable) => variable.name === name)
        if (inspectVar) deleteInspectVar(id, inspectVar.id)
      }
    }
  }

  const generateNewKey = () => {
    let keyIndex = Object.keys((inputs as any)[varKey]).length + 1
    while ((inputs as any)[varKey][`var_${keyIndex}`]) keyIndex++
    return `var_${keyIndex}`
  }
  const handleAddVariable = () => {
    const newKey = generateNewKey()
    const newInputs = produce(inputs, (draft: any) => {
      draft[varKey] = {
        ...draft[varKey],
        [newKey]: {
          type: VarType.string,
          children: null,
        },
      }

      if (
        (inputs as CodeNodeType).type === BlockEnum.Code &&
        (inputs as CodeNodeType).error_strategy === ErrorHandleTypeEnum.defaultValue &&
        varKey === 'outputs'
      )
        draft.default_value = mergeDefaultValue(draft, (inputs as CodeNodeType).default_value)
    })
    setInputs(newInputs)
    onOutputKeyOrdersChange([...outputKeyOrders, newKey])
  }

  const [isShowRemoveVarConfirm, setIsShowRemoveVarConfirm] = useState(false)
  const [removedVar, setRemovedVar] = useState<ValueSelector>([])
  const [removedIndex, setRemovedIndex] = useState(-1)

  const removeOutputVariable = (index: number) => {
    const key = outputKeyOrders[index]!

    const newOutputKeyOrders = outputKeyOrders.filter((_, i) => i !== index)
    const newInputs = produce(inputs, (draft: any) => {
      // Only delete from outputs when no remaining entry shares this name
      if (!newOutputKeyOrders.includes(key)) delete draft[varKey][key]

      if (
        (inputs as CodeNodeType).type === BlockEnum.Code &&
        (inputs as CodeNodeType).error_strategy === ErrorHandleTypeEnum.defaultValue &&
        varKey === 'outputs'
      )
        draft.default_value = mergeDefaultValue(draft, (inputs as CodeNodeType).default_value)
    })
    setInputs(newInputs)
    onOutputKeyOrdersChange(newOutputKeyOrders)

    if (!newOutputKeyOrders.includes(key)) {
      const varId = nodesWithInspectVars
        .find((node) => node.nodeId === id)
        ?.vars.find((varItem) => {
          return varItem.name === key
        })?.id
      if (varId) deleteInspectVar(id, varId)
    }
  }

  const removeVarInNode = () => {
    // The confirmation only covers variables that other nodes still reference,
    // the row itself has to be removed from this node as well.
    removeOutputVariable(removedIndex)
    removeUsedVarInNodes(removedVar)
    setIsShowRemoveVarConfirm(false)
  }

  const handleRemoveVariable = (index: number) => {
    const key = outputKeyOrders[index]!

    if (isVarUsedInNodes([id, key])) {
      setRemovedIndex(index)
      setIsShowRemoveVarConfirm(true)
      setRemovedVar([id, key])
      return
    }

    removeOutputVariable(index)
  }

  return {
    handleVarsChange,
    handleAddVariable,
    handleRemoveVariable,
    isShowRemoveVarConfirm,
    hideRemoveVarConfirm: () => setIsShowRemoveVarConfirm(false),
    onRemoveVarConfirm: removeVarInNode,
  }
}

export default useOutputVarList
