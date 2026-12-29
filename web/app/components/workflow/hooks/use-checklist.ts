import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { ModelProviderSummaryResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { AgentNodeType } from '../nodes/agent/types'
import type { DataSourceNodeType } from '../nodes/data-source/types'
import type { KnowledgeBaseNodeType } from '../nodes/knowledge-base/types'
import type { KnowledgeRetrievalNodeType } from '../nodes/knowledge-retrieval/types'
import type { LLMNodeType } from '../nodes/llm/types'
import type { ToolNodeType } from '../nodes/tool/types'
import type { PluginTriggerNodeType } from '../nodes/trigger-plugin/types'
import type { CommonNodeType, Edge, EnvironmentVariable, Node, ValueSelector } from '../types'
import type { ToolIconSources } from '../utils/tool-icon-sources'
import type { ModelItem } from '@/app/components/header/account-setting/model-provider-page/declarations'
import type { AppUserAuthDraft } from '@/app/components/plugins/plugin-auth/app-user-auth/draft'
import type { EditorResource } from '@/app/components/workflow/editor-resource/resource'
import type { AgentToolPublishIssue } from '@/features/agent-v2/agent-editor/tool-provider-catalog'
import { safe } from '@orpc/client'
import { useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import isDeepEqual from 'fast-deep-equal'
import { useAtomValue } from 'jotai'
import { useCallback, useEffect, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useStore as useReactFlowStore, useStoreApi } from 'reactflow'
import { ModelTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { normalizeModelProviderModelsResponse } from '@/app/components/header/account-setting/model-provider-page/utils'
import { useToolIssueMessage } from '@/app/components/tools/utils/agent-settings'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import {
  editorResourceAtom,
  editorResourceKindAtom,
} from '@/app/components/workflow/editor-resource/state'
import useNodes from '@/app/components/workflow/store/workflow/use-nodes'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import { ENABLE_HITL_IM, MAX_TREE_DEPTH } from '@/config'
import { useGetLanguage } from '@/context/language'
import { currentWorkspaceIdAtom } from '@/context/workspace-state'
import { agentSoulConfigToFormState } from '@/features/agent-v2/agent-composer/conversions'
import {
  createAgentToolProviderCatalog,
  getAgentToolPublishIssues,
  useAgentToolPresentation,
} from '@/features/agent-v2/agent-editor/tool-provider-catalog'
import { toExternalAgentOverview } from '@/features/agent-v2/external-agent/model'
import { isExternalAgentWorkflowPreviewData } from '@/features/agent-v2/external-agent/workflow-preview/types'
import { getExternalAgentNodeIssues } from '@/features/agent-v2/external-agent/workflow-preview/validation'
import { deploymentEditionAtom } from '@/features/system-features/state'
import { IndexingType as IndexMethodEnum } from '@/models/datasets'
import { consoleClient, consoleQuery } from '@/service/console'
import { isNotFoundError } from '@/service/http-error'
import { allTriggerPluginsQueryOptions } from '@/service/trigger-queries'
import { matchesProviderReference } from '@/utils/provider-reference'
import { CUSTOM_NODE } from '../constants'
import { useDatasetsDetailStore } from '../datasets-detail-store/store'
import { getNodeUsedVars } from '../nodes/_base/components/variable/node-used-vars'
import { isSpecialVar } from '../nodes/_base/components/variable/var-prefix'
import { hasValidInlineAgentBinding, isAgentV2NodeData } from '../nodes/agent-v2/types'
import AgentDefault from '../nodes/agent/default'
import { getContactRecipientQueryOptions } from '../nodes/human-input-v2/contact-queries'
import { isHumanInputV2NodeData } from '../nodes/human-input-v2/types'
import {
  getLLMModelIssue,
  isLLMModelProviderInstalled,
  LLMModelIssueCode,
  resolveLLMNodeModel,
} from '../nodes/llm/utils'
import { resolveToolAuthorization } from '../nodes/tool/authorization'
import { getToolAuthorizationTab } from '../nodes/tool/authorization-config'
import { useStore, useWorkflowStore } from '../store/workflow'
import { BlockEnum, isTriggerNode } from '../types'
import { getDataSourceCheckParams } from '../utils/data-source'
import { getNodeCatalogType } from '../utils/node'
import { extractPluginId } from '../utils/plugin'
import { isNodePluginMissing } from '../utils/plugin-install-check'
import { getToolCheckParams } from '../utils/tool'
import { getNeededToolCollections, getWorkflowToolCollectionNeeds } from '../utils/tool-provider'
import { getTriggerCheckParams } from '../utils/trigger'
import { normalizeWorkflowOutputName } from '../utils/variable'
import { getValidTreeNodes, getWorkflowPathDepthIssue } from '../utils/workflow'
import { useCollaborativeWorkflow } from './use-collaborative-workflow'
import useNodesAvailableVarList, {
  useGetNodesAvailableVarList,
} from './use-nodes-available-var-list'
import { useNodesMetaData } from './use-nodes-meta-data'
import { useToolCollections } from './use-tool-collections'
import { useGetToolIconSources } from './use-tool-icon'

const EMPTY_MODEL_PROVIDERS: ModelProviderSummaryResponse[] = []
const EMPTY_MODELS: never[] = []

function getChecklistQueryNeeds(nodes: readonly Node<CommonNodeType>[]) {
  let hasLegacyAgent = false
  let hasTriggerPlugin = false
  let hasLLM = false
  let hasKnowledgeBaseEmbedding = false
  let hasKnowledgeBaseRerank = false
  for (const node of nodes) {
    const type = node.data?.type
    if (type === BlockEnum.TriggerPlugin) hasTriggerPlugin = true
    else if (type === BlockEnum.LLM) hasLLM = true
    else if (type === BlockEnum.KnowledgeBase) {
      const kbData = node.data as CommonNodeType<KnowledgeBaseNodeType>
      if (kbData.indexing_technique === IndexMethodEnum.QUALIFIED) hasKnowledgeBaseEmbedding = true
      if (kbData.retrieval_model?.reranking_enable) hasKnowledgeBaseRerank = true
    } else if (
      type === BlockEnum.Agent &&
      !isAgentV2NodeData(node.data) &&
      !isExternalAgentWorkflowPreviewData(node.data)
    )
      hasLegacyAgent = true
  }
  return {
    tools: getWorkflowToolCollectionNeeds(nodes),
    hasLegacyAgent,
    hasTriggerPlugin,
    hasLLM,
    hasKnowledgeBaseEmbedding,
    hasKnowledgeBaseRerank,
  }
}

export type ChecklistItem = ToolIconSources & {
  id: string
  type: string
  title: string
  unConnected?: boolean
  errorMessages: string[]
  canNavigate: boolean
  disableGoTo?: boolean
  isPluginMissing?: boolean
  pluginUniqueIdentifier?: string
  openInlineAgentPanel?: boolean
  editAgentId?: string
  missingTestConnection?: boolean
}

const isRequiredQueryLoading = (
  required: boolean,
  hasData: boolean,
  isPending: boolean,
  isFetching: boolean,
) => required && !hasData && (isPending || isFetching)

const isRequiredQueryError = (
  required: boolean,
  hasData: boolean,
  isFetching: boolean,
  isError: boolean,
) => required && !hasData && !isFetching && isError

export const hasWorkflowError = (item: ChecklistItem) =>
  item.errorMessages.length > 0 || !!item.unConnected

type CheckValidExtraData = Record<string, unknown> | undefined
type NodeValidator = NonNullable<
  ReturnType<typeof useNodesMetaData>['nodesMap']
>[BlockEnum]['checkValid']

const EMPTY_ENVIRONMENT_VARIABLES: EnvironmentVariable[] = []

const getHumanInputContactIds = (nodes: Node[]) => {
  if (!ENABLE_HITL_IM) return []

  return [
    ...new Set(
      nodes.flatMap((node) =>
        node.type === CUSTOM_NODE && isHumanInputV2NodeData(node.data)
          ? node.data.recipients_spec.flatMap((recipient) =>
              recipient.type === 'contact' && recipient.contact_id.trim()
                ? [recipient.contact_id]
                : [],
            )
          : [],
      ),
    ),
  ].sort()
}

const withResourceKind = (
  moreDataForCheckValid: CheckValidExtraData,
  resourceKind: EditorResource['kind'],
) => {
  return {
    ...moreDataForCheckValid,
    resourceKind,
  }
}

const resolveNodeValidator = (
  data: CommonNodeType,
  nodesExtraData: ReturnType<typeof useNodesMetaData>['nodesMap'],
): NodeValidator | undefined => {
  if (isExternalAgentWorkflowPreviewData(data)) return undefined
  const validator = nodesExtraData?.[getNodeCatalogType(data)]?.checkValid
  if (validator) return validator

  if (data.type === BlockEnum.Agent && !isAgentV2NodeData(data)) return AgentDefault.checkValid
}

const getExternalAgentValidationMessages = (
  { issues, variableIssues }: ReturnType<typeof getExternalAgentNodeIssues>,
  t: ReturnType<typeof useTranslation>['t'],
) => {
  const taskLabel = t(($) => $['nodes.agent.task.label'], { ns: 'workflowAgent' })
  const describeUnsupportedType = (variable: string, type: string) =>
    t(($) => $['external.workflow.task.unsupportedType'], { ns: 'agentRoster', variable, type })
  return [
    ...issues.map((issue) => {
      switch (issue) {
        case 'invalidVariable':
          return t(($) => $['errorMsg.invalidVariable'], { ns: 'workflow' })
        case 'taskRequired':
          return t(($) => $['errorMsg.fieldRequired'], { ns: 'workflow', field: taskLabel })
        case 'taskInputUnsupported':
          return describeUnsupportedType(taskLabel, 'text/plain')
        default:
          return t(($) => $[`external.workflow.${issue}`], { ns: 'agentRoster' })
      }
    }),
    ...variableIssues.map(({ variable, type }) => describeUnsupportedType(variable, type)),
  ]
}

const START_NODE_TYPES: BlockEnum[] = [
  BlockEnum.Start,
  BlockEnum.TriggerSchedule,
  BlockEnum.TriggerWebhook,
  BlockEnum.TriggerPlugin,
]

const getEndUserAuthTriggerConflictNodeIds = (nodes: Node[]) => {
  const executionNodes = nodes.filter((node) => node.type === CUSTOM_NODE)
  if (!executionNodes.some((node) => isTriggerNode(node.data.type))) return new Set<string>()

  return new Set(
    executionNodes
      .filter(
        (node) =>
          node.data.type === BlockEnum.Tool &&
          getToolAuthorizationTab(node.data as ToolNodeType) === 'app-user-auth',
      )
      .map((node) => node.id),
  )
}

const getDuplicateEndOutputMessages = (
  nodes: Node[],
  t: ReturnType<typeof useTranslation>['t'],
) => {
  const variableOccurrences = new Map<string, string[]>()

  nodes.forEach((node) => {
    if (node.type !== CUSTOM_NODE || node.data.type !== BlockEnum.End) return

    const outputs = (node.data as { outputs?: Array<{ variable?: string }> }).outputs || []
    outputs.forEach((output) => {
      const variable = normalizeWorkflowOutputName(output.variable)
      if (!variable) return

      const occurrences = variableOccurrences.get(variable) || []
      occurrences.push(node.id)
      variableOccurrences.set(variable, occurrences)
    })
  })

  const nodeMessages = new Map<string, string[]>()
  variableOccurrences.forEach((nodeIds, variable) => {
    if (nodeIds.length <= 1) return

    Array.from(new Set(nodeIds)).forEach((nodeId) => {
      const messages = nodeMessages.get(nodeId) || []
      messages.push(t(($) => $['errorMsg.duplicateOutputVariable'], { ns: 'workflow', variable }))
      nodeMessages.set(nodeId, messages)
    })
  })

  return nodeMessages
}

// Hover and selection update edge objects without changing which nodes are connected.
export const useWorkflowConnections = () =>
  useReactFlowStore(
    (state): readonly Pick<Edge, 'source' | 'target'>[] => state.edges,
    (previous, current) =>
      previous === current ||
      (previous.length === current.length &&
        previous.every(
          (edge, index) =>
            edge.source === current[index]!.source && edge.target === current[index]!.target,
        )),
  )

export const useChecklist = (
  nodes: Node[],
  connections: ReturnType<typeof useWorkflowConnections>,
) => {
  const getToolMessage = useToolIssueMessage()
  const filteredNodes = nodes.filter((node) => node.type === CUSTOM_NODE)
  const { validNodeIds, maxDepth } = useMemo(() => {
    const { validNodes, maxDepth } = getValidTreeNodes(filteredNodes, connections)
    return { validNodeIds: new Set(validNodes.map((node) => node.id)), maxDepth }
  }, [filteredNodes, connections])
  const { t } = useTranslation([
    'agentV2',
    'common',
    'workflow',
    'modelProvider',
    'agentRoster',
    'workflowAgent',
    'plugin',
  ])
  const language = useGetLanguage()
  const workspaceId = useAtomValue(currentWorkspaceIdAtom)
  const contactIds = useMemo(() => getHumanInputContactIds(nodes), [nodes])
  const contactQuery = useQuery(getContactRecipientQueryOptions(workspaceId, contactIds))
  const contactLookup = useMemo(
    () => ({
      resolvedContactIds: contactQuery.isSuccess
        ? new Set(contactQuery.data.data.map((contact) => contact.id))
        : undefined,
      contactLookupFailed: contactQuery.isError,
    }),
    [contactQuery.data, contactQuery.isError, contactQuery.isSuccess],
  )
  const { nodesMap: nodesExtraData } = useNodesMetaData()
  const resource = useAtomValue(editorResourceAtom)
  const nodeQueryNeeds = getChecklistQueryNeeds(nodes)
  const inlineAgentNodes = useMemo(
    () =>
      nodes.filter(
        (node) =>
          node.type === CUSTOM_NODE &&
          isAgentV2NodeData(node.data) &&
          hasValidInlineAgentBinding(node.data),
      ),
    [nodes],
  )
  const inlineAgentComposerEntries = useQueries({
    queries:
      resource.kind !== 'app' && resource.kind !== 'snippet'
        ? []
        : inlineAgentNodes.map((node) =>
            resource.kind === 'snippet'
              ? consoleQuery.snippets.bySnippetId.workflows.draft.nodes.byNodeId.agentComposer.get.queryOptions(
                  {
                    input: {
                      params: {
                        snippet_id: resource.snippetId,
                        node_id: node.id,
                      },
                    },
                  },
                )
              : consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.get.queryOptions(
                  {
                    input: {
                      params: {
                        app_id: resource.appId,
                        node_id: node.id,
                      },
                    },
                  },
                ),
          ),
    combine: (results) =>
      results.flatMap((result, index) => {
        const nodeId = inlineAgentNodes[index]?.id
        const agentSoul = result.data?.agent_soul
        if (!nodeId || !agentSoul) return []
        return [{ nodeId, agentSoul, formState: agentSoulConfigToFormState(agentSoul) }]
      }),
  })
  const requiredToolNeeds = { ...nodeQueryNeeds.tools }
  for (const { formState } of inlineAgentComposerEntries) {
    for (const tool of formState.tools) {
      if (tool.kind !== 'provider') continue
      if (tool.actions.length > 0 && !tool.actions.some((action) => action.enabled !== false))
        continue
      const toolNeeds = getNeededToolCollections(tool.providerType)
      requiredToolNeeds.buildIn ||= toolNeeds.buildIn
      requiredToolNeeds.custom ||= toolNeeds.custom
      requiredToolNeeds.workflow ||= toolNeeds.workflow
      requiredToolNeeds.mcp ||= toolNeeds.mcp
    }
  }
  const {
    buildInTools,
    customTools,
    workflowTools,
    mcpTools,
    buildInToolsError,
    customToolsError,
    workflowToolsError,
    mcpToolsError,
    isToolsPending,
    isToolsError,
    refetchTools,
  } = useToolCollections(requiredToolNeeds)
  const inlineAgentToolProviderCatalog = createAgentToolProviderCatalog({
    buildInTools,
    customTools,
    mcpTools,
    workflowTools,
    buildInToolsError,
    customToolsError,
    mcpToolsError,
    workflowToolsError,
  })
  const dataSourceList = useStore((s) => s.dataSourceList)
  const environmentVariables =
    useStore((s) => s.environmentVariables) ?? EMPTY_ENVIRONMENT_VARIABLES
  const strategyProvidersQuery = useQuery(
    consoleQuery.workspaces.current.agentProviders.get.queryOptions({
      enabled: nodeQueryNeeds.hasLegacyAgent,
    }),
  )
  const strategyProviders = strategyProvidersQuery.data
  const isStrategyProvidersLoading = isRequiredQueryLoading(
    nodeQueryNeeds.hasLegacyAgent,
    strategyProvidersQuery.data !== undefined,
    strategyProvidersQuery.isPending,
    strategyProvidersQuery.isFetching,
  )
  const isStrategyProvidersError = isRequiredQueryError(
    nodeQueryNeeds.hasLegacyAgent,
    strategyProvidersQuery.data !== undefined,
    strategyProvidersQuery.isFetching,
    strategyProvidersQuery.isError,
  )
  const triggerPluginsQuery = useQuery(
    allTriggerPluginsQueryOptions(nodeQueryNeeds.hasTriggerPlugin),
  )
  const triggerPlugins = triggerPluginsQuery.data
  const isTriggerPluginsLoading = isRequiredQueryLoading(
    nodeQueryNeeds.hasTriggerPlugin,
    triggerPluginsQuery.data !== undefined,
    triggerPluginsQuery.isPending,
    triggerPluginsQuery.isFetching,
  )
  const isTriggerPluginsError = isRequiredQueryError(
    nodeQueryNeeds.hasTriggerPlugin,
    triggerPluginsQuery.data !== undefined,
    triggerPluginsQuery.isFetching,
    triggerPluginsQuery.isError,
  )
  const datasetsDetail = useDatasetsDetailStore((s) => s.datasetsDetail)
  const getToolIconSources = useGetToolIconSources({
    buildIn: requiredToolNeeds.buildIn,
    custom: requiredToolNeeds.custom,
    workflow: requiredToolNeeds.workflow,
    mcp: requiredToolNeeds.mcp,
    triggers: nodeQueryNeeds.hasTriggerPlugin,
  })
  const resourceKind = useAtomValue(editorResourceKindAtom)
  const shouldCheckStartNode = resourceKind === 'app'
  const modelProvidersQuery = useQuery(
    consoleQuery.workspaces.current.modelProviders.summary.get.queryOptions({
      enabled: nodeQueryNeeds.hasLLM,
      select: (response) => response.data,
    }),
  )
  const modelProviders = modelProvidersQuery.data ?? EMPTY_MODEL_PROVIDERS
  const isModelProvidersPending =
    nodeQueryNeeds.hasLLM &&
    modelProvidersQuery.data === undefined &&
    (modelProvidersQuery.isPending || modelProvidersQuery.isError)
  const isModelProvidersLoading = isRequiredQueryLoading(
    nodeQueryNeeds.hasLLM,
    modelProvidersQuery.data !== undefined,
    modelProvidersQuery.isPending,
    modelProvidersQuery.isFetching,
  )
  const isModelProvidersError = isRequiredQueryError(
    nodeQueryNeeds.hasLLM,
    modelProvidersQuery.data !== undefined,
    modelProvidersQuery.isFetching,
    modelProvidersQuery.isError,
  )
  const workflowStore = useWorkflowStore()

  const map = useNodesAvailableVarList(nodes, connections)
  const externalAgentIds = useMemo(
    () => [
      ...new Set(
        nodes.flatMap((node) =>
          isExternalAgentWorkflowPreviewData(node.data) && node.data.agent_binding?.agent_id
            ? [node.data.agent_binding.agent_id]
            : [],
        ),
      ),
    ],
    [nodes],
  )
  const externalAgentQueries = externalAgentIds.map((agent_id) =>
    consoleQuery.externalAgents.byAgentId.get.queryOptions({
      input: { params: { agent_id } },
      select: toExternalAgentOverview,
    }),
  )
  const combineExternalAgents = (
    queries: { data?: ReturnType<typeof toExternalAgentOverview>; error: unknown }[],
  ) =>
    Object.fromEntries(
      queries.map((query, index) => [
        externalAgentIds[index]!,
        { overview: query.data, error: query.error },
      ]),
    )
  const externalAgents = useQueries({
    queries: externalAgentQueries,
    combine: combineExternalAgents,
  })
  const externalCapabilities = useQuery(
    consoleQuery.externalAgents.capabilities.get.queryOptions({
      enabled: nodes.some((node) => isExternalAgentWorkflowPreviewData(node.data)),
    }),
  )
  const inlineAgentConfigurationIssues = useMemo(() => {
    const issuesByNodeId: Record<
      string,
      {
        hasMissingModel: boolean
        hasMissingFiles: boolean
        hasMissingSkills: boolean
        toolIssues: AgentToolPublishIssue[]
      }
    > = {}
    for (const { nodeId, agentSoul, formState } of inlineAgentComposerEntries) {
      const hasMissingModel = !formState.model
      const hasMissingFiles = agentSoul.config_files?.some((file) => file.is_missing === true)
      const hasMissingSkills = agentSoul.config_skills?.some((skill) => skill.is_missing === true)
      const toolIssues = getAgentToolPublishIssues(
        formState.tools,
        inlineAgentToolProviderCatalog,
        formState,
      ).filter((issue) => !issue.warning)
      if (!hasMissingModel && !hasMissingFiles && !hasMissingSkills && toolIssues.length === 0)
        continue

      issuesByNodeId[nodeId] = {
        hasMissingModel,
        hasMissingFiles: !!hasMissingFiles,
        hasMissingSkills: !!hasMissingSkills,
        toolIssues,
      }
    }
    return issuesByNodeId
  }, [inlineAgentComposerEntries, inlineAgentToolProviderCatalog])
  const inlineAgentIssueTools = Object.values(inlineAgentConfigurationIssues).flatMap((issues) =>
    issues.toolIssues.map((issue) => issue.tool),
  )
  const inlineAgentToolPresentation = useAgentToolPresentation(
    inlineAgentIssueTools,
    inlineAgentToolProviderCatalog,
  )
  const embeddingModelQuery = useQuery(
    consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryOptions({
      enabled: nodeQueryNeeds.hasKnowledgeBaseEmbedding,
      input: { params: { model_type: ModelTypeEnum.textEmbedding } },
      select: (response) => response.data,
    }),
  )
  const rerankModelQuery = useQuery(
    consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryOptions({
      enabled: nodeQueryNeeds.hasKnowledgeBaseRerank,
      input: { params: { model_type: ModelTypeEnum.rerank } },
      select: (response) => response.data,
    }),
  )
  const embeddingModelList = embeddingModelQuery.data ?? EMPTY_MODELS
  const rerankModelList = rerankModelQuery.data ?? EMPTY_MODELS
  const isKnowledgeBaseEmbeddingPending =
    nodeQueryNeeds.hasKnowledgeBaseEmbedding &&
    embeddingModelQuery.data === undefined &&
    (embeddingModelQuery.isPending || embeddingModelQuery.isError)
  const isKnowledgeBaseEmbeddingLoading = isRequiredQueryLoading(
    nodeQueryNeeds.hasKnowledgeBaseEmbedding,
    embeddingModelQuery.data !== undefined,
    embeddingModelQuery.isPending,
    embeddingModelQuery.isFetching,
  )
  const isKnowledgeBaseEmbeddingError = isRequiredQueryError(
    nodeQueryNeeds.hasKnowledgeBaseEmbedding,
    embeddingModelQuery.data !== undefined,
    embeddingModelQuery.isFetching,
    embeddingModelQuery.isError,
  )
  const isKnowledgeBaseRerankPending =
    nodeQueryNeeds.hasKnowledgeBaseRerank &&
    rerankModelQuery.data === undefined &&
    (rerankModelQuery.isPending || rerankModelQuery.isError)
  const isKnowledgeBaseRerankLoading = isRequiredQueryLoading(
    nodeQueryNeeds.hasKnowledgeBaseRerank,
    rerankModelQuery.data !== undefined,
    rerankModelQuery.isPending,
    rerankModelQuery.isFetching,
  )
  const isKnowledgeBaseRerankError = isRequiredQueryError(
    nodeQueryNeeds.hasKnowledgeBaseRerank,
    rerankModelQuery.data !== undefined,
    rerankModelQuery.isFetching,
    rerankModelQuery.isError,
  )
  const refetchModelProviders = modelProvidersQuery.refetch
  const refetchEmbeddingModels = embeddingModelQuery.refetch
  const refetchRerankModels = rerankModelQuery.refetch
  const refetchStrategyProviders = strategyProvidersQuery.refetch
  const refetchTriggerPlugins = triggerPluginsQuery.refetch
  const knowledgeBaseEmbeddingProviders = useMemo(() => {
    const providers = new Set<string>()

    nodes.forEach((node) => {
      if (node.type !== CUSTOM_NODE || node.data.type !== BlockEnum.KnowledgeBase) return

      const knowledgeBaseData = node.data as CommonNodeType<KnowledgeBaseNodeType>
      if (knowledgeBaseData.indexing_technique !== IndexMethodEnum.QUALIFIED) return

      const provider = knowledgeBaseData.embedding_model_provider
      if (provider) providers.add(provider)
    })

    return [...providers]
  }, [nodes])
  const knowledgeBaseProviderModelMap = useQueries({
    queries: knowledgeBaseEmbeddingProviders.map((provider) =>
      consoleQuery.workspaces.current.modelProviders.byProvider.models.get.queryOptions({
        input: { params: { provider } },
        enabled: !!provider,
        refetchOnWindowFocus: false,
        select: normalizeModelProviderModelsResponse,
      }),
    ),
    combine: (results) => {
      const modelMap: Partial<Record<string, ModelItem[]>> = {}
      knowledgeBaseEmbeddingProviders.forEach((provider, index) => {
        const models = results[index]?.data
        if (models) modelMap[provider] = models
      })
      return modelMap
    },
  })

  const getCheckData = useCallback(
    (data: CommonNodeType) => {
      let checkData = data
      if (data.type === BlockEnum.KnowledgeRetrieval) {
        const datasetIds = (data as CommonNodeType<KnowledgeRetrievalNodeType>).dataset_ids
        const _datasets = datasetIds.reduce<DatasetDetailWithPartialMembersResponse[]>(
          (acc, id) => {
            if (datasetsDetail[id]) acc.push(datasetsDetail[id])
            return acc
          },
          [],
        )
        checkData = {
          ...data,
          _datasets,
        } as CommonNodeType<KnowledgeRetrievalNodeType>
      } else if (data.type === BlockEnum.KnowledgeBase) {
        const modelProviderName = (data as CommonNodeType<KnowledgeBaseNodeType>)
          .embedding_model_provider
        checkData = {
          ...data,
          _embeddingModelList: embeddingModelList,
          _embeddingProviderModelList: modelProviderName
            ? knowledgeBaseProviderModelMap[modelProviderName]
            : undefined,
          _rerankModelList: rerankModelList,
          _isEmbeddingModelListPending: isKnowledgeBaseEmbeddingPending,
          _isRerankModelListPending: isKnowledgeBaseRerankPending,
        } as CommonNodeType<KnowledgeBaseNodeType>
      }
      return checkData
    },
    [
      datasetsDetail,
      embeddingModelList,
      isKnowledgeBaseEmbeddingPending,
      isKnowledgeBaseRerankPending,
      knowledgeBaseProviderModelMap,
      rerankModelList,
    ],
  )

  const { displayItems, testConnections } = useMemo(() => {
    const list: ChecklistItem[] = []
    const testConnections = new Map<string, { provider?: string; draft: AppUserAuthDraft }>()
    const nodesById = new Map(filteredNodes.map((item) => [item.id, item]))
    const isSourceNodeCatalogPending = (sourceNode: Node | undefined) => {
      if (!sourceNode) return false
      if (sourceNode.data.type === BlockEnum.Tool) {
        const needs = getNeededToolCollections((sourceNode.data as ToolNodeType).provider_type)
        return (
          (needs.buildIn && buildInTools === undefined) ||
          (needs.custom && customTools === undefined) ||
          (needs.workflow && workflowTools === undefined) ||
          (needs.mcp && mcpTools === undefined)
        )
      }
      if (sourceNode.data.type === BlockEnum.TriggerPlugin) return triggerPlugins === undefined
      if (
        sourceNode.data.type === BlockEnum.Agent &&
        !isAgentV2NodeData(sourceNode.data) &&
        !isExternalAgentWorkflowPreviewData(sourceNode.data)
      )
        return strategyProviders === undefined
      return false
    }
    const duplicateEndOutputMessages = getDuplicateEndOutputMessages(filteredNodes, t)
    const endUserAuthTriggerConflictNodeIds = getEndUserAuthTriggerConflictNodeIds(filteredNodes)
    const installedPluginIds = new Set(modelProviders.map((p) => extractPluginId(p.provider)))

    for (let i = 0; i < filteredNodes.length; i++) {
      const node = filteredNodes[i]
      if (node && isExternalAgentWorkflowPreviewData(node.data)) {
        const agent = externalAgents[node.data.agent_binding?.agent_id ?? '']
        const { issues, variableIssues } = getExternalAgentNodeIssues(
          node.data,
          agent?.overview,
          externalCapabilities.data?.enabled ?? (externalCapabilities.isError ? false : undefined),
          map[node.id]!.availableVars,
          externalCapabilities.data?.input_file_modes,
          agent?.error,
        )
        const errorMessages = getExternalAgentValidationMessages({ issues, variableIssues }, t)
        const unConnected = shouldCheckStartNode && !validNodeIds.has(node.id)
        if (errorMessages.length || unConnected)
          list.push({
            id: node.id,
            type: BlockEnum.AgentV2,
            title: node.data.title,
            errorMessages,
            unConnected,
            canNavigate: true,
          })
        continue
      }
      const authorization = resolveToolAuthorization({ node: node!, nodes })
      const appUserAuthDraft =
        authorization?.status === 'resolved' &&
        authorization.sourceNodeId === node!.id &&
        authorization.authorizationTab === 'app-user-auth'
          ? authorization.appUserDraft
          : undefined
      let moreDataForCheckValid: CheckValidExtraData
      let usedVars: ValueSelector[] = []

      if (node!.data.type === BlockEnum.Tool) {
        moreDataForCheckValid = getToolCheckParams(
          node!.data as ToolNodeType,
          buildInTools || [],
          customTools || [],
          workflowTools || [],
          language,
        )
        if (getToolAuthorizationTab(node!.data as ToolNodeType) !== 'workspace-auth')
          moreDataForCheckValid = { ...moreDataForCheckValid, notAuthed: false }
      }

      if (node!.data.type === BlockEnum.DataSource)
        moreDataForCheckValid = getDataSourceCheckParams(
          node!.data as DataSourceNodeType,
          dataSourceList || [],
          language,
        )

      if (node!.data.type === BlockEnum.TriggerPlugin)
        moreDataForCheckValid = getTriggerCheckParams(
          node!.data as PluginTriggerNodeType,
          triggerPlugins,
          language,
        )

      const toolIcons = getToolIconSources(node!.data)
      if (
        node!.data.type === BlockEnum.Agent &&
        !isAgentV2NodeData(node!.data) &&
        !isExternalAgentWorkflowPreviewData(node!.data)
      ) {
        const data = node!.data as AgentNodeType
        const isReadyForCheckValid = !!strategyProviders
        const provider = strategyProviders?.find(
          (provider) => provider.declaration.identity.name === data.agent_strategy_provider_name,
        )
        const strategy = provider?.declaration.strategies?.find(
          (s) => s.identity.name === data.agent_strategy_name,
        )
        moreDataForCheckValid = {
          provider,
          strategy,
          language,
          isReadyForCheckValid,
        }
      } else {
        usedVars = getNodeUsedVars(node!, { forExecution: true }).filter((v) => v.length > 0)
      }

      if (node!.data.type === BlockEnum.LLM) {
        moreDataForCheckValid = {
          ...moreDataForCheckValid,
          environmentVariables,
        }
      }

      if (isHumanInputV2NodeData(node!.data)) moreDataForCheckValid = contactLookup

      if (node!.type === CUSTOM_NODE) {
        const checkData = getCheckData(node!.data)
        const validator = resolveNodeValidator(node!.data, nodesExtraData)
        const isPluginMissing = isNodePluginMissing(node!.data, {
          builtInTools: buildInTools,
          customTools,
          workflowTools,
          mcpTools,
          triggerPlugins,
          dataSourceList,
        })

        const errorMessages: string[] = []
        if (endUserAuthTriggerConflictNodeIds.has(node!.id))
          errorMessages.push(t(($) => $['errorMsg.endUserAuthWithTrigger'], { ns: 'workflow' }))
        if (authorization?.status === 'invalid')
          errorMessages.push(t(($) => $['panel.selectReuseNode'], { ns: 'workflow' }))
        const inlineAgentIssues = inlineAgentConfigurationIssues[node!.id]
        if (appUserAuthDraft) {
          if (appUserAuthDraft.errors?.methods)
            errorMessages.push(t(($) => $['auth.appUser.selectMethod'], { ns: 'plugin' }))
          if (appUserAuthDraft.errors?.oauthClient)
            errorMessages.push(t(($) => $['auth.appUser.clientRequired'], { ns: 'plugin' }))
          if (appUserAuthDraft.errors?.description)
            errorMessages.push(t(($) => $['auth.appUser.descriptionRequired'], { ns: 'plugin' }))
        }

        if (isPluginMissing) {
          errorMessages.push(t(($) => $['nodes.common.pluginNotInstalled'], { ns: 'workflow' }))
        } else {
          if (node!.data.type === BlockEnum.LLM && !isModelProvidersPending) {
            const llmNodeData = node!.data as LLMNodeType
            const modelProvider = resolveLLMNodeModel(
              llmNodeData.model,
              llmNodeData.model_selector,
              environmentVariables,
            )?.provider
            const modelIssue = getLLMModelIssue({
              modelProvider,
              isModelProviderInstalled: isLLMModelProviderInstalled(
                modelProvider,
                installedPluginIds,
              ),
            })
            if (modelIssue === LLMModelIssueCode.providerPluginUnavailable)
              errorMessages.push(t(($) => $['errorMsg.configureModel'], { ns: 'workflow' }))
          }

          if (validator) {
            const validationError = validator(
              checkData,
              t,
              withResourceKind(moreDataForCheckValid, resourceKind),
            ).errorMessage
            if (validationError) errorMessages.push(validationError)
          }

          if (inlineAgentIssues?.hasMissingModel)
            errorMessages.push(t(($) => $['nodes.agent.modelNotSelected'], { ns: 'workflow' }))
          if (inlineAgentIssues?.hasMissingFiles)
            errorMessages.push(
              t(($) => $['agentDetail.configure.files.missing'], { ns: 'agentV2' }),
            )
          if (inlineAgentIssues?.hasMissingSkills)
            errorMessages.push(
              t(($) => $['agentDetail.configure.skills.missing'], { ns: 'agentV2' }),
            )
          for (const toolIssue of inlineAgentIssues?.toolIssues ?? []) {
            const toolName =
              inlineAgentToolPresentation.toolDisplayNameById.get(toolIssue.tool.id) ??
              toolIssue.tool.name
            if (toolIssue.type !== 'uninstalled' && toolIssue.type !== 'unauthorized') {
              errorMessages.push(
                [toolName, toolIssue.actionName, getToolMessage(toolIssue)]
                  .filter(Boolean)
                  .join(' · '),
              )
              continue
            }
            errorMessages.push(
              toolIssue.type === 'uninstalled'
                ? t(($) => $['nodes.agent.toolNotInstallTooltip'], {
                    ns: 'workflow',
                    tool: toolName,
                  })
                : t(($) => $['nodes.agent.toolNotAuthorizedTooltip'], {
                    ns: 'workflow',
                    tool: toolName,
                  }),
            )
          }

          const availableVars = map[node!.id]!.availableVars
          let hasInvalidVar = false
          for (const variable of usedVars) {
            if (hasInvalidVar) break
            if (isSpecialVar(variable[0]!)) continue
            const usedNode = availableVars.find((v) => v.nodeId === variable?.[0])
            if (!usedNode || !usedNode.vars.some((v) => v.variable === variable?.[1])) {
              if (isSourceNodeCatalogPending(nodesById.get(variable[0]!))) continue
              hasInvalidVar = true
            }
          }
          if (hasInvalidVar)
            errorMessages.push(t(($) => $['errorMsg.invalidVariable'], { ns: 'workflow' }))

          errorMessages.push(...(duplicateEndOutputMessages.get(node!.id) || []))
        }

        const isStartNodeMeta = nodesExtraData?.[node!.data.type]?.metaData.isStart ?? false
        const isStartPlaceholderNode = node!.data.type === BlockEnum.StartPlaceholder
        const canSkipConnectionCheck = shouldCheckStartNode
          ? isStartNodeMeta || isStartPlaceholderNode
          : true

        const isUnconnected = !validNodeIds.has(node!.id)
        const shouldShowError =
          errorMessages.length > 0 || (isUnconnected && !canSkipConnectionCheck)

        if (!isPluginMissing && appUserAuthDraft) {
          const { provider_id } = node!.data as ToolNodeType
          const provider = buildInTools?.find((tool) => matchesProviderReference(tool, provider_id))
          testConnections.set(node!.id, { provider: provider?.name, draft: appUserAuthDraft.draft })
        }
        if (shouldShowError || testConnections.has(node!.id)) {
          list.push({
            id: node!.id,
            type: node!.data.type,
            title: node!.data.title,
            ...toolIcons,
            unConnected: isUnconnected && !canSkipConnectionCheck,
            errorMessages,
            canNavigate: !isPluginMissing,
            disableGoTo: isPluginMissing,
            isPluginMissing,
            pluginUniqueIdentifier: isPluginMissing
              ? (node!.data as { plugin_unique_identifier?: string }).plugin_unique_identifier
              : undefined,
            ...(inlineAgentIssues ? { openInlineAgentPanel: true } : {}),
          })
        }
      }
    }

    // Check for start nodes (including triggers)
    if (shouldCheckStartNode) {
      const startNodesFiltered = nodes.filter((node) => START_NODE_TYPES.includes(node.data.type))
      const hasStartPlaceholderNode = nodes.some(
        (node) => node.data.type === BlockEnum.StartPlaceholder,
      )
      if (startNodesFiltered.length === 0 && !hasStartPlaceholderNode) {
        list.push({
          id: 'start-node-required',
          type: BlockEnum.Start,
          title: t(($) => $['panel.startNode'], { ns: 'workflow' }),
          errorMessages: [t(($) => $['common.needStartNode'], { ns: 'workflow' })],
          canNavigate: false,
        })
      }
    }

    const isRequiredNodesType = Object.entries(nodesExtraData!)
      .filter(([, node]) => node.metaData.isRequired)
      .map(([type]) => type as BlockEnum)

    isRequiredNodesType.forEach((type) => {
      if (!filteredNodes.some((node) => node.data.type === type)) {
        list.push({
          id: `${type}-need-added`,
          type,
          title: t(($) => $[`blocks.${type}`], {
            ns: 'workflow',
          }),
          errorMessages: [
            t(($) => $['common.needAdd'], {
              ns: 'workflow',
              node: t(($) => $[`blocks.${type}`], {
                ns: 'workflow',
              }),
            }),
          ],
          canNavigate: false,
        })
      }
    })

    return { displayItems: list, testConnections }
  }, [
    nodes,
    filteredNodes,
    validNodeIds,
    shouldCheckStartNode,
    nodesExtraData,
    buildInTools,
    customTools,
    workflowTools,
    mcpTools,
    language,
    dataSourceList,
    environmentVariables,
    triggerPlugins,
    getToolIconSources,
    strategyProviders,
    getCheckData,
    t,
    map,
    modelProviders,
    inlineAgentConfigurationIssues,
    externalAgents,
    externalCapabilities.data,
    externalCapabilities.isError,
    inlineAgentToolPresentation.toolDisplayNameById,
    getToolMessage,
    resourceKind,
    contactLookup,
    isModelProvidersPending,
  ])

  // Test connections belong to Studio. Only workflow errors should block publishing or preview.
  const needWarningNodes = displayItems.filter(hasWorkflowError)

  useEffect(() => {
    const currentChecklistItems = workflowStore.getState().checklistItems
    if (isDeepEqual(currentChecklistItems, needWarningNodes)) return

    workflowStore.setState({ checklistItems: needWarningNodes })
  }, [needWarningNodes, workflowStore])

  const isValidationPending =
    isModelProvidersLoading ||
    isKnowledgeBaseEmbeddingLoading ||
    isKnowledgeBaseRerankLoading ||
    isToolsPending ||
    isStrategyProvidersLoading ||
    isTriggerPluginsLoading

  const hasValidationLoadError =
    isModelProvidersError ||
    isKnowledgeBaseEmbeddingError ||
    isKnowledgeBaseRerankError ||
    isToolsError ||
    isStrategyProvidersError ||
    isTriggerPluginsError

  const retryValidation = () => {
    if (isModelProvidersError) void refetchModelProviders()
    if (isKnowledgeBaseEmbeddingError) void refetchEmbeddingModels()
    if (isKnowledgeBaseRerankError) void refetchRerankModels()
    if (isStrategyProvidersError) void refetchStrategyProviders()
    if (isTriggerPluginsError) void refetchTriggerPlugins()
    if (isToolsError) refetchTools()
  }

  return {
    needWarningNodes,
    displayItems,
    testConnections,
    maxDepth,
    isValidationPending,
    hasValidationLoadError,
    retryValidation,
  }
}

type PublishChecklistOptions = {
  hasUnresolvedItems?: boolean
  onCloudDepthLimitExceeded?: () => void
}

export const useChecklistBeforePublish = ({
  hasUnresolvedItems,
  onCloudDepthLimitExceeded,
}: PublishChecklistOptions = {}) => {
  const { t } = useTranslation([
    'common',
    'workflow',
    'modelProvider',
    'agentRoster',
    'workflowAgent',
  ])
  const language = useGetLanguage()
  const queryClient = useQueryClient()
  const workspaceId = useAtomValue(currentWorkspaceIdAtom)
  const deploymentEdition = useAtomValue(deploymentEditionAtom)
  const store = useStoreApi()
  const nodes = useNodes()
  const publishQueryNeeds = getChecklistQueryNeeds(nodes)
  const { setNodes } = useCollaborativeWorkflow()
  const { nodesMap: nodesExtraData } = useNodesMetaData()
  const { data: strategyProviders } = useQuery(
    consoleQuery.workspaces.current.agentProviders.get.queryOptions({
      enabled: publishQueryNeeds.hasLegacyAgent,
    }),
  )
  const { data: triggerPlugins } = useQuery(
    allTriggerPluginsQueryOptions(publishQueryNeeds.hasTriggerPlugin),
  )
  const { data: modelProviders = EMPTY_MODEL_PROVIDERS } = useQuery(
    consoleQuery.workspaces.current.modelProviders.summary.get.queryOptions({
      enabled: publishQueryNeeds.hasLLM,
      select: (response) => response.data,
    }),
  )
  const updateDatasetsDetail = useDatasetsDetailStore((s) => s.updateDatasetsDetail)
  const updateTimeRef = useRef(0)
  const workflowStore = useWorkflowStore()
  const { getNodesAvailableVarList } = useGetNodesAvailableVarList()
  const { data: embeddingModelList = EMPTY_MODELS } = useQuery(
    consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryOptions({
      enabled: publishQueryNeeds.hasKnowledgeBaseEmbedding,
      input: { params: { model_type: ModelTypeEnum.textEmbedding } },
      select: (response) => response.data,
    }),
  )
  const { data: rerankModelList = EMPTY_MODELS } = useQuery(
    consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryOptions({
      enabled: publishQueryNeeds.hasKnowledgeBaseRerank,
      input: { params: { model_type: ModelTypeEnum.rerank } },
      select: (response) => response.data,
    }),
  )
  const { buildInTools, customTools, workflowTools, mcpTools } = useToolCollections(
    publishQueryNeeds.tools,
  )
  const resourceKind = useAtomValue(editorResourceKindAtom)
  const shouldCheckStartNode = resourceKind === 'app'

  const getCheckData = useCallback(
    (
      data: CommonNodeType<object>,
      datasets: DatasetDetailWithPartialMembersResponse[],
      embeddingProviderModelMap?: Partial<Record<string, ModelItem[]>>,
      resolvedEmbeddingModelList = embeddingModelList,
      resolvedRerankModelList = rerankModelList,
    ) => {
      let checkData = data
      if (data.type === BlockEnum.KnowledgeRetrieval) {
        const datasetIds = (data as CommonNodeType<KnowledgeRetrievalNodeType>).dataset_ids
        const datasetsDetail = datasets.reduce<
          Record<string, DatasetDetailWithPartialMembersResponse>
        >((acc, dataset) => {
          acc[dataset.id] = dataset
          return acc
        }, {})
        const _datasets = datasetIds.reduce<DatasetDetailWithPartialMembersResponse[]>(
          (acc, id) => {
            if (datasetsDetail[id]) acc.push(datasetsDetail[id])
            return acc
          },
          [],
        )
        checkData = {
          ...data,
          _datasets,
        } as CommonNodeType<KnowledgeRetrievalNodeType>
      } else if (data.type === BlockEnum.KnowledgeBase) {
        const modelProviderName = (data as CommonNodeType<KnowledgeBaseNodeType>)
          .embedding_model_provider
        checkData = {
          ...data,
          _embeddingModelList: resolvedEmbeddingModelList,
          _embeddingProviderModelList: modelProviderName
            ? embeddingProviderModelMap?.[modelProviderName]
            : undefined,
          _rerankModelList: resolvedRerankModelList,
        } as CommonNodeType<KnowledgeBaseNodeType>
      }
      return checkData
    },
    [embeddingModelList, rerankModelList],
  )

  const handleCheckBeforePublish = useCallback(async () => {
    let depthLimit = MAX_TREE_DEPTH
    const usesCloudDepthLimit = resourceKind === 'app' && deploymentEdition === 'CLOUD'
    if (usesCloudDepthLimit) {
      try {
        const features = await queryClient.query(
          consoleQuery.features.get.queryOptions({ staleTime: 0 }),
        )
        if (features.workflow_max_tree_depth == null)
          throw new Error('Missing Cloud workflow depth limit')
        depthLimit = features.workflow_max_tree_depth
      } catch (error) {
        reportRequestError(error)
        return false
      }
    }
    const { getNodes, edges } = store.getState()
    const nodes = getNodes()
    const filteredNodes = nodes.filter((node) => node.type === CUSTOM_NODE)
    const { validNodes, maxDepth } = getValidTreeNodes(filteredNodes, edges)
    const depthIssue = getWorkflowPathDepthIssue(maxDepth, depthLimit)
    if (usesCloudDepthLimit && depthIssue && onCloudDepthLimitExceeded) {
      onCloudDepthLimitExceeded()
      return false
    }
    if (hasUnresolvedItems) {
      toast.error(t(($) => $['panel.checklistTip'], { ns: 'workflow' }))
      return false
    }
    if (depthIssue) {
      toast.error(t(($) => $['common.maxTreeDepth'], { ns: 'workflow', depth: depthLimit }))
      return false
    }

    const { dataSourceList, environmentVariables = [] } = workflowStore.getState()
    const duplicateEndOutputMessages = getDuplicateEndOutputMessages(filteredNodes, t)
    const endUserAuthTriggerConflictNodeIds = getEndUserAuthTriggerConflictNodeIds(filteredNodes)
    const knowledgeBaseEmbeddingProviders = [
      ...new Set(
        filteredNodes
          .filter((node) => node.data.type === BlockEnum.KnowledgeBase)
          .map((node) => node.data as CommonNodeType<KnowledgeBaseNodeType>)
          .filter((node) => node.indexing_technique === IndexMethodEnum.QUALIFIED)
          .map((node) => node.embedding_model_provider)
          .filter((provider): provider is string => !!provider),
      ),
    ]

    const fetchKnowledgeBaseProviderModelMap = async () => {
      const modelMap: Partial<Record<string, ModelItem[]>> = {}
      await Promise.all(
        knowledgeBaseEmbeddingProviders.map(async (provider) => {
          try {
            const modelList = await queryClient.query(
              consoleQuery.workspaces.current.modelProviders.byProvider.models.get.queryOptions({
                input: { params: { provider } },
              }),
            )

            if (modelList.data) modelMap[provider] = normalizeModelProviderModelsResponse(modelList)
          } catch {}
        }),
      )
      return modelMap
    }

    const fetchLatestDatasets = async (): Promise<
      DatasetDetailWithPartialMembersResponse[] | null
    > => {
      const allDatasetIds = new Set<string>()
      filteredNodes.forEach((node) => {
        if (node.data.type !== BlockEnum.KnowledgeRetrieval) return

        const datasetIds = (node.data as CommonNodeType<KnowledgeRetrievalNodeType>).dataset_ids
        datasetIds.forEach((id) => allDatasetIds.add(id))
      })

      if (allDatasetIds.size === 0) return []

      updateTimeRef.current = updateTimeRef.current + 1
      const currUpdateTime = updateTimeRef.current
      let datasetsDetail: DatasetDetailWithPartialMembersResponse[] | undefined
      try {
        ;({ data: datasetsDetail } = await consoleClient.datasets.get({
          query: { page: 1, ids: [...allDatasetIds] },
        }))
      } catch (error) {
        // A failed lookup blocks the publish; the callers treat `null` as not publishable.
        reportRequestError(error)
        return null
      }
      if (currUpdateTime < updateTimeRef.current) return null
      if (datasetsDetail?.length) updateDatasetsDetail(datasetsDetail)
      return datasetsDetail || []
    }

    const fetchLatestContactLookup = async () => {
      const contactIds = getHumanInputContactIds(filteredNodes)
      if (!contactIds.length) return { resolvedContactIds: new Set<string>() }
      if (!workspaceId) return { contactLookupFailed: true }

      try {
        const response = await queryClient.query(
          getContactRecipientQueryOptions(workspaceId, contactIds),
        )
        return { resolvedContactIds: new Set(response.data.map((contact) => contact.id)) }
      } catch {
        return { contactLookupFailed: true }
      }
    }

    const filteredNeeds = getChecklistQueryNeeds(filteredNodes)

    const fetchLatestModelProviders = async (): Promise<ModelProviderSummaryResponse[] | null> => {
      if (!filteredNeeds.hasLLM) return modelProviders
      try {
        const response = await queryClient.query(
          consoleQuery.workspaces.current.modelProviders.summary.get.queryOptions(),
        )
        return response.data
      } catch (error) {
        reportRequestError(error)
        return null
      }
    }

    const fetchLatestEmbeddingModels = async () => {
      if (!filteredNeeds.hasKnowledgeBaseEmbedding) return embeddingModelList
      try {
        const response = await queryClient.query(
          consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryOptions({
            input: { params: { model_type: ModelTypeEnum.textEmbedding } },
          }),
        )
        return response.data
      } catch (error) {
        reportRequestError(error)
        return null
      }
    }

    const fetchLatestRerankModels = async () => {
      if (!filteredNeeds.hasKnowledgeBaseRerank) return rerankModelList
      try {
        const response = await queryClient.query(
          consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryOptions({
            input: { params: { model_type: ModelTypeEnum.rerank } },
          }),
        )
        return response.data
      } catch (error) {
        reportRequestError(error)
        return null
      }
    }

    const fetchLatestBuiltInTools = async () => {
      if (!filteredNeeds.tools.buildIn) return buildInTools ?? []
      try {
        const response = await queryClient.query(
          consoleQuery.workspaces.current.tools.builtin.get.queryOptions(),
        )
        return selectToolsWithProvider(response)
      } catch (error) {
        reportRequestError(error)
        return null
      }
    }

    const fetchLatestCustomTools = async () => {
      if (!filteredNeeds.tools.custom) return customTools ?? []
      try {
        const response = await queryClient.query(
          consoleQuery.workspaces.current.tools.api.get.queryOptions(),
        )
        return selectToolsWithProvider(response)
      } catch (error) {
        reportRequestError(error)
        return null
      }
    }

    const fetchLatestWorkflowTools = async () => {
      if (!filteredNeeds.tools.workflow) return workflowTools ?? []
      try {
        const response = await queryClient.query(
          consoleQuery.workspaces.current.tools.workflow.get.queryOptions(),
        )
        return selectToolsWithProvider(response)
      } catch (error) {
        reportRequestError(error)
        return null
      }
    }

    const fetchLatestMcpTools = async () => {
      if (!filteredNeeds.tools.mcp) return mcpTools ?? []
      try {
        const response = await queryClient.query(
          consoleQuery.workspaces.current.tools.mcp.get.queryOptions(),
        )
        return selectToolsWithProvider(response)
      } catch (error) {
        reportRequestError(error)
        return null
      }
    }

    const fetchLatestStrategyProviders = async () => {
      if (!filteredNeeds.hasLegacyAgent) return strategyProviders
      try {
        return await queryClient.query(
          consoleQuery.workspaces.current.agentProviders.get.queryOptions(),
        )
      } catch (error) {
        reportRequestError(error)
        return null
      }
    }

    const fetchLatestTriggerPlugins = async () => {
      if (!filteredNeeds.hasTriggerPlugin) return triggerPlugins
      try {
        return await queryClient.query(allTriggerPluginsQueryOptions(true))
      } catch (error) {
        reportRequestError(error)
        return null
      }
    }

    const [
      embeddingProviderModelMap,
      datasets,
      contactLookup,
      resolvedModelProviders,
      resolvedEmbeddingModelList,
      resolvedRerankModelList,
      resolvedBuiltInTools,
      resolvedCustomTools,
      resolvedWorkflowTools,
      resolvedMcpTools,
      resolvedStrategyProviders,
      resolvedTriggerPlugins,
    ] = await Promise.all([
      fetchKnowledgeBaseProviderModelMap(),
      fetchLatestDatasets(),
      fetchLatestContactLookup(),
      fetchLatestModelProviders(),
      fetchLatestEmbeddingModels(),
      fetchLatestRerankModels(),
      fetchLatestBuiltInTools(),
      fetchLatestCustomTools(),
      fetchLatestWorkflowTools(),
      fetchLatestMcpTools(),
      fetchLatestStrategyProviders(),
      fetchLatestTriggerPlugins(),
    ])

    if (
      datasets === null ||
      resolvedModelProviders === null ||
      resolvedEmbeddingModelList === null ||
      resolvedRerankModelList === null ||
      resolvedBuiltInTools === null ||
      resolvedCustomTools === null ||
      resolvedWorkflowTools === null ||
      resolvedMcpTools === null ||
      resolvedStrategyProviders === null ||
      resolvedTriggerPlugins === null
    )
      return false

    const installedPluginIds = new Set(
      resolvedModelProviders.map((p) => extractPluginId(p.provider)),
    )
    const map = getNodesAvailableVarList(nodes, {
      filterVar: () => true,
      allPluginInfoList: {
        buildInTools: resolvedBuiltInTools,
        customTools: resolvedCustomTools,
        workflowTools: resolvedWorkflowTools,
        mcpTools: resolvedMcpTools,
      },
    })
    for (let i = 0; i < filteredNodes.length; i++) {
      const node = filteredNodes[i]
      if (node && isExternalAgentWorkflowPreviewData(node.data)) {
        let errorMessage: string | undefined
        try {
          const capabilities = await queryClient.query(
            consoleQuery.externalAgents.capabilities.get.queryOptions(),
          )
          const agentId = node.data.agent_binding?.agent_id
          const agent = agentId
            ? await safe(
                queryClient.query(
                  consoleQuery.externalAgents.byAgentId.get.queryOptions({
                    input: { params: { agent_id: agentId } },
                    select: toExternalAgentOverview,
                  }),
                ),
              )
            : undefined
          if (agent?.error && !isNotFoundError(agent.error)) throw agent.error
          const validation = getExternalAgentNodeIssues(
            node.data,
            agent?.data,
            capabilities.enabled,
            map[node.id]!.availableVars,
            capabilities.input_file_modes,
            agent?.error,
          )
          errorMessage = getExternalAgentValidationMessages(validation, t)[0]
        } catch {
          errorMessage = t(($) => $['external.workflow.detailUnavailable'], { ns: 'agentRoster' })
        }
        if (errorMessage) {
          toast.error(`[${node.data.title}] ${errorMessage}`)
          setNodes(
            store
              .getState()
              .getNodes()
              .map((item) => ({
                ...item,
                selected: item.id === node.id,
                data: { ...item.data, selected: item.id === node.id },
              })),
            false,
          )
          return false
        }
        if (shouldCheckStartNode && !validNodes.some((item) => item.id === node.id)) {
          toast.error(
            `[${node.data.title}] ${t(($) => $['common.needConnectTip'], { ns: 'workflow' })}`,
          )
          return false
        }
        continue
      }
      let moreDataForCheckValid: CheckValidExtraData
      let usedVars: ValueSelector[] = []
      if (node!.data.type === BlockEnum.Tool) {
        if (endUserAuthTriggerConflictNodeIds.has(node!.id)) {
          toast.error(
            `[${node!.data.title}] ${t(($) => $['errorMsg.endUserAuthWithTrigger'], { ns: 'workflow' })}`,
          )
          return false
        }
        moreDataForCheckValid = getToolCheckParams(
          node!.data as ToolNodeType,
          resolvedBuiltInTools,
          resolvedCustomTools,
          resolvedWorkflowTools,
          language,
        )
        const authorization = resolveToolAuthorization({ node: node!, nodes })
        if (authorization?.status === 'invalid') {
          toast.error(
            `[${node!.data.title}] ${t(($) => $['panel.selectReuseNode'], { ns: 'workflow' })}`,
          )
          return false
        }
        if (getToolAuthorizationTab(node!.data as ToolNodeType) !== 'workspace-auth')
          moreDataForCheckValid = { ...moreDataForCheckValid, notAuthed: false }
      }

      if (
        isNodePluginMissing(node!.data, {
          builtInTools: resolvedBuiltInTools,
          customTools: resolvedCustomTools,
          workflowTools: resolvedWorkflowTools,
          mcpTools: resolvedMcpTools,
          triggerPlugins: resolvedTriggerPlugins,
          dataSourceList,
        })
      ) {
        toast.error(
          `[${node!.data.title}] ${t(($) => $['nodes.common.pluginNotInstalled'], { ns: 'workflow' })}`,
        )
        return false
      }

      if (node!.data.type === BlockEnum.DataSource)
        moreDataForCheckValid = getDataSourceCheckParams(
          node!.data as DataSourceNodeType,
          dataSourceList || [],
          language,
        )

      if (node!.data.type === BlockEnum.TriggerPlugin)
        moreDataForCheckValid = getTriggerCheckParams(
          node!.data as PluginTriggerNodeType,
          resolvedTriggerPlugins,
          language,
        )

      if (
        node!.data.type === BlockEnum.Agent &&
        !isAgentV2NodeData(node!.data) &&
        !isExternalAgentWorkflowPreviewData(node!.data)
      ) {
        const data = node!.data as AgentNodeType
        const isReadyForCheckValid = !!resolvedStrategyProviders
        const provider = resolvedStrategyProviders?.find(
          (provider) => provider.declaration.identity.name === data.agent_strategy_provider_name,
        )
        const strategy = provider?.declaration.strategies?.find(
          (s) => s.identity.name === data.agent_strategy_name,
        )
        moreDataForCheckValid = {
          provider,
          strategy,
          language,
          isReadyForCheckValid,
        }
      } else {
        usedVars = getNodeUsedVars(node!, { forExecution: true }).filter((v) => v.length > 0)
      }

      if (node!.data.type === BlockEnum.LLM) {
        moreDataForCheckValid = {
          ...moreDataForCheckValid,
          environmentVariables,
        }
      }

      if (node!.data.type === BlockEnum.LLM) {
        const llmNodeData = node!.data as LLMNodeType
        const modelProvider = resolveLLMNodeModel(
          llmNodeData.model,
          llmNodeData.model_selector,
          environmentVariables,
        )?.provider
        const modelIssue = getLLMModelIssue({
          modelProvider,
          isModelProviderInstalled: isLLMModelProviderInstalled(modelProvider, installedPluginIds),
        })
        if (modelIssue === LLMModelIssueCode.providerPluginUnavailable) {
          toast.error(
            `[${node!.data.title}] ${t(($) => $['errorMsg.configureModel'], { ns: 'workflow' })}`,
          )
          return false
        }
      }

      if (isHumanInputV2NodeData(node!.data)) moreDataForCheckValid = contactLookup

      const checkData = getCheckData(
        node!.data,
        datasets,
        embeddingProviderModelMap,
        resolvedEmbeddingModelList,
        resolvedRerankModelList,
      )
      const validator = resolveNodeValidator(node!.data, nodesExtraData)
      if (validator) {
        const { errorMessage } = validator(
          checkData,
          t,
          withResourceKind(moreDataForCheckValid, resourceKind),
        )

        if (errorMessage) {
          toast.error(`[${node!.data.title}] ${errorMessage}`)
          return false
        }
      }

      const duplicateOutputMessages = duplicateEndOutputMessages.get(node!.id) || []
      if (duplicateOutputMessages.length > 0) {
        toast.error(`[${node!.data.title}] ${duplicateOutputMessages[0]}`)
        return false
      }

      const availableVars = map[node!.id]!.availableVars

      for (const variable of usedVars) {
        const isSpecialVars = isSpecialVar(variable[0]!)
        if (!isSpecialVars) {
          const usedNode = availableVars.find((v) => v.nodeId === variable?.[0])
          if (usedNode) {
            const usedVar = usedNode.vars.find((v) => v.variable === variable?.[1])
            if (!usedVar) {
              toast.error(
                `[${node!.data.title}] ${t(($) => $['errorMsg.invalidVariable'], { ns: 'workflow' })}`,
              )
              return false
            }
          } else {
            toast.error(
              `[${node!.data.title}] ${t(($) => $['errorMsg.invalidVariable'], { ns: 'workflow' })}`,
            )
            return false
          }
        }
      }

      const isStartNodeMeta =
        nodesExtraData?.[node!.data.type as BlockEnum]?.metaData.isStart ?? false
      const canSkipConnectionCheck = shouldCheckStartNode ? isStartNodeMeta : true
      const isUnconnected = !validNodes.some((n) => n.id === node!.id)

      if (isUnconnected && !canSkipConnectionCheck) {
        toast.error(
          `[${node!.data.title}] ${t(($) => $['common.needConnectTip'], { ns: 'workflow' })}`,
        )
        return false
      }
    }

    if (shouldCheckStartNode) {
      const startNodesFiltered = nodes.filter((node) =>
        START_NODE_TYPES.includes(node.data.type as BlockEnum),
      )
      if (startNodesFiltered.length === 0) {
        toast.error(t(($) => $['common.needStartNode'], { ns: 'workflow' }))
        return false
      }
    }

    const isRequiredNodesType = Object.entries(nodesExtraData!)
      .filter(([, node]) => node.metaData.isRequired)
      .map(([type]) => type as BlockEnum)

    for (const type of isRequiredNodesType) {
      if (!filteredNodes.some((node) => node.data.type === type)) {
        toast.error(
          t(($) => $['common.needAdd'], {
            ns: 'workflow',
            node: t(($) => $[`blocks.${type}`], {
              ns: 'workflow',
            }),
          }),
        )
        return false
      }
    }

    return true
  }, [
    store,
    setNodes,
    workflowStore,
    getNodesAvailableVarList,
    shouldCheckStartNode,
    nodesExtraData,
    t,
    updateDatasetsDetail,
    buildInTools,
    customTools,
    workflowTools,
    mcpTools,
    language,
    getCheckData,
    queryClient,
    strategyProviders,
    triggerPlugins,
    modelProviders,
    resourceKind,
    workspaceId,
    deploymentEdition,
    hasUnresolvedItems,
    onCloudDepthLimitExceeded,
    embeddingModelList,
    rerankModelList,
  ])

  return {
    handleCheckBeforePublish,
  }
}

export const useWorkflowRunValidation = () => {
  const { t } = useTranslation(['workflow'] as const)
  const nodes = useNodes()
  const connections = useWorkflowConnections()
  const { needWarningNodes, isValidationPending, hasValidationLoadError, retryValidation } =
    useChecklist(nodes, connections)

  const validateBeforeRun = () => {
    if (isValidationPending || hasValidationLoadError) return false
    if (needWarningNodes.length > 0) {
      toast.error(t(($) => $['panel.checklistTip'], { ns: 'workflow' }))
      return false
    }
    return true
  }

  return {
    validateBeforeRun,
    hasValidationErrors: needWarningNodes.length > 0,
    isValidationPending,
    hasValidationLoadError,
    retryValidation,
    warningNodes: needWarningNodes,
  }
}
