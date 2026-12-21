import type { Var, Variable } from '../../types'
import type { TemplateTransformNodeType } from './types'
import { produce } from 'immer'
import { useCallback, useEffect, useEffectEvent, useRef } from 'react'
import useAvailableVarList from '@/app/components/workflow/nodes/_base/hooks/use-available-var-list'
import useNodeCrud from '@/app/components/workflow/nodes/_base/hooks/use-node-crud'
import { useNodesReadOnly } from '../../hooks/use-workflow'
import { useStore } from '../../store/workflow'
import { VarType } from '../../types'
import useVarList from '../_base/hooks/use-var-list'

const useConfig = (id: string, payload: TemplateTransformNodeType) => {
  const { nodesReadOnly: readOnly } = useNodesReadOnly()
  const defaultConfig = useStore((s) => s.nodesDefaultConfigs)?.[payload.type]

  const { inputs, setInputs: doSetInputs } = useNodeCrud<TemplateTransformNodeType>(id, payload)
  const inputsRef = useRef(inputs)
  const setInputs = useCallback(
    (newPayload: TemplateTransformNodeType) => {
      doSetInputs(newPayload)
      inputsRef.current = newPayload
    },
    [doSetInputs],
  )

  const { availableVars } = useAvailableVarList(id, {
    onlyLeafNodeVar: false,
    filterVar: () => true,
  })

  const { handleAddVariable: handleAddEmptyVariable } = useVarList<TemplateTransformNodeType>({
    inputs,
    setInputs,
  })

  const handleVarListChange = useCallback(
    (newList: Variable[]) => {
      const newInputs = produce(inputsRef.current, (draft) => {
        draft.variables = newList
      })
      setInputs(newInputs)
    },
    [setInputs],
  )

  const handleAddVariable = useCallback(
    (payload: Variable) => {
      const newInputs = produce(inputsRef.current, (draft) => {
        draft.variables.push(payload)
      })
      setInputs(newInputs)
    },
    [setInputs],
  )

  // rename var in code
  const handleVarNameChange = useCallback(
    (oldName: string, newName: string) => {
      const newInputs = produce(inputsRef.current, (draft) => {
        draft.template = draft.template.replaceAll(`{{ ${oldName} }}`, `{{ ${newName} }}`)
      })
      setInputs(newInputs)
    },
    [setInputs],
  )

  const initTemplateConfig = useEffectEvent(() => {
    if (inputs.template) return

    const isReady = defaultConfig && Object.keys(defaultConfig).length > 0
    if (isReady) {
      setInputs({
        ...inputs,
        ...defaultConfig,
      })
    }
  })

  useEffect(() => {
    initTemplateConfig()
  }, [defaultConfig])

  const handleCodeChange = useCallback(
    (template: string) => {
      const newInputs = produce(inputsRef.current, (draft) => {
        draft.template = template
      })
      setInputs(newInputs)
    },
    [setInputs],
  )

  const filterVar = useCallback((varPayload: Var) => {
    const supportedVariableTypes: readonly VarType[] = [
      VarType.string,
      VarType.number,
      VarType.integer,
      VarType.boolean,
      VarType.object,
      VarType.array,
      VarType.arrayNumber,
      VarType.arrayString,
      VarType.arrayBoolean,
      VarType.arrayObject,
    ]

    return supportedVariableTypes.includes(varPayload.type)
  }, [])

  return {
    readOnly,
    inputs,
    availableVars,
    handleVarListChange,
    handleVarNameChange,
    handleAddVariable,
    handleAddEmptyVariable,
    handleCodeChange,
    filterVar,
  }
}

export default useConfig
