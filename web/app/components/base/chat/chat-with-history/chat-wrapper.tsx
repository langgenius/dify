import type { ChatConfig, ChatItem, ChatItemInTree, OnSend } from '../types'
import type { FileEntity } from '@/app/components/base/file-uploader/types'
import type { SpeechToTextTarget } from '@/app/components/base/voice-input/types'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle, Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { trackWebAppEvent } from '@/app/components/base/amplitude/web-app-event'
import AnswerIcon from '@/app/components/base/answer-icon'
import AppIcon from '@/app/components/base/app-icon'
import SuggestedQuestions from '@/app/components/base/chat/chat/answer/suggested-questions'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { Markdown } from '@/app/components/base/markdown'
import {
  InstalledConnectionDialogContent,
  InstalledConnectionSetup,
} from '@/app/components/explore/installed-app/connections'
import { useOptionalInstalledAppConnections } from '@/app/components/explore/installed-app/connections/use-installed-app-connections'
import ConnectionLoadState from '@/app/components/share/connections/connection-load-state'
import { useOptionalWebAppConnections } from '@/app/components/share/connections/use-connections'
import WebAppConnectionDialog from '@/app/components/share/connections/webapp-connection-dialog'
import WebAppConnectionSetup from '@/app/components/share/connections/webapp-connection-setup'
import { useWebAppEntry } from '@/app/components/share/webapp-entry'
import { InputVarType } from '@/app/components/workflow/types'
import {
  AppSourceType,
  chatMessagesSender,
  fetchChatList,
  fetchSuggestedQuestions,
  stopChatMessageResponding,
} from '@/service/share'
import { TransferMethod } from '@/types/app'
import { getAvatarInitial } from '@/utils/avatar'
import Chat from '../chat'
import { useChat } from '../chat/hooks'
import { getChatRunConnectionFields, useChatHumanInputSubmission } from '../submission'
import { getLastAnswer, isValidGeneratedAnswer } from '../utils'
import { useChatWithHistoryContext } from './context'
import { chatHistoryQueryOptions } from './hooks'
import InputsForm from './inputs-form'

