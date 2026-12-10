import type { Memory, MoreInfo, ValueSelector, Var } from '../../types'
import type { Param, ParameterExtractorNodeType, ReasoningModeType } from './types'
import { produce } from 'immer'
import { useAtomValue } from 'jotai'
import { useCallback, useEffect, useEffectEvent, useRef, useState } from 'react'
import { checkHasQueryBlock } from '@/app/components/base/prompt-editor/constants'
import { ModelTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import {
  useModelListAndDefaultModelAndCurrentProviderAndModel,
  useTextGenerationCurrentProviderAndModelAndModelList,
} from '@/app/components/header/account-setting/model-provider-page/hooks'
import { isChatflowAtom } from '@/app/components/workflow/editor-resource/state'
import useAvailableVarList from '@/app/components/workflow/nodes/_base/hooks/use-available-var-list'
import useNodeCrud from '@/app/components/workflow/nodes/_base/hooks/use-node-crud'
import { supportFunctionCall } from '@/utils/tool-call'
import useConfigVision from '../../hooks/use-config-vision'
import useInspectVarsCrud from '../../hooks/use-inspect-vars-crud'
import { useNodesReadOnly, useWorkflow } from '../../hooks/use-workflow'
import { useStore } from '../../store/workflow'
import { ChangeType, VarType } from '../../types'

const useConfig = (id: string, payload: ParameterExtractorNodeType) => {
  const { deleteNodeInspectorVars, renameInspectVarName } = useInspectVarsCrud()
  const { nodesReadOnly: readOnly } = useNodesReadOnly()
  const { handleOutVarRenameChange } = useWorkflow()
  const isChatflow = useAtomValue(isChatflowAtom)

  const defaultConfig = useStore((s) => s.nodesDefaultConfigs)?.[payload.type]

  const [defaultRolePrefix, setDefaultRolePrefix] = useState<{ user: string; assistant: string }>({
    user: '',
    assistant: '',
  })
  const { inputs, setInputs: doSetInputs } = useNodeCrud<ParameterExtractorNodeType>(id, payload)
  const inputRef = useRef(inputs)

  useEffect(() => {
    inputRef.current = inputs
  }, [inputs])

  const setInputs = useCallback(
    (newInputs: ParameterExtractorNodeType) => {
      if (newInputs.memory && !newInputs.memory.role_prefix) {
        const newPayload = produce(newInputs, (draft) => {
          draft.memory!.role_prefix = defaultRolePrefix
        })
        doSetInputs(newPayload)
        inputRef.current = newPayload
        return
      }
      doSetInputs(newInputs)
      inputRef.current = newInputs
    },
    [doSetInputs, defaultRolePrefix],
  )

  const filterVar = useCallback((varPayload: Var) => {
    const stringVariableTypes: readonly VarType[] = [VarType.string]

    return stringVariableTypes.includes(varPayload.type)
  }, [])

  const handleInputVarChange = useCallback(
    (newInputVar: ValueSelector | string) => {
      const newInputs = produce(inputs, (draft) => {
        draft.query = (newInputVar as ValueSelector) || []
      })
      setInputs(newInputs)
    },
    [inputs, setInputs],
  )

  const handleExactParamsChange = useCallback(
    (newParams: Param[], moreInfo?: MoreInfo) => {
      const newInputs = produce(inputs, (draft) => {
        draft.parameters = newParams
      })
      setInputs(newInputs)

      if (moreInfo && moreInfo?.type === ChangeType.changeVarName && moreInfo.payload) {
        handleOutVarRenameChange(
          id,
          [id, moreInfo.payload.beforeKey],
          [id, moreInfo.payload.afterKey!],
        )
        void renameInspectVarName(id, moreInfo.payload.beforeKey, moreInfo.payload.afterKey!)
      } else {
        void deleteNodeInspectorVars(id)
      }
    },
    [
      deleteNodeInspectorVars,
      handleOutVarRenameChange,
      id,
      inputs,
      renameInspectVarName,
      setInputs,
    ],
  )

  const addExtractParameter = useCallback(
    (payload: Param) => {
      const newInputs = produce(inputs, (draft) => {
        if (!draft.parameters) draft.parameters = []
        draft.parameters.push(payload)
      })
      setInputs(newInputs)
      void deleteNodeInspectorVars(id)
    },
    [deleteNodeInspectorVars, id, inputs, setInputs],
  )

  // model
  const model = inputs.model || {
    provider: '',
    name: '',
    mode: 'chat' as const,
    completion_params: {
      temperature: 0.7,
    },
  }
  const modelMode = inputs.model?.mode
  const isChatModel = modelMode === 'chat'
  const isCompletionModel = modelMode === 'completion'

  const {
    isVisionModel,
    handleVisionResolutionEnabledChange,
    handleVisionResolutionChange,
    handleModelChanged: handleVisionConfigAfterModelChanged,
  } = useConfigVision(model, {
    payload: inputs.vision,
    onChange: (newPayload) => {
      const newInputs = produce(inputRef.current, (draft) => {
        draft.vision = newPayload
      })
      setInputs(newInputs)
    },
  })

  const appendDefaultPromptConfig = useCallback(
    (draft: ParameterExtractorNodeType, defaultConfig: any, _passInIsChatMode?: boolean) => {
      const promptTemplates = defaultConfig.prompt_templates
      if (!isChatModel) {
        setDefaultRolePrefix({
          user: promptTemplates.completion_model.conversation_histories_role.user_prefix,
          assistant: promptTemplates.completion_model.conversation_histories_role.assistant_prefix,
        })
      }
    },
    [isChatModel],
  )

  const pendingVisionSyncModelRef = useRef<{
    provider: string
    name: string
    mode?: string
  } | null>(null)
  const { currentProvider, currentModel } = useModelListAndDefaultModelAndCurrentProviderAndModel(
    ModelTypeEnum.textGeneration,
  )

  const handleModelChanged = useCallback(
    (model: { provider: string; modelId: string; mode?: string }) => {
      const newInputs = produce(inputRef.current, (draft) => {
        draft.model.provider = model.provider
        draft.model.name = model.modelId
        draft.model.mode = model.mode!
        const isModeChange = model.mode !== inputRef.current.model?.mode
        if (isModeChange && defaultConfig && Object.keys(defaultConfig).length > 0)
          appendDefaultPromptConfig(draft, defaultConfig, model.mode === 'chat')
      })
      setInputs(newInputs)
      pendingVisionSyncModelRef.current = {
        provider: model.provider,
        name: model.modelId,
        mode: model.mode,
      }
    },
    [setInputs, defaultConfig, appendDefaultPromptConfig],
  )

  useEffect(() => {
    if (currentProvider?.provider && currentModel?.model && !model.provider) {
      handleModelChanged({
        provider: currentProvider?.provider,
        modelId: currentModel?.model,
        mode: currentModel?.model_properties?.mode as string,
      })
    }
  }, [model?.provider, currentProvider, currentModel, handleModelChanged])

  const syncVisionConfigAfterModelChanged = useEffectEvent(() => {
    handleVisionConfigAfterModelChanged()
  })

  // change to vision model to set vision enabled, else disabled
  useEffect(() => {
    const pendingModel = pendingVisionSyncModelRef.current
    if (
      !pendingModel ||
      model.provider !== pendingModel.provider ||
      model.name !== pendingModel.name ||
      model.mode !== pendingModel.mode
    )
      return
    pendingVisionSyncModelRef.current = null
    syncVisionConfigAfterModelChanged()
  }, [isVisionModel, model.provider, model.name, model.mode])

  const { currentModel: currModel } = useTextGenerationCurrentProviderAndModelAndModelList({
    provider: model.provider,
    model: model.name,
  })

  const isSupportFunctionCall = supportFunctionCall(currModel?.features)

  const filterInputVar = useCallback((varPayload: Var) => {
    const scalarVariableTypes: readonly VarType[] = [VarType.number, VarType.string]

    return scalarVariableTypes.includes(varPayload.type)
  }, [])

  const { availableVars, availableNodesWithParent } = useAvailableVarList(id, {
    onlyLeafNodeVar: false,
    filterVar: filterInputVar,
  })

  const handleCompletionParamsChange = useCallback(
    (newParams: Record<string, any>) => {
      const newInputs = produce(inputs, (draft) => {
        draft.model.completion_params = newParams
      })
      setInputs(newInputs)
    },
    [inputs, setInputs],
  )

  const handleInstructionChange = useCallback(
    (newInstruction: string) => {
      const newInputs = produce(inputs, (draft) => {
        draft.instruction = newInstruction
      })
      setInputs(newInputs)
    },
    [inputs, setInputs],
  )

  const hasSetBlockStatus = {
    history: false,
    query: isChatflow ? checkHasQueryBlock(inputs.instruction) : false,
    context: false,
  }

  const handleMemoryChange = useCallback(
    (newMemory?: Memory) => {
      const newInputs = produce(inputs, (draft) => {
        draft.memory = newMemory
      })
      setInputs(newInputs)
    },
    [inputs, setInputs],
  )

  const handleReasoningModeChange = useCallback(
    (newReasoningMode: ReasoningModeType) => {
      const newInputs = produce(inputs, (draft) => {
        draft.reasoning_mode = newReasoningMode
      })
      setInputs(newInputs)
    },
    [inputs, setInputs],
  )

  const handleImportFromTool = useCallback(
    (params: Param[]) => {
      const newInputs = produce(inputs, (draft) => {
        draft.parameters = params
      })
      setInputs(newInputs)
    },
    [inputs, setInputs],
  )

  return {
    readOnly,
    handleInputVarChange,
    filterVar,
    isChatflow,
    inputs,
    isChatModel,
    isCompletionModel,
    handleModelChanged,
    handleCompletionParamsChange,
    handleImportFromTool,
    handleExactParamsChange,
    addExtractParameter,
    handleInstructionChange,
    hasSetBlockStatus,
    availableVars,
    availableNodesWithParent,
    isSupportFunctionCall,
    handleReasoningModeChange,
    handleMemoryChange,
    isVisionModel,
    handleVisionResolutionEnabledChange,
    handleVisionResolutionChange,
  }
}

export default useConfig
