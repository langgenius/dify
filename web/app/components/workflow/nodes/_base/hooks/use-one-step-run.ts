import type { DraftWorkflowNodeRunPayload } from '@dify/contracts/api/console/apps/types.gen'
import type { TFunction } from 'i18next'
import type { EditorResource } from '@/app/components/workflow/editor-resource/resource'
import type {
  CommonNodeType,
  InputVar,
  TriggerNodeType,
  ValueSelector,
  Var,
  Variable,
} from '@/app/components/workflow/types'
import type { StreamRequest } from '@/service/event-stream'
import type { NodeTracing } from '@/types/workflow'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import unionBy from 'es-toolkit/compat/unionBy'
import { noop } from 'es-toolkit/function'
import { produce } from 'immer'
import { useCallback, useEffect, useEffectEvent, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useStoreApi } from 'reactflow'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import { getInputVars as doGetInputVars } from '@/app/components/base/prompt-editor/constants'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import { getEditorResourceId, isChatflow } from '@/app/components/workflow/editor-resource/resource'
import { getNodeInfoById } from '@/app/components/workflow/nodes/_base/components/variable/node-used-vars'
import { toNodeOutputVars } from '@/app/components/workflow/nodes/_base/components/variable/utils'
import {
  isConversationVar,
  isENV,
  isSystemVar,
} from '@/app/components/workflow/nodes/_base/components/variable/var-prefix'
import AgentV2Default from '@/app/components/workflow/nodes/agent-v2/default'
import { isAgentV2NodeData } from '@/app/components/workflow/nodes/agent-v2/types'
import Assigner from '@/app/components/workflow/nodes/assigner/default'
import CodeDefault from '@/app/components/workflow/nodes/code/default'
import DocumentExtractorDefault from '@/app/components/workflow/nodes/document-extractor/default'
import HTTPDefault from '@/app/components/workflow/nodes/http/default'
import HumanInputV2Default from '@/app/components/workflow/nodes/human-input-v2/default'
import HumanInputDefault from '@/app/components/workflow/nodes/human-input/default'
import IfElseDefault from '@/app/components/workflow/nodes/if-else/default'
import IterationDefault from '@/app/components/workflow/nodes/iteration/default'
import KnowledgeRetrievalV2Default from '@/app/components/workflow/nodes/knowledge-retrieval-v2/default'
import KnowledgeRetrievalDefault from '@/app/components/workflow/nodes/knowledge-retrieval/default'
import LLMDefault from '@/app/components/workflow/nodes/llm/default'
import LoopDefault from '@/app/components/workflow/nodes/loop/default'
import ParameterExtractorDefault from '@/app/components/workflow/nodes/parameter-extractor/default'
import QuestionClassifyDefault from '@/app/components/workflow/nodes/question-classifier/default'
import TemplateTransformDefault from '@/app/components/workflow/nodes/template-transform/default'
import ToolDefault from '@/app/components/workflow/nodes/tool/default'
import VariableAssigner from '@/app/components/workflow/nodes/variable-assigner/default'
import { useStore, useWorkflowStore } from '@/app/components/workflow/store/workflow'
import {
  BlockEnum,
  InputVarType,
  NodeRunningStatus,
  VarType,
  WorkflowRunningStatus,
} from '@/app/components/workflow/types'
import { getNodeCatalogType } from '@/app/components/workflow/utils/node'
import { EVENT_WORKFLOW_STOP } from '@/app/components/workflow/variable-inspect/types'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import { useEventEmitterSubscription } from '@/context/event-emitter'
import { useExternalAgentSingleRun } from '@/features/agent-v2/external-agent/workflow-preview/use-single-run'
import { consoleClient, consoleQuery } from '@/service/console'
import { streamEvents } from '@/service/event-stream'
import { markErrorHandled } from '@/service/handled-error'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { fetchNodeInspectVars, singleNodeRun } from '@/service/workflow'
import { lastRunQueryKey } from '@/service/workflow-queries'
import { getErrorMessage } from '@/utils/error-message'
import useInspectVarsCrud from '../../../hooks/use-inspect-vars-crud'
import { useNodeDataUpdate } from '../../../hooks/use-node-data-update'
import { useWorkflowGraph } from '../../../hooks/use-workflow'
import useMatchSchemaType from '../components/variable/use-match-schema-type'

/** A failure this hook already toasted, so the run's catch does not report it again. */
const handledError = (message: string) => {
  const error = new Error(message)
  markErrorHandled(error)
  return error
}

// Iteration and loop runs report their progress as an event stream.
function getContainerNodeRunRequest(
  resource: EditorResource,
  type: 'iteration' | 'loop',
  nodeId: string,
  inputs: Record<string, unknown>,
): StreamRequest {
  const body = { inputs }
  switch (resource.kind) {
    case 'app': {
      const params = { app_id: resource.appId, node_id: nodeId }
      if (resource.mode === 'advanced-chat')
        return type === 'iteration'
          ? (options) =>
              consoleClient.apps.byAppId.advancedChat.workflows.draft.iteration.nodes.byNodeId.run.post(
                { params, body },
                options,
              )
          : (options) =>
              consoleClient.apps.byAppId.advancedChat.workflows.draft.loop.nodes.byNodeId.run.post(
                { params, body },
                options,
              )
      return type === 'iteration'
        ? (options) =>
            consoleClient.apps.byAppId.workflows.draft.iteration.nodes.byNodeId.run.post(
              { params, body },
              options,
            )
        : (options) =>
            consoleClient.apps.byAppId.workflows.draft.loop.nodes.byNodeId.run.post(
              { params, body },
              options,
            )
    }
    case 'knowledge-pipeline': {
      const params = { pipeline_id: resource.pipelineId, node_id: nodeId }
      return type === 'iteration'
        ? (options) =>
            consoleClient.rag.pipelines.byPipelineId.workflows.draft.iteration.nodes.byNodeId.run.post(
              { params, body },
              options,
            )
        : (options) =>
            consoleClient.rag.pipelines.byPipelineId.workflows.draft.loop.nodes.byNodeId.run.post(
              { params, body },
              options,
            )
    }
    case 'snippet': {
      const params = { snippet_id: resource.snippetId, node_id: nodeId }
      return type === 'iteration'
        ? (options) =>
            consoleClient.snippets.bySnippetId.workflows.draft.iteration.nodes.byNodeId.run.post(
              { params, body },
              options,
            )
        : (options) =>
            consoleClient.snippets.bySnippetId.workflows.draft.loop.nodes.byNodeId.run.post(
              { params, body },
              options,
            )
    }
  }
}

