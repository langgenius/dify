import type {
  AgentConfigSnapshotSummaryResponse,
  AgentSoulConfig,
} from '@dify/contracts/api/console/agent/types.gen'
import type {
  AgentComposerBindingResponse,
  WorkflowAgentComposerResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { Ref } from 'react'
import type { AgentWorkflowMetadataFilter } from './configuration/knowledge/metadata-filter-context'
import type { AgentPreviewChatController } from './preview/chat-conversation'
import type { AgentWorkingDirectorySource } from './preview/working-directory-panel'
import type { EditorResource } from '@/app/components/workflow/editor-resource/resource'
import { AlertDialog } from '@langgenius/dify-ui/alert-dialog'
import { createDialogHandle, Dialog } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@langgenius/dify-ui/menu'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useAtom, useAtomValue, useStore as useJotaiStore, useSetAtom } from 'jotai'
import { ScopeProvider } from 'jotai-scope'
import { useCallback, useImperativeHandle, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { getEditorResourceId } from '@/app/components/workflow/editor-resource/resource'
import { toast } from '@/app/notifications'
import {
  agentSoulConfigToFormState,
  formStateToAgentSoulConfig,
} from '@/features/agent-v2/agent-composer/conversions'
import { AgentComposerProvider } from '@/features/agent-v2/agent-composer/provider'
import {
  agentComposerDraftAtom,
  isAgentComposerDirtyAtom,
  rebaseAgentComposerDraftAtom,
} from '@/features/agent-v2/agent-composer/store'
import {
  trackAgentBuildModeRun,
  trackAgentPreviewModeRun,
  useInlineAgentScope,
} from '@/features/agent-v2/analytics'
import { useAgentBuildDraftRefresh } from '@/features/agent-v2/build-draft-refresh'
import { useCanCreateAgents } from '@/features/agent-v2/permissions'
import { consoleClient, consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { AgentConfigurationPanel } from './configuration'
import { AgentBuildDraftBar } from './configuration/build-draft-bar'
import { AgentMetadataFilterContext } from './configuration/knowledge/metadata-filter-context'
import { ClearSessionConfirmDialogContent } from './confirm-clear-session-dialog'
import { useAgentPreviewEnabled } from './data'
import { AgentDraftConflict, AgentDraftDiscardDialog } from './draft-conflict'
import { useAgentEditorModel } from './model'
import { AgentBuildPanelBackground } from './preview/build-background'
import { AgentPreviewHeader } from './preview/header'
import { AgentConfigureRightPanelChat } from './preview/right-panel-chat'
import { AgentConfigurePreviewBody, AgentConfigurePreviewSurface } from './preview/surface'
import { invalidateAgentWorkingDirectoryFiles } from './preview/working-directory-cache'
import { AgentWorkingDirectoryDialogContent } from './preview/working-directory-panel'
import {
  agentConfigureConversationIdsAtom,
  agentConfigureRightPanelModeAtom,
  agentConfigureSoulSourceOverrideAtom,
  resetAgentConfigureConversationAtom,
  setAgentConfigureConversationIdAtom,
  workflowInlineAgentConfigureScopedAtoms,
} from './state'
import { useAgentConfigureBuildDraftData } from './use-agent-configure-build-draft'
import { useAgentConfigureSessionController } from './use-agent-configure-session-controller'
import { useToolPreflight } from './use-tool-preflight'
import { useWorkflowInlineAgentConfigureSync } from './workflow-sync'

type WorkflowInlineAgentEditorProps = {
  metadataFilter: AgentWorkflowMetadataFilter
  agentId?: string
  resource?: Extract<EditorResource, { kind: 'app' | 'snippet' }>
  inlineComposerState?: WorkflowAgentComposerResponse
  nodeId: string
  closeGuardRef?: Ref<(close: () => void) => boolean>
  onSaved?: (binding: AgentComposerBindingResponse) => void
  syncWorkflowDraft?: () => Promise<boolean>
  onSaveInlineToRoster?: (revision?: string) => void
  readOnly?: boolean
  open: boolean
}

export function WorkflowInlineAgentEditor(props: WorkflowInlineAgentEditorProps) {
  const { metadataFilter, ...editorProps } = props
  const { agentId, inlineComposerState, nodeId } = editorProps
  const composerState = inlineComposerState
  const agentSoulConfig = composerState?.agent_soul
  const activeConfigSnapshot =
    'active_config_snapshot' in (composerState ?? {})
      ? composerState?.active_config_snapshot
      : undefined

  if (!agentId) {
    return <AgentEditorLoading />
  }

  const composerSessionKey = `${nodeId}:${agentId}`

  return (
    <AgentMetadataFilterContext value={{ component: metadataFilter, nodeId }}>
      <ScopeProvider
        key={composerSessionKey}
        atoms={workflowInlineAgentConfigureScopedAtoms}
        name="WorkflowInlineAgentConfigure"
      >
        <WorkflowInlineAgentComposerSession
          {...editorProps}
          activeConfigSnapshot={activeConfigSnapshot}
          agentId={agentId}
          agentSoulConfig={agentSoulConfig}
        />
      </ScopeProvider>
    </AgentMetadataFilterContext>
  )
}

function WorkflowInlineAgentComposerSession({
  agentId,
  agentSoulConfig,
  activeConfigSnapshot,
  ...props
}: Omit<WorkflowInlineAgentEditorProps, 'agentId' | 'metadataFilter'> & {
  activeConfigSnapshot?: AgentConfigSnapshotSummaryResponse | null
  agentId: string
  agentSoulConfig?: AgentSoulConfig
}) {
  const soulSourceOverride = useAtomValue(agentConfigureSoulSourceOverrideAtom)
  const rightPanelMode = useAtomValue(agentConfigureRightPanelModeAtom)
  const setSoulSourceOverride = useSetAtom(agentConfigureSoulSourceOverrideAtom)
  const buildDraft = useAgentConfigureBuildDraftData({
    agentId,
    activeVersionId: activeConfigSnapshot?.id,
    composerAgentSoulConfig: agentSoulConfig,
    isBuildMode: props.open && !props.readOnly && rightPanelMode === 'build',
    isViewingVersion: false,
    normalAgentSoulConfig: agentSoulConfig,
    setSoulSourceOverride,
    soulSourceOverride,
  })
  const composerSessionKey = `${props.nodeId}:${agentId}`

  if (!agentSoulConfig || buildDraft.isPending) {
    return <AgentEditorLoading />
  }

  return (
    <ScopeProvider
      atoms={[
        [
          agentConfigureConversationIdsAtom,
          {
            build: props.inlineComposerState?.debug_conversation_id ?? null,
            preview: null,
          },
        ],
      ]}
      name="WorkflowInlineAgentConfigureConversation"
    >
      <AgentComposerProvider
        key={composerSessionKey}
        initialDraft={agentSoulConfigToFormState(buildDraft.agentSoulConfig)}
      >
        <WorkflowInlineAgentEditorContent
          {...props}
          agentId={agentId}
          agentSoulConfig={agentSoulConfig}
          buildDraft={buildDraft}
        />
      </AgentComposerProvider>
    </ScopeProvider>
  )
}

function WorkflowInlineAgentEditorContent({
  agentId,
  agentSoulConfig,
  buildDraft,
  resource,
  inlineComposerState,
  nodeId,
  closeGuardRef,
  onSaved,
  syncWorkflowDraft,
  onSaveInlineToRoster,
  readOnly = false,
  open,
}: Omit<WorkflowInlineAgentEditorProps, 'agentId' | 'metadataFilter'> & {
  agentId: string
  agentSoulConfig: AgentSoulConfig
  buildDraft: ReturnType<typeof useAgentConfigureBuildDraftData>
}) {
  const { t } = useTranslation(['common'])
  const { t: tAgent } = useTranslation(['agentV2'])
  const preflight = useToolPreflight()
  const agentScope = useInlineAgentScope()
  const queryClient = useQueryClient()
  const jotaiStore = useJotaiStore()
  const setBuildDraftSoulSourceOverride = buildDraft.setSoulSourceOverride
  const agentPreviewEnabled = useAgentPreviewEnabled()
  const composerState = inlineComposerState
  const [clearPreviewChat, setClearPreviewChat] = useState(false)
  const [completedBuildConversationId, setCompletedBuildConversationId] = useState<string | null>(
    null,
  )
  const rightPanelChatControllerRef = useRef<AgentPreviewChatController>(null)
  const appId = resource?.kind === 'app' ? resource.appId : undefined
  const conversationIds = useAtomValue(agentConfigureConversationIdsAtom)
  const [rightPanelMode, setRightPanelMode] = useAtom(agentConfigureRightPanelModeAtom)
  const previewEnabled = agentPreviewEnabled === true
  const [workingDirectoryDialog] = useState(() => createDialogHandle<AgentWorkingDirectorySource>())

  const resetConversation = useSetAtom(resetAgentConfigureConversationAtom)
  const setConversationId = useSetAtom(setAgentConfigureConversationIdAtom)
  const rebaseComposerDraft = useSetAtom(rebaseAgentComposerDraftAtom)
  const { currentModel, setConfigureModel } = useAgentEditorModel()
  const [isApplyingInlineBuildDraft, setIsApplyingInlineBuildDraft] = useState(false)
  const {
    saveAgentSoulConfig,
    saveDraft,
    callAgentActions,
    prepareRosterSave,
    hasDraftConflict,
    reloadDraft,
    saveBeforeClose,
  } = useWorkflowInlineAgentConfigureSync({
    resource,
    nodeId,
    composer: composerState,
    syncWorkflowDraft,
    baseConfig: agentSoulConfig,
    currentModel,
    onDraftSaved: (composerState) => {
      const binding = composerState.binding
      if (
        binding?.binding_type !== 'inline_agent' ||
        !binding.agent_id ||
        !binding.current_snapshot_id
      ) {
        return
      }

      onSaved?.(binding)
    },
    readOnly,
    enabled: open && !readOnly && !!agentSoulConfig && !buildDraft.isActive,
  })
  const refreshDebugConversationMutation = useMutation(
    consoleQuery.agent.byAgentId.debugConversation.refresh.post.mutationOptions({
      onSuccess: ({
        debug_conversation_has_messages,
        debug_conversation_id,
        debug_conversation_message_count,
      }) => {
        // The policy updates the agent detail; the node's composer belongs to this editor.
        if (!resource) return

        if (resource.kind === 'snippet') {
          queryClient.setQueryData(
            consoleQuery.snippets.bySnippetId.workflows.draft.nodes.byNodeId.agentComposer.get.queryKey(
              {
                input: {
                  params: {
                    snippet_id: resource.snippetId,
                    node_id: nodeId,
                  },
                },
              },
            ),
            (composerState) =>
              composerState
                ? {
                    ...composerState,
                    debug_conversation_has_messages,
                    debug_conversation_id,
                    debug_conversation_message_count,
                  }
                : composerState,
          )
          return
        }

        if (resource.kind === 'app') {
          queryClient.setQueryData(
            consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.get.queryKey({
              input: {
                params: {
                  app_id: resource.appId,
                  node_id: nodeId,
                },
              },
            }),
            (composerState) =>
              composerState
                ? {
                    ...composerState,
                    debug_conversation_has_messages,
                    debug_conversation_id,
                    debug_conversation_message_count,
                  }
                : composerState,
          )
        }
      },
    }),
  )
  const {
    mutateAsync: refreshDebugConversationRequestAsync,
    isPending: isRefreshingBuildConversation,
  } = refreshDebugConversationMutation
  const refreshDebugConversationAsync = useCallback(
    () => refreshDebugConversationRequestAsync({ params: { agent_id: agentId } }),
    [agentId, refreshDebugConversationRequestAsync],
  )
  const resetBuildChatState = useCallback(async () => {
    await refreshDebugConversationAsync().catch(() => undefined)
    setCompletedBuildConversationId(null)
    setConversationId({ mode: 'build', conversationId: null })
    setClearPreviewChat(true)
  }, [refreshDebugConversationAsync, setClearPreviewChat, setConversationId])
  const rebaseComposerDraftFromSoulConfig = useCallback(
    (agentSoulConfig?: AgentSoulConfig) => {
      rebaseComposerDraft({
        draft: agentSoulConfigToFormState(agentSoulConfig),
      })
    },
    [rebaseComposerDraft],
  )
  const sessionController = useAgentConfigureSessionController({
    buildDraftAgentSoulConfig: buildDraft.buildDraftAgentSoulConfig,
    hasActiveBuildDraft: buildDraft.hasActiveBuildDraft,
    isBuildDraftActive: buildDraft.isActive,
    mode: rightPanelMode,
    normalAgentSoulConfig: agentSoulConfig,
    onModeChange: setRightPanelMode,
  })
  const {
    buildCallbackGeneration,
    buildDraftActionsDisabled,
    changeMode,
    confirmSwitchToPreview: confirmSessionSwitchToPreview,
    finishBuildAction,
    isConfirmingSwitchToPreview,
    isBuildCallbackCurrent,
    resetBuildSession: resetSessionController,
    runBuildPreparation,
    switchToPreviewConfirmDialog,
    waitForPendingPreviewDraftSave,
  } = sessionController
  const resetBuildSession = useCallback(
    () => resetSessionController(resetBuildChatState),
    [resetBuildChatState, resetSessionController],
  )
  const { cancelBuildDraftRefresh, refreshBuildDraftAfterBuildChat } = useAgentBuildDraftRefresh({
    refetchBuildDraft: buildDraft.refetch,
    rebaseComposerDraft: rebaseComposerDraftFromSoulConfig,
  })
  const buildDraftQueryOptions = consoleQuery.agent.byAgentId.buildDraft.get.queryOptions({
    input: {
      params: {
        agent_id: agentId,
      },
    },
  })
  const { mutateAsync: saveBuildDraft } = useMutation(
    consoleQuery.agent.byAgentId.buildDraft.put.mutationOptions(),
  )
  const { mutateAsync: discardBuildDraft, isPending: isDiscardingBuildDraft } = useMutation(
    consoleQuery.agent.byAgentId.buildDraft.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const getInlineAgentSoulDraft = useCallback(
    () =>
      formStateToAgentSoulConfig({
        baseConfig: agentSoulConfig,
        formState: jotaiStore.get(agentComposerDraftAtom),
        currentModel,
      }),
    [agentSoulConfig, currentModel, jotaiStore],
  )
  const prepareInlineBuildDraftBeforeRun = useCallback(async () => {
    await waitForPendingPreviewDraftSave()
    cancelBuildDraftRefresh()
    const configSnapshot = getInlineAgentSoulDraft()
    const savedComposerState = await saveDraft()
    const preparedAgentSoulConfig = savedComposerState?.agent_soul ?? configSnapshot
    const buildDraftState = await saveBuildDraft({
      params: {
        agent_id: agentId,
      },
      body: {
        variant: 'agent_app',
        save_strategy: 'save_to_current_version',
        agent_soul: preparedAgentSoulConfig,
      },
    })
    const savedBuildAgentSoulConfig = buildDraftState.agent_soul ?? preparedAgentSoulConfig
    rebaseComposerDraftFromSoulConfig(savedBuildAgentSoulConfig)
    setBuildDraftSoulSourceOverride('build-draft')
    return savedBuildAgentSoulConfig
  }, [
    agentId,
    cancelBuildDraftRefresh,
    getInlineAgentSoulDraft,
    rebaseComposerDraftFromSoulConfig,
    saveBuildDraft,
    saveDraft,
    setBuildDraftSoulSourceOverride,
    waitForPendingPreviewDraftSave,
  ])
  const binding = composerState?.binding
  const canEditInline =
    open &&
    !readOnly &&
    !composerState?.soul_lock.locked &&
    binding?.binding_type === 'inline_agent' &&
    binding.agent_id === agentId
  const buildOwner =
    canEditInline && resource
      ? `${resource.kind}:${getEditorResourceId(resource)}:${nodeId}:${binding.id}:${agentId}`
      : undefined
  const buildSessionRef = useRef<symbol | null>(null)
  // A late Build response belongs only to the editable session that started it.
  useLayoutEffect(() => {
    buildSessionRef.current = buildOwner ? Symbol(buildOwner) : null
    return () => {
      buildSessionRef.current = null
    }
  }, [buildOwner])

  const [discardAndClose, setDiscardAndClose] = useState<() => void>()
  const savingOnCloseRef = useRef(false)
  useImperativeHandle(
    closeGuardRef,
    () => (close) => {
      if (hasDraftConflict) {
        setDiscardAndClose(() => close)
        return false
      }
      if (!canEditInline || buildDraft.isActive || !jotaiStore.get(isAgentComposerDirtyAtom))
        return true
      if (savingOnCloseRef.current) return false
      const session = buildSessionRef.current
      savingOnCloseRef.current = true
      void saveBeforeClose()
        .then((result) => {
          if (session !== buildSessionRef.current) return
          if (result === 'close') close()
          if (result === 'confirm-discard') setDiscardAndClose(() => close)
        })
        .finally(() => {
          savingOnCloseRef.current = false
        })
      return false
    },
    [buildDraft.isActive, canEditInline, hasDraftConflict, jotaiStore, saveBeforeClose],
  )

  const validateInlineTools = (snapshot: AgentSoulConfig) => {
    const body = {
      variant: 'workflow' as const,
      save_strategy: 'node_job_only' as const,
      agent_soul: snapshot,
    }
    if (resource?.kind === 'snippet')
      return consoleClient.snippets.bySnippetId.workflows.draft.nodes.byNodeId.agentComposer.validate.post(
        {
          params: { snippet_id: resource.snippetId, node_id: nodeId },
          body,
        },
      )
    if (!appId) throw new Error('No workflow selected.')
    return consoleClient.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.validate.post({
      params: { app_id: appId, node_id: nodeId },
      body,
    })
  }
  const applyInlineBuildDraft = async () => {
    const session = buildSessionRef.current
    if (!session) return
    const isCurrent = () => buildSessionRef.current === session
    cancelBuildDraftRefresh()
    setIsApplyingInlineBuildDraft(true)
    try {
      const latestBuildDraft = await buildDraft.refetch()
      const agentSoulConfig = latestBuildDraft.data?.agent_soul
      if (!isCurrent() || latestBuildDraft.isError || !agentSoulConfig) return

      const toolsValid = await preflight(agentSoulConfigToFormState(agentSoulConfig), () =>
        validateInlineTools(agentSoulConfig),
      )
      if (!isCurrent() || !toolsValid) return

      const savedComposerState = await saveAgentSoulConfig(agentSoulConfig, isCurrent)
      if (!savedComposerState || !isCurrent()) return
      await discardBuildDraft({
        params: {
          agent_id: agentId,
        },
      })
      if (!isCurrent()) return
      await resetBuildSession().catch(() => undefined)
      if (!isCurrent()) return
      setBuildDraftSoulSourceOverride('draft')
      queryClient.removeQueries({
        queryKey: buildDraftQueryOptions.queryKey,
      })
      rebaseComposerDraftFromSoulConfig(savedComposerState.agent_soul)
      toast.success(t(($) => $['api.actionSuccess']))
    } catch (error) {
      if (!isCurrent()) return
      toast.error(getErrorMessage(error) ?? t(($) => $['api.actionFailed']))
    } finally {
      setIsApplyingInlineBuildDraft(false)
    }
  }
  const discardInlineBuildDraft = useCallback(async () => {
    cancelBuildDraftRefresh()
    try {
      await discardBuildDraft({
        params: {
          agent_id: agentId,
        },
      })
      await resetBuildSession().catch(() => undefined)
      setBuildDraftSoulSourceOverride('draft')
      queryClient.removeQueries({
        queryKey: buildDraftQueryOptions.queryKey,
      })
      rebaseComposerDraftFromSoulConfig(agentSoulConfig)
      toast.success(t(($) => $['api.actionSuccess']))
      return true
    } catch (error) {
      toast.error(getErrorMessage(error) ?? t(($) => $['api.actionFailed']))
      return false
    }
  }, [
    agentId,
    agentSoulConfig,
    buildDraftQueryOptions.queryKey,
    cancelBuildDraftRefresh,
    discardBuildDraft,
    queryClient,
    rebaseComposerDraftFromSoulConfig,
    resetBuildSession,
    setBuildDraftSoulSourceOverride,
    t,
  ])
  const stopBuildChat = useCallback(() => {
    rightPanelChatControllerRef.current?.stop()
  }, [])
  const changeRightPanelMode = useCallback(
    (nextMode: typeof rightPanelMode) =>
      changeMode(nextMode, {
        discardBuildDraft: discardInlineBuildDraft,
        rebaseComposerDraft: rebaseComposerDraftFromSoulConfig,
        savePreviewDraft: saveDraft,
        stopBuildChat,
      }),
    [
      changeMode,
      discardInlineBuildDraft,
      rebaseComposerDraftFromSoulConfig,
      saveDraft,
      stopBuildChat,
    ],
  )
  const confirmSwitchToPreview = useCallback(
    () => confirmSessionSwitchToPreview(discardInlineBuildDraft, stopBuildChat),
    [confirmSessionSwitchToPreview, discardInlineBuildDraft, stopBuildChat],
  )
  const canEditCallAgents =
    canEditInline && !hasDraftConflict && !buildDraft.isActive && !buildDraftActionsDisabled
  const hasRestartCurrentChatTarget =
    rightPanelMode === 'build'
      ? (inlineComposerState?.debug_conversation_has_messages ?? false) || buildDraft.isActive
      : !!conversationIds.preview
  const isRestartCurrentChatDisabled =
    !hasRestartCurrentChatTarget ||
    buildDraftActionsDisabled ||
    isApplyingInlineBuildDraft ||
    isDiscardingBuildDraft ||
    isRefreshingBuildConversation
  const buildConversationHasAgentResponse =
    !!conversationIds.build &&
    (conversationIds.build === completedBuildConversationId ||
      (conversationIds.build === inlineComposerState?.debug_conversation_id &&
        (inlineComposerState?.debug_conversation_has_messages ?? false)))
  const showWorkingDirectoryAction =
    rightPanelMode === 'build' && !!buildDraft.id && buildConversationHasAgentResponse
  const restartCurrentChat = () => {
    if (isRestartCurrentChatDisabled) return

    if (rightPanelMode === 'build' && buildDraft.isActive) {
      void discardInlineBuildDraft()
      return
    }

    if (rightPanelMode === 'build') void refreshDebugConversationAsync().catch(() => undefined)
    resetConversation(rightPanelMode)
    setClearPreviewChat(true)
  }

  const handleConversationComplete = (
    mode: 'build' | 'preview',
    completedConversationId: string,
  ) => {
    if (mode !== 'build' || !isBuildCallbackCurrent(buildCallbackGeneration)) return

    setCompletedBuildConversationId(completedConversationId)
    invalidateAgentWorkingDirectoryFiles({
      conversationId: completedConversationId,
      queryClient,
    })
    refreshBuildDraftAfterBuildChat(() => finishBuildAction(buildCallbackGeneration))
  }
  const handleConversationIdChange = (mode: 'build' | 'preview', conversationId: string) => {
    if (mode === 'build' && !isBuildCallbackCurrent(buildCallbackGeneration)) return
    setConversationId({ mode, conversationId })
  }
  const saveDraftBeforeChatRun =
    rightPanelMode === 'build'
      ? async () => {
          const preparedBuildDraft = await runBuildPreparation({
            generation: buildCallbackGeneration,
            markBuildChatStarted: true,
            prepare: prepareInlineBuildDraftBeforeRun,
          })
          trackAgentBuildModeRun(agentScope)
          return preparedBuildDraft
        }
      : async () => {
          const draft = jotaiStore.get(agentComposerDraftAtom)
          const snapshot = getInlineAgentSoulDraft()
          await saveDraft()
          const valid = await preflight(draft, () => validateInlineTools(snapshot))
          if (!valid || jotaiStore.get(agentComposerDraftAtom) !== draft)
            throw new Error('Agent tool validation failed or the draft changed.')
          trackAgentPreviewModeRun(agentScope)
        }
  const handleSendInterrupted = () => {
    finishBuildAction(buildCallbackGeneration)
  }

  return (
    <>
      <section className="flex h-full min-w-0 flex-1 gap-1 overflow-hidden rounded-[inherit] bg-background-body p-1">
        <AgentConfigurationPanel
          agentId={agentId}
          appId={appId}
          nodeId={nodeId}
          agentName={composerState?.agent?.name}
          currentModel={currentModel}
          callAgents={
            appId
              ? {
                  candidates: agentSoulConfig.call_agents ?? [],
                  allowTemporaryAgents: agentSoulConfig.allow_temporary_agents,
                  canReadReferences: open,
                  ...(canEditCallAgents ? callAgentActions : {}),
                }
              : undefined
          }
          readOnly={readOnly || buildDraft.isActive}
          isBuildDraftActive={buildDraft.isActive}
          buildDraftChangedKeys={buildDraft.changedKeys}
          showPublishBar={false}
          bottomAction={
            hasDraftConflict ? (
              <AgentDraftConflict onReload={reloadDraft} />
            ) : !readOnly && buildDraft.isActive ? (
              <AgentBuildDraftBar
                changeSummary={buildDraft.changeSummary}
                changesCount={buildDraft.changesCount}
                disabled={buildDraftActionsDisabled}
                isApplying={isApplyingInlineBuildDraft}
                isDiscarding={isDiscardingBuildDraft}
                onApply={() => {
                  void applyInlineBuildDraft()
                }}
                onDiscard={() => {
                  void discardInlineBuildDraft()
                }}
              />
            ) : undefined
          }
          headerAction={
            !readOnly && onSaveInlineToRoster ? (
              <WorkflowInlineAgentConfigureMoreAction
                disabled={hasDraftConflict || buildDraft.isActive || buildDraftActionsDisabled}
                onSaveInlineToRoster={() => {
                  void prepareRosterSave()
                    .then((state) => {
                      if (state) onSaveInlineToRoster(state.config_revision)
                    })
                    .catch(() => undefined)
                }}
              />
            ) : undefined
          }
          className={
            readOnly ? 'min-w-0 flex-1' : 'max-w-140 min-w-0 flex-[0_0_min(41.08280255%,560px)]'
          }
          onSelectModel={setConfigureModel}
        />
        {!readOnly && (
          <AgentConfigurePreviewSurface className="min-w-0 flex-1">
            <AgentBuildPanelBackground visible={rightPanelMode === 'build'} />
            <AgentPreviewHeader
              mode={rightPanelMode}
              previewEnabled={previewEnabled}
              onModeChange={changeRightPanelMode}
              onOpenWorkingDirectory={() => {
                if (!buildDraft.id) return
                workingDirectoryDialog.openWithPayload({
                  type: 'agent',
                  agentId,
                  callerType: 'build_draft',
                  callerId: buildDraft.id,
                })
              }}
              onRefresh={restartCurrentChat}
              refreshDisabled={isRestartCurrentChatDisabled}
              showWorkingDirectoryAction={showWorkingDirectoryAction}
            />
            <AgentConfigurePreviewBody>
              <AgentConfigureRightPanelChat
                agentId={agentId}
                answerActionPosition="below"
                agentName={composerState?.agent?.name}
                agentSoulConfig={buildDraft.agentSoulConfig}
                clearChatList={clearPreviewChat}
                controllerRef={rightPanelChatControllerRef}
                conversationIds={conversationIds}
                mode={rightPanelMode}
                onClearChatListChange={setClearPreviewChat}
                onConversationComplete={handleConversationComplete}
                onConversationIdChange={handleConversationIdChange}
                onSaveDraftBeforeRun={saveDraftBeforeChatRun}
                onSendInterrupted={handleSendInterrupted}
              />
            </AgentConfigurePreviewBody>
          </AgentConfigurePreviewSurface>
        )}
      </section>
      <AgentDraftDiscardDialog
        hasDraftConflict={hasDraftConflict}
        discardAndClose={discardAndClose}
        onStay={() => setDiscardAndClose(undefined)}
      />
      <Dialog handle={workingDirectoryDialog}>
        {({ payload }) => <AgentWorkingDirectoryDialogContent source={payload} />}
      </Dialog>
      <AlertDialog
        handle={switchToPreviewConfirmDialog}
        onOpenChange={(open, details) => {
          if (!open && details.reason !== 'imperative-action' && isConfirmingSwitchToPreview)
            details.cancel()
        }}
      >
        <ClearSessionConfirmDialogContent
          isConfirming={isConfirmingSwitchToPreview}
          title={tAgent(($) => $['agentDetail.configure.switchToPreviewConfirm.title'])}
          onConfirm={() => {
            void confirmSwitchToPreview()
          }}
        />
      </AlertDialog>
    </>
  )
}

function WorkflowInlineAgentConfigureMoreAction({
  disabled,
  onSaveInlineToRoster,
}: {
  disabled: boolean
  onSaveInlineToRoster: () => void
}) {
  const { t } = useTranslation(['common', 'agentRoster'])
  const canCreateAgents = useCanCreateAgents()

  if (!canCreateAgents) return null

  return (
    <Menu modal={false}>
      <MenuTrigger
        render={
          <IconButton aria-label={t(($) => $['operation.more'])}>
            <span aria-hidden className="i-ri-more-fill size-4" />
          </IconButton>
        }
      />
      <MenuContent align="end" className="min-w-44">
        <MenuItem
          disabled={disabled}
          className="gap-2 whitespace-nowrap"
          onClick={onSaveInlineToRoster}
        >
          <span
            aria-hidden
            className="i-ri-inbox-archive-line size-4 shrink-0 text-text-tertiary"
          />
          <span>{t(($) => $['roster.saveToRoster'], { ns: 'agentRoster' })}</span>
        </MenuItem>
      </MenuContent>
    </Menu>
  )
}

function AgentEditorLoading() {
  return (
    <div className="flex h-full min-h-80 items-center justify-center bg-components-panel-bg">
      <LoadingPlaceholder className="h-full" />
    </div>
  )
}
