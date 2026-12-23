import type {
  AgentComposerBindingResponse,
  DeclaredOutputConfig,
  WorkflowAgentComposerResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { AgentRosterNodeData } from '../../block-selector/types'
import type { NodePanelProps } from '../../types'
import type { AgentV2NodeType } from './types'
import type { AgentOutputEditTarget } from '@/app/components/base/prompt-editor/plugins/agent-output-block/edit-popover-context'
import type { ExternalAgentWorkflowPreviewAgent } from '@/features/agent-v2/external-agent/workflow-preview/types'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle, Dialog } from '@langgenius/dify-ui/dialog'
import { createPopoverHandle, Popover } from '@langgenius/dify-ui/popover'
import { useRefWithInit } from '@langgenius/dify-ui/use-ref-with-init'
import { useMutation, useQuery } from '@tanstack/react-query'
import { produce } from 'immer'
import { useAtomValue } from 'jotai'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { InheritedTracingSummary } from '@/app/components/app/tracing/inherited-tracing-summary'
import {
  extractAgentOutputNames,
  replaceAgentOutputName,
} from '@/app/components/base/prompt-editor/plugins/agent-output-block/utils'
import { editorResourceAtom, isChatflowAtom } from '@/app/components/workflow/editor-resource/state'
import { useEdgesInteractions } from '@/app/components/workflow/hooks/use-edges-interactions'
import { useNodesReadOnly, useWorkflow } from '@/app/components/workflow/hooks/use-workflow'
import { useStore } from '@/app/components/workflow/store/workflow'
import { AgentRosterConfigurationPanel } from '@/features/agent-v2/agent-editor/roster-panel'
import { WorkflowInlineAgentEditor } from '@/features/agent-v2/agent-editor/workflow-panel'
import { createExternalAgentWorkflowPreviewData } from '@/features/agent-v2/external-agent/workflow-preview/defaults'
import {
  getQuotaLockedConsoleResourceDetails,
  isQuotaLockedConsoleResource,
} from '@/features/subscription-downgrade/locked-resource-error'
import { consoleQuery } from '@/service/console'
import { useNodeDataUpdate } from '../../hooks/use-node-data-update'
import useNodeCrud from '../_base/hooks/use-node-crud'
import { AgentOutputRoutes } from './components/agent-output-routes'
import { AgentOutputVariables } from './components/agent-output-variables'
import { TaskOutputEditorContent } from './components/agent-output-variables/task-output-editor'
import { AgentRosterDetailDialogContent } from './components/agent-roster-detail-dialog'
import { AgentRosterField } from './components/agent-roster-field'
import { AgentSessionContinuityField } from './components/agent-session-continuity-field'
import { AgentTaskField } from './components/agent-task-field'
import { InlineAgentConfigureDialogContent } from './components/inline-agent-configure-dialog'
import { WorkflowAgentMetadataFilter } from './components/knowledge-metadata-filter'
import { SaveInlineAgentToRosterDialog } from './components/save-inline-agent-to-roster-dialog'
import {
  useAgentRosterDetail,
  useCreateInlineAgentBinding,
  useRosterAgentError,
  useWorkflowInlineAgentDetail,
} from './hooks'
import {
  AGENT_V2_RESERVED_OUTPUT_NAMES,
  getAgentV2CustomDeclaredOutputs,
  getAgentV2DeclaredOutputs,
  normalizeAgentV2DeclaredOutputs,
} from './output-variables'
import { hasValidInlineAgentBinding } from './types'