type NodeValidationResult = {
  isValid: boolean
  errorMessage?: string
}

type SingleRunTranslator = TFunction<['common', 'workflow']>

type SingleRunNodeValidator = (
  payload: CommonNodeType<unknown>,
  t: SingleRunTranslator,
  moreDataForCheckValid?: unknown,
) => NodeValidationResult

const createNodeValidator =
  <T, TTranslator = SingleRunTranslator, TMore = unknown>(
    checkValid: (payload: T, t: TTranslator, moreDataForCheckValid: TMore) => NodeValidationResult,
  ): SingleRunNodeValidator =>
  (payload, t, moreDataForCheckValid) =>
    checkValid(payload as unknown as T, t as unknown as TTranslator, moreDataForCheckValid as TMore)

const checkValidFns: Partial<Record<BlockEnum, SingleRunNodeValidator>> = {
  // External agents share the catalog entry but have their own input contract.
  [BlockEnum.AgentV2]: (payload, t) =>
    isAgentV2NodeData(payload) ? AgentV2Default.checkValid(payload, t) : { isValid: true },
  [BlockEnum.LLM]: createNodeValidator(LLMDefault.checkValid),
  [BlockEnum.KnowledgeRetrieval]: createNodeValidator(KnowledgeRetrievalDefault.checkValid),
  [BlockEnum.KnowledgeRetrievalV2]: createNodeValidator(KnowledgeRetrievalV2Default.checkValid),
  [BlockEnum.IfElse]: createNodeValidator(IfElseDefault.checkValid),
  [BlockEnum.Code]: createNodeValidator(CodeDefault.checkValid),
  [BlockEnum.TemplateTransform]: createNodeValidator(TemplateTransformDefault.checkValid),
  [BlockEnum.QuestionClassifier]: createNodeValidator(QuestionClassifyDefault.checkValid),
  [BlockEnum.HttpRequest]: createNodeValidator(HTTPDefault.checkValid),
  [BlockEnum.Tool]: createNodeValidator(ToolDefault.checkValid),
  [BlockEnum.VariableAssigner]: createNodeValidator(Assigner.checkValid),
  [BlockEnum.VariableAggregator]: createNodeValidator(VariableAssigner.checkValid),
  [BlockEnum.ParameterExtractor]: createNodeValidator(ParameterExtractorDefault.checkValid),
  [BlockEnum.Iteration]: createNodeValidator(IterationDefault.checkValid),
  [BlockEnum.DocExtractor]: createNodeValidator(DocumentExtractorDefault.checkValid),
  [BlockEnum.Loop]: createNodeValidator(LoopDefault.checkValid),
  [BlockEnum.HumanInput]: createNodeValidator(HumanInputDefault.checkValid),
  [BlockEnum.HumanInputV2]: createNodeValidator(HumanInputV2Default.checkValid),
}

export type Params<T> = {
  id: string
  resource: EditorResource
  data: CommonNodeType<T>
  defaultRunInputData: Record<string, any>
  moreDataForCheckValid?: any
  iteratorInputKey?: string
  loopInputKey?: string
  isRunAfterSingleRun: boolean
  isPaused: boolean
}

const varTypeToInputVarType = (
  type: VarType,
  {
    isSelect,
    isParagraph,
  }: {
    isSelect: boolean
    isParagraph: boolean
  },
) => {
  const structuredVariableTypes: readonly VarType[] = [
    VarType.object,
    VarType.array,
    VarType.arrayNumber,
    VarType.arrayString,
    VarType.arrayObject,
  ]

  if (isSelect) return InputVarType.select
  if (isParagraph) return InputVarType.paragraph
  if (type === VarType.number) return InputVarType.number
  if (type === VarType.boolean) return InputVarType.checkbox
  if (structuredVariableTypes.includes(type)) return InputVarType.json
  if (type === VarType.file) return InputVarType.singleFile
  if (type === VarType.arrayFile) return InputVarType.multiFiles

  return InputVarType.textInput
}

