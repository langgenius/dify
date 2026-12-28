import type { Dispatch, SetStateAction } from 'react'
import type { Props as FormProps } from '@/app/components/workflow/nodes/_base/components/before-run-form/form'
import type { Params as OneStepRunParams } from '@/app/components/workflow/nodes/_base/hooks/use-one-step-run'
// import
import type { ValueSelector } from '@/app/components/workflow/types'
import type { NodeTracing } from '@/types/workflow'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useStoreApi } from 'reactflow'
import { useNodeDataUpdate } from '@/app/components/workflow/hooks/use-node-data-update'
import useOneStepRun from '@/app/components/workflow/nodes/_base/hooks/use-one-step-run'
import { isAgentV2NodeData } from '@/app/components/workflow/nodes/agent-v2/types'
import getAgentV2SingleRunFormParams, {
  getAgentV2SingleRunInputs,
} from '@/app/components/workflow/nodes/agent-v2/use-single-run-form-params'
import useVariableAssignerSingleRunFormParams from '@/app/components/workflow/nodes/assigner/use-single-run-form-params'
import useCodeSingleRunFormParams from '@/app/components/workflow/nodes/code/use-single-run-form-params'
import useDocExtractorSingleRunFormParams from '@/app/components/workflow/nodes/document-extractor/use-single-run-form-params'
import useHttpRequestSingleRunFormParams from '@/app/components/workflow/nodes/http/use-single-run-form-params'
import { isHumanInputV2NodeData } from '@/app/components/workflow/nodes/human-input-v2/types'
import useHumanInputSingleRunFormParams from '@/app/components/workflow/nodes/human-input/hooks/use-single-run-form-params'
import useIfElseSingleRunFormParams from '@/app/components/workflow/nodes/if-else/use-single-run-form-params'
import useIterationSingleRunFormParams from '@/app/components/workflow/nodes/iteration/use-single-run-form-params'
import useKnowledgeBaseSingleRunFormParams from '@/app/components/workflow/nodes/knowledge-base/use-single-run-form-params'
import useKnowledgeRetrievalV2SingleRunFormParams from '@/app/components/workflow/nodes/knowledge-retrieval-v2/use-single-run-form-params'
import useKnowledgeRetrievalSingleRunFormParams from '@/app/components/workflow/nodes/knowledge-retrieval/use-single-run-form-params'
import useLLMSingleRunFormParams from '@/app/components/workflow/nodes/llm/use-single-run-form-params'
import useLoopSingleRunFormParams from '@/app/components/workflow/nodes/loop/use-single-run-form-params'
import useParameterExtractorSingleRunFormParams from '@/app/components/workflow/nodes/parameter-extractor/use-single-run-form-params'
import useQuestionClassifierSingleRunFormParams from '@/app/components/workflow/nodes/question-classifier/use-single-run-form-params'
import useStartSingleRunFormParams from '@/app/components/workflow/nodes/start/use-single-run-form-params'
import useTemplateTransformSingleRunFormParams from '@/app/components/workflow/nodes/template-transform/use-single-run-form-params'
import useToolGetDataForCheckMore from '@/app/components/workflow/nodes/tool/hooks/use-get-data-for-check-more'
import useToolSingleRunFormParams from '@/app/components/workflow/nodes/tool/hooks/use-single-run-form-params'
import useTriggerPluginGetDataForCheckMore from '@/app/components/workflow/nodes/trigger-plugin/use-check-params'
import useVariableAggregatorSingleRunFormParams from '@/app/components/workflow/nodes/variable-assigner/use-single-run-form-params'
import { useStore, useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { BlockEnum, NodeRunningStatus } from '@/app/components/workflow/types'
import { isSupportCustomRunForm } from '@/app/components/workflow/utils/workflow'
import { toast } from '@/app/notifications'
import { VALUE_SELECTOR_DELIMITER as DELIMITER } from '@/config'
import { getExternalAgentSingleRunFormParams } from '@/features/agent-v2/external-agent/workflow-preview/single-run-form-params'
import { getExternalAgentSingleRunScope } from '@/features/agent-v2/external-agent/workflow-preview/use-single-run'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { lastRunQueryKey } from '@/service/workflow-queries'
import { useWorkflowRunValidation } from '../../../../../hooks/use-checklist'
import useInspectVarsCrud from '../../../../../hooks/use-inspect-vars-crud'
import { useNodesSyncDraft } from '../../../../../hooks/use-nodes-sync-draft'
import { useSetWorkflowVarsWithValue } from '../../../../../hooks/use-set-workflow-vars-with-value'
import { useSingleRunAuthorization } from '../../../../../hooks/use-single-run-authorization'
import { TabType } from '../types'

type NodeTypeHook = (params: any) => any

const singleRunFormParamsHooks: Record<BlockEnum, NodeTypeHook | undefined> = {
  [BlockEnum.LLM]: useLLMSingleRunFormParams,
  [BlockEnum.KnowledgeRetrieval]: useKnowledgeRetrievalSingleRunFormParams,
  [BlockEnum.KnowledgeRetrievalV2]: useKnowledgeRetrievalV2SingleRunFormParams,
  [BlockEnum.Code]: useCodeSingleRunFormParams,
  [BlockEnum.TemplateTransform]: useTemplateTransformSingleRunFormParams,
  [BlockEnum.QuestionClassifier]: useQuestionClassifierSingleRunFormParams,
  [BlockEnum.HttpRequest]: useHttpRequestSingleRunFormParams,
  [BlockEnum.Tool]: useToolSingleRunFormParams,
  [BlockEnum.ParameterExtractor]: useParameterExtractorSingleRunFormParams,
  [BlockEnum.Iteration]: useIterationSingleRunFormParams,
  [BlockEnum.Agent]: undefined,
  [BlockEnum.AgentV2]: undefined,
  [BlockEnum.DocExtractor]: useDocExtractorSingleRunFormParams,
  [BlockEnum.Loop]: useLoopSingleRunFormParams,
  [BlockEnum.Start]: useStartSingleRunFormParams,
  [BlockEnum.StartPlaceholder]: undefined,
  [BlockEnum.IfElse]: useIfElseSingleRunFormParams,
  [BlockEnum.VariableAggregator]: useVariableAggregatorSingleRunFormParams,
  [BlockEnum.Assigner]: useVariableAssignerSingleRunFormParams,
  [BlockEnum.KnowledgeBase]: useKnowledgeBaseSingleRunFormParams,
  [BlockEnum.VariableAssigner]: undefined,
  [BlockEnum.End]: undefined,
  [BlockEnum.Answer]: undefined,
  [BlockEnum.ListFilter]: undefined,
  [BlockEnum.IterationStart]: undefined,
  [BlockEnum.LoopStart]: undefined,
  [BlockEnum.LoopEnd]: undefined,
  [BlockEnum.HumanInput]: useHumanInputSingleRunFormParams,
  [BlockEnum.HumanInputV2]: useHumanInputSingleRunFormParams,
  [BlockEnum.DataSource]: undefined,
  [BlockEnum.DataSourceEmpty]: undefined,
  [BlockEnum.TriggerWebhook]: undefined,
  [BlockEnum.TriggerSchedule]: undefined,
  [BlockEnum.TriggerPlugin]: undefined,
}

const getDataForCheckMoreHooks: Record<BlockEnum, NodeTypeHook | undefined> = {
  [BlockEnum.Tool]: useToolGetDataForCheckMore,
  [BlockEnum.LLM]: undefined,
  [BlockEnum.KnowledgeRetrieval]: undefined,
  [BlockEnum.KnowledgeRetrievalV2]: undefined,
  [BlockEnum.Code]: undefined,
  [BlockEnum.TemplateTransform]: undefined,
  [BlockEnum.QuestionClassifier]: undefined,
  [BlockEnum.HttpRequest]: undefined,
  [BlockEnum.ParameterExtractor]: undefined,
  [BlockEnum.Iteration]: undefined,
  [BlockEnum.Agent]: undefined,
  [BlockEnum.AgentV2]: undefined,
  [BlockEnum.DocExtractor]: undefined,
  [BlockEnum.Loop]: undefined,
  [BlockEnum.Start]: undefined,
  [BlockEnum.StartPlaceholder]: undefined,
  [BlockEnum.IfElse]: undefined,
  [BlockEnum.VariableAggregator]: undefined,
  [BlockEnum.End]: undefined,
  [BlockEnum.Answer]: undefined,
  [BlockEnum.VariableAssigner]: undefined,
  [BlockEnum.ListFilter]: undefined,
  [BlockEnum.IterationStart]: undefined,
  [BlockEnum.Assigner]: undefined,
  [BlockEnum.LoopStart]: undefined,
  [BlockEnum.LoopEnd]: undefined,
  [BlockEnum.HumanInput]: undefined,
  [BlockEnum.HumanInputV2]: undefined,
  [BlockEnum.DataSource]: undefined,
  [BlockEnum.DataSourceEmpty]: undefined,
  [BlockEnum.KnowledgeBase]: undefined,
  [BlockEnum.TriggerWebhook]: undefined,
  [BlockEnum.TriggerSchedule]: undefined,
  [BlockEnum.TriggerPlugin]: useTriggerPluginGetDataForCheckMore,
}

const getNoSingleRunFormParams: NodeTypeHook = () => ({})
const getNoDataForCheckMore: NodeTypeHook = () => ({ getData: () => ({}) })

type Params<T> = Omit<OneStepRunParams<T>, 'isRunAfterSingleRun'>

/**
 * Each node type runs its own hooks, so every type gets its own `useLastRun` at module scope. The
 * caller must pick one per mounted panel and never switch it between renders.
 */
const createUseLastRun = (
  useSingleRunFormParams: NodeTypeHook,
  useGetDataForCheckMore: NodeTypeHook,
) => {
  return function useLastRun<T>({ ...oneStepRunParams }: Params<T>) {
    const { conversationVars, systemVars, hasSetInspectVar, nodesWithInspectVars } =
      useInspectVarsCrud()
    const blockType = isHumanInputV2NodeData(oneStepRunParams.data)
      ? BlockEnum.HumanInputV2
      : oneStepRunParams.data.type
    const isStartNode = blockType === BlockEnum.Start
    const isIterationNode = blockType === BlockEnum.Iteration
    const isLoopNode = blockType === BlockEnum.Loop
    const isAggregatorNode = blockType === BlockEnum.VariableAggregator
    const isCustomRunNode = isSupportCustomRunForm(blockType)
    const isHumanInputNode =
      blockType === BlockEnum.HumanInput || blockType === BlockEnum.HumanInputV2
    const { handleSyncWorkflowDraft } = useNodesSyncDraft()
    const { getData: getDataForCheckMore } = useGetDataForCheckMore({
      id: oneStepRunParams.id,
      payload: oneStepRunParams.data,
    })

    const { id, resource, data } = oneStepRunParams
    const flowStore = useStoreApi()
    const { handleNodeDataUpdate } = useNodeDataUpdate()
    const externalSubmissionRef = useRef<string | undefined>(undefined)
    const externalScope = getExternalAgentSingleRunScope(resource, id, data)
    const isNativeAgent = !externalScope && isAgentV2NodeData(data)
    const currentSingleRunScope = externalScope ?? null
    const [singleRunTabScope, setSingleRunTabScope] = useState<string | null>()
    const isRunAfterSingleRun = singleRunTabScope === currentSingleRunScope
    const setIsRunAfterSingleRun: Dispatch<SetStateAction<boolean>> = (action) => {
      setSingleRunTabScope((previousScope) => {
        const show =
          typeof action === 'function' ? action(previousScope === currentSingleRunScope) : action
        return show ? currentSingleRunScope : undefined
      })
    }
    const getCurrentData = () =>
      flowStore
        .getState()
        .getNodes()
        .find((node) => node.id === id)?.data
    const scopeIsCurrent = () =>
      !externalScope ||
      getExternalAgentSingleRunScope(resource, id, getCurrentData()) === externalScope
    const externalIsBusy = () => {
      if (!externalScope) return false
      const status = getCurrentData()?._singleRunningStatus
      return (
        externalSubmissionRef.current === externalScope ||
        status === NodeRunningStatus.Running ||
        status === NodeRunningStatus.Paused ||
        data._singleRunningStatus === NodeRunningStatus.Running ||
        data._singleRunningStatus === NodeRunningStatus.Paused
      )
    }
    const { disabledReason: singleRunDisabledReason, usesAppUserAuth } = useSingleRunAuthorization(
      id,
      data,
    )
    const oneStepRunRes = useOneStepRun({
      ...oneStepRunParams,
      iteratorInputKey: blockType === BlockEnum.Iteration ? `${id}.input_selector` : '',
      moreDataForCheckValid: {
        ...getDataForCheckMore(),
        ...(usesAppUserAuth ? { notAuthed: false } : {}),
      },
      isRunAfterSingleRun,
    })

    const { warningNodes } = useWorkflowRunValidation()
    const blockIfChecklistFailed = () => {
      const warningForNode = warningNodes.find((item) => item.id === id)
      if (!warningForNode) return false

      if (warningForNode.unConnected && warningForNode.errorMessages.length === 0) return false

      const message = warningForNode.errorMessages[0] || 'This node has unresolved checklist issues'
      toast.error(message)
      return true
    }

    const {
      hideSingleRun,
      handleRun: doCallRunApi,
      getInputVars,
      getInputVarsFromSelectors,
      toVarInputs,
      varSelectorsToVarInputs,
      runInputData,
      setRunInputData,
      showSingleRun,
      runResult,
      iterationRunResult,
      loopRunResult,
      setNodeRunning,
      checkValid,
    } = oneStepRunRes

    const singleRunFormParamsInput = {
      id,
      payload: data,
      runInputData,
      getInputVars,
      getInputVarsFromSelectors,
      setRunInputData,
      toVarInputs,
      varSelectorsToVarInputs,
      runResult,
      iterationRunResult,
      loopRunResult,
    }
    // Agent nodes have no form params hook of their own; their params are plain functions.
    const typedSingleRunParams = useSingleRunFormParams(singleRunFormParamsInput)
    const singleRunParams = externalScope
      ? getExternalAgentSingleRunFormParams(singleRunFormParamsInput)
      : isNativeAgent
        ? getAgentV2SingleRunFormParams({ ...singleRunFormParamsInput, payload: data })
        : typedSingleRunParams
    // Iteration and Loop single runs collect their child executions in
    // iterationRunResult/loopRunResult. Their form params fold those children into
    // nodeInfo.details, which Last Run needs to offer the child logs (issue #46165).
    // Other nodes keep the raw single-run result.
    const containerNodeInfo = (singleRunParams as { nodeInfo?: NodeTracing | null }).nodeInfo
    const nodeInfo =
      (isIterationNode || isLoopNode) && containerNodeInfo ? containerNodeInfo : runResult

    const toSubmitData = useCallback(
      (data: Record<string, any>) => {
        if (!isIterationNode && !isLoopNode) return data

        const allVarObject = singleRunParams?.allVarObject || {}
        const formattedData: Record<string, any> = {}
        Object.keys(allVarObject).forEach((key) => {
          const [varSectorStr, nodeId] = key.split(DELIMITER)
          formattedData[`${nodeId}.${allVarObject[key].inSingleRunPassedKey}`] = data[varSectorStr!]
        })
        if (isIterationNode) {
          const iteratorInputKey = `${id}.input_selector`
          formattedData[iteratorInputKey] = data[iteratorInputKey]
        }
        return formattedData
      },
      [isIterationNode, isLoopNode, singleRunParams?.allVarObject, id],
    )

    const callRunApi = (data: Record<string, any>, cb?: () => void) => {
      if (externalScope && externalSubmissionRef.current === externalScope) return
      if (externalScope) externalSubmissionRef.current = externalScope
      const release = () => {
        if (externalSubmissionRef.current === externalScope)
          externalSubmissionRef.current = undefined
      }
      let submitted = false
      const failToStart = () => {
        if (!externalScope || submitted || externalSubmissionRef.current !== externalScope) return
        release()
        if (scopeIsCurrent())
          handleNodeDataUpdate({ id, data: { _singleRunningStatus: NodeRunningStatus.Failed } })
      }
      const sync = handleSyncWorkflowDraft(true, true, {
        onSuccess() {
          if (!scopeIsCurrent()) {
            release()
            return
          }
          submitted = true
          const execution = doCallRunApi(toSubmitData(data))
          if (externalScope) void execution.then(release, release)
          cb?.()
        },
        onError: failToStart,
        onSettled: failToStart,
      })
      if (externalScope) void Promise.resolve(sync).then(failToStart, failToStart)
    }
    const workflowStore = useWorkflowStore()
    const { fetchInspectVars } = useSetWorkflowVarsWithValue()
    const { setInitShowLastRunTab, setShowVariableInspectPanel } = workflowStore.getState()
    const initShowLastRunTab = useStore((s) => s.initShowLastRunTab)
    const [tabType, setTabType] = useState<TabType>(
      initShowLastRunTab ? TabType.lastRun : TabType.settings,
    )
    const [prevInitShowLastRunTab, setPrevInitShowLastRunTab] = useState(initShowLastRunTab)
    if (prevInitShowLastRunTab !== initShowLastRunTab) {
      setPrevInitShowLastRunTab(initShowLastRunTab)
      if (initShowLastRunTab) setTabType(TabType.lastRun)
    }

    useEffect(() => {
      if (initShowLastRunTab) setInitShowLastRunTab(false)
    }, [initShowLastRunTab, setInitShowLastRunTab])
    const queryClient = useQueryClient()
    const invalidLastRun = useCallback(
      () => invalidateQueryKeys(queryClient, [lastRunQueryKey(resource, id)]),
      [queryClient, id, resource],
    )

    const handleTabClicked = useCallback(
      (type: TabType) => {
        setSingleRunTabScope(undefined)
        setTabType(type)
      },
      [setSingleRunTabScope],
    )

    const hasDraftValue = ([nodeId, name, ...path]: ValueSelector) => {
      if (!nodeId || !name) return false
      if (!isNativeAgent) return hasSetInspectVar(nodeId, name, systemVars, conversationVars)

      const vars =
        nodeId === 'conversation'
          ? conversationVars
          : nodeId === 'sys'
            ? systemVars
            : nodesWithInspectVars.find((node) => node.nodeId === nodeId)?.vars
      const targetVar = vars?.find(({ selector }) => {
        const draftName = selector[1]
        return (nodeId === 'sys' ? draftName?.replace('sys.', '') : draftName) === name
      })
      if (!targetVar) return false
      if (path.length === 0) return true
      // The server loads full draft values when the inspector only has a summary or preview.
      if (!Object.hasOwn(targetVar, 'value') || targetVar.is_truncated) return true

      let value = targetVar.value
      for (const key of path) {
        if (
          !value ||
          typeof value !== 'object' ||
          Array.isArray(value) ||
          !Object.hasOwn(value, key)
        )
          return false
        value = value[key]
      }
      return value !== undefined
    }

    const getExistVarValuesInForms = (forms: FormProps[]) => {
      if (!forms || forms.length === 0) return []

      const valuesArr = forms.map((form) => {
        const values: Record<string, boolean> = {}
        form.inputs.forEach(({ variable, getVarValueFromDependent }) => {
          const isGetValueFromDependent = getVarValueFromDependent || !variable.includes('.')
          if (isGetValueFromDependent && !singleRunParams?.getDependentVar) return

          const selector = isGetValueFromDependent
            ? singleRunParams?.getDependentVar(variable) || []
            : variable.slice(1, -1).split('.')
          if (!selector || selector.length === 0) return
          if (!isStartNode && selector[0] === id) {
            // inner vars like loop vars
            values[variable] = true
            return
          }
          if (hasDraftValue(selector)) values[variable] = true
        })
        return values
      })
      return valuesArr
    }

    const isAllVarsHasValue = (vars?: ValueSelector[]) => {
      if (!vars || vars.length === 0) return true
      return vars.every(hasDraftValue)
    }

    const isSomeVarsHasValue = (vars?: ValueSelector[]) => {
      if (!vars || vars.length === 0) return true
      return vars.some((varItem) => {
        const [nodeId, varName] = varItem.slice(0, 2)
        const inspectVarValue = hasSetInspectVar(nodeId!, varName!, systemVars, conversationVars) // also detect system var , env and  conversation var
        return inspectVarValue
      })
    }
    const getFilteredExistVarForms = (forms: FormProps[]) => {
      if (!forms || forms.length === 0) return []

      const existVarValuesInForms = getExistVarValuesInForms(forms)

      const res = forms
        .map((form, i) => {
          const existVarValuesInForm = existVarValuesInForms[i]
          const newForm = { ...form }
          const inputs = form.inputs.filter((input) => {
            return !(input.variable in existVarValuesInForm!)
          })
          newForm.inputs = inputs
          return newForm
        })
        .filter((form) => form.inputs.length > 0)
      return res
    }

    const checkAggregatorVarsSet = (vars: ValueSelector[][]) => {
      if (!vars || vars.length === 0) return true
      // in each group, at last one set is ok
      return vars.every((varItem) => {
        return isSomeVarsHasValue(varItem)
      })
    }

    const handleRunWithParams = async (data: Record<string, any>) => {
      if (singleRunDisabledReason || externalIsBusy()) return
      if (blockIfChecklistFailed()) return
      const { isValid } = checkValid()
      if (!isValid) return
      setNodeRunning()
      setIsRunAfterSingleRun(true)
      setTabType(TabType.lastRun)
      const inputs = isNativeAgent
        ? getAgentV2SingleRunInputs(getFilteredExistVarForms(singleRunParams.forms), data)
        : data
      callRunApi(inputs, () => {
        void invalidLastRun()
      })
      hideSingleRun()
    }

    const handleAfterCustomSingleRun = async () => {
      if (blockType === BlockEnum.HumanInputV2) {
        await fetchInspectVars({})
        workflowStore.getState().setCurrentFocusNodeId(null)
        setTabType(TabType.settings)
        setShowVariableInspectPanel(true)
        hideSingleRun()
        return
      }
      void invalidLastRun()
      setTabType(TabType.lastRun)
      hideSingleRun()
    }

    const showSingleRunWithDraftSync = () => {
      void handleSyncWorkflowDraft(true)
      showSingleRun()
    }

    const handleSingleRun = () => {
      if (singleRunDisabledReason || externalIsBusy()) return
      if (blockIfChecklistFailed()) return
      const { isValid } = checkValid()
      if (!isValid) return
      if (
        blockType === BlockEnum.TriggerWebhook ||
        blockType === BlockEnum.TriggerPlugin ||
        blockType === BlockEnum.TriggerSchedule
      )
        setShowVariableInspectPanel(true)
      if (isCustomRunNode || isHumanInputNode) {
        showSingleRunWithDraftSync()
        return
      }
      const vars = singleRunParams?.getDependentVars?.()
      // no need to input params
      if (isAggregatorNode ? checkAggregatorVarsSet(vars) : isAllVarsHasValue(vars)) {
        callRunApi({}, async () => {
          setIsRunAfterSingleRun(true)
          setNodeRunning()
          void invalidLastRun()
          setTabType(TabType.lastRun)
        })
      } else {
        showSingleRunWithDraftSync()
      }
    }

    return {
      ...oneStepRunRes,
      tabType,
      isRunAfterSingleRun,
      setIsRunAfterSingleRun,
      setTabType: handleTabClicked,
      handleAfterCustomSingleRun,
      singleRunParams,
      nodeInfo,
      setRunInputData,
      handleSingleRun,
      singleRunDisabledReason,
      handleRunWithParams,
      getExistVarValuesInForms,
      getFilteredExistVarForms,
    }
  }
}

export type UseLastRun = ReturnType<typeof createUseLastRun>

export const defaultUseLastRun = createUseLastRun(getNoSingleRunFormParams, getNoDataForCheckMore)

export const lastRunHooks = Object.fromEntries(
  Object.values(BlockEnum).map((type) => [
    type,
    singleRunFormParamsHooks[type] || getDataForCheckMoreHooks[type]
      ? createUseLastRun(
          singleRunFormParamsHooks[type] ?? getNoSingleRunFormParams,
          getDataForCheckMoreHooks[type] ?? getNoDataForCheckMore,
        )
      : defaultUseLastRun,
  ]),
) as Record<BlockEnum, UseLastRun>
