import type { InstalledAppResponse } from '@dify/contracts/api/console/installed-apps/types.gen'
import type { QueryClient } from '@tanstack/react-query'
import type { ExtraContent } from '../chat/type'
import type { Callback, ChatConfig, ChatItem, ChatItemInTree, OnFeedback } from '../types'
import type { AppData, ConversationItem } from '@/models/share'
import type { HumanInputFilledFormData, HumanInputFormData } from '@/types/workflow'
import {
  hashKey,
  queryOptions,
  useIsMutating,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import { noop } from 'es-toolkit/function'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  useConversationSelection,
  webAppSidebarStateStorage,
} from '@/app/components/base/chat/storage'
import { getProcessedFilesFromResponse } from '@/app/components/base/file-uploader/utils'
import { addFileInfos, sortAgentSorts } from '@/app/components/tools/utils'
import { InputVarType } from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import { useWebAppStore } from '@/context/web-app-context'
import { useAppFavicon } from '@/hooks/use-app-favicon'
import { changeLanguage } from '@/i18n/client'
import {
  beginOptimisticSequence,
  isLatestOptimisticSequence,
  resolveRestoredListIndex,
} from '@/service/optimistic-sequence'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import {
  AppSourceType,
  delConversation,
  pinConversation,
  renameConversation,
  unpinConversation,
  updateFeedback,
} from '@/service/share'
import {
  EnvironmentConversationNotFoundError,
  shareChatListQuery,
  shareConversationNameQueryOptions,
  shareConversationsQueryOptions,
  shareQueryKeys,
} from '@/service/share-queries'
import { getWebAppConversationScopeId, resolveWebAppAddress } from '@/service/webapp-address'
import { TransferMethod } from '@/types/app'
import { useStorageValue } from '@/utils/storage'
import { readHistoryAgentCalls } from '../chat/agent-call-history'
import { enrichSubmittedHumanInputFormData } from '../chat/answer/human-input-content/submitted-utils'
import {
  buildChatItemTree,
  getHistoryAnswerError,
  getProcessedSystemVariablesFromUrlParams,
  getRawInputsFromUrlParams,
  getRawUserVariablesFromUrlParams,
  updateConversationList,
  writeGeneratedConversation,
} from '../utils'

type ConversationListQueryKey = ReturnType<typeof shareConversationsQueryOptions>['queryKey']

const EMPTY_CHAT_CONFIG = {} as ChatConfig

type PendingMembershipAction = {
  id: number
  pin: boolean
  status: 'pending' | 'succeeded'
}

type ConversationMembershipBaseline = {
  pinned: boolean
  pinnedIndex: number
  unpinnedIndex: number
  item?: ConversationItem
}

type ConversationLedgerEntry = {
  baseline?: ConversationMembershipBaseline
  hadOverlappingMembership: boolean
  deleted: boolean
  membershipActions: PendingMembershipAction[]
}

type ActiveSidebarMutation = {
  id: number
  conversationId: string
  kind: 'membership' | 'rename' | 'delete'
}

type PendingConversationRename = {
  mutationId: number
  sequence: number
  optimisticName: string
  rollbackName: string | undefined
}

type SidebarOptimisticLedger = {
  conversations: Map<string, ConversationLedgerEntry>
  activeMutations: Map<number, ActiveSidebarMutation>
  pendingRenames: Map<string, PendingConversationRename>
  queryKeys: Map<string, ConversationListQueryKey>
  pinnedBaselineOrder?: string[]
  unpinnedBaselineOrder?: string[]
  needsRefresh: boolean
}

const sidebarLedgers = new WeakMap<QueryClient, Map<string, SidebarOptimisticLedger>>()
let nextSidebarMutationId = 0

function getSidebarLedger(client: QueryClient, scopeKey: string): SidebarOptimisticLedger {
  let scopeMap = sidebarLedgers.get(client)
  if (!scopeMap) {
    scopeMap = new Map()
    sidebarLedgers.set(client, scopeMap)
  }
  let ledger = scopeMap.get(scopeKey)
  if (!ledger) {
    ledger = {
      conversations: new Map(),
      activeMutations: new Map(),
      pendingRenames: new Map(),
      queryKeys: new Map(),
      needsRefresh: false,
    }
    scopeMap.set(scopeKey, ledger)
  }
  return ledger
}

function recordSidebarQueryKeys(
  ledger: SidebarOptimisticLedger,
  ...queryKeys: ConversationListQueryKey[]
) {
  for (const queryKey of queryKeys) ledger.queryKeys.set(hashKey(queryKey), queryKey)
}

function hasActiveMembershipMutation(ledger: SidebarOptimisticLedger): boolean {
  for (const active of ledger.activeMutations.values()) {
    if (active.kind === 'membership') return true
  }
  return false
}

function captureMembershipBaseline(
  queryClient: QueryClient,
  pinnedKey: ConversationListQueryKey,
  unpinnedKey: ConversationListQueryKey,
  conversationId: string,
): ConversationMembershipBaseline {
  const pinnedData = queryClient.getQueryData(pinnedKey)
  const pinnedIndex = pinnedData?.data.findIndex((item) => item.id === conversationId) ?? -1
  if (pinnedIndex !== -1) {
    return {
      pinned: true,
      pinnedIndex,
      unpinnedIndex: -1,
      item: pinnedData!.data[pinnedIndex],
    }
  }
  const unpinnedData = queryClient.getQueryData(unpinnedKey)
  const unpinnedIndex = unpinnedData?.data.findIndex((item) => item.id === conversationId) ?? -1
  if (unpinnedIndex !== -1) {
    return {
      pinned: false,
      pinnedIndex: -1,
      unpinnedIndex,
      item: unpinnedData!.data[unpinnedIndex],
    }
  }
  return { pinned: false, pinnedIndex: -1, unpinnedIndex: -1, item: undefined }
}

function foldMembershipActionIntoBaseline(
  queryClient: QueryClient,
  pinnedKey: ConversationListQueryKey,
  ledger: SidebarOptimisticLedger,
  conversationId: string,
  baseline: ConversationMembershipBaseline,
  pin: boolean,
) {
  if (pin && !baseline.pinned) {
    const currentPinnedLength = queryClient.getQueryData(pinnedKey)?.data.length ?? 0
    baseline.pinned = true
    baseline.pinnedIndex = Math.max(0, currentPinnedLength - 1)
    baseline.unpinnedIndex = -1
    if (ledger.unpinnedBaselineOrder) {
      ledger.unpinnedBaselineOrder = ledger.unpinnedBaselineOrder.filter(
        (id) => id !== conversationId,
      )
    }
    if (ledger.pinnedBaselineOrder && !ledger.pinnedBaselineOrder.includes(conversationId))
      ledger.pinnedBaselineOrder.push(conversationId)
  } else if (!pin && baseline.pinned) {
    baseline.pinned = false
    baseline.unpinnedIndex = 0
    baseline.pinnedIndex = -1
    if (ledger.pinnedBaselineOrder)
      ledger.pinnedBaselineOrder = ledger.pinnedBaselineOrder.filter((id) => id !== conversationId)
    if (ledger.unpinnedBaselineOrder && !ledger.unpinnedBaselineOrder.includes(conversationId))
      ledger.unpinnedBaselineOrder.unshift(conversationId)
  }
}