const useOneStepRun = <T>({
  id,
  resource,
  data,
  defaultRunInputData,
  moreDataForCheckValid,
  iteratorInputKey,
  loopInputKey,
  isRunAfterSingleRun,
  isPaused,
}: Params<T>) => {
  const { t } = useTranslation(['common', 'workflow'])
  const { getBeforeNodesInSameBranch, getBeforeNodesInSameBranchIncludeParent } = useWorkflowGraph()
  const conversationVariables = useStore((s) => s.conversationVariables)
  const isChatflowMode = isChatflow(resource)
  const flowId = getEditorResourceId(resource)
  const isIteration = data.type === BlockEnum.Iteration
  const isLoop = data.type === BlockEnum.Loop
  const isStartNode = data.type === BlockEnum.Start

  const availableNodes = getBeforeNodesInSameBranch(id)
  const availableNodesIncludeParent = getBeforeNodesInSameBranchIncludeParent(id)
  const workflowStore = useWorkflowStore()
  const { schemaTypeDefinitions } = useMatchSchemaType()

  const { data: buildInTools } = useQuery(
    consoleQuery.workspaces.current.tools.builtin.get.queryOptions({
      select: selectToolsWithProvider,
    }),
  )
  const { data: customTools } = useQuery(
    consoleQuery.workspaces.current.tools.api.get.queryOptions({ select: selectToolsWithProvider }),
  )
  const { data: workflowTools } = useQuery(
    consoleQuery.workspaces.current.tools.workflow.get.queryOptions({
      select: selectToolsWithProvider,
    }),
  )
  const { data: mcpTools } = useQuery(
    consoleQuery.workspaces.current.tools.mcp.get.queryOptions({ select: selectToolsWithProvider }),
  )

  const getVar = (valueSelector: ValueSelector): Var | undefined => {
    const isSystem = valueSelector[0] === 'sys'
    const { dataSourceList } = workflowStore.getState()
    const allPluginInfoList = {
      buildInTools: buildInTools || [],
      customTools: customTools || [],
      workflowTools: workflowTools || [],
      mcpTools: mcpTools || [],
      dataSourceList: dataSourceList || [],
    }

    const allOutputVars = toNodeOutputVars(
      availableNodes,
      isChatflowMode,
      undefined,
      undefined,
      conversationVariables,
      [],
      allPluginInfoList,
      schemaTypeDefinitions,
    )
    if (isSystem) {
      const selectorKey = valueSelector.join('.')
      return allOutputVars
        .flatMap((item) => item.vars)
        .find((item) => item.variable === selectorKey)
    }

    const targetVar = allOutputVars.find((item) => item.nodeId === valueSelector[0])
    if (!targetVar) return undefined

    let curr: any = targetVar.vars
    for (let i = 1; i < valueSelector.length; i++) {
      const key = valueSelector[i]
      const isLast = i === valueSelector.length - 1

      if (Array.isArray(curr))
        curr = curr.find((v: any) => v.variable.replace('conversation.', '') === key)

      if (isLast) return curr
      else if (curr?.type === VarType.object || curr?.type === VarType.file) curr = curr.children
    }

    return undefined
  }

  const checkValid = checkValidFns[getNodeCatalogType(data)]

  const [runInputData, setRunInputData] = useState<Record<string, any>>(defaultRunInputData || {})
  const iterationTimes = iteratorInputKey ? runInputData[iteratorInputKey]?.length : 0
  const loopTimes = loopInputKey ? runInputData[loopInputKey]?.length : 0

  const store = useStoreApi()
  const {
    setShowSingleRunPanel,
    setIsListening,
    setListeningTriggerType,
    setListeningTriggerNodeId,
    setListeningTriggerNodeIds,
    setListeningTriggerIsAll,
    setShowVariableInspectPanel,
  } = workflowStore.getState()
  const updateNodeInspectRunningState = useCallback(
    (nodeId: string, isRunning: boolean) => {
      const { nodesWithInspectVars, setNodesWithInspectVars } = workflowStore.getState()

      let hasChanges = false
      const nodes = produce(nodesWithInspectVars, (draft) => {
        const index = draft.findIndex((node) => node.nodeId === nodeId)
        if (index !== -1) {
          const targetNode = draft[index]
          if (targetNode!.isSingRunRunning !== isRunning) {
            targetNode!.isSingRunRunning = isRunning
            if (isRunning) targetNode!.isValueFetched = false
            hasChanges = true
          }
        } else if (isRunning) {
          const { getNodes } = store.getState()
          const target = getNodes().find((node) => node.id === nodeId)
          if (target) {
            draft.unshift({
              nodeId,
              nodeType: target.data.type,
              title: target.data.title,
              vars: [],
              nodePayload: target.data,
              isSingRunRunning: true,
              isValueFetched: false,
            })
            hasChanges = true
          }
        }
      })

      if (hasChanges) setNodesWithInspectVars(nodes)
    },
    [workflowStore, store],
  )
  const queryClient = useQueryClient()
  const invalidLastRun = useCallback(async () => {
    await invalidateQueryKeys(queryClient, [lastRunQueryKey(resource, id)])
  }, [queryClient, id, resource])
  const [runResult, doSetRunResult] = useState<NodeTracing | null>(null)
  const { appendNodeInspectVars, invalidateSysVarValues, invalidateConversationVarValues } =
    useInspectVarsCrud()
  const runningStatus = data._singleRunningStatus || NodeRunningStatus.NotStart
  const webhookSingleRunActiveRef = useRef(false)
  const webhookSingleRunAbortRef = useRef<AbortController | null>(null)
  const webhookSingleRunTimeoutRef = useRef<number | undefined>(undefined)
  const webhookSingleRunTokenRef = useRef(0)
  const webhookSingleRunDelayResolveRef = useRef<(() => void) | null>(null)
  const pluginSingleRunActiveRef = useRef(false)
  const pluginSingleRunAbortRef = useRef<AbortController | null>(null)
  const pluginSingleRunTimeoutRef = useRef<number | undefined>(undefined)
  const pluginSingleRunTokenRef = useRef(0)
  const pluginSingleRunDelayResolveRef = useRef<(() => void) | null>(null)
  const isPausedRef = useRef(isPaused)
  useEffect(() => {
    isPausedRef.current = isPaused
  }, [isPaused])

  const isScheduleTriggerNode = data.type === BlockEnum.TriggerSchedule
  const isWebhookTriggerNode = data.type === BlockEnum.TriggerWebhook
  const isPluginTriggerNode = data.type === BlockEnum.TriggerPlugin
  const isTriggerNode = isWebhookTriggerNode || isPluginTriggerNode || isScheduleTriggerNode

  const refreshInspectVars = useCallback(
    async (data: NodeTracing | null, isCurrent?: () => boolean) => {
      // run fail may also update the inspect vars when the node set the error default output.
      let vars: Awaited<ReturnType<typeof fetchNodeInspectVars>>
      try {
        vars = await fetchNodeInspectVars(resource, id)
      } catch (error) {
        if (isCurrent && !isCurrent()) return
        reportRequestError(error)
        updateNodeInspectRunningState(id, false)
        return
      }
      if (isCurrent && !isCurrent()) return
      const { getNodes } = store.getState()
      const nodes = getNodes()
      appendNodeInspectVars(id, vars, nodes)
      updateNodeInspectRunningState(id, false)
      if (data?.status === NodeRunningStatus.Succeeded) {
        invalidLastRun()
        if (isStartNode || isTriggerNode) invalidateSysVarValues()
        invalidateConversationVarValues() // loop, iteration, variable assigner node can update the conversation variables, but to simple the logic(some nodes may also can update in the future), all nodes refresh.
      }
    },
    [
      resource,
      id,
      store,
      appendNodeInspectVars,
      updateNodeInspectRunningState,
      invalidLastRun,
      isStartNode,
      isTriggerNode,
      invalidateSysVarValues,
      invalidateConversationVarValues,
    ],
  )

  const { handleNodeDataUpdate }: { handleNodeDataUpdate: (data: any) => void } =
    useNodeDataUpdate()
  const isNativeAgent = isAgentV2NodeData(data)
  const setRunResult = useCallback(
    async (data: NodeTracing | null) => {
      if (isPausedRef.current) return
      const showResult = isRunAfterSingleRun && runningStatus !== NodeRunningStatus.Succeeded
      if (isNativeAgent || showResult) doSetRunResult(data)
      if (isNativeAgent || !showResult) await refreshInspectVars(data)
    },
    [isNativeAgent, isRunAfterSingleRun, runningStatus, refreshInspectVars],
  )
  const externalRun = useExternalAgentSingleRun({
    resource,
    id,
    data,
    isPausedRef,
    isRunAfterSingleRun,
    invalidateLastRun: invalidLastRun,
    setInspectRunning: updateNodeInspectRunningState,
    refreshInspectVars,
    handleNodeDataUpdate,
  })
  const setNodeRunning = () => {
    handleNodeDataUpdate({
      id,
      data: {
        _singleRunningStatus: NodeRunningStatus.Running,
      },
    })
  }

  const cancelWebhookSingleRun = useCallback(() => {
    webhookSingleRunActiveRef.current = false
    webhookSingleRunTokenRef.current += 1
    if (webhookSingleRunAbortRef.current) webhookSingleRunAbortRef.current.abort()
    webhookSingleRunAbortRef.current = null
    if (webhookSingleRunTimeoutRef.current !== undefined) {
      window.clearTimeout(webhookSingleRunTimeoutRef.current)
      webhookSingleRunTimeoutRef.current = undefined
    }
    if (webhookSingleRunDelayResolveRef.current) {
      webhookSingleRunDelayResolveRef.current()
      webhookSingleRunDelayResolveRef.current = null
    }
  }, [])

  const cancelPluginSingleRun = useCallback(() => {
    pluginSingleRunActiveRef.current = false
    pluginSingleRunTokenRef.current += 1
    if (pluginSingleRunAbortRef.current) pluginSingleRunAbortRef.current.abort()
    pluginSingleRunAbortRef.current = null
    if (pluginSingleRunTimeoutRef.current !== undefined) {
      window.clearTimeout(pluginSingleRunTimeoutRef.current)
      pluginSingleRunTimeoutRef.current = undefined
    }
    if (pluginSingleRunDelayResolveRef.current) {
      pluginSingleRunDelayResolveRef.current()
      pluginSingleRunDelayResolveRef.current = null
    }
  }, [])

  const startTriggerListening = useCallback(() => {
    if (!isTriggerNode) return

    setIsListening(true)
    setShowVariableInspectPanel(true)
    setListeningTriggerType(data.type as TriggerNodeType)
    setListeningTriggerNodeId(id)
    setListeningTriggerNodeIds([id])
    setListeningTriggerIsAll(false)
  }, [
    isTriggerNode,
    setIsListening,
    setShowVariableInspectPanel,
    setListeningTriggerType,
    data.type,
    setListeningTriggerNodeId,
    id,
    setListeningTriggerNodeIds,
    setListeningTriggerIsAll,
  ])

  const stopTriggerListening = useCallback(() => {
    if (!isTriggerNode) return

    setIsListening(false)
    setListeningTriggerType(null)
    setListeningTriggerNodeId(null)
    setListeningTriggerNodeIds([])
    setListeningTriggerIsAll(false)
  }, [
    isTriggerNode,
    setIsListening,
    setListeningTriggerType,
    setListeningTriggerNodeId,
    setListeningTriggerNodeIds,
    setListeningTriggerIsAll,
  ])

  const runScheduleSingleRun = useCallback(async (): Promise<NodeTracing | null> => {
    if (resource.kind !== 'app') return null

    try {
      const response: any =
        await consoleClient.apps.byAppId.workflows.draft.nodes.byNodeId.trigger.run.post({
          params: { app_id: resource.appId, node_id: id },
        })

      if (!response) {
        const message = t(($) => $['common.scheduleTriggerRunFailed'], { ns: 'workflow' })
        throw new Error(message)
      }

      if (response?.status === 'error') {
        const message =
          response?.message || t(($) => $['common.scheduleTriggerRunFailed'], { ns: 'workflow' })
        throw new Error(message)
      }

      handleNodeDataUpdate({
        id,
        data: {
          _isSingleRun: false,
          _singleRunningStatus: NodeRunningStatus.Succeeded,
        },
      })

      return response as NodeTracing
    } catch (error) {
      console.error('handleRun: schedule trigger single run error', error)
      handleNodeDataUpdate({
        id,
        data: {
          ...data,
          _isSingleRun: false,
          _singleRunningStatus: NodeRunningStatus.Failed,
        },
      })
      toast.error(
        getErrorMessage(error) ??
          t(($) => $['common.scheduleTriggerRunFailed'], { ns: 'workflow' }),
      )
      // The failure is reported here, so `handleRun` must not report it again.
      markErrorHandled(error)
      throw error
    }
  }, [resource, id, handleNodeDataUpdate, data, t])

  const runWebhookSingleRun = useCallback(async (): Promise<any> => {
    if (resource.kind !== 'app') return null

    webhookSingleRunActiveRef.current = true
    const token = ++webhookSingleRunTokenRef.current

    while (webhookSingleRunActiveRef.current && token === webhookSingleRunTokenRef.current) {
      const controller = new AbortController()
      webhookSingleRunAbortRef.current = controller

      try {
        const response: any =
          await consoleClient.apps.byAppId.workflows.draft.nodes.byNodeId.trigger.run.post(
            { params: { app_id: resource.appId, node_id: id } },
            { signal: controller.signal },
          )

        if (!webhookSingleRunActiveRef.current || token !== webhookSingleRunTokenRef.current)
          return null

        if (!response) {
          const message =
            response?.message || t(($) => $['common.webhookDebugFailed'], { ns: 'workflow' })
          throw new Error(message)
        }

        if (response?.status === 'waiting') {
          const delay = Number(response.retry_in) || 2000
          webhookSingleRunAbortRef.current = null
          if (!webhookSingleRunActiveRef.current || token !== webhookSingleRunTokenRef.current)
            return null

          await new Promise<void>((resolve) => {
            const timeoutId = window.setTimeout(resolve, delay)
            webhookSingleRunTimeoutRef.current = timeoutId
            webhookSingleRunDelayResolveRef.current = resolve
            controller.signal.addEventListener(
              'abort',
              () => {
                window.clearTimeout(timeoutId)
                resolve()
              },
              { once: true },
            )
          })

          webhookSingleRunTimeoutRef.current = undefined
          webhookSingleRunDelayResolveRef.current = null
          continue
        }

        if (response?.status === 'error') {
          const message =
            response.message || t(($) => $['common.webhookDebugFailed'], { ns: 'workflow' })
          throw new Error(message)
        }

        handleNodeDataUpdate({
          id,
          data: {
            ...data,
            _isSingleRun: false,
            _singleRunningStatus: NodeRunningStatus.Listening,
          },
        })

        cancelWebhookSingleRun()
        return response
      } catch (error) {
        if (
          controller.signal.aborted &&
          (!webhookSingleRunActiveRef.current || token !== webhookSingleRunTokenRef.current)
        )
          return null
        if (controller.signal.aborted) return null

        toast.error(
          getErrorMessage(error) ??
            t(($) => $['common.webhookDebugRequestFailed'], { ns: 'workflow' }),
        )
        cancelWebhookSingleRun()
        markErrorHandled(error)
        if (error instanceof Error) throw error
        throw new Error(String(error))
      } finally {
        webhookSingleRunAbortRef.current = null
      }
    }

    return null
  }, [resource, id, data, handleNodeDataUpdate, cancelWebhookSingleRun, t])

  const runPluginSingleRun = useCallback(async (): Promise<any> => {
    if (resource.kind !== 'app') return null

    pluginSingleRunActiveRef.current = true
    const token = ++pluginSingleRunTokenRef.current

    while (pluginSingleRunActiveRef.current && token === pluginSingleRunTokenRef.current) {
      const controller = new AbortController()
      pluginSingleRunAbortRef.current = controller

      let requestError: unknown
      const response: any =
        await consoleClient.apps.byAppId.workflows.draft.nodes.byNodeId.trigger.run
          .post({ params: { app_id: resource.appId, node_id: id } }, { signal: controller.signal })
          .catch((error: unknown) => {
            requestError = error
            return null
          })
          .finally(() => {
            pluginSingleRunAbortRef.current = null
          })

      if (!pluginSingleRunActiveRef.current || token !== pluginSingleRunTokenRef.current)
        return null

      if (requestError) {
        if (controller.signal.aborted) return null

        toast.error(getErrorMessage(requestError) ?? 'Unknown error')
        cancelPluginSingleRun()
        markErrorHandled(requestError)
        throw requestError instanceof Error
          ? requestError
          : new Error('Request failed', { cause: requestError })
      }

      if (!response) {
        const message = 'Plugin debug failed'
        toast.error(message)
        cancelPluginSingleRun()
        throw handledError(message)
      }

      if (response?.status === 'waiting') {
        const delay = Number(response.retry_in) || 2000
        if (!pluginSingleRunActiveRef.current || token !== pluginSingleRunTokenRef.current)
          return null

        await new Promise<void>((resolve) => {
          const timeoutId = window.setTimeout(resolve, delay)
          pluginSingleRunTimeoutRef.current = timeoutId
          pluginSingleRunDelayResolveRef.current = resolve
          controller.signal.addEventListener(
            'abort',
            () => {
              window.clearTimeout(timeoutId)
              resolve()
            },
            { once: true },
          )
        })

        pluginSingleRunTimeoutRef.current = undefined
        pluginSingleRunDelayResolveRef.current = null
        continue
      }

      if (response?.status === 'error') {
        const message = response.message || 'Plugin debug failed'
        toast.error(message)
        cancelPluginSingleRun()
        throw handledError(message)
      }

      handleNodeDataUpdate({
        id,
        data: {
          ...data,
          _isSingleRun: false,
          _singleRunningStatus: NodeRunningStatus.Listening,
        },
      })

      cancelPluginSingleRun()
      return response
    }

    return null
  }, [resource, id, data, handleNodeDataUpdate, cancelPluginSingleRun])

  const checkValidWrap = () => {
    if (!checkValid) return { isValid: true, errorMessage: '' }
    const res = checkValid(data, t, moreDataForCheckValid)
    if (!res.isValid) {
      handleNodeDataUpdate({
        id,
        data: {
          ...data,
          _isSingleRun: false,
        },
      })
      if (res.errorMessage) toast.error(res.errorMessage)
    }
    return res
  }
  const singleRunValidation =
    data._isSingleRun && checkValid
      ? checkValid(data, t, moreDataForCheckValid)
      : { isValid: true, errorMessage: '' }
  const isShowSingleRun = Boolean(data._isSingleRun && singleRunValidation.isValid)
  const [iterationRunResult, setIterationRunResult] = useState<NodeTracing[]>([])
  const [loopRunResult, setLoopRunResult] = useState<NodeTracing[]>([])

  const notifyInvalidSingleRun = useEffectEvent(() => checkValidWrap())

  useEffect(() => {
    if (data._isSingleRun && !singleRunValidation.isValid) notifyInvalidSingleRun()
  }, [data._isSingleRun, singleRunValidation.isValid])

  useEffect(() => {
    setShowSingleRunPanel(!!isShowSingleRun)
  }, [isShowSingleRun, setShowSingleRunPanel])

  const hideSingleRun = () => {
    handleNodeDataUpdate({
      id,
      data: {
        _isSingleRun: false,
      },
    })
  }
  const showSingleRun = () => {
    handleNodeDataUpdate({
      id,
      data: {
        _isSingleRun: true,
      },
    })
  }
  const isCompleted =
    runningStatus === NodeRunningStatus.Succeeded || runningStatus === NodeRunningStatus.Failed

  const handleContainerWorkflowPaused = (currentRunResult: NodeTracing | null) => {
    if (isPausedRef.current) return
    handleNodeDataUpdate({
      id,
      data: {
        ...data,
        _isSingleRun: false,
        _singleRunningStatus: NodeRunningStatus.Paused,
      },
    })
    doSetRunResult({
      ...currentRunResult,
      status: NodeRunningStatus.Paused,
    } as NodeTracing)
  }

  const handleRun = async (submitData: Record<string, any>) => {
    if (externalRun) return externalRun.run(submitData)
    if (isNativeAgent) doSetRunResult(null)
    if (isWebhookTriggerNode) cancelWebhookSingleRun()
    if (isPluginTriggerNode) cancelPluginSingleRun()

    updateNodeInspectRunningState(id, true)

    if (isTriggerNode) startTriggerListening()
    else stopTriggerListening()

    handleNodeDataUpdate({
      id,
      data: {
        ...data,
        _isSingleRun: false,
        _singleRunningStatus: isTriggerNode
          ? NodeRunningStatus.Listening
          : NodeRunningStatus.Running,
      },
    })
    let res: any
    let hasError = false
    try {
      if (!isIteration && !isLoop) {
        if (isScheduleTriggerNode) {
          res = await runScheduleSingleRun()
        } else if (isWebhookTriggerNode) {
          res = await runWebhookSingleRun()
          if (!res) {
            if (webhookSingleRunActiveRef.current) {
              handleNodeDataUpdate({
                id,
                data: {
                  ...data,
                  _isSingleRun: false,
                  _singleRunningStatus: NodeRunningStatus.Stopped,
                },
              })
            }
            return false
          }
        } else if (isPluginTriggerNode) {
          res = await runPluginSingleRun()
          if (!res) {
            if (pluginSingleRunActiveRef.current) {
              handleNodeDataUpdate({
                id,
                data: {
                  ...data,
                  _isSingleRun: false,
                  _singleRunningStatus: NodeRunningStatus.Stopped,
                },
              })
            }
            return false
          }
        } else {
          const isStartNode = data.type === BlockEnum.Start
          const postData: DraftWorkflowNodeRunPayload = { inputs: submitData }
          if (isStartNode) {
            const { '#sys.query#': query, '#sys.files#': files, ...inputs } = submitData
            postData.inputs = inputs
            postData.query = query
            postData.files = files || []
          }
          res = (await singleNodeRun(resource, id, postData)) as any
        }
      } else if (isIteration) {
        setIterationRunResult([])
        let _iterationResult: NodeTracing[] = []
        let _runResult: any = null
        streamEvents(getContainerNodeRunRequest(resource, 'iteration', id, submitData), {
          onWorkflowStarted: noop,
          onWorkflowPaused: () => handleContainerWorkflowPaused(_runResult),
          onWorkflowFinished: (params) => {
            if (isPausedRef.current) return
            handleNodeDataUpdate({
              id,
              data: {
                ...data,
                _isSingleRun: false,
                _singleRunningStatus: NodeRunningStatus.Succeeded,
              },
            })
            const { data: iterationData } = params
            _runResult.created_by = iterationData.created_by.name
            setRunResult(_runResult)
          },
          onIterationStart: (params) => {
            const newIterationRunResult = produce(_iterationResult, (draft) => {
              draft.push({
                ...params.data,
                status: NodeRunningStatus.Running,
              })
            })
            _iterationResult = newIterationRunResult
            setIterationRunResult(newIterationRunResult)
          },
          onIterationNext: () => {
            // iteration next trigger time is triggered one more time than iterationTimes
            if (_iterationResult.length >= iterationTimes!)
              return _iterationResult.length >= iterationTimes!
          },
          onIterationFinish: (params) => {
            _runResult = params.data
            setRunResult(_runResult)
            const iterationRunResult = _iterationResult
            const currentIndex = iterationRunResult.findIndex(
              (trace) => trace.id === params.data.id,
            )
            const newIterationRunResult = produce(iterationRunResult, (draft) => {
              if (currentIndex > -1) {
                draft[currentIndex] = {
                  ...draft[currentIndex]!,
                  ...data,
                }
              }
            })
            _iterationResult = newIterationRunResult
            setIterationRunResult(newIterationRunResult)
          },
          onNodeStarted: (params) => {
            const newIterationRunResult = produce(_iterationResult, (draft) => {
              draft.push({
                ...params.data,
                status: NodeRunningStatus.Running,
              })
            })
            _iterationResult = newIterationRunResult
            setIterationRunResult(newIterationRunResult)
          },
          onNodeFinished: (params) => {
            const iterationRunResult = _iterationResult

            const { data } = params
            const currentIndex = iterationRunResult.findIndex((trace) => trace.id === data.id)
            const newIterationRunResult = produce(iterationRunResult, (draft) => {
              if (currentIndex > -1) {
                draft[currentIndex] = {
                  ...draft[currentIndex],
                  ...data,
                }
              }
            })
            _iterationResult = newIterationRunResult
            setIterationRunResult(newIterationRunResult)
          },
          onNodeRetry: (params) => {
            const newIterationRunResult = produce(_iterationResult, (draft) => {
              draft.push(params.data)
            })
            _iterationResult = newIterationRunResult
            setIterationRunResult(newIterationRunResult)
          },
          onError: () => {
            if (isPausedRef.current) return
            handleNodeDataUpdate({
              id,
              data: {
                ...data,
                _isSingleRun: false,
                _singleRunningStatus: NodeRunningStatus.Failed,
              },
            })
          },
        })
      } else if (isLoop) {
        setLoopRunResult([])
        let _loopResult: NodeTracing[] = []
        let _runResult: any = null
        streamEvents(getContainerNodeRunRequest(resource, 'loop', id, submitData), {
          onWorkflowStarted: noop,
          onWorkflowPaused: () => handleContainerWorkflowPaused(_runResult),
          onWorkflowFinished: (params) => {
            if (isPausedRef.current) return
            handleNodeDataUpdate({
              id,
              data: {
                ...data,
                _isSingleRun: false,
                _singleRunningStatus: NodeRunningStatus.Succeeded,
              },
            })
            const { data: loopData } = params
            _runResult.created_by = loopData.created_by.name
            setRunResult(_runResult)
          },
          onLoopStart: (params) => {
            const newLoopRunResult = produce(_loopResult, (draft) => {
              draft.push({
                ...params.data,
                status: NodeRunningStatus.Running,
              })
            })
            _loopResult = newLoopRunResult
            setLoopRunResult(newLoopRunResult)
          },
          onLoopNext: () => {
            // loop next trigger time is triggered one more time than loopTimes
            if (_loopResult.length >= loopTimes!) return _loopResult.length >= loopTimes!
          },
          onLoopFinish: (params) => {
            _runResult = params.data
            setRunResult(_runResult)

            const loopRunResult = _loopResult
            const currentIndex = loopRunResult.findIndex((trace) => trace.id === params.data.id)
            const newLoopRunResult = produce(loopRunResult, (draft) => {
              if (currentIndex > -1) {
                draft[currentIndex] = {
                  ...draft[currentIndex]!,
                  ...data,
                }
              }
            })
            _loopResult = newLoopRunResult
            setLoopRunResult(newLoopRunResult)
          },
          onNodeStarted: (params) => {
            const newLoopRunResult = produce(_loopResult, (draft) => {
              draft.push({
                ...params.data,
                status: NodeRunningStatus.Running,
              })
            })
            _loopResult = newLoopRunResult
            setLoopRunResult(newLoopRunResult)
          },
          onNodeFinished: (params) => {
            const loopRunResult = _loopResult

            const { data } = params
            const currentIndex = loopRunResult.findIndex((trace) => trace.id === data.id)
            const newLoopRunResult = produce(loopRunResult, (draft) => {
              if (currentIndex > -1) {
                draft[currentIndex] = {
                  ...draft[currentIndex],
                  ...data,
                }
              }
            })
            _loopResult = newLoopRunResult
            setLoopRunResult(newLoopRunResult)
          },
          onNodeRetry: (params) => {
            const newLoopRunResult = produce(_loopResult, (draft) => {
              draft.push(params.data)
            })
            _loopResult = newLoopRunResult
            setLoopRunResult(newLoopRunResult)
          },
          onError: () => {
            if (isPausedRef.current) return
            handleNodeDataUpdate({
              id,
              data: {
                ...data,
                _isSingleRun: false,
                _singleRunningStatus: NodeRunningStatus.Failed,
              },
            })
            trackEvent('workflow_run_failed', {
              workflow_id: flowId,
              node_id: id,
              reason: res.error,
              node_type: data?.type,
            })
          },
        })
      }
      if (res && res.error) throw new Error(res.error)
    } catch (e: any) {
      console.error(e)
      reportRequestError(e)
      hasError = true
      invalidLastRun()
      if (!isIteration && !isLoop) {
        if (isPausedRef.current) return
        handleNodeDataUpdate({
          id,
          data: {
            ...data,
            _isSingleRun: false,
            _singleRunningStatus: NodeRunningStatus.Failed,
          },
        })
        return false
      }
    } finally {
      if (isWebhookTriggerNode) cancelWebhookSingleRun()
      if (isPluginTriggerNode) cancelPluginSingleRun()
      if (isTriggerNode) stopTriggerListening()
      if (!isIteration && !isLoop) updateNodeInspectRunningState(id, false)
      if (!isPausedRef.current && !isIteration && !isLoop && res) {
        setRunResult({
          ...res,
          total_tokens: res.execution_metadata?.total_tokens || 0,
          created_by: res.created_by_account?.name || '',
        })
      }
    }
    if (isPausedRef.current) return

    if (!isIteration && !isLoop && !hasError) {
      if (isPausedRef.current) return
      handleNodeDataUpdate({
        id,
        data: {
          ...data,
          _isSingleRun: false,
          _singleRunningStatus: NodeRunningStatus.Succeeded,
        },
      })
    }
  }

  const canStop = !externalRun
  const handleStop = useCallback(() => {
    // External single runs have no workflow task ID to stop.
    if (!canStop) return
    if (isTriggerNode) {
      const isTriggerActive =
        runningStatus === NodeRunningStatus.Listening ||
        webhookSingleRunActiveRef.current ||
        pluginSingleRunActiveRef.current
      if (!isTriggerActive) return
    } else if (runningStatus !== NodeRunningStatus.Running) {
      return
    }

    cancelWebhookSingleRun()
    cancelPluginSingleRun()
    handleNodeDataUpdate({
      id,
      data: {
        _isSingleRun: false,
        _singleRunningStatus: NodeRunningStatus.Stopped,
      },
    })
    stopTriggerListening()
    updateNodeInspectRunningState(id, false)
    const {
      workflowRunningData,
      setWorkflowRunningData,
      nodesWithInspectVars,
      deleteNodeInspectVars,
    } = workflowStore.getState()
    if (workflowRunningData) {
      setWorkflowRunningData(
        produce(workflowRunningData, (draft) => {
          draft.result.status = WorkflowRunningStatus.Stopped
        }),
      )
    }

    const inspectNode = nodesWithInspectVars.find((node) => node.nodeId === id)
    if (
      inspectNode &&
      !inspectNode.isValueFetched &&
      (!inspectNode.vars || inspectNode.vars.length === 0)
    )
      deleteNodeInspectVars(id)
  }, [
    canStop,
    isTriggerNode,
    runningStatus,
    cancelWebhookSingleRun,
    cancelPluginSingleRun,
    handleNodeDataUpdate,
    id,
    stopTriggerListening,
    updateNodeInspectRunningState,
    workflowStore,
  ])

  const toVarInputs = (variables: Variable[], useSourceMetadata = false): InputVar[] => {
    if (!variables) return []

    const varInputs = variables
      .filter((item) => !isENV(item.value_selector))
      .map((item) => {
        const originalVar = getVar(item.value_selector)
        if (!originalVar) {
          const fallbackType = item.value_type
            ? varTypeToInputVarType(item.value_type, {
                isSelect: !!item.options?.length,
                isParagraph: !!item.isParagraph,
              })
            : InputVarType.textInput
          return {
            label: item.label || item.variable,
            variable: item.variable,
            type: fallbackType,
            required: true,
            value_selector: item.value_selector,
            options: item.options,
          }
        }
        const label = item.label || item.variable
        return {
          label:
            !useSourceMetadata && typeof label === 'object'
              ? label.variable || item.variable
              : label,
          variable: item.variable,
          type: varTypeToInputVarType(originalVar.type, {
            isSelect: !!originalVar.isSelect,
            isParagraph: !!originalVar.isParagraph,
          }),
          required: item.required ?? (useSourceMetadata ? originalVar.required : undefined) ?? true,
          options: originalVar.options,
        }
      })

    return varInputs
  }

  const getInputVarsFromSelectors = (
    valueSelectors: ValueSelector[],
    useSourceMetadata = false,
  ) => {
    const variables = unionBy(valueSelectors, (item) => item.join('.')).map((item) => {
      const varInfo = getNodeInfoById(availableNodesIncludeParent, item[0]!)?.data

      return {
        label: {
          nodeType: varInfo?.type as BlockEnum,
          nodeName: varInfo?.title || availableNodesIncludeParent[0]?.data.title || '', // default start node title
          variable: isSystemVar(item) ? item.join('.') : item[item.length - 1]!,
          isChatVar: isConversationVar(item),
        },
        variable: `#${item.join('.')}#`,
        value_selector: item,
      }
    })

    return toVarInputs(variables, useSourceMetadata)
  }

  const getInputVars = (textList: string[]) => {
    return getInputVarsFromSelectors(textList.flatMap(doGetInputVars))
  }

  const varSelectorsToVarInputs = (valueSelectors: ValueSelector[] | string[]): InputVar[] => {
    return valueSelectors
      .filter((item) => !!item)
      .map((item) => {
        return getInputVars([`{{#${typeof item === 'string' ? item : item.join('.')}#}}`])[0]!
      })
  }

  useEventEmitterSubscription((v: any) => {
    if (v.type === EVENT_WORKFLOW_STOP) handleStop()
  })

  return {
    isShowSingleRun,
    hideSingleRun,
    showSingleRun,
    toVarInputs,
    varSelectorsToVarInputs,
    getInputVars,
    getInputVarsFromSelectors,
    runningStatus,
    isCompleted,
    handleRun,
    handleStop,
    runInputData,
    setRunInputData,
    runResult: externalRun ? externalRun.runResult : runResult,
    setRunResult: externalRun?.setRunResult ?? doSetRunResult,
    completeExternalRun: externalRun?.complete ?? setRunResult,
    iterationRunResult,
    loopRunResult,
    setNodeRunning,
    checkValid: checkValidWrap,
  }
}

export default useOneStepRun
