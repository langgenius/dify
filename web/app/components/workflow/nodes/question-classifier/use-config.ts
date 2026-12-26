import type { Memory, ValueSelector, Var } from '../../types'
import type { QuestionClassifierNodeType } from './types'
import type { Topic } from '@/app/components/workflow/nodes/_base/components/branch-list/types'
import { produce } from 'immer'
import { useAtomValue } from 'jotai'
import { startTransition, useCallback, useEffect, useEffectEvent, useRef } from 'react'
import { useUpdateNodeInternals } from 'reactflow'
import { checkHasQueryBlock } from '@/app/components/base/prompt-editor/constants'
import { ModelTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { useModelListAndDefaultModelAndCurrentProviderAndModel } from '@/app/components/header/account-setting/model-provider-page/hooks'
import {
  editorResourceKindAtom,
  isChatflowAtom,
} from '@/app/components/workflow/editor-resource/state'
import useNodeCrud from '@/app/components/workflow/nodes/_base/hooks/use-node-crud'
import useConfigVision from '../../hooks/use-config-vision'
import { useNodesReadOnly, useWorkflowGraph } from '../../hooks/use-workflow'
import { useStore } from '../../store/workflow'
import { BlockEnum, VarType } from '../../types'
import useAvailableVarList from '../_base/hooks/use-available-var-list'

const useConfig = (id: string, payload: QuestionClassifierNodeType) => {
  const updateNodeInternals = useUpdateNodeInternals()
  const { nodesReadOnly: readOnly } = useNodesReadOnly()
  const isChatflow = useAtomValue(isChatflowAtom)
  const resourceKind = useAtomValue(editorResourceKindAtom)
  const isSnippetFlow = resourceKind === 'snippet'
  const defaultConfig = useStore((s) => s.nodesDefaultConfigs)?.[payload.type]
  const { getBeforeNodesInSameBranch } = useWorkflowGraph()
  const startNode = getBeforeNodesInSameBranch(id).find(
    (node) => node.data.type === BlockEnum.Start,
  )
  const startNodeId = startNode?.id
  const { inputs, setInputs: doSetInputs } = useNodeCrud<QuestionClassifierNodeType>(id, payload)
  const inputRef = useRef(inputs)
  const setInputs = useCallback(
    (newInputs: QuestionClassifierNodeType) => {
      doSetInputs(newInputs)
      inputRef.current = newInputs
    },
    [doSetInputs],
  )
  useEffect(() => {
    inputRef.current = inputs
  }, [inputs])

  const pendingVisionSyncModelRef = useRef<{
    provider: string
    name: string
    mode?: string
  } | null>(null)
  const { currentProvider, currentModel } = useModelListAndDefaultModelAndCurrentProviderAndModel(
    ModelTypeEnum.textGeneration,
  )

  const model = inputs.model
  const modelMode = inputs.model?.mode
  const isChatModel = modelMode === 'chat'

  const handleVisionChange = (newPayload: QuestionClassifierNodeType['vision']) => {
    const newInputs = produce(inputRef.current, (draft) => {
      draft.vision = newPayload
    })
    setInputs(newInputs)
  }

  const {
    isVisionModel,
    handleVisionResolutionEnabledChange,
    handleVisionResolutionChange,
    handleModelChanged: handleVisionConfigAfterModelChanged,
  } = useConfigVision(model, {
    payload: inputs.vision,
    onChange: handleVisionChange,
  })

  const handleModelChanged = useCallback(
    (model: { provider: string; modelId: string; mode?: string }) => {
      const newInputs = produce(inputRef.current, (draft) => {
        draft.model.provider = model.provider
        draft.model.name = model.modelId
        draft.model.mode = model.mode!
      })
      setInputs(newInputs)
      pendingVisionSyncModelRef.current = {
        provider: model.provider,
        name: model.modelId,
        mode: model.mode,
      }
    },
    [setInputs],
  )

  useEffect(() => {
    if (currentProvider?.provider && currentModel?.model && !model.provider) {
      startTransition(() => {
        handleModelChanged({
          provider: currentProvider?.provider,
          modelId: currentModel?.model,
          mode: currentModel?.model_properties?.mode as string | undefined,
        })
      })
    }
  }, [model.provider, currentProvider, currentModel, handleModelChanged])

  const handleCompletionParamsChange = (newParams: Record<string, unknown>) => {
    const newInputs = produce(inputs, (draft) => {
      draft.model.completion_params = newParams
    })
    setInputs(newInputs)
  }

  const syncVisionConfigAfterModelChanged = useEffectEvent(() => {
    startTransition(() => {
      handleVisionConfigAfterModelChanged()
    })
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
  }, [model.provider, model.name, model.mode])

  const handleQueryVarChange = (newVar: ValueSelector | string) => {
    const newInputs = produce(inputs, (draft) => {
      draft.query_variable_selector = newVar as ValueSelector
    })
    setInputs(newInputs)
  }

  useEffect(() => {
    const isReady = defaultConfig && Object.keys(defaultConfig).length > 0
    if (!isReady) return

    const currentInputs = inputRef.current
    let shouldUpdate = false

    const nextInputs = produce(currentInputs, (draft) => {
      if (!draft.model) draft.model = defaultConfig.model

      if (!draft.classes) draft.classes = defaultConfig.classes

      if (!draft._targetBranches) draft._targetBranches = defaultConfig._targetBranches

      if (!draft.vision) draft.vision = defaultConfig.vision

      if (
        !isSnippetFlow &&
        draft.query_variable_selector.length === 0 &&
        isChatflow &&
        startNodeId
      ) {
        draft.query_variable_selector = [startNodeId, 'sys.query']
        shouldUpdate = true
      }

      if (!currentInputs.model && defaultConfig.model) shouldUpdate = true

      if (!currentInputs.classes && defaultConfig.classes) shouldUpdate = true

      if (!currentInputs._targetBranches && defaultConfig._targetBranches) shouldUpdate = true

      if (!currentInputs.vision && defaultConfig.vision) shouldUpdate = true
    })

    if (!shouldUpdate) return

    startTransition(() => {
      setInputs(nextInputs)
    })
  }, [defaultConfig, isChatflow, isSnippetFlow, setInputs, startNodeId])

  const handleClassesChange = (newClasses: Topic[]) => {
    const newInputs = produce(inputs, (draft) => {
      draft.classes = newClasses
      draft._targetBranches = newClasses.map((item: Topic) => ({
        id: item.id,
        name: item.name,
      }))
    })
    setInputs(newInputs)
  }

  const filterInputVar = (varPayload: Var) => {
    const scalarVariableTypes: readonly VarType[] = [VarType.number, VarType.string]

    return scalarVariableTypes.includes(varPayload.type)
  }

  const filterVisionInputVar = (varPayload: Var) => {
    const fileVariableTypes: readonly VarType[] = [VarType.file, VarType.arrayFile]

    return fileVariableTypes.includes(varPayload.type)
  }

  const { availableVars, availableNodesWithParent } = useAvailableVarList(id, {
    onlyLeafNodeVar: false,
    filterVar: filterInputVar,
  })

  const { availableVars: availableVisionVars } = useAvailableVarList(id, {
    onlyLeafNodeVar: false,
    filterVar: filterVisionInputVar,
  })

  const hasSetBlockStatus = {
    history: false,
    query: isChatflow ? checkHasQueryBlock(inputs.instruction) : false,
    context: false,
  }

  const handleInstructionChange = (instruction: string) => {
    const newInputs = produce(inputs, (draft) => {
      draft.instruction = instruction
    })
    setInputs(newInputs)
  }

  const handleMemoryChange = (memory?: Memory) => {
    const newInputs = produce(inputs, (draft) => {
      draft.memory = memory
    })
    setInputs(newInputs)
  }

  const filterVar = (varPayload: Var) => {
    return varPayload.type === VarType.string
  }

  const handleSortTopic = (newTopics: (Topic & { id: string })[]) => {
    const newInputs = produce(inputs, (draft) => {
      const sortedTopics = newTopics.filter(Boolean)
      draft.classes = sortedTopics.map((item) => ({
        id: item.id,
        name: item.name,
        label: item.label,
      }))
      draft._targetBranches = sortedTopics.map((item) => ({
        id: item.id,
        name: item.name,
      }))
    })
    setInputs(newInputs)
    updateNodeInternals(id)
  }

  return {
    readOnly,
    inputs,
    handleModelChanged,
    isChatflow,
    isChatModel,
    handleCompletionParamsChange,
    handleQueryVarChange,
    filterVar,
    handleTopicsChange: handleClassesChange,
    hasSetBlockStatus,
    availableVars,
    availableNodesWithParent,
    availableVisionVars,
    handleInstructionChange,
    handleMemoryChange,
    isVisionModel,
    handleVisionResolutionEnabledChange,
    handleVisionResolutionChange,
    handleSortTopic,
  }
}

export default useConfig