function removeConversationFromList(
  queryClient: QueryClient,
  queryKey: ConversationListQueryKey,
  conversationId: string,
) {
  updateConversationList(
    queryClient,
    queryKey,
    (data) =>
      data && {
        ...data,
        data: data.data.filter((entry) => entry.id !== conversationId),
      },
  )
}

function applyConversationNameToLists(
  queryClient: QueryClient,
  pinnedKey: ConversationListQueryKey,
  unpinnedKey: ConversationListQueryKey,
  conversationId: string,
  name: string,
) {
  for (const queryKey of [pinnedKey, unpinnedKey]) {
    if (!queryClient.getQueryData(queryKey)) continue
    updateConversationList(
      queryClient,
      queryKey,
      (data) =>
        data && {
          ...data,
          data: data.data.map((item) => (item.id === conversationId ? { ...item, name } : item)),
        },
    )
  }
}

function syncConversationMembershipInCaches(
  queryClient: QueryClient,
  pinnedKey: ConversationListQueryKey,
  unpinnedKey: ConversationListQueryKey,
  conversationId: string,
  ledger: SidebarOptimisticLedger,
  entry: ConversationLedgerEntry,
) {
  const baseline = entry.baseline
  if (!baseline?.item) return

  // Preserve any concurrent rename or generated-name update that succeeded or remains pending.
  const currentItem =
    queryClient.getQueryData(pinnedKey)?.data.find((item) => item.id === conversationId) ??
    queryClient.getQueryData(unpinnedKey)?.data.find((item) => item.id === conversationId)
  const effectiveItem = currentItem ? { ...baseline.item, ...currentItem } : baseline.item
  const isRestoringBaseline = entry.membershipActions.length === 0
  const targetPinned = isRestoringBaseline ? baseline.pinned : entry.membershipActions.at(-1)!.pin

  const sourceKey = targetPinned ? unpinnedKey : pinnedKey
  const targetKey = targetPinned ? pinnedKey : unpinnedKey
  removeConversationFromList(queryClient, sourceKey, conversationId)

  if (isRestoringBaseline) {
    const baselineOrder = targetPinned ? ledger.pinnedBaselineOrder : ledger.unpinnedBaselineOrder
    const fallbackIndex = targetPinned
      ? baseline.pinnedIndex >= 0
        ? baseline.pinnedIndex
        : Number.MAX_SAFE_INTEGER
      : baseline.unpinnedIndex >= 0
        ? baseline.unpinnedIndex
        : 0
    const newItemsPosition = targetPinned ? 'end' : 'start'
    updateConversationList(queryClient, targetKey, (data) => {
      if (!data) return { data: [effectiveItem], has_more: false, limit: 100 }
      const filtered = data.data.filter((item) => item.id !== effectiveItem.id)
      const restoreIndex = resolveRestoredListIndex(
        filtered.map((item) => item.id),
        conversationId,
        baselineOrder,
        fallbackIndex,
        newItemsPosition,
      )
      const next = filtered.slice()
      next.splice(restoreIndex, 0, effectiveItem)
      return { ...data, data: next }
    })
    return
  }

  updateConversationList(queryClient, targetKey, (data) => {
    if (!data) return { data: [effectiveItem], has_more: false, limit: 100 }
    if (data.data.some((item) => item.id === conversationId)) {
      return {
        ...data,
        data: data.data.map((item) =>
          item.id === conversationId ? { ...item, name: effectiveItem.name } : item,
        ),
      }
    }
    return {
      ...data,
      data: targetPinned ? [...data.data, effectiveItem] : [effectiveItem, ...data.data],
    }
  })
}

function markConversationDeletedInLedger(ledger: SidebarOptimisticLedger, conversationId: string) {
  let entry = ledger.conversations.get(conversationId)
  if (!entry) {
    entry = {
      hadOverlappingMembership: false,
      deleted: true,
      membershipActions: [],
    }
    ledger.conversations.set(conversationId, entry)
    return
  }
  entry.deleted = true
}

const cachedListPredicate = (query: { state: { data: unknown } }) => query.state.data !== undefined

function hasFetchingConversationList(
  queryClient: QueryClient,
  pinnedKey: ConversationListQueryKey,
  unpinnedKey: ConversationListQueryKey,
  options?: { includeUncached?: boolean },
): boolean {
  const predicate = options?.includeUncached ? undefined : cachedListPredicate
  return Boolean(
    queryClient.isFetching({ queryKey: pinnedKey, exact: true, predicate }) ||
    queryClient.isFetching({ queryKey: unpinnedKey, exact: true, predicate }),
  )
}

async function cancelConversationListFetches(
  queryClient: QueryClient,
  pinnedKey: ConversationListQueryKey,
  unpinnedKey: ConversationListQueryKey,
  ledger: SidebarOptimisticLedger,
  options?: { cancelUncached?: boolean },
) {
  recordSidebarQueryKeys(ledger, pinnedKey, unpinnedKey)
  // Preserve uncached initial loads unless a membership move will seed the target cache.
  const predicate = options?.cancelUncached ? undefined : cachedListPredicate
  if (
    hasFetchingConversationList(queryClient, pinnedKey, unpinnedKey, {
      includeUncached: options?.cancelUncached,
    })
  ) {
    // Restart any cancelled read once active sidebar mutations finish.
    ledger.needsRefresh = true
    await Promise.all([
      queryClient.cancelQueries({ queryKey: pinnedKey, exact: true, predicate }),
      queryClient.cancelQueries({ queryKey: unpinnedKey, exact: true, predicate }),
    ])
  }
}

function shouldFlushSidebarRefresh(ledger: SidebarOptimisticLedger): boolean {
  if (!ledger.needsRefresh) return false
  for (const active of ledger.activeMutations.values()) {
    if (!ledger.conversations.get(active.conversationId)?.deleted) return false
  }
  return true
}

