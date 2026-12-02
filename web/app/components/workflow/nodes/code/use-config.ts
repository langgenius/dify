import type { Var, Variable } from '../../types'
import type { CodeNodeType, OutputVar } from './types'
import { useQueries } from '@tanstack/react-query'
import { produce } from 'immer'
import { useAtomValue } from 'jotai'
import { useCallback, useEffect, useEffectEvent, useState } from 'react'
import {
  editorAppIdAtom,
  editorPipelineIdAtom,
} from '@/app/components/workflow/editor-resource/state'
import useNodeCrud from '@/app/components/workflow/nodes/_base/hooks/use-node-crud'
import { consoleQuery } from '@/service/console'
import { useNodesReadOnly } from '../../hooks/use-workflow'
import { useStore } from '../../store/workflow'
import { BlockEnum, VarType } from '../../types'
import useOutputVarList from '../_base/hooks/use-output-var-list'
import useVarList from '../_base/hooks/use-var-list'
import { CodeLanguage } from './types'

const CODE_LANGUAGES = [CodeLanguage.javascript, CodeLanguage.python3] as const

const getInitialOutputKeyOrders = (inputs: CodeNodeType, defaultConfig?: CodeNodeType) => {
  if (inputs.code) {
    return inputs.outputs && Object.keys(inputs.outputs).length > 0
      ? Object.keys(inputs.outputs)
      : []
  }

  const isReady = defaultConfig && Object.keys(defaultConfig).length > 0
  if (isReady && defaultConfig.outputs) return Object.keys(defaultConfig.outputs)

  return []
}