const ChatWrapper = () => {
  const { t } = useTranslation(['share'])
  const queryClient = useQueryClient()
  const entry = useWebAppEntry()
  const webAppConnections = useOptionalWebAppConnections()
  const installedConnections = useOptionalInstalledAppConnections()
  const connections = webAppConnections ?? installedConnections
  const [connectionSetupComplete, setConnectionSetupComplete] = useState(false)
  const [connectionDialogHandle] = useState(() => createDialogHandle())
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const {
    appParams,
    appPrevChatTree,
    currentConversationId,
    currentConversationItem,
    currentConversationInputs,
    inputsForms,
    newConversationInputs,
    newConversationInputsRef,
    handleNewConversationCompleted,
    isBelowSm,
    isInstalledApp,
    appId,
    appMeta,
    handleFeedback,
    currentChatInstanceRef,
    appData,
    theme,
    sidebarCollapseState,
    clearChatList,
    setClearChatList,
    setIsResponding,
    allInputsHidden,
    initUserVariables,
    isNewAgent,
    renderAgentContent,
  } = useChatWithHistoryContext()

  const connectionsReady = connections?.canRun ?? true

  const appSourceType = isInstalledApp ? AppSourceType.installedApp : AppSourceType.webApp
  const timezone =
    appSourceType === AppSourceType.webApp
      ? new Intl.DateTimeFormat().resolvedOptions().timeZone
      : undefined

  // Semantic variable for better code readability
  const isHistoryConversation = !!currentConversationId

  const appConfig = useMemo(() => {
    const config = appParams || {}

    return {
      ...config,
      file_upload: {
        ...(config as any).file_upload,
        fileUploadConfig: (config as any).system_parameters,
      },
      supportFeedback: true,
      opening_statement: currentConversationItem?.introduction || (config as any).opening_statement,
    } as ChatConfig
  }, [appParams, currentConversationItem?.introduction])
  const {
    chatList,
    handleSend,
    handleStop,
    handleSwitchSibling,
    syncChatTree,
    prepareHumanInputSubmission,
    isResponding: respondingState,
    suggestedQuestions,
  } = useChat(
    appConfig,
    {
      inputs: (currentConversationId ? currentConversationInputs : newConversationInputs) as any,
      inputsForm: inputsForms,
    },
    appPrevChatTree,
    (taskId) => stopChatMessageResponding('', taskId, appSourceType, appId),
    clearChatList,
    setClearChatList,
    undefined,
    { isNewAgent, timezone },
  )
  const inputsFormValue = currentConversationId
    ? currentConversationInputs
    : newConversationInputsRef?.current
  const inputDisabled = useMemo(() => {
    if (allInputsHidden) return false

    let hasEmptyInput = ''
    let fileIsUploading = false
    const requiredVars = inputsForms.filter(
      ({ required, type }) => required && type !== InputVarType.checkbox,
    )
    if (requiredVars.length) {
      requiredVars.forEach(({ variable, label, type }) => {
        if (hasEmptyInput) return

        if (fileIsUploading) return

        const inputValue = inputsFormValue?.[variable]
        if (
          inputValue === undefined ||
          inputValue === null ||
          inputValue === '' ||
          (Array.isArray(inputValue) && inputValue.length === 0)
        )
          hasEmptyInput = label as string

        if (
          (type === InputVarType.singleFile || type === InputVarType.multiFiles) &&
          inputsFormValue?.[variable]
        ) {
          const files = inputsFormValue[variable]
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
    if (hasEmptyInput) return true

    if (fileIsUploading) return true

    if (
      chatList.some(
        (item) =>
          item.isAnswer && item.humanInputFormDataList && item.humanInputFormDataList.length > 0,
      )
    )
      return true
    return false
  }, [allInputsHidden, inputsForms, chatList, inputsFormValue])

  useEffect(() => {
    if (currentChatInstanceRef.current) currentChatInstanceRef.current.handleStop = handleStop
  }, [currentChatInstanceRef, handleStop])

  useEffect(() => {
    setIsResponding(respondingState)
  }, [respondingState, setIsResponding])

  // Resume once when history arrives, including histories loaded after the initial render.
  const syncedPrevChatTreeRef = useRef(appPrevChatTree)
  const resumedWorkflowRef = useRef<string | undefined>(undefined)
  useEffect(() => {
    return () => {
      resumedWorkflowRef.current = undefined
    }
  }, [])
  useEffect(() => {
    if (!appPrevChatTree || appPrevChatTree.length === 0) return

    // Find the last answer item with workflow_run_id that needs resumption (DFS - find deepest first)
    let lastPausedNode: ChatItemInTree | undefined
    const findLastPausedWorkflow = (nodes: ChatItemInTree[]) => {
      nodes.forEach((node) => {
        // Track the last node with humanInputFormDataList
        if (
          node.isAnswer &&
          node.workflow_run_id &&
          node.humanInputFormDataList &&
          node.humanInputFormDataList.length > 0
        )
          lastPausedNode = node

        // A paused descendant supersedes its ancestor.
        if (node.children && node.children.length > 0) findLastPausedWorkflow(node.children)
      })
    }

    findLastPausedWorkflow(appPrevChatTree)

    // Only resume the last paused workflow
    if (lastPausedNode) {
      const key = JSON.stringify([
        currentConversationId,
        lastPausedNode.id,
        lastPausedNode.workflow_run_id,
      ])
      if (resumedWorkflowRef.current === key) return
      if (syncedPrevChatTreeRef.current !== appPrevChatTree) {
        if (!syncChatTree(appPrevChatTree)) return
        syncedPrevChatTreeRef.current = appPrevChatTree
      }
      resumedWorkflowRef.current = key
      handleSwitchSibling(lastPausedNode.id, {
        onGetSuggestedQuestions: (responseItemId) =>
          fetchSuggestedQuestions(responseItemId, appSourceType, appId),
        onConversationComplete: currentConversationId ? undefined : handleNewConversationCompleted,
        isPublicAPI: appSourceType === AppSourceType.webApp,
      })
    }
  }, [
    appPrevChatTree,
    currentConversationId,
    handleSwitchSibling,
    syncChatTree,
    appSourceType,
    appId,
    handleNewConversationCompleted,
  ])

  const [hasSent, setHasSent] = useState(false)
  const [prevConversationId, setPrevConversationId] = useState(currentConversationId)
  if (prevConversationId !== currentConversationId) {
    setPrevConversationId(currentConversationId)
    if (!currentConversationId) setHasSent(false)
  }

  const doSend: OnSend = useCallback(
    (message, files, isRegenerate = false, parentAnswer: ChatItem | null = null) => {
      const connectionFields = getChatRunConnectionFields(
        connections,
        currentConversationId,
        connectionSetupComplete,
      )
      if (connectionFields === null) return false
      if (!currentConversationId) setHasSent(true)
      const data: any = {
        query: message,
        files,
        inputs: currentConversationId ? currentConversationInputs : newConversationInputs,
        conversation_id: currentConversationId,
        parent_message_id: (isRegenerate ? parentAnswer?.id : getLastAnswer(chatList)?.id) || null,
        ...connectionFields,
      }

      const accepted = handleSend(chatMessagesSender(appSourceType, appId || ''), data, {
        onGetConversationMessages: isNewAgent
          ? (conversationId) => fetchChatList(conversationId, appSourceType, appId)
          : undefined,
        onGetSuggestedQuestions: (responseItemId) =>
          fetchSuggestedQuestions(responseItemId, appSourceType, appId),
        onConversationComplete: isHistoryConversation ? undefined : handleNewConversationCompleted,
        onAnswerComplete: async (id, tree) => {
          const conversationId = currentConversationId || id
          if (!conversationId) return
          const { queryKey } = chatHistoryQueryOptions(
            { conversationId, appSourceType, appId },
            !!isNewAgent,
          )
          await queryClient.cancelQueries({ queryKey, exact: true })
          queryClient.setQueryData(queryKey, { tree, inputs: data.inputs })
        },
        isPublicAPI: appSourceType === AppSourceType.webApp,
      })
      const appMode = isNewAgent ? 'agent-v2' : appData?.mode
      if (appSourceType === AppSourceType.webApp && appMode)
        trackWebAppEvent('webapp_run', { app_mode: appMode })
      return accepted
    },
    [
      connections,
      connectionSetupComplete,
      currentConversationId,
      currentConversationInputs,
      newConversationInputs,
      chatList,
      handleSend,
      appSourceType,
      appId,
      isHistoryConversation,
      queryClient,
      handleNewConversationCompleted,
      isNewAgent,
      appData?.mode,
    ],
  )

  const doRegenerate = useCallback(
    (chatItem: ChatItem, editedQuestion?: { message: string; files?: FileEntity[] }) => {
      const question = editedQuestion
        ? chatItem
        : chatList.find((item) => item.id === chatItem.parentMessageId)!
      const parentAnswer = chatList.find((item) => item.id === question.parentMessageId)
      void doSend(
        editedQuestion ? editedQuestion.message : question.content,
        editedQuestion ? editedQuestion.files : question.message_files,
        true,
        isValidGeneratedAnswer(parentAnswer) ? parentAnswer : null,
      )
    },
    [chatList, doSend],
  )

  const doSwitchSibling = useCallback(
    (siblingMessageId: string) => {
      handleSwitchSibling(siblingMessageId, {
        onGetSuggestedQuestions: (responseItemId) =>
          fetchSuggestedQuestions(responseItemId, appSourceType, appId),
        onConversationComplete: currentConversationId ? undefined : handleNewConversationCompleted,
        isPublicAPI: appSourceType === AppSourceType.webApp,
      })
    },
    [
      handleSwitchSibling,
      currentConversationId,
      handleNewConversationCompleted,
      appSourceType,
      appId,
    ],
  )

  const messageList = useMemo(() => {
    if (currentConversationId || chatList.length > 1) return chatList
    // Without messages we are in the welcome screen, so hide the opening statement from chatlist
    return chatList.filter((item) => !item.isOpeningStatement)
  }, [chatList, currentConversationId])

  const handleSubmitHumanInputForm = useChatHumanInputSubmission({
    connectionsReady,
    isInstalledApp,
    prepare: prepareHumanInputSubmission,
  })

  const [collapsed, setCollapsed] = useState(!!currentConversationId)
  const [descExpanded, setDescExpanded] = useState(false)

  const description = appData?.site.description
  const isStartingConversation = !currentConversationId && !connectionSetupComplete
  const hasRequiredConnections = Boolean(
    webAppConnections?.services.length ?? installedConnections?.requirements.length,
  )
  const signInRequired = connections?.status === 'sign-in-required'
  const showConnectionRepair =
    connections && !connections.canRun && connections.status !== 'inactive' && !signInRequired
  const focusAfterConnectionDialog = () =>
    inputRef.current?.disabled === false ? inputRef.current : true
  const showConnectionSetup =
    isStartingConversation &&
    hasRequiredConnections &&
    (connections?.status === 'ready' || connections?.status === 'error' || signInRequired)
  const showConnectionSignIn = showConnectionSetup && signInRequired
  const showAppDetails = !currentConversationId && !hasSent
  const accountLoginEnabled =
    !isInstalledApp &&
    entry !== null &&
    'parameters' in entry &&
    entry.parameters.account_login_enabled
  const showIntroduction =
    showAppDetails && (showConnectionSetup || (accountLoginEnabled && Boolean(description)))
  const [showDescToggle, setShowDescToggle] = useState(false)
  const handleDescRef = useCallback((node: HTMLDivElement | null) => {
    setShowDescToggle(!!node && node.scrollHeight > node.clientHeight)
  }, [])

  const descriptionContent =
    showAppDetails && description ? (
      <div>
        <div
          ref={handleDescRef}
          className={cn(
            'system-xs-regular whitespace-pre-wrap text-text-tertiary',
            showIntroduction ? 'wrap-anywhere' : 'relative wrap-break-word',
            !descExpanded && 'line-clamp-3',
            descExpanded && 'max-h-32 overflow-y-auto',
          )}
        >
          {description}
          {!showIntroduction && !descExpanded && showDescToggle && (
            <div className="pointer-events-none absolute inset-x-0 bottom-0 h-6 bg-linear-to-b from-components-panel-bg-transparent to-components-panel-bg" />
          )}
        </div>
        {showDescToggle && (
          <button
            type="button"
            aria-expanded={descExpanded}
            className="mt-0.5 flex items-center gap-0.5 system-xs-regular text-text-accent hover:opacity-80"
            onClick={() => setDescExpanded((v) => !v)}
          >
            {descExpanded ? (
              <>
                <span aria-hidden="true" className="i-ri-arrow-up-s-line size-3" />
                {t(($) => $['chat.collapse'], { ns: 'share' })}
              </>
            ) : (
              <>
                <span aria-hidden="true" className="i-ri-arrow-down-s-line size-3" />
                {t(($) => $['chat.expand'], { ns: 'share' })}
              </>
            )}
          </button>
        )}
      </div>
    ) : null

  const descriptionNode = showIntroduction ? (
    <div className={showConnectionSignIn ? undefined : 'px-4'}>
      <div className="mx-auto flex w-full max-w-150 flex-col items-start gap-3">
        <AppIcon size="xxl" icon={appData?.site} className="shadow-xs" />
        <div className="flex w-full min-w-0 flex-col gap-2">
          <h1 className="system-xl-semibold wrap-anywhere text-text-primary">
            {appData?.site.title}
          </h1>
          {descriptionContent}
        </div>
      </div>
    </div>
  ) : (
    descriptionContent && (
      <div className={cn('flex flex-col items-center px-4 pt-6', isBelowSm && 'pt-4')}>
        <div className="w-full max-w-2xl rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-md">
          <div className={isBelowSm ? 'p-4' : 'p-6'}>{descriptionContent}</div>
        </div>
      </div>
    )
  )

  const chatNode = useMemo(() => {
    if (allInputsHidden || !inputsForms.length) return null
    if (isBelowSm) {
      if (!currentConversationId)
        return <InputsForm collapsed={collapsed} setCollapsed={setCollapsed} />
      return null
    } else {
      return <InputsForm collapsed={collapsed} setCollapsed={setCollapsed} />
    }
  }, [inputsForms.length, isBelowSm, currentConversationId, collapsed, allInputsHidden])

  const welcome = useMemo(() => {
    const welcomeMessage = chatList.find((item) => item.isOpeningStatement)
    if (respondingState) return null
    if (currentConversationId) return null
    if (!welcomeMessage) return null
    if (!collapsed && inputsForms.length > 0 && !allInputsHidden) return null
    if (welcomeMessage.suggestedQuestions && welcomeMessage.suggestedQuestions?.length > 0) {
      return (
        <div className="flex min-h-[50vh] items-center justify-center px-4 py-12">
          <div className="flex max-w-180 grow gap-4">
            <AppIcon size="xl" icon={appData?.site} />
            <div className="w-0 grow">
              <div className="grow rounded-2xl bg-chat-bubble-bg px-4 py-3 body-lg-regular text-text-primary">
                <Markdown content={welcomeMessage.content} />
                <SuggestedQuestions item={welcomeMessage} />
              </div>
            </div>
          </div>
        </div>
      )
    }
    return (
      <div className={cn('flex min-h-[50vh] flex-col items-center justify-center gap-3 py-12')}>
        <AppIcon size="xl" icon={appData?.site} />
        <div className="max-w-3xl px-4">
          <Markdown
            className="body-2xl-regular! text-text-tertiary!"
            content={welcomeMessage.content}
          />
        </div>
      </div>
    )
  }, [
    appData?.site,
    chatList,
    collapsed,
    currentConversationId,
    inputsForms.length,
    respondingState,
    allInputsHidden,
  ])

  const answerIcon =
    appData?.site && appData.site.use_icon_as_answer_icon ? (
      <AnswerIcon
        iconType={appData.site.icon_type}
        icon={appData.site.icon}
        background={appData.site.icon_background}
        imageUrl={appData.site.icon_url}
      />
    ) : null
  const speechToTextTarget: SpeechToTextTarget | undefined =
    appSourceType === AppSourceType.webApp
      ? { type: 'app' as const, appSourceType: AppSourceType.webApp }
      : appId
        ? { type: 'app' as const, appId, appSourceType }
        : undefined
  const welcomeContent = (
    <>
      {descriptionNode}
      {chatNode}
      {welcome}
    </>
  )

  if (isStartingConversation && connections?.status === 'loading')
    return <LoadingPlaceholder className="h-full" />

  if (isStartingConversation && connections?.status === 'error' && !hasRequiredConnections)
    return (
      <div className="mx-auto w-full max-w-150 p-6">
        <ConnectionLoadState error onRetry={() => void connections.retry()} />
      </div>
    )

  if (showConnectionSetup && !showConnectionSignIn)
    return (
      <div className="flex h-full flex-col gap-6 overflow-y-auto p-6">
        {descriptionNode}
        {installedConnections ? (
          <div className="mx-auto w-full max-w-150">
            <InstalledConnectionSetup onStart={() => setConnectionSetupComplete(true)} />
          </div>
        ) : (
          <WebAppConnectionSetup
            className="mx-auto w-full max-w-150"
            onStart={() => setConnectionSetupComplete(true)}
          />
        )}
      </div>
    )

  return (
    <div className="h-full overflow-hidden bg-chatbot-bg">
      <Chat
        appData={appData ?? undefined}
        config={appConfig}
        speechToTextTarget={speechToTextTarget}
        chatList={showConnectionSignIn ? [] : messageList}
        isResponding={respondingState}
        chatContainerClassName={showIntroduction ? 'flex flex-col' : undefined}
        chatContainerInnerClassName={cn(
          'mx-auto w-full max-w-192',
          !showIntroduction && 'pt-6',
          isBelowSm && 'px-4',
        )}
        chatFooterClassName={showConnectionSignIn ? 'pb-2' : 'pb-4'}
        chatFooterInnerClassName={
          showConnectionSignIn
            ? 'mx-auto w-full max-w-196 px-2'
            : `mx-auto w-full max-w-[768px] ${isBelowSm ? 'px-2' : 'px-4'}`
        }
        onSend={doSend}
        inputs={currentConversationId ? (currentConversationInputs as any) : newConversationInputs}
        inputsForm={inputsForms}
        onRegenerate={doRegenerate}
        onStopResponding={handleStop}
        humanInputFormDisabled={!connectionsReady}
        onHumanInputFormSubmit={handleSubmitHumanInputForm}
        chatNode={
          showConnectionSignIn ? (
            <div className="my-auto w-full shrink-0 px-4 py-6">
              <div className="mx-auto flex w-full max-w-150 flex-col gap-6">
                {descriptionNode}
                <WebAppConnectionSetup onStart={() => setConnectionSetupComplete(true)} />
              </div>
            </div>
          ) : showIntroduction ? (
            <div className="my-auto w-full shrink-0 py-6">{welcomeContent}</div>
          ) : (
            welcomeContent
          )
        }
        allToolIcons={appMeta?.tool_icons || {}}
        onFeedback={handleFeedback}
        suggestedQuestions={suggestedQuestions}
        answerIcon={answerIcon}
        hideProcessDetail
        theme={theme}
        switchSibling={doSwitchSibling}
        inputDisabled={inputDisabled || Boolean(connections && !connections.canRun)}
        inputRef={inputRef}
        disabledInputAction={
          showConnectionRepair ? (
            <DialogTrigger
              handle={connectionDialogHandle}
              className="size-full rounded-xl focus-visible:-outline-offset-2"
            >
              <span className="sr-only">
                {t(($) => $['connections.configure.title'], { ns: 'share' })}
              </span>
            </DialogTrigger>
          ) : undefined
        }
        inputPlaceholder={
          signInRequired
            ? t(($) => $['connections.required.inputPlaceholder'], { ns: 'share' })
            : undefined
        }
        sidebarCollapseState={sidebarCollapseState}
        renderAgentContent={renderAgentContent}
        questionIcon={
          initUserVariables?.avatar_url ? (
            <Avatar size="xl" role="img" aria-label={initUserVariables.name || 'user'}>
              <AvatarFallback>{getAvatarInitial(initUserVariables.name || 'user')}</AvatarFallback>
              <AvatarImage src={initUserVariables.avatar_url} alt="" />
            </Avatar>
          ) : undefined
        }
      />
      {installedConnections ? (
        <Dialog handle={connectionDialogHandle}>
          <InstalledConnectionDialogContent
            isResponding={respondingState}
            finalFocus={focusAfterConnectionDialog}
          />
        </Dialog>
      ) : (
        <WebAppConnectionDialog
          handle={connectionDialogHandle}
          isResponding={respondingState}
          finalFocus={focusAfterConnectionDialog}
        />
      )}
    </div>
  )
}

export default ChatWrapper