function getFormattedChatList(messages: any[], { isNewAgent }: { isNewAgent: boolean }) {
  const newChatList: ChatItem[] = []
  messages.forEach((item) => {
    const questionFiles =
      item.message_files?.filter((file: any) => file.belongs_to === 'user') || []
    newChatList.push({
      id: `question-${item.id}`,
      content: item.query,
      isAnswer: false,
      message_files: getProcessedFilesFromResponse(
        questionFiles.map((item: any) => ({
          ...item,
          related_id: item.id,
          upload_file_id: item.upload_file_id,
        })),
      ),
      parentMessageId: item.parent_message_id || undefined,
    })
    const answerFiles =
      item.message_files?.filter((file: any) => file.belongs_to === 'assistant') || []
    const answerTokens = item.answer_tokens ?? 0
    const messageTokens = item.message_tokens ?? 0
    const latency = Number(item.provider_response_latency)
    const more =
      item.provider_response_latency == null || !Number.isFinite(latency)
        ? undefined
        : {
            time: '',
            tokens: answerTokens + messageTokens,
            latency: latency.toFixed(2),
            tokens_per_second: latency > 0 ? (answerTokens / latency).toFixed(2) : undefined,
          }
    const humanInputFormDataList: HumanInputFormData[] = []
    const humanInputFilledFormDataList: HumanInputFilledFormData[] = []
    let workflowRunId = ''
    item.extra_contents?.forEach((content: ExtraContent, contentIndex: number) => {
      if (content.type !== 'human_input') return

      const formDefinition = 'form_definition' in content ? content.form_definition : undefined
      if (!content.submitted) {
        if (!formDefinition) return
        humanInputFormDataList.push(formDefinition)
        workflowRunId = content.workflow_run_id || workflowRunId
        return
      }

      if (!('form_submission_data' in content) || !content.form_submission_data) return
      // Legacy submissions without a definition expose no form ID, so give their
      // cards a history-only identity.
      const formId =
        formDefinition?.form_id ??
        `${content.workflow_run_id ?? item.id}:${content.form_submission_data.node_id}:${contentIndex}`
      workflowRunId = content.workflow_run_id || workflowRunId
      humanInputFilledFormDataList.push(
        enrichSubmittedHumanInputFormData(
          { ...content.form_submission_data, form_id: formId },
          formDefinition,
        ),
      )
    })
    newChatList.push({
      id: item.id,
      content: item.answer,
      agent_calls: isNewAgent ? readHistoryAgentCalls(item) : undefined,
      agent_thoughts: addFileInfos(
        item.agent_thoughts ? sortAgentSorts(item.agent_thoughts) : item.agent_thoughts,
        item.message_files,
      ),
      feedback: item.feedback,
      isAnswer: true,
      citation: item.retriever_resources,
      reasoningContent: item.metadata?.reasoning,
      reasoningFinished: true,
      message_files: getProcessedFilesFromResponse(
        answerFiles.map((item: any) => ({
          ...item,
          related_id: item.id,
          upload_file_id: item.upload_file_id,
        })),
      ),
      parentMessageId: `question-${item.id}`,
      humanInputFormDataList,
      humanInputFilledFormDataList,
      workflow_run_id: workflowRunId,
      more,
      ...getHistoryAnswerError(item, { withReason: !isNewAgent }),
    })
  })
  return newChatList
}

type ChatHistory = {
  tree: ChatItemInTree[]
  inputs?: Record<string, unknown>
}

export function chatHistoryQueryOptions(
  params: Parameters<typeof shareChatListQuery>[0],
  isNewAgent: boolean,
) {
  const query = shareChatListQuery(params, {
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  })
  return queryOptions({
    ...query,
    queryKey: [...query.queryKey, 'history', isNewAgent] as const,
    queryFn: async (): Promise<ChatHistory> => {
      const { data } = await query.queryFn()
      return {
        tree: buildChatItemTree(getFormattedChatList(data, { isNewAgent })),
        inputs: data.at(-1)?.inputs,
      }
    },
  })
}