const useConfig = (id: string, payload: CodeNodeType) => {
  const { nodesReadOnly: readOnly } = useNodesReadOnly()

  const appId = useAtomValue(editorAppIdAtom)
  const pipelineId = useAtomValue(editorPipelineIdAtom)

  const codeDefaultInput = (codeLanguage: CodeLanguage) => ({
    query: { q: JSON.stringify({ code_language: codeLanguage }) },
  })
  const allLanguageDefault = useQueries({
    queries: CODE_LANGUAGES.map((codeLanguage) =>
      appId || !pipelineId
        ? consoleQuery.apps.byAppId.workflows.defaultWorkflowBlockConfigs.byBlockType.get.queryOptions(
            {
              input: {
                params: { app_id: appId ?? '', block_type: BlockEnum.Code },
                ...codeDefaultInput(codeLanguage),
              },
              enabled: !!appId,
            },
          )
        : consoleQuery.rag.pipelines.byPipelineId.workflows.defaultWorkflowBlockConfigs.byBlockType.get.queryOptions(
            {
              input: {
                params: { pipeline_id: pipelineId, block_type: BlockEnum.Code },
                ...codeDefaultInput(codeLanguage),
              },
            },
          ),
    ),
    combine: (results) => {
      const [javaScript, python] = results
      if (!javaScript?.data || !python?.data) return null
      return {
        [CodeLanguage.javascript]: javaScript.data.config as CodeNodeType,
        [CodeLanguage.python3]: python.data.config as CodeNodeType,
      } as Record<CodeLanguage, CodeNodeType>
    },
  })

  const defaultConfig = useStore((s) => s.nodesDefaultConfigs)?.[payload.type]
  const { inputs, setInputs } = useNodeCrud<CodeNodeType>(id, payload)
  const { handleVarListChange, handleAddVariable } = useVarList<CodeNodeType>({
    inputs,
    setInputs,
  })

  const [outputKeyOrders, setOutputKeyOrders] = useState<string[]>(() =>
    getInitialOutputKeyOrders(inputs, defaultConfig),
  )
  const syncOutputKeyOrders = useCallback((outputs: OutputVar) => {
    setOutputKeyOrders(Object.keys(outputs))
  }, [])
  const [prevDefaultConfig, setPrevDefaultConfig] = useState(defaultConfig)
  if (prevDefaultConfig !== defaultConfig) {
    setPrevDefaultConfig(defaultConfig)
    const nextOrders = getInitialOutputKeyOrders(inputs, defaultConfig)
    if (nextOrders.length > 0) setOutputKeyOrders(nextOrders)
  }

  const initCodeConfig = useEffectEvent(() => {
    if (inputs.code) return

    const isReady = defaultConfig && Object.keys(defaultConfig).length > 0
    if (isReady) {
      setInputs({
        ...inputs,
        ...defaultConfig,
      })
    }
  })

  useEffect(() => {
    initCodeConfig()
  }, [defaultConfig])

  const handleCodeChange = useCallback(
    (code: string) => {
      const newInputs = produce(inputs, (draft) => {
        draft.code = code
      })
      setInputs(newInputs)
    },
    [inputs, setInputs],
  )

  const handleCodeLanguageChange = useCallback(
    (codeLanguage: CodeLanguage) => {
      const currDefaultConfig = allLanguageDefault?.[codeLanguage]

      const newInputs = produce(inputs, (draft) => {
        draft.code_language = codeLanguage
        if (!currDefaultConfig) return
        draft.code = currDefaultConfig.code
        draft.variables = currDefaultConfig.variables
        draft.outputs = currDefaultConfig.outputs
      })
      setInputs(newInputs)
    },
    [allLanguageDefault, inputs, setInputs],
  )

  const handleSyncFunctionSignature = useCallback(() => {
    const generateSyncSignatureCode = (code: string) => {
      let mainDefRe
      let newMainDef
      if (inputs.code_language === CodeLanguage.javascript) {
        mainDefRe = /function\s+main\s*\([\s\S]*?\)/g
        newMainDef = 'function main({{var_list}})'
        let param_list = inputs.variables?.map((item) => item.variable).join(', ') || ''
        param_list = param_list ? `{${param_list}}` : ''
        newMainDef = newMainDef.replace('{{var_list}}', param_list)
      } else if (inputs.code_language === CodeLanguage.python3) {
        mainDefRe = /def\s+main\s*\([\s\S]*?\)/g
        const param_list = []
        for (const item of inputs.variables) {
          let param = item.variable
          let param_type = ''
          switch (item.value_type) {
            case VarType.string:
              param_type = ': str'
              break
            case VarType.number:
              param_type = ': float'
              break
            case VarType.object:
              param_type = ': dict'
              break
            case VarType.array:
              param_type = ': list'
              break
            case VarType.arrayNumber:
              param_type = ': list[float]'
              break
            case VarType.arrayString:
              param_type = ': list[str]'
              break
            case VarType.arrayObject:
              param_type = ': list[dict]'
              break
            default:
              break
          }
          param += param_type
          param_list.push(`${param}`)
        }

        newMainDef = `def main(${param_list.join(', ')})`
      } else {
        return code
      }

      const newCode = code.replace(mainDefRe, newMainDef)
      return newCode
    }

    const newInputs = produce(inputs, (draft) => {
      draft.code = generateSyncSignatureCode(draft.code)
    })
    setInputs(newInputs)
  }, [inputs, setInputs])

  const {
    handleVarsChange,
    handleAddVariable: handleAddOutputVariable,
    handleRemoveVariable,
    isShowRemoveVarConfirm,
    hideRemoveVarConfirm,
    onRemoveVarConfirm,
  } = useOutputVarList<CodeNodeType>({
    id,
    inputs,
    setInputs,
    outputKeyOrders,
    onOutputKeyOrdersChange: setOutputKeyOrders,
  })

  const filterVar = useCallback((varPayload: Var) => {
    const supportedVariableTypes: readonly VarType[] = [
      VarType.string,
      VarType.number,
      VarType.integer,
      VarType.boolean,
      VarType.secret,
      VarType.object,
      VarType.array,
      VarType.arrayNumber,
      VarType.arrayString,
      VarType.arrayObject,
      VarType.arrayBoolean,
      VarType.file,
      VarType.arrayFile,
    ]

    return supportedVariableTypes.includes(varPayload.type)
  }, [])

  const handleCodeAndVarsChange = useCallback(
    (code: string, inputVariables: Variable[], outputVariables: OutputVar) => {
      const newInputs = produce(inputs, (draft) => {
        draft.code = code
        draft.variables = inputVariables
        draft.outputs = outputVariables
      })
      setInputs(newInputs)
      syncOutputKeyOrders(outputVariables)
    },
    [inputs, setInputs, syncOutputKeyOrders],
  )
  return {
    readOnly,
    inputs,
    outputKeyOrders,
    handleVarListChange,
    handleAddVariable,
    handleRemoveVariable,
    handleSyncFunctionSignature,
    handleCodeChange,
    handleCodeLanguageChange,
    handleVarsChange,
    filterVar,
    handleAddOutputVariable,
    isShowRemoveVarConfirm,
    hideRemoveVarConfirm,
    onRemoveVarConfirm,
    handleCodeAndVarsChange,
  }
}

export default useConfig