export function AgentV2Panel({ id, data }: NodePanelProps<AgentV2NodeType>) {
  const { t } = useTranslation(['workflowAgent', 'agentRoster'])
  const { inputs, setInputs } = useNodeCrud<AgentV2NodeType>(id, data)
  const { data: textVariableCharacterLimit } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: (features) => {
        const limit = features.workflow_agent_text_variable_character_limit
        return Number.isInteger(limit) && limit > 0 ? limit : undefined
      },
    }),
  )
  const inputsRef = useRef(inputs)
  const promptOutputNamesRef = useRefWithInit(extractAgentOutputNames, inputs.agent_task || '')
  const [isRosterAgentPanelOpen, setIsRosterAgentPanelOpen] = useState(false)
  const [rosterSave, setRosterSave] = useState<{ agentId: string; revision?: string }>()
  const [isOutputVariablesCollapsed, setIsOutputVariablesCollapsed] = useState(true)
  const { handleNodeDataUpdate, handleNodeDataUpdateWithSyncDraft } = useNodeDataUpdate()
  const { removeBranchEdges } = useEdgesInteractions()
  const { removeUsedVarInNodes } = useWorkflow()
  const { nodesReadOnly, getNodesReadOnly } = useNodesReadOnly()
  const [rosterDetailDialogHandle] = useState(() => createDialogHandle())
  const [inlineConfigureDialogHandle] = useState(() => createDialogHandle())
  const [outputEditHandle] = useState(() => createPopoverHandle<AgentOutputEditTarget>())
  const openInlineAgentPanelNodeId = useStore((state) => state.openInlineAgentPanelNodeId)
  const setOpenInlineAgentPanelNodeId = useStore((state) => state.setOpenInlineAgentPanelNodeId)
  const resource = useAtomValue(editorResourceAtom)
  const isChatflow = useAtomValue(isChatflowAtom)
  const drawerPortalContainerRef = useRef<HTMLDivElement>(null)
  const [localDeclaredOutputs, setLocalDeclaredOutputs] = useState<DeclaredOutputConfig[] | null>(
    null,
  )
  const declaredOutputs = useMemo(
    () =>
      normalizeAgentV2DeclaredOutputs(
        localDeclaredOutputs ?? inputs.agent_declared_outputs ?? [],
        inputs.agent_output_routes,
      ),
    [localDeclaredOutputs, inputs.agent_declared_outputs, inputs.agent_output_routes],
  )
  const rosterAgentId =
    inputs.agent_binding?.binding_type === 'roster_agent'
      ? inputs.agent_binding.agent_id
      : undefined
  const sourceInlineAgentId =
    inputs.agent_binding?.binding_type === 'inline_agent'
      ? inputs.agent_binding.agent_id
      : undefined
  const isInlineAgentReady = hasValidInlineAgentBinding(inputs)
  const isInlineAgentPending =
    inputs.agent_binding?.binding_type === 'inline_agent' && !isInlineAgentReady
  const isInlineAgent = isInlineAgentReady || isInlineAgentPending
  const taskReadOnly = nodesReadOnly || isInlineAgentPending
  const rosterAgentQuery = useAgentRosterDetail(rosterAgentId)
  const rosterAgentDetailError = rosterAgentQuery.error
  const planDisabledRosterAgent =
    rosterAgentId &&
    isQuotaLockedConsoleResource(rosterAgentDetailError) &&
    rosterAgentDetailError.code === 'agent_disabled'
      ? (getQuotaLockedConsoleResourceDetails(
          rosterAgentDetailError,
          'agent_disabled',
          rosterAgentId,
        ) ??
        rosterAgentQuery.data ?? { name: inputs.title })
      : undefined
  const inlineAgentQuery = useWorkflowInlineAgentDetail(id, sourceInlineAgentId, {
    pollUntilReady: isInlineAgentReady,
  })
  const { createInlineAgentBinding, isCreatingInlineAgent } = useCreateInlineAgentBinding()
  const inlineAgent = inlineAgentQuery.data?.agent
  const inlineAgentBinding = inlineAgentQuery.data?.binding
  const inlineAgentId =
    inlineAgentBinding?.binding_type === 'inline_agent' && inlineAgentBinding.agent_id
      ? inlineAgentBinding.agent_id
      : sourceInlineAgentId
  const isInlineAgentCreated = isInlineAgentReady && !!inlineAgent
  const isInlineAgentLoadError = isInlineAgentReady && inlineAgentQuery.isError
  const isInlineAgentWaitingForCreation =
    isInlineAgentReady && !isInlineAgentCreated && !isInlineAgentLoadError
  const isInlineAgentPanelOpen =
    (isInlineAgentCreated || isInlineAgentPending) && openInlineAgentPanelNodeId === id
  const { isPending: isAppCopyingFromRoster, mutate: copyFromRosterApp } = useMutation(
    consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.copyFromRoster.post.mutationOptions(),
  )
  const { isPending: isSnippetCopyingFromRoster, mutate: copyFromRosterSnippet } = useMutation(
    consoleQuery.snippets.bySnippetId.workflows.draft.nodes.byNodeId.agentComposer.copyFromRoster.post.mutationOptions(),
  )
  const isCopyingFromRoster = isAppCopyingFromRoster || isSnippetCopyingFromRoster
  const isInlineAgentLoading = isInlineAgentPending || isInlineAgentWaitingForCreation
  const isAgentBindingPending =
    isInlineAgentPending || isInlineAgentWaitingForCreation || isCreatingInlineAgent
  const canStartFromScratch = inputs.agent_binding?.binding_type !== 'inline_agent'
  const inlineAgentResource =
    resource.kind === 'app' || resource.kind === 'snippet' ? resource : null
  const canSaveInlineToRoster =
    !nodesReadOnly && isInlineAgentReady && !!inlineAgent && !!inlineAgentResource
  const inlineComposerStateForPanel = inlineAgentQuery.data
  const rosterError = useRosterAgentError(rosterAgentQuery.error)
  const rosterAgent = rosterError ? undefined : rosterAgentQuery.data
  const failedDetailQuery = isInlineAgentLoadError
    ? inlineAgentQuery
    : rosterError && !planDisabledRosterAgent
      ? rosterAgentQuery
      : undefined
  const inlineAgentName =
    inlineAgent?.name || t(($) => $['nodes.agent.roster.inlineSetup.name'], { ns: 'workflowAgent' })
  const isRosterDetailOpen =
    isRosterAgentPanelOpen && !isInlineAgent && !planDisabledRosterAgent && !!rosterAgent
  const isInlineDialogOpen = isInlineAgentPanelOpen

  useEffect(() => {
    inputsRef.current = inputs
    promptOutputNamesRef.current = extractAgentOutputNames(inputs.agent_task || '')
  }, [inputs, promptOutputNamesRef])

  useEffect(() => {
    if (!inputs._openInlineAgentPanel || !isInlineAgentReady) return

    setOpenInlineAgentPanelNodeId(id)
    handleNodeDataUpdate({
      id,
      data: {
        _openInlineAgentPanel: false,
      },
    })
  }, [
    handleNodeDataUpdate,
    id,
    inputs._openInlineAgentPanel,
    isInlineAgentReady,
    setOpenInlineAgentPanelNodeId,
  ])

  const handleTaskChange = useCallback(
    (value: string) => {
      const currentPromptOutputNames = extractAgentOutputNames(value)
      const removedPromptOutputNames = [...promptOutputNamesRef.current].filter(
        (name) => !currentPromptOutputNames.has(name),
      )
      const addedPromptOutputNames = [...currentPromptOutputNames].filter(
        (name) => !promptOutputNamesRef.current.has(name),
      )
      const newInputs = produce(inputsRef.current, (draft) => {
        draft.agent_task = value
        if (removedPromptOutputNames.length) {
          const currentDeclaredOutputs = getAgentV2CustomDeclaredOutputs(
            draft.agent_declared_outputs ?? [],
          )
          if (
            removedPromptOutputNames.length === 1 &&
            addedPromptOutputNames.length === 1 &&
            !AGENT_V2_RESERVED_OUTPUT_NAMES.has(removedPromptOutputNames[0]!) &&
            !AGENT_V2_RESERVED_OUTPUT_NAMES.has(addedPromptOutputNames[0]!)
          ) {
            const oldName = removedPromptOutputNames[0]!
            const nextName = addedPromptOutputNames[0]!
            draft.agent_declared_outputs = currentDeclaredOutputs.map((output) =>
              output.name === oldName ? { ...output, name: nextName } : output,
            )
          } else {
            const removedNameSet = new Set(removedPromptOutputNames)
            draft.agent_declared_outputs = currentDeclaredOutputs.filter(
              (output) => !removedNameSet.has(output.name),
            )
          }
        }
      })
      inputsRef.current = newInputs
      promptOutputNamesRef.current = currentPromptOutputNames
      if (removedPromptOutputNames.length)
        setLocalDeclaredOutputs(getAgentV2DeclaredOutputs(newInputs))
      setInputs(newInputs)
    },
    [setInputs, promptOutputNamesRef],
  )

  const handleRosterChange = useCallback(
    (agent: AgentRosterNodeData) => {
      setOpenInlineAgentPanelNodeId(undefined)
      const newInputs = produce(inputs, (draft) => {
        delete (draft as AgentV2NodeType & { agent_roster?: unknown }).agent_roster
        draft.agent_binding = {
          binding_type: 'roster_agent',
          agent_id: agent.id,
        }
      })
      handleNodeDataUpdateWithSyncDraft(
        {
          id,
          data: newInputs,
        },
        {
          sync: true,
          notRefreshWhenSyncError: true,
        },
      )
    },
    [handleNodeDataUpdateWithSyncDraft, id, inputs, setOpenInlineAgentPanelNodeId],
  )

  const handleExternalChange = useCallback(
    (agent: ExternalAgentWorkflowPreviewAgent) => {
      if (resource.kind !== 'app') return
      setIsRosterAgentPanelOpen(false)
      setOpenInlineAgentPanelNodeId(undefined)
      const current = inputsRef.current
      const external = createExternalAgentWorkflowPreviewData(agent)
      if (current.agent_output_routes?.enabled) {
        removeUsedVarInNodes([id, 'switch'])
        removeBranchEdges(id, current.agent_output_routes.routes?.map((route) => route.id) ?? [])
      }
      handleNodeDataUpdateWithSyncDraft(
        {
          id,
          data: {
            ...external,
            agent_task: current.agent_task ?? '',
            agent_output_routes: undefined,
            _targetBranches: [],
            default_value: undefined,
            retry_config: undefined,
            agent_roster: undefined,
            _openInlineAgentPanel: undefined,
            _singleRunningStatus: undefined,
            _isSingleRun: undefined,
          },
        },
        { sync: true, notRefreshWhenSyncError: true },
      )
    },
    [
      handleNodeDataUpdateWithSyncDraft,
      id,
      removeBranchEdges,
      removeUsedVarInNodes,
      resource,
      setOpenInlineAgentPanelNodeId,
    ],
  )

  const handleRosterCopySuccess = useCallback(
    (composerState: WorkflowAgentComposerResponse) => {
      const binding = composerState.binding
      if (
        binding?.binding_type !== 'inline_agent' ||
        !binding.agent_id ||
        !binding.current_snapshot_id
      ) {
        return
      }

      setIsRosterAgentPanelOpen(false)
      setOpenInlineAgentPanelNodeId(id)

      const newInputs = produce(inputsRef.current, (draft) => {
        delete (draft as AgentV2NodeType & { agent_roster?: unknown }).agent_roster
        draft.agent_binding = {
          binding_type: 'inline_agent',
          agent_id: binding.agent_id,
          current_snapshot_id: binding.current_snapshot_id,
        }
        draft._openInlineAgentPanel = true
      })
      inputsRef.current = newInputs
      handleNodeDataUpdateWithSyncDraft(
        {
          id,
          data: newInputs,
        },
        {
          sync: true,
          notRefreshWhenSyncError: true,
        },
      )
    },
    [handleNodeDataUpdateWithSyncDraft, id, setOpenInlineAgentPanelNodeId],
  )

  const handleMakeRosterCopy = useCallback(() => {
    if (!rosterAgentId || isCopyingFromRoster) return

    const body = {
      source_agent_id: rosterAgentId,
    }
    const options = {
      onSuccess: handleRosterCopySuccess,
    }

    if (resource.kind === 'snippet') {
      copyFromRosterSnippet(
        {
          params: {
            snippet_id: resource.snippetId,
            node_id: id,
          },
          body,
        },
        options,
      )
      return
    }

    if (resource.kind === 'app') {
      copyFromRosterApp(
        {
          params: {
            app_id: resource.appId,
            node_id: id,
          },
          body,
        },
        options,
      )
    }
  }, [
    resource,
    copyFromRosterApp,
    copyFromRosterSnippet,
    handleRosterCopySuccess,
    id,
    isCopyingFromRoster,
    rosterAgentId,
  ])

  const handleSaveInlineToRosterOpen = useCallback(
    (revision?: string) => {
      if (getNodesReadOnly() || !inlineAgentId) return
      // Keep the revision the editor reviewed, even if a background read lands mid-form.
      setRosterSave({ agentId: inlineAgentId, revision })
    },
    [getNodesReadOnly, inlineAgentId],
  )

  const handleInlineSavedToRoster = useCallback(
    (agentId: string) => {
      setOpenInlineAgentPanelNodeId(undefined)
      setIsRosterAgentPanelOpen(true)

      const newInputs = produce(inputsRef.current, (draft) => {
        delete (draft as AgentV2NodeType & { agent_roster?: unknown }).agent_roster
        delete draft._openInlineAgentPanel
        draft.agent_binding = {
          binding_type: 'roster_agent',
          agent_id: agentId,
        }
      })
      inputsRef.current = newInputs
      handleNodeDataUpdateWithSyncDraft(
        {
          id,
          data: newInputs,
        },
        {
          sync: true,
          notRefreshWhenSyncError: true,
        },
      )
    },
    [handleNodeDataUpdateWithSyncDraft, id, setOpenInlineAgentPanelNodeId],
  )

  const handleInlineAgentBindingCreated = useCallback(
    (binding: { agent_id: string; binding_type: 'inline_agent'; current_snapshot_id: string }) => {
      const newInputs = produce(inputsRef.current, (draft) => {
        delete (draft as AgentV2NodeType & { agent_roster?: unknown }).agent_roster
        draft.agent_binding = binding
        draft._openInlineAgentPanel = true
      })
      inputsRef.current = newInputs
      handleNodeDataUpdateWithSyncDraft(
        {
          id,
          data: newInputs,
        },
        {
          sync: true,
          notRefreshWhenSyncError: true,
        },
      )
    },
    [handleNodeDataUpdateWithSyncDraft, id],
  )

  const handleInlineAgentSaved = useCallback(
    (binding: AgentComposerBindingResponse) => {
      if (
        binding.binding_type !== 'inline_agent' ||
        !binding.agent_id ||
        !binding.current_snapshot_id
      ) {
        return
      }

      const newInputs = produce(inputsRef.current, (draft) => {
        delete (draft as AgentV2NodeType & { agent_roster?: unknown }).agent_roster
        delete draft._openInlineAgentPanel
        draft.agent_binding = {
          binding_type: 'inline_agent',
          agent_id: binding.agent_id,
          current_snapshot_id: binding.current_snapshot_id,
        }
      })
      inputsRef.current = newInputs
      handleNodeDataUpdateWithSyncDraft(
        {
          id,
          data: newInputs,
        },
        {
          sync: true,
          notRefreshWhenSyncError: true,
        },
      )
    },
    [handleNodeDataUpdateWithSyncDraft, id],
  )

  const handleStartFromScratch = useCallback(() => {
    setIsRosterAgentPanelOpen(false)
    setOpenInlineAgentPanelNodeId(id)

    const pendingInputs = produce(inputsRef.current, (draft) => {
      delete (draft as AgentV2NodeType & { agent_roster?: unknown }).agent_roster
      draft.agent_binding = {
        binding_type: 'inline_agent',
      }
      draft._openInlineAgentPanel = true
    })
    inputsRef.current = pendingInputs
    handleNodeDataUpdateWithSyncDraft(
      {
        id,
        data: pendingInputs,
      },
      {
        sync: true,
        notRefreshWhenSyncError: true,
      },
    )

    createInlineAgentBinding(id, {
      onSuccess: handleInlineAgentBindingCreated,
    })
  }, [
    createInlineAgentBinding,
    handleInlineAgentBindingCreated,
    handleNodeDataUpdateWithSyncDraft,
    id,
    setOpenInlineAgentPanelNodeId,
  ])

  const handleInlineAgentPanelOpenChange = useCallback(
    (open: boolean) => {
      if (open && isInlineAgentWaitingForCreation) return

      setOpenInlineAgentPanelNodeId(open ? id : undefined)
      if (open && isInlineAgentReady) void inlineAgentQuery.refetch()

      if (open && isInlineAgentPending && !isCreatingInlineAgent && !getNodesReadOnly()) {
        createInlineAgentBinding(id, {
          onSuccess: handleInlineAgentBindingCreated,
        })
      }
    },
    [
      createInlineAgentBinding,
      handleInlineAgentBindingCreated,
      getNodesReadOnly,
      id,
      inlineAgentQuery,
      isCreatingInlineAgent,
      isInlineAgentPending,
      isInlineAgentReady,
      isInlineAgentWaitingForCreation,
      setOpenInlineAgentPanelNodeId,
    ],
  )

  const handleDeclaredOutputsChange = useCallback(
    (outputs: ReturnType<typeof getAgentV2DeclaredOutputs>, agentTask?: string) => {
      setIsOutputVariablesCollapsed(false)
      const previousOutputs = getAgentV2DeclaredOutputs(inputsRef.current)
      let nextAgentTask = agentTask
      let nextOutputs = normalizeAgentV2DeclaredOutputs(
        outputs,
        inputsRef.current.agent_output_routes,
      )
      if (agentTask !== undefined) {
        const nextPromptOutputNames = extractAgentOutputNames(agentTask)
        const removedPromptOutputNames = [...promptOutputNamesRef.current].filter(
          (name) => !nextPromptOutputNames.has(name),
        )
        const addedPromptOutputNames = [...nextPromptOutputNames].filter(
          (name) => !promptOutputNamesRef.current.has(name),
        )

        if (
          removedPromptOutputNames.length === 1 &&
          addedPromptOutputNames.length === 1 &&
          !AGENT_V2_RESERVED_OUTPUT_NAMES.has(removedPromptOutputNames[0]!) &&
          !AGENT_V2_RESERVED_OUTPUT_NAMES.has(addedPromptOutputNames[0]!)
        ) {
          const oldName = removedPromptOutputNames[0]!
          const nextName = addedPromptOutputNames[0]!
          const oldOutputIndex = previousOutputs.findIndex((output) => output.name === oldName)
          const nextOutput = nextOutputs.find((output) => output.name === nextName)
          if (oldOutputIndex >= 0 && nextOutput) {
            nextOutputs = previousOutputs.map((output, index) =>
              index === oldOutputIndex ? nextOutput : output,
            )
          }
        }
      }
      if (nextAgentTask === undefined && previousOutputs.length === nextOutputs.length) {
        const renamedOutputs = previousOutputs
          .map((previousOutput, index) => ({
            oldName: previousOutput.name,
            nextName: nextOutputs[index]?.name,
          }))
          .filter(({ oldName, nextName }) => nextName && oldName !== nextName)

        if (renamedOutputs.length === 1) {
          const { oldName, nextName } = renamedOutputs[0]!
          const currentAgentTask = inputsRef.current.agent_task || ''
          if (extractAgentOutputNames(currentAgentTask).has(oldName))
            nextAgentTask = replaceAgentOutputName(currentAgentTask, oldName, nextName!)
        }
      }

      const customOutputs = getAgentV2CustomDeclaredOutputs(nextOutputs)
      const newInputs = produce(inputsRef.current, (draft) => {
        draft.agent_declared_outputs = customOutputs
        if (nextAgentTask !== undefined) draft.agent_task = nextAgentTask
      })
      inputsRef.current = newInputs
      setLocalDeclaredOutputs(nextOutputs)
      if (nextAgentTask !== undefined)
        promptOutputNamesRef.current = extractAgentOutputNames(nextAgentTask)
      handleNodeDataUpdateWithSyncDraft(
        {
          id,
          data: newInputs,
        },
        {
          sync: true,
          notRefreshWhenSyncError: true,
        },
      )
    },
    [handleNodeDataUpdateWithSyncDraft, id, promptOutputNamesRef],
  )

  return (
    <div ref={drawerPortalContainerRef} className="relative pt-2">
      <div className="divide-y divide-divider-subtle">
        <AgentRosterField
          agent={!isInlineAgent ? rosterAgent : undefined}
          planDisabledAgent={planDisabledRosterAgent}
          agentId={rosterAgentId ?? inlineAgentId ?? (isInlineAgentPending ? id : undefined)}
          readOnly={nodesReadOnly}
          canOpenPanel={
            !isInlineAgentWaitingForCreation && !(nodesReadOnly && isInlineAgentPending)
          }
          error={
            isInlineAgentLoadError
              ? {
                  kind: 'loadFailed',
                  message: t(($) => $['roster.nodeSelector.createInlineFailed'], {
                    ns: 'agentRoster',
                  }),
                }
              : rosterError
          }
          isInlineSetup={isInlineAgentCreated || isInlineAgentPending}
          isLoading={isInlineAgentLoading}
          isPending={isAgentBindingPending}
          isRetrying={failedDetailQuery?.isFetching}
          panelHandle={isInlineAgent ? inlineConfigureDialogHandle : rosterDetailDialogHandle}
          onChange={handleRosterChange}
          onSelectExternal={resource.kind === 'app' ? handleExternalChange : undefined}
          onRetry={failedDetailQuery ? () => void failedDetailQuery.refetch() : undefined}
          onStartFromScratch={canStartFromScratch ? handleStartFromScratch : undefined}
        />
        <div
          aria-disabled={isInlineAgentPending}
          inert={isInlineAgentPending ? true : undefined}
          className={cn(
            'divide-y divide-divider-subtle',
            isInlineAgentPending && 'pointer-events-none',
          )}
        >
          <AgentTaskField
            id={id}
            value={inputs.agent_task || ''}
            textVariableCharacterLimit={textVariableCharacterLimit}
            outputs={declaredOutputs}
            onChange={handleTaskChange}
            readOnly={taskReadOnly}
            outputEditHandle={taskReadOnly ? undefined : outputEditHandle}
            reservedOutputNames={AGENT_V2_RESERVED_OUTPUT_NAMES}
            onOutputsChange={handleDeclaredOutputsChange}
          />
          {isChatflow && <AgentSessionContinuityField id={id} data={inputs} />}
          <AgentOutputRoutes id={id} data={inputs} />
          <AgentOutputVariables
            disabled={taskReadOnly}
            collapsed={isOutputVariablesCollapsed}
            outputs={declaredOutputs}
            onCollapse={setIsOutputVariablesCollapsed}
            onChange={handleDeclaredOutputsChange}
          />
        </div>
        {resource.kind === 'app' && (
          <InheritedTracingSummary
            resource={{ kind: 'app', appId: resource.appId, mode: resource.mode }}
          />
        )}
      </div>
      <Dialog
        handle={rosterDetailDialogHandle}
        open={isRosterDetailOpen}
        modal={false}
        disablePointerDismissal
        onOpenChange={setIsRosterAgentPanelOpen}
      >
        {!isInlineAgent && rosterAgent && (
          <AgentRosterDetailDialogContent
            agent={rosterAgent}
            container={drawerPortalContainerRef}
            isCopyPending={isCopyingFromRoster}
            onMakeCopy={!nodesReadOnly && rosterAgentId ? handleMakeRosterCopy : undefined}
          >
            <AgentRosterConfigurationPanel
              agentId={rosterAgentId}
              appId={resource.kind === 'app' ? resource.appId : undefined}
              nodeId={id}
              open
            />
          </AgentRosterDetailDialogContent>
        )}
      </Dialog>
      <Dialog
        handle={inlineConfigureDialogHandle}
        open={isInlineDialogOpen}
        disablePointerDismissal
        onOpenChange={handleInlineAgentPanelOpenChange}
      >
        <InlineAgentConfigureDialogContent
          agentName={inlineAgentName}
          className={nodesReadOnly ? 'w-140' : undefined}
        >
          <WorkflowInlineAgentEditor
            metadataFilter={WorkflowAgentMetadataFilter}
            agentId={inlineAgentId ?? undefined}
            resource={inlineAgentResource ?? undefined}
            inlineComposerState={inlineComposerStateForPanel}
            readOnly={nodesReadOnly}
            nodeId={id}
            onSaved={handleInlineAgentSaved}
            onSaveInlineToRoster={canSaveInlineToRoster ? handleSaveInlineToRosterOpen : undefined}
            open={isInlineDialogOpen}
          />
        </InlineAgentConfigureDialogContent>
      </Dialog>
      {!nodesReadOnly && inlineAgentResource && inlineAgent && (
        <SaveInlineAgentToRosterDialog
          resource={inlineAgentResource}
          initialAgent={inlineAgent}
          nodeId={id}
          expectedConfigRevision={rosterSave?.revision}
          open={rosterSave?.agentId === inlineAgent.id}
          onOpenChange={(open) => {
            if (!open) setRosterSave(undefined)
          }}
          onSaved={handleInlineSavedToRoster}
        />
      )}
      {!taskReadOnly && (
        <Popover handle={outputEditHandle}>
          {({ payload }) =>
            payload && (
              <TaskOutputEditorContent
                target={payload}
                outputs={declaredOutputs}
                task={inputs.agent_task ?? ''}
                reservedNames={AGENT_V2_RESERVED_OUTPUT_NAMES}
                onClose={() => outputEditHandle.close()}
                onSave={handleDeclaredOutputsChange}
              />
            )
          }
        </Popover>
      )}
    </div>
  )
}
