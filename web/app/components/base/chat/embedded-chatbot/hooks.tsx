import type { ChatConfig, ChatItem, OnFeedback } from '../types'
import type { InputValueTypes } from '@/app/components/share/text-generation/types'
import type { AppData } from '@/models/share'
import { skipToken, useQuery, useQueryClient } from '@tanstack/react-query'
import { noop } from 'es-toolkit/function'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useConversationSelection } from '@/app/components/base/chat/storage'
import { getProcessedFilesFromResponse } from '@/app/components/base/file-uploader/utils'
import { addFileInfos, sortAgentSorts } from '@/app/components/tools/utils'
import { InputVarType } from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import { useWebAppStore } from '@/context/web-app-context'
import { changeLanguage } from '@/i18n/client'
import { consoleQuery } from '@/service/console'
import { isNotFoundError } from '@/service/http-error'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { AppSourceType, updateFeedback } from '@/service/share'
import {
  shareChatListQueryOptions,
  shareConversationNameQueryOptions,
  shareConversationsQueryOptions,
  shareQueryKeys,
} from '@/service/share-queries'
import { tryAppParamsQueryOptions } from '@/service/try-app-queries'
import { getWebAppConversationScopeId, resolveWebAppAddress } from '@/service/webapp-address'
import { TransferMethod } from '@/types/app'
import {
  buildChatItemTree,
  getHistoryAnswerError,
  getProcessedInputsFromUrlParams,
  getProcessedSystemVariablesFromUrlParams,
  getProcessedUserVariablesFromUrlParams,
  writeGeneratedConversation,
} from '../utils'

const EMPTY_CHAT_CONFIG = {} as ChatConfig

function isMissingConversationError(error: unknown): boolean {
  return resolveWebAppAddress()?.kind !== 'environment' && isNotFoundError(error)
}

