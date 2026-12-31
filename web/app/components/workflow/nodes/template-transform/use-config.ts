import type { Var, Variable } from '../../types'
import type { TemplateTransformNodeType } from './types'
import { produce } from 'immer'
import { useEffect, useEffectEvent, useRef } from 'react'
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

  useEffect(() => {
    inputsRef.current = inputs
  }, [inputs])

  const setInputs = (newPayload: TemplateTransformNodeType) => {
    doSetInputs(newPayload)
    inputsRef.current = newPayload
  }

  const { availableVars } = useAvailableVarList(id, {
    onlyLeafNodeVar: false,
    filterVar: () => true,
  })

  const { handleAddVariable: handleAddEmptyVariable } = useVarList<TemplateTransformNodeType>({
    inputs,
    setInputs,
  })

  const handleVarListChange = (newList: Variable[]) => {
    const newInputs = produce(inputsRef.current, (draft) => {
      draft.variables = newList
    })
    setInputs(newInputs)
  }

  const handleAddVariable = (payload: Variable) => {
    const newInputs = produce(inputsRef.current, (draft) => {
      draft.variables.push(payload)
    })
    setInputs(newInputs)
  }

  // rename var in code
  const handleVarNameChange = (oldName: string, newName: string) => {
    const newInputs = produce(inputsRef.current, (draft) => {
      draft.template = draft.template.replaceAll(`{{ ${oldName} }}`, `{{ ${newName} }}`)
    })
    setInputs(newInputs)
  }

  const initTemplateConfig = useEffectEvent((config: typeof defaultConfig) => {
    if (inputs.template) return

    const isReady = config && Object.keys(config).length > 0
    if (isReady) {
      setInputs({
        ...inputs,
        ...config,
      })
    }
  })

  useEffect(() => {
    initTemplateConfig(defaultConfig)
  }, [defaultConfig])

  const handleCodeChange = (template: string) => {
    const newInputs = produce(inputsRef.current, (draft) => {
      draft.template = template
    })
    setInputs(newInputs)
  }

  const filterVar = (varPayload: Var) => {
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
  }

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