export const useChatWithHistory = (
  installedAppInfo?: InstalledAppResponse,
  { isNewAgent = false }: { isNewAgent?: boolean } = {},
) => {
  const isInstalledApp = useMemo(() => !!installedAppInfo, [installedAppInfo])
  const appSourceType = isInstalledApp ? AppSourceType.installedApp : AppSourceType.webApp
  const appInfo = useWebAppStore((s) => s.appInfo)
  const appParams = useWebAppStore((s) => s.appParams)
  const appMeta = useWebAppStore((s) => s.appMeta)
  useAppFavicon({
    enable: !installedAppInfo,
    icon_type: appInfo?.site.icon_type,
    icon: appInfo?.site.icon,
    icon_background: appInfo?.site.icon_background,
    icon_url: appInfo?.site.icon_url,
  })
  const appData = useMemo(() => {
    if (isInstalledApp) {
      const { id, app } = installedAppInfo!
      return {
        app_id: id,
        site: {
          title: app.name,
          description: app.description,
          icon_type: app.icon_type,
          icon: app.icon ?? undefined,
          icon_background: app.icon_background,
          icon_url: app.icon_url,
          prompt_public: false,
          copyright: '',
          show_workflow_steps: true,
          use_icon_as_answer_icon: app.use_icon_as_answer_icon,
        },
        custom_config: null,
      } satisfies AppData
    }
    return appInfo
  }, [isInstalledApp, installedAppInfo, appInfo])
  const appId = useMemo(() => appData?.app_id, [appData])
  const conversationScopeId = getWebAppConversationScopeId(resolveWebAppAddress(), appId)
  const [userId, setUserId] = useState<string>()
  const [isSystemVariablesResolved, setIsSystemVariablesResolved] = useState(false)
  const draftUserId = isInstalledApp ? userId : appData?.end_user_id
  const isUserIdResolved = isInstalledApp ? isSystemVariablesResolved : !!draftUserId
  useEffect(() => {
    let isActive = true

    getProcessedSystemVariablesFromUrlParams()
      .then(({ user_id }) => {
        if (isActive) setUserId(user_id)
      })
      .catch(noop)
      .finally(() => {
        if (isActive) setIsSystemVariablesResolved(true)
      })

    return () => {
      isActive = false
    }
  }, [])
  useEffect(() => {
    const setLocaleFromProps = async () => {
      if (appData?.site.default_language) await changeLanguage(appData.site.default_language)
    }
    setLocaleFromProps()
  }, [appData])
  const sidebarCollapseState = useStorageValue(webAppSidebarStateStorage) === 'collapsed'
  const handleSidebarCollapse = useCallback(
    (state: boolean) => {
      if (appId) webAppSidebarStateStorage.set(state ? 'collapsed' : 'expanded')
    },
    [appId],
  )
  const { currentConversationId, handleConversationIdInfoChange } = useConversationSelection({
    scopeId: isInstalledApp || appData?.end_user_id ? conversationScopeId : '',
    userId: isInstalledApp ? userId : appData?.end_user_id,
  })
  const chatInputDraftKey = useMemo(() => {
    if (!conversationScopeId || !isUserIdResolved) return undefined

    return `chat-input-draft:${JSON.stringify([
      appSourceType,
      conversationScopeId,
      draftUserId || 'DEFAULT',
      currentConversationId || 'NEW',
    ])}`
  }, [appSourceType, conversationScopeId, currentConversationId, draftUserId, isUserIdResolved])
  const [newConversationId, setNewConversationId] = useState('')
  const [conversationSession, setConversationSession] = useState(0)
  const chatShouldReloadKey = useMemo(() => {
    if (currentConversationId === newConversationId) return ''
    return currentConversationId
  }, [currentConversationId, newConversationId])
  const pinnedConversationListQueryOptions = useMemo(
    () =>
      shareConversationsQueryOptions(
        {
          appSourceType,
          appId,
          pinned: true,
          limit: 100,
        },
        {
          enabled: !!appId,
          refetchOnWindowFocus: false,
          refetchOnReconnect: false,
        },
      ),
    [appSourceType, appId],
  )
  const { data: appPinnedConversationData } = useQuery(pinnedConversationListQueryOptions)
  const conversationListQueryOptions = useMemo(
    () =>
      shareConversationsQueryOptions(
        {
          appSourceType,
          appId,
          pinned: false,
          limit: 100,
        },
        {
          enabled: !!appId,
          refetchOnWindowFocus: false,
          refetchOnReconnect: false,
        },
      ),
    [appSourceType, appId],
  )
  const { data: appConversationData, isLoading: appConversationDataLoading } = useQuery(
    conversationListQueryOptions,
  )
  const {
    data: appChatListData,
    error: appChatListError,
    isLoading: appChatListDataLoading,
  } = useQuery(
    chatHistoryQueryOptions(
      { conversationId: chatShouldReloadKey, appSourceType, appId },
      isNewAgent,
    ),
  )
  const queryClient = useQueryClient()
  const invalidateShareConversations = useCallback(() => {
    void invalidateQueryKeys(
      queryClient,
      [pinnedConversationListQueryOptions.queryKey, conversationListQueryOptions.queryKey],
      { exact: true },
    )
  }, [
    conversationListQueryOptions.queryKey,
    pinnedConversationListQueryOptions.queryKey,
    queryClient,
  ])
  const [clearChatList, setClearChatList] = useState(false)
  const [isResponding, setIsResponding] = useState(false)
  const [prevAppChatListError, setPrevAppChatListError] = useState<unknown>(null)
  if (prevAppChatListError !== appChatListError) {
    setPrevAppChatListError(appChatListError)
    if (appChatListError instanceof EnvironmentConversationNotFoundError) {
      setNewConversationId('')
      setClearChatList(true)
    }
  }
  useEffect(() => {
    if (appChatListError instanceof EnvironmentConversationNotFoundError)
      handleConversationIdInfoChange('')
  }, [appChatListError, handleConversationIdInfoChange])
  const appPrevChatTree = useMemo(() => appChatListData?.tree ?? [], [appChatListData])
  const [showNewConversationItemInList, setShowNewConversationItemInList] = useState(false)
  const pinnedConversationList = useMemo(() => {
    return appPinnedConversationData?.data || []
  }, [appPinnedConversationData])
  const { t } = useTranslation(['appDebug', 'common', 'share'])
  const [initInputs, setInitInputs] = useState<Record<string, any>>({})
  const [initUserVariables, setInitUserVariables] = useState<Record<string, any>>({})
  const inputsForms = useMemo(() => {
    return (appParams?.user_input_form || [])
      .filter((item: any) => !item.external_data_tool)
      .map((item: any) => {
        if (item.paragraph) {
          let value = initInputs[item.paragraph.variable]
          if (value && item.paragraph.max_length && value.length > item.paragraph.max_length)
            value = value.slice(0, item.paragraph.max_length)
          return {
            ...item.paragraph,
            default: value || item.default || item.paragraph.default,
            type: 'paragraph',
          }
        }
        if (item.number) {
          const rawNumber = initInputs[item.number.variable]
          const convertedNumber =
            rawNumber === undefined || rawNumber === null || rawNumber === ''
              ? Number.NaN
              : Number(rawNumber)
          return {
            ...item.number,
            default: Number.isNaN(convertedNumber)
              ? (item.default ?? item.number.default)
              : convertedNumber,
            type: 'number',
          }
        }
        if (item.checkbox) {
          const preset = initInputs[item.checkbox.variable]
          return {
            ...item.checkbox,
            default: typeof preset === 'boolean' ? preset : (item.default ?? item.checkbox.default),
            type: 'checkbox',
          }
        }
        if (item.select) {
          const isInputInOptions = item.select.options.includes(initInputs[item.select.variable])
          return {
            ...item.select,
            default:
              (isInputInOptions ? initInputs[item.select.variable] : undefined) ||
              item.select.default,
            type: 'select',
          }
        }
        if (item['file-list']) {
          return {
            ...item['file-list'],
            type: 'file-list',
          }
        }
        if (item.file) {
          return {
            ...item.file,
            type: 'file',
          }
        }
        if (item.json_object) {
          return {
            ...item.json_object,
            type: 'json_object',
          }
        }
        let value = initInputs[item['text-input'].variable]
        if (value && item['text-input'].max_length && value.length > item['text-input'].max_length)
          value = value.slice(0, item['text-input'].max_length)
        return {
          ...item['text-input'],
          default: value || item.default || item['text-input'].default,
          type: 'text-input',
        }
      })
  }, [initInputs, appParams])
  const defaultNewConversationInputs = useMemo(() => {
    const conversationInputs: Record<string, any> = {}
    inputsForms.forEach((item: any) => {
      conversationInputs[item.variable] = item.default === '' ? null : (item.default ?? null)
    })
    return conversationInputs
  }, [inputsForms])
  const [newConversationInputs, setNewConversationInputs] = useState<Record<string, any>>(
    defaultNewConversationInputs,
  )
  const [prevDefaultNewConversationInputs, setPrevDefaultNewConversationInputs] = useState(
    defaultNewConversationInputs,
  )
  if (prevDefaultNewConversationInputs !== defaultNewConversationInputs) {
    setPrevDefaultNewConversationInputs(defaultNewConversationInputs)
    setNewConversationInputs(defaultNewConversationInputs)
  }
  const newConversationInputsRef = useRef<Record<string, any>>(newConversationInputs)
  useEffect(() => {
    newConversationInputsRef.current = newConversationInputs
  }, [newConversationInputs])
  const handleNewConversationInputsChange = useCallback((newInputs: Record<string, any>) => {
    newConversationInputsRef.current = newInputs
    setNewConversationInputs(newInputs)
  }, [])
  const allInputsHidden = useMemo(() => {
    return inputsForms.length > 0 && inputsForms.every((item) => item.hide === true)
  }, [inputsForms])
  useEffect(() => {
    // init inputs from url params
    ;(async () => {
      const inputs = await getRawInputsFromUrlParams()
      const userVariables = await getRawUserVariablesFromUrlParams()
      setInitInputs(inputs)
      setInitUserVariables(userVariables)
    })()
  }, [])
  const conversationList = useMemo(() => {
    const data = (appConversationData?.data ?? []).slice()
    if (showNewConversationItemInList && data[0]?.id !== '') {
      data.unshift({
        id: '',
        name: t(($) => $['chat.newChatDefaultName'], { ns: 'share' }),
        inputs: {},
        introduction: '',
      })
    }
    return data
  }, [appConversationData, showNewConversationItemInList, t])
  const currentConversationItem = useMemo(() => {
    let conversationItem = conversationList.find((item) => item.id === currentConversationId)
    if (!conversationItem && pinnedConversationList.length)
      conversationItem = pinnedConversationList.find((item) => item.id === currentConversationId)
    return conversationItem
  }, [conversationList, currentConversationId, pinnedConversationList])
  // A conversation without messages starts from the new-conversation inputs as they were when it
  // was selected or its messages changed; later edits to those inputs must not overwrite it.
  const [newInputsSnapshot, setNewInputsSnapshot] = useState({
    appChatListData,
    currentConversationId,
    inputs: newConversationInputs,
  })
  let startingInputs = newInputsSnapshot.inputs
  if (
    newInputsSnapshot.appChatListData !== appChatListData ||
    newInputsSnapshot.currentConversationId !== currentConversationId
  ) {
    startingInputs = newConversationInputs
    setNewInputsSnapshot({
      appChatListData,
      currentConversationId,
      inputs: newConversationInputs,
    })
  }
  const currentConversationLatestInputs = useMemo(() => {
    if (!currentConversationId || !appChatListData?.tree.length) return startingInputs
    return appChatListData.inputs ?? {}
  }, [appChatListData, currentConversationId, startingInputs])
  const [currentConversationInputs, setCurrentConversationInputs] = useState<Record<string, any>>(
    currentConversationLatestInputs || {},
  )
  const currentConversationItemId = currentConversationItem?.id
  const [prevCurrentConversationSync, setPrevCurrentConversationSync] = useState({
    id: currentConversationItemId,
    latestInputs: currentConversationLatestInputs,
  })
  if (
    prevCurrentConversationSync.id !== currentConversationItemId ||
    prevCurrentConversationSync.latestInputs !== currentConversationLatestInputs
  ) {
    setPrevCurrentConversationSync({
      id: currentConversationItemId,
      latestInputs: currentConversationLatestInputs,
    })
    if (currentConversationItemId !== undefined)
      setCurrentConversationInputs(currentConversationLatestInputs || {})
  }
  const checkInputsRequired = useCallback(
    (silent?: boolean) => {
      if (allInputsHidden) return true
      let hasEmptyInput = ''
      let fileIsUploading = false
      const requiredVars = inputsForms.filter(
        ({ required, type }) => required && type !== InputVarType.checkbox,
      )
      if (requiredVars.length) {
        requiredVars.forEach(({ variable, label, type }) => {
          if (hasEmptyInput) return
          if (fileIsUploading) return
          const inputValue = newConversationInputsRef.current[variable]
          if (
            (inputValue === undefined ||
              inputValue === null ||
              inputValue === '' ||
              (Array.isArray(inputValue) && inputValue.length === 0)) &&
            !silent
          )
            hasEmptyInput = label as string
          if (
            (type === InputVarType.singleFile || type === InputVarType.multiFiles) &&
            newConversationInputsRef.current[variable] &&
            !silent
          ) {
            const files = newConversationInputsRef.current[variable]
            if (Array.isArray(files))
              fileIsUploading = files.find(
                (item) => item.transferMethod === TransferMethod.local_file && !item.uploadedId,
              )
            else
              fileIsUploading =
                files.transferMethod === TransferMethod.local_file && !files.uploadedId
          }
        })
      }
      if (hasEmptyInput) {
        toast.error(
          t(($) => $['errorMessage.valueOfVarRequired'], { ns: 'appDebug', key: hasEmptyInput }),
        )
        return false
      }
      if (fileIsUploading) {
        toast.info(t(($) => $['errorMessage.waitForFileUpload'], { ns: 'appDebug' }))
        return
      }
      return true
    },
    [inputsForms, t, allInputsHidden],
  )
  const handleStartChat = useCallback(
    (callback?: () => void) => {
      if (checkInputsRequired()) {
        setShowNewConversationItemInList(true)
        callback?.()
      }
    },
    [setShowNewConversationItemInList, checkInputsRequired],
  )
  const currentChatInstanceRef = useRef<{
    handleStop: () => void
  }>({ handleStop: noop })
  // The conversation whose generated name is still loading. Leaving it drops the late name,
  // so a conversation pinned or deleted meanwhile does not come back to this list.
  const pendingNameConversationIdRef = useRef('')
  useEffect(
    () => () => {
      // A name that arrives after this chat unmounts must not edit the shared list cache.
      pendingNameConversationIdRef.current = ''
    },
    [],
  )
  const handleChangeConversation = useCallback(
    (conversationId: string) => {
      currentChatInstanceRef.current.handleStop()
      if (conversationId !== pendingNameConversationIdRef.current)
        pendingNameConversationIdRef.current = ''
      setNewConversationId('')
      handleConversationIdInfoChange(conversationId)
      if (conversationId) setClearChatList(false)
    },
    [handleConversationIdInfoChange, setClearChatList],
  )
  const handleNewConversation = useCallback(async () => {
    setConversationSession((session) => session + 1)
    currentChatInstanceRef.current.handleStop()
    setShowNewConversationItemInList(true)
    const conversationInputs: Record<string, any> = {}
    inputsForms.forEach((item: any) => {
      conversationInputs[item.variable] = item.default === '' ? null : (item.default ?? null)
    })
    handleNewConversationInputsChange(conversationInputs)
    handleChangeConversation('')
    setClearChatList(true)
  }, [
    handleChangeConversation,
    setShowNewConversationItemInList,
    handleNewConversationInputsChange,
    setClearChatList,
    inputsForms,
  ])
  const sidebarScopeKey = `${appSourceType}:${appId ?? ''}`
  const appScopeId = installedAppInfo?.id ?? appId ?? null
  const pinMutationKey = useMemo(
    () => [...shareQueryKeys.conversations, 'pin', isInstalledApp, appScopeId] as const,
    [appScopeId, isInstalledApp],
  )
  const unpinMutationKey = useMemo(
    () => [...shareQueryKeys.conversations, 'unpin', isInstalledApp, appScopeId] as const,
    [appScopeId, isInstalledApp],
  )
  const conversationRenameScopeKey = (scopeKey: string, conversationId: string) =>
    `chat-conversation-rename:${scopeKey}:${conversationId}`
  const flushSidebarRefreshIfReady = useCallback(
    (ledger: SidebarOptimisticLedger) => {
      if (!shouldFlushSidebarRefresh(ledger)) {
        if (ledger.activeMutations.size === 0 && !ledger.needsRefresh) ledger.queryKeys.clear()
        return
      }
      ledger.needsRefresh = false
      const queryKeys = ledger.queryKeys.size
        ? Array.from(ledger.queryKeys.values())
        : [pinnedConversationListQueryOptions.queryKey, conversationListQueryOptions.queryKey]
      if (ledger.activeMutations.size === 0) ledger.queryKeys.clear()
      void invalidateQueryKeys(queryClient, queryKeys, { exact: true })
    },
    [
      conversationListQueryOptions.queryKey,
      pinnedConversationListQueryOptions.queryKey,
      queryClient,
    ],
  )
  const moveConversationOptimistically = async (conversationId: string, pin: boolean) => {
    const scopeKey = sidebarScopeKey
    const ledger = getSidebarLedger(queryClient, scopeKey)
    const mutationId = ++nextSidebarMutationId
    ledger.activeMutations.set(mutationId, { id: mutationId, conversationId, kind: 'membership' })
    const pinnedKey = pinnedConversationListQueryOptions.queryKey
    const unpinnedKey = conversationListQueryOptions.queryKey
    try {
      await cancelConversationListFetches(queryClient, pinnedKey, unpinnedKey, ledger, {
        cancelUncached: true,
      })
    } catch (error) {
      ledger.activeMutations.delete(mutationId)
      if (!hasActiveMembershipMutation(ledger)) {
        ledger.pinnedBaselineOrder = undefined
        ledger.unpinnedBaselineOrder = undefined
      }
      flushSidebarRefreshIfReady(ledger)
      throw error
    }
    let entry = ledger.conversations.get(conversationId)
    if (!entry) {
      entry = {
        hadOverlappingMembership: false,
        deleted: false,
        membershipActions: [],
      }
      ledger.conversations.set(conversationId, entry)
    }
    if (!entry.deleted) {
      if (ledger.pinnedBaselineOrder === undefined) {
        ledger.pinnedBaselineOrder =
          queryClient.getQueryData(pinnedKey)?.data.map((item) => item.id) ?? []
      }
      if (ledger.unpinnedBaselineOrder === undefined) {
        ledger.unpinnedBaselineOrder =
          queryClient.getQueryData(unpinnedKey)?.data.map((item) => item.id) ?? []
      }
      if (!entry.baseline) {
        entry.baseline = captureMembershipBaseline(
          queryClient,
          pinnedKey,
          unpinnedKey,
          conversationId,
        )
      }
      if (entry.membershipActions.length > 0) entry.hadOverlappingMembership = true
      entry.membershipActions.push({ id: mutationId, pin, status: 'pending' })
      syncConversationMembershipInCaches(
        queryClient,
        pinnedKey,
        unpinnedKey,
        conversationId,
        ledger,
        entry,
      )
    } else {
      entry.membershipActions.push({ id: mutationId, pin, status: 'pending' })
    }
    return { mutationId, conversationId, scopeKey, pinnedKey, unpinnedKey }
  }
  const settleConversationMove = async (
    conversationId: string,
    snapshot: Awaited<ReturnType<typeof moveConversationOptimistically>> | undefined,
    outcome: 'success' | 'error',
  ) => {
    const ledger = getSidebarLedger(queryClient, snapshot?.scopeKey ?? sidebarScopeKey)
    if (!snapshot) {
      if (outcome === 'success') ledger.needsRefresh = true
      flushSidebarRefreshIfReady(ledger)
      return
    }
    const preEntry = ledger.conversations.get(conversationId)
    const preIndex =
      preEntry?.membershipActions.findIndex((action) => action.id === snapshot.mutationId) ?? -1
    if (
      preEntry &&
      !preEntry.deleted &&
      preIndex !== -1 &&
      (outcome === 'error' || preEntry.membershipActions.length > 1)
    )
      await cancelConversationListFetches(
        queryClient,
        snapshot.pinnedKey,
        snapshot.unpinnedKey,
        ledger,
      )

    const entry = ledger.conversations.get(conversationId)
    const actionIndex =
      entry?.membershipActions.findIndex((action) => action.id === snapshot.mutationId) ?? -1
    if (entry && actionIndex !== -1) {
      const syncNeeded =
        !entry.deleted && (outcome === 'error' || entry.membershipActions.length > 1)
      if (outcome === 'error') {
        entry.membershipActions.splice(actionIndex, 1)
      } else {
        entry.membershipActions[actionIndex]!.status = 'succeeded'
        if (!entry.deleted) ledger.needsRefresh = true
      }
      while (entry.membershipActions[0]?.status === 'succeeded') {
        const done = entry.membershipActions.shift()!
        if (entry.baseline)
          foldMembershipActionIntoBaseline(
            queryClient,
            snapshot.pinnedKey,
            ledger,
            conversationId,
            entry.baseline,
            done.pin,
          )
      }
      if (syncNeeded) {
        syncConversationMembershipInCaches(
          queryClient,
          snapshot.pinnedKey,
          snapshot.unpinnedKey,
          conversationId,
          ledger,
          entry,
        )
      }
      if (entry.membershipActions.length === 0) {
        if (entry.hadOverlappingMembership) {
          if (!entry.deleted) ledger.needsRefresh = true
          entry.hadOverlappingMembership = false
        }
        if (!entry.deleted) ledger.conversations.delete(conversationId)
      }
    }
    ledger.activeMutations.delete(snapshot.mutationId)
    if (!hasActiveMembershipMutation(ledger)) {
      ledger.pinnedBaselineOrder = undefined
      ledger.unpinnedBaselineOrder = undefined
    }
    flushSidebarRefreshIfReady(ledger)
  }
  const { mutateAsync: pinConversationAsync } = useMutation({
    mutationKey: pinMutationKey,
    meta: { errorToast: false },
    mutationFn: (conversationId: string) => pinConversation(appSourceType, appId, conversationId),
    onMutate: (conversationId) => moveConversationOptimistically(conversationId, true),
    onError: async (error, conversationId, context) => {
      await settleConversationMove(conversationId, context, 'error')
      reportRequestError(error)
    },
    onSuccess: async (_data, conversationId, context) => {
      if (conversationId === pendingNameConversationIdRef.current)
        pendingNameConversationIdRef.current = ''
      toast.success(t(($) => $['api.success'], { ns: 'common' }))
      await settleConversationMove(conversationId, context, 'success')
    },
  })
  const { mutateAsync: unpinConversationAsync } = useMutation({
    mutationKey: unpinMutationKey,
    meta: { errorToast: false },
    mutationFn: (conversationId: string) => unpinConversation(appSourceType, appId, conversationId),
    onMutate: (conversationId) => moveConversationOptimistically(conversationId, false),
    onError: async (error, conversationId, context) => {
      await settleConversationMove(conversationId, context, 'error')
      reportRequestError(error)
    },
    onSuccess: async (_data, conversationId, context) => {
      toast.success(t(($) => $['api.success'], { ns: 'common' }))
      await settleConversationMove(conversationId, context, 'success')
    },
  })
  const handlePinConversation = useCallback(
    (conversationId: string) => pinConversationAsync(conversationId).catch(noop),
    [pinConversationAsync],
  )
  const handleUnpinConversation = useCallback(
    (conversationId: string) => unpinConversationAsync(conversationId).catch(noop),
    [unpinConversationAsync],
  )
  const [conversationDeleting, setConversationDeleting] = useState(false)
  const handleDeleteConversation = useCallback(
    async (conversationId: string, { onSuccess }: Callback) => {
      if (conversationDeleting) return
      const ledger = getSidebarLedger(queryClient, sidebarScopeKey)
      recordSidebarQueryKeys(
        ledger,
        pinnedConversationListQueryOptions.queryKey,
        conversationListQueryOptions.queryKey,
      )
      const mutationId = ++nextSidebarMutationId
      ledger.activeMutations.set(mutationId, { id: mutationId, conversationId, kind: 'delete' })
      try {
        setConversationDeleting(true)
        await delConversation(appSourceType, appId, conversationId)
      } catch (error) {
        ledger.activeMutations.delete(mutationId)
        flushSidebarRefreshIfReady(ledger)
        reportRequestError(error)
        return
      } finally {
        setConversationDeleting(false)
      }
      // Mark deleted before any await so in-flight pin/unpin failures never resurrect the item.
      markConversationDeletedInLedger(ledger, conversationId)
      await cancelConversationListFetches(
        queryClient,
        pinnedConversationListQueryOptions.queryKey,
        conversationListQueryOptions.queryKey,
        ledger,
      )
      removeConversationFromList(
        queryClient,
        pinnedConversationListQueryOptions.queryKey,
        conversationId,
      )
      removeConversationFromList(queryClient, conversationListQueryOptions.queryKey, conversationId)
      ledger.needsRefresh = true
      ledger.activeMutations.delete(mutationId)
      flushSidebarRefreshIfReady(ledger)
      toast.success(t(($) => $['api.success'], { ns: 'common' }))
      onSuccess()
      if (conversationId === currentConversationId) handleNewConversation()
    },
    [
      appSourceType,
      appId,
      conversationListQueryOptions.queryKey,
      currentConversationId,
      conversationDeleting,
      flushSidebarRefreshIfReady,
      handleNewConversation,
      pinnedConversationListQueryOptions.queryKey,
      queryClient,
      sidebarScopeKey,
      t,
    ],
  )
  const renameMutationKey = useMemo(
    () => [...shareQueryKeys.conversations, 'rename', isInstalledApp, appScopeId] as const,
    [appScopeId, isInstalledApp],
  )
  const isRenameMutating = useIsMutating({ mutationKey: renameMutationKey }) > 0
  const [localRenameAppScope, setLocalRenameAppScope] = useState<string | null>(null)
  const conversationRenaming = isRenameMutating || localRenameAppScope === sidebarScopeKey
  const { mutateAsync: renameConversationAsync } = useMutation({
    mutationKey: renameMutationKey,
    meta: { errorToast: false },
    mutationFn: ({
      conversationId,
      newName,
    }: {
      conversationId: string
      newName: string
      onSuccess: () => void
    }) => renameConversation(appSourceType, appId, conversationId, newName),
    onMutate: async ({ conversationId, newName }) => {
      const scopeKey = sidebarScopeKey
      const pinnedKey = pinnedConversationListQueryOptions.queryKey
      const unpinnedKey = conversationListQueryOptions.queryKey
      const ledger = getSidebarLedger(queryClient, scopeKey)
      const mutationId = ++nextSidebarMutationId
      ledger.activeMutations.set(mutationId, { id: mutationId, conversationId, kind: 'rename' })
      try {
        // Restart any cancelled cached read (e.g. pin reconciliation) after sidebar mutations settle.
        await cancelConversationListFetches(queryClient, pinnedKey, unpinnedKey, ledger)
      } catch (error) {
        ledger.activeMutations.delete(mutationId)
        flushSidebarRefreshIfReady(ledger)
        throw error
      }
      const sequence = beginOptimisticSequence(
        queryClient,
        conversationRenameScopeKey(scopeKey, conversationId),
      )
      const existingPendingRename = ledger.pendingRenames.get(conversationId)
      const cachedName = [pinnedKey, unpinnedKey]
        .map(
          (queryKey) =>
            queryClient.getQueryData(queryKey)?.data.find((item) => item.id === conversationId)
              ?.name,
        )
        .find((name): name is string => name !== undefined)
      const previousName = existingPendingRename ? existingPendingRename.rollbackName : cachedName
      ledger.pendingRenames.set(conversationId, {
        mutationId,
        sequence,
        optimisticName: newName,
        rollbackName: previousName,
      })
      // The renamed conversation can be in either list, so patch both optimistically.
      applyConversationNameToLists(queryClient, pinnedKey, unpinnedKey, conversationId, newName)
      return { mutationId, scopeKey, pinnedKey, unpinnedKey, sequence, previousName }
    },
    onSuccess: async (_data, variables, context) => {
      const scopeKey = context?.scopeKey ?? sidebarScopeKey
      const pinnedKey = context?.pinnedKey ?? pinnedConversationListQueryOptions.queryKey
      const unpinnedKey = context?.unpinnedKey ?? conversationListQueryOptions.queryKey
      const ledger = getSidebarLedger(queryClient, scopeKey)
      if (
        !context ||
        isLatestOptimisticSequence(
          queryClient,
          conversationRenameScopeKey(scopeKey, variables.conversationId),
          context.sequence,
        )
      ) {
        // Cancel intervening list reads and reapply the persisted name across both lists.
        await cancelConversationListFetches(queryClient, pinnedKey, unpinnedKey, ledger)
        applyConversationNameToLists(
          queryClient,
          pinnedKey,
          unpinnedKey,
          variables.conversationId,
          variables.newName,
        )
      }
      variables.onSuccess()
      if (context) {
        if (ledger.pendingRenames.get(variables.conversationId)?.mutationId === context.mutationId)
          ledger.pendingRenames.delete(variables.conversationId)
        ledger.activeMutations.delete(context.mutationId)
      }
      flushSidebarRefreshIfReady(ledger)
    },
    onError: async (error, { conversationId }, context) => {
      const scopeKey = context?.scopeKey ?? sidebarScopeKey
      const pinnedKey = context?.pinnedKey ?? pinnedConversationListQueryOptions.queryKey
      const unpinnedKey = context?.unpinnedKey ?? conversationListQueryOptions.queryKey
      const ledger = getSidebarLedger(queryClient, scopeKey)
      if (
        context &&
        isLatestOptimisticSequence(
          queryClient,
          conversationRenameScopeKey(scopeKey, conversationId),
          context.sequence,
        )
      ) {
        const currentPending = ledger.pendingRenames.get(conversationId)
        const rollbackBeforeAwait =
          currentPending?.sequence === context.sequence
            ? currentPending.rollbackName
            : context.previousName
        if (rollbackBeforeAwait !== undefined || currentPending?.sequence === context.sequence) {
          await cancelConversationListFetches(queryClient, pinnedKey, unpinnedKey, ledger)
          const rebasedPending = ledger.pendingRenames.get(conversationId)
          const rollbackName =
            rebasedPending?.sequence === context.sequence
              ? rebasedPending.rollbackName
              : context.previousName
          if (rollbackName !== undefined) {
            applyConversationNameToLists(
              queryClient,
              pinnedKey,
              unpinnedKey,
              conversationId,
              rollbackName,
            )
          }
        }
      }
      if (context) {
        if (ledger.pendingRenames.get(conversationId)?.mutationId === context.mutationId)
          ledger.pendingRenames.delete(conversationId)
        ledger.activeMutations.delete(context.mutationId)
        flushSidebarRefreshIfReady(ledger)
      }
      reportRequestError(error)
    },
  })
  const handleRenameConversation = useCallback(
    async (conversationId: string, newName: string, { onSuccess }: Callback) => {
      if (conversationRenaming || queryClient.isMutating({ mutationKey: renameMutationKey }) > 0)
        return
      if (!newName.trim()) {
        toast.error(t(($) => $['chat.conversationNameCanNotEmpty'], { ns: 'common' }))
        return
      }
      const activeScopeKey = sidebarScopeKey
      setLocalRenameAppScope(activeScopeKey)
      try {
        await renameConversationAsync({ conversationId, newName, onSuccess }).catch(noop)
      } finally {
        setLocalRenameAppScope((current) => (current === activeScopeKey ? null : current))
      }
    },
    [
      conversationRenaming,
      queryClient,
      renameConversationAsync,
      renameMutationKey,
      sidebarScopeKey,
      t,
    ],
  )
  const handleNewConversationCompleted = useCallback(
    (newConversationId: string) => {
      setNewConversationId(newConversationId)
      handleConversationIdInfoChange(newConversationId)
      setShowNewConversationItemInList(false)
      invalidateShareConversations()
      // The generated name stays in the list cache until the list is loaded again after it.
      pendingNameConversationIdRef.current = newConversationId
      queryClient
        .query({
          ...shareConversationNameQueryOptions({
            conversationId: newConversationId,
            appSourceType,
            appId,
          }),
          // Imperative queries do not retry by default; keep the retries the name query observer had.
          retry: 3,
        })
        .then((conversation) => {
          if (pendingNameConversationIdRef.current !== newConversationId) return
          const ledger = getSidebarLedger(queryClient, sidebarScopeKey)
          if (ledger.conversations.get(newConversationId)?.deleted) return
          pendingNameConversationIdRef.current = ''
          // Rebase any in-flight rename rollback baseline while preserving its optimistic title.
          const pendingRename = ledger.pendingRenames.get(newConversationId)
          if (pendingRename) pendingRename.rollbackName = conversation.name
          writeGeneratedConversation(
            queryClient,
            conversationListQueryOptions.queryKey,
            pendingRename ? { ...conversation, name: pendingRename.optimisticName } : conversation,
            pinnedConversationListQueryOptions.queryKey,
          )
        })
        .catch(noop)
    },
    [
      handleConversationIdInfoChange,
      invalidateShareConversations,
      queryClient,
      appSourceType,
      appId,
      conversationListQueryOptions.queryKey,
      pinnedConversationListQueryOptions.queryKey,
      sidebarScopeKey,
    ],
  )
  const handleFeedback: OnFeedback = useCallback(
    async (messageId, feedback) => {
      try {
        await updateFeedback(
          {
            messageId,
            body: { rating: feedback.rating, content: feedback.content },
          },
          appSourceType,
          appId,
        )
      } catch (error) {
        reportRequestError(error)
        throw error
      }
    },
    [appSourceType, appId],
  )
  return {
    isInstalledApp,
    appId,
    isUserIdResolved,
    currentConversationId,
    chatInputDraftKey,
    migrateChatInputDraft: !!currentConversationId && currentConversationId === newConversationId,
    currentConversationItem,
    handleConversationIdInfoChange,
    appData,
    appParams: appParams || EMPTY_CHAT_CONFIG,
    appMeta,
    appPinnedConversationData,
    appConversationData,
    appConversationDataLoading,
    appChatListData,
    appChatListDataLoading,
    appPrevChatTree,
    pinnedConversationList,
    conversationList,
    setShowNewConversationItemInList,
    newConversationInputs,
    newConversationInputsRef,
    handleNewConversationInputsChange,
    inputsForms,
    handleNewConversation,
    handleStartChat,
    handleChangeConversation,
    handlePinConversation,
    handleUnpinConversation,
    conversationDeleting,
    handleDeleteConversation,
    conversationRenaming,
    handleRenameConversation,
    handleNewConversationCompleted,
    newConversationId,
    chatShouldReloadKey,
    conversationSession,
    handleFeedback,
    currentChatInstanceRef,
    sidebarCollapseState,
    handleSidebarCollapse,
    clearChatList,
    setClearChatList,
    isResponding,
    setIsResponding,
    currentConversationInputs,
    setCurrentConversationInputs,
    allInputsHidden,
    initUserVariables,
  }
}