function getFormattedChatList(messages: any[]) {
  const newChatList: ChatItem[] = []
  messages.forEach((item) => {
    const questionFiles =
      item.message_files?.filter((file: any) => file.belongs_to === 'user') || []
    newChatList.push({
      id: `question-${item.id}`,
      content: item.query,
      isAnswer: false,
      message_files: getProcessedFilesFromResponse(
        questionFiles.map((item: any) => ({ ...item, related_id: item.id })),
      ),
      parentMessageId: item.parent_message_id || undefined,
    })
    const answerFiles =
      item.message_files?.filter((file: any) => file.belongs_to === 'assistant') || []
    newChatList.push({
      id: item.id,
      content: item.answer,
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
        answerFiles.map((item: any) => ({ ...item, related_id: item.id })),
      ),
      parentMessageId: `question-${item.id}`,
      ...getHistoryAnswerError(item),
    })
  })
  return newChatList
}
export const useEmbeddedChatbot = (appSourceType: AppSourceType, tryAppId?: string) => {
  const isInstalledApp = false // just can be webapp and try app
  const isTryApp = appSourceType === AppSourceType.tryApp
  const { data: tryAppInfo } = useQuery(
    consoleQuery.trialApps.byAppId.get.queryOptions({
      input: isTryApp && tryAppId ? { params: { app_id: tryAppId } } : skipToken,
    }),
  )
  const webAppInfo = useWebAppStore((s) => s.appInfo)
  const appInfo = isTryApp ? tryAppInfo : webAppInfo
  const appMeta = useWebAppStore((s) => s.appMeta)
  const { data: tryAppParams } = useQuery(tryAppParamsQueryOptions(isTryApp ? tryAppId! : ''))
  const webAppParams = useWebAppStore((s) => s.appParams)
  const appParams = isTryApp ? tryAppParams : webAppParams
  const appId = useMemo(() => {
    return isTryApp ? tryAppId : (appInfo as any)?.app_id
  }, [appInfo, isTryApp, tryAppId])
  const embeddedConversationId = useWebAppStore((s) => s.embeddedConversationId)
  const embeddedUserId = useWebAppStore((s) => s.embeddedUserId)
  const [userId, setUserId] = useState<string | undefined>(() => embeddedUserId || undefined)
  const [prevEmbeddedUserId, setPrevEmbeddedUserId] = useState(embeddedUserId)
  if (prevEmbeddedUserId !== embeddedUserId) {
    setPrevEmbeddedUserId(embeddedUserId)
    setUserId(embeddedUserId || undefined)
  }
  const [conversationId, setConversationId] = useState<string | undefined>(
    () => embeddedConversationId || undefined,
  )
  const [prevEmbeddedConversationId, setPrevEmbeddedConversationId] =
    useState(embeddedConversationId)
  if (prevEmbeddedConversationId !== embeddedConversationId) {
    setPrevEmbeddedConversationId(embeddedConversationId)
    setConversationId(embeddedConversationId || undefined)
  }
  useEffect(() => {
    if (isTryApp) return
    let cancelled = false
    getProcessedSystemVariablesFromUrlParams().then(({ user_id, conversation_id }) => {
      if (cancelled) return
      setUserId(user_id)
      setConversationId(conversation_id)
    })
    return () => {
      cancelled = true
    }
  }, [isTryApp])
  useEffect(() => {
    if (isTryApp) return
    const setLanguageFromParams = async () => {
      // Check URL parameters for language override
      const urlParams = new URLSearchParams(window.location.search)
      const localeParam = urlParams.get('locale')
      // Check for encoded system variables
      const systemVariables = await getProcessedSystemVariablesFromUrlParams()
      const localeFromSysVar = systemVariables.locale
      if (localeParam) {
        // If locale parameter exists in URL, use it instead of default
        await changeLanguage(localeParam)
      } else if (localeFromSysVar) {
        // If locale is set as a system variable, use that
        await changeLanguage(localeFromSysVar)
      } else if ((appInfo as AppData)?.site?.default_language) {
        // Otherwise use the default from app config
        await changeLanguage((appInfo as AppData).site?.default_language)
      }
    }
    setLanguageFromParams()
  }, [appInfo, isTryApp])
  const allowResetChat = !conversationId
  const conversationScopeId = getWebAppConversationScopeId(resolveWebAppAddress(), appId)
  const endUserId = (appInfo as AppData | undefined)?.end_user_id
  const { currentConversationId, handleConversationIdInfoChange, removeConversationIdInfo } =
    useConversationSelection({
      scopeId: isTryApp || endUserId ? conversationScopeId : '',
      userId: isTryApp ? userId : endUserId,
      conversationId,
    })
  const [newConversationId, setNewConversationId] = useState('')
  const [conversationSession, setConversationSession] = useState(0)
  const chatShouldReloadKey = useMemo(() => {
    if (currentConversationId === newConversationId) return ''
    return currentConversationId
  }, [currentConversationId, newConversationId])
  const pinnedConversationListQueryOptions = shareConversationsQueryOptions({
    appSourceType,
    appId,
    pinned: true,
    limit: 100,
  })
  const { data: appPinnedConversationData } = useQuery(pinnedConversationListQueryOptions)
  const conversationListQueryOptions = shareConversationsQueryOptions({
    appSourceType,
    appId,
    pinned: false,
    limit: 100,
  })
  const { data: appConversationData, isLoading: appConversationDataLoading } = useQuery(
    conversationListQueryOptions,
  )
  const {
    data: appChatListData,
    error: appChatListError,
    isLoading: appChatListDataLoading,
  } = useQuery(
    shareChatListQueryOptions({
      conversationId: chatShouldReloadKey,
      appSourceType,
      appId,
    }),
  )
  const queryClient = useQueryClient()
  const invalidateShareConversations = useCallback(() => {
    void invalidateQueryKeys(queryClient, [shareQueryKeys.conversations])
  }, [queryClient])
  const [clearChatList, setClearChatList] = useState(false)
  const [isResponding, setIsResponding] = useState(false)
  // When the backend reports the conversation no longer exists (404), reset the
  // active conversation for the current user so the chatbot falls back to a new
  // conversation instead of retrying forever (issue #39484). Environment
  // addresses carry their own 404 protocol and are not handled here.
  const [prevAppChatListError, setPrevAppChatListError] = useState<unknown>(null)
  if (prevAppChatListError !== appChatListError) {
    setPrevAppChatListError(appChatListError)
    if (isMissingConversationError(appChatListError)) {
      setNewConversationId('')
      setClearChatList(true)
    }
  }
  useEffect(() => {
    if (isMissingConversationError(appChatListError)) handleConversationIdInfoChange('')
  }, [appChatListError, handleConversationIdInfoChange])
  const appPrevChatList =
    currentConversationId && appChatListData?.data.length
      ? buildChatItemTree(getFormattedChatList(appChatListData.data))
      : []
  const [showNewConversationItemInList, setShowNewConversationItemInList] = useState(false)
  const pinnedConversationList = useMemo(() => {
    return appPinnedConversationData?.data || []
  }, [appPinnedConversationData])
  const { t } = useTranslation(['appDebug', 'common', 'share'])
  const [initInputs, setInitInputs] = useState<Record<string, any>>({})
  const [initUserVariables, setInitUserVariables] = useState<Record<string, any>>({})
  const inputsForms = (appParams?.user_input_form || [])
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
        const preset = initInputs[item.checkbox.variable] === true
        return {
          ...item.checkbox,
          default: preset || item.default || item.checkbox.default,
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
  const defaultNewConversationInputs = useMemo(() => {
    const conversationInputs: Record<string, InputValueTypes> = {}
    inputsForms.forEach((item) => {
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
  const handleNewConversationInputsChange = (newInputs: Record<string, any>) => {
    newConversationInputsRef.current = newInputs
    setNewConversationInputs(newInputs)
  }
  const allInputsHidden = inputsForms.length > 0 && inputsForms.every((item) => item.hide === true)
  useEffect(() => {
    // init inputs from url params
    ;(async () => {
      if (isTryApp) return
      const inputs = await getProcessedInputsFromUrlParams()
      const userVariables = await getProcessedUserVariablesFromUrlParams()
      setInitInputs(inputs)
      setInitUserVariables(userVariables)
    })()
  }, [isTryApp])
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
    if (!currentConversationId || !appChatListData?.data.length) return startingInputs
    return appChatListData.data.slice().pop().inputs || {}
  }, [appChatListData, currentConversationId, startingInputs])
  const [currentConversationInputs, setCurrentConversationInputs] = useState<Record<string, any>>(
    currentConversationLatestInputs || {},
  )
  const [prevCurrentConversationSync, setPrevCurrentConversationSync] = useState({
    item: currentConversationItem,
    latestInputs: currentConversationLatestInputs,
    isTryApp,
  })
  if (
    prevCurrentConversationSync.item !== currentConversationItem ||
    prevCurrentConversationSync.latestInputs !== currentConversationLatestInputs ||
    prevCurrentConversationSync.isTryApp !== isTryApp
  ) {
    setPrevCurrentConversationSync({
      item: currentConversationItem,
      latestInputs: currentConversationLatestInputs,
      isTryApp,
    })
    if (currentConversationItem && !isTryApp)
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
  const handleStartChat = (callback?: () => void) => {
    if (checkInputsRequired()) {
      setShowNewConversationItemInList(true)
      callback?.()
    }
  }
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
  const handleChangeConversation = (conversationId: string) => {
    currentChatInstanceRef.current.handleStop()
    if (conversationId !== pendingNameConversationIdRef.current)
      pendingNameConversationIdRef.current = ''
    setNewConversationId('')
    handleConversationIdInfoChange(conversationId)
    if (conversationId) setClearChatList(false)
  }
  const handleNewConversation = () => {
    if (isTryApp) {
      setClearChatList(true)
      return
    }
    setConversationSession((session) => session + 1)
    currentChatInstanceRef.current.handleStop()
    const conversationInputs: Record<string, InputValueTypes> = {}
    inputsForms.forEach((item) => {
      conversationInputs[item.variable] = item.default === '' ? null : (item.default ?? null)
    })
    handleNewConversationInputsChange(conversationInputs)
    setShowNewConversationItemInList(true)
    handleChangeConversation('')
    setClearChatList(true)
  }
  const handleNewConversationCompleted = useCallback(
    (newConversationId: string) => {
      setNewConversationId(newConversationId)
      handleConversationIdInfoChange(newConversationId)
      setShowNewConversationItemInList(false)
      invalidateShareConversations()
      if (isTryApp) return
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
          pendingNameConversationIdRef.current = ''
          writeGeneratedConversation(
            queryClient,
            conversationListQueryOptions.queryKey,
            conversation,
            pinnedConversationListQueryOptions.queryKey,
          )
        })
        .catch(noop)
    },
    [
      handleConversationIdInfoChange,
      invalidateShareConversations,
      isTryApp,
      queryClient,
      appSourceType,
      appId,
      conversationListQueryOptions.queryKey,
      pinnedConversationListQueryOptions.queryKey,
    ],
  )
  const handleFeedback: OnFeedback = async (messageId, feedback) => {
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
  }
  return {
    appSourceType,
    isInstalledApp,
    allowResetChat,
    appId,
    currentConversationId,
    currentConversationItem,
    removeConversationIdInfo,
    handleConversationIdInfoChange,
    appData: appInfo,
    appParams: appParams || EMPTY_CHAT_CONFIG,
    appMeta,
    appPinnedConversationData,
    appConversationData,
    appConversationDataLoading,
    appChatListData,
    appChatListDataLoading,
    appPrevChatList,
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
    handleNewConversationCompleted,
    newConversationId,
    chatShouldReloadKey,
    conversationSession,
    handleFeedback,
    currentChatInstanceRef,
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
