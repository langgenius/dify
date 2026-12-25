import type {
  AgentCallCandidateRef,
  AgentSoulConfig,
  CallTargetIdentity,
  ComposerSavePayloadWritable,
  WorkflowAgentComposerResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { RefObject } from 'react'
import type { EditorResource } from '@/app/components/workflow/editor-resource/resource'
import { useRefWithInit } from '@langgenius/dify-ui/use-ref-with-init'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { omit, pick } from 'es-toolkit'
import { debounce } from 'es-toolkit/compat'
import isEqual from 'fast-deep-equal'
import { useStore as useJotaiStore, useSetAtom } from 'jotai'
import { useCallback, useEffect, useMemo, useRef } from 'react'
import { v4 as uuid } from 'uuid'
import { reportRequestError } from '@/app/query-error-toast'
import {
  agentSoulConfigToFormState,
  formStateToAgentSoulConfig,
} from '@/features/agent-v2/agent-composer/conversions'
import {
  agentComposerDraftAtom,
  agentComposerSavedDraftAtom,
  isAgentComposerDirtyAtom,
  rebaseAgentComposerDraftAtom,
} from '@/features/agent-v2/agent-composer/store'
import { useSerialAsyncCallback } from '@/hooks/use-serial-async-callback'
import { consoleQuery } from '@/service/console'
import { getHttpErrorStatus, isTransientHttpError } from '@/service/http-error'
import { canAdvanceComposerBaseline, SERVER_OWNED_DRAFT_FIELDS } from './composer-baseline'
import { callAgentCardOptions } from './configuration/call-agents/queries'

const DRAFT_AUTOSAVE_WAIT = 5000

type CallChange =
  | { type: 'add'; target: CallTargetIdentity }
  | { type: 'remove'; previous: AgentCallCandidateRef }
  | { type: 'replace'; previous: AgentCallCandidateRef; target: CallTargetIdentity }
  | { type: 'temporary'; enabled: boolean }

type ComposerWrite =
  | CallChange
  | { type: 'draft'; config: AgentSoulConfig; replaceFiles?: boolean; isCurrent?: () => boolean }

type SaveCommand = ComposerWrite | { type: 'prepare-roster' }

function appComposerOptions(appId: string, nodeId: string) {
  return consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.get.queryOptions({
    input: { params: { app_id: appId, node_id: nodeId } },
    staleTime: 0,
    meta: { errorToast: false },
  })
}

function nodeSaveBody(
  composer: WorkflowAgentComposerResponse | undefined,
  soul: AgentSoulConfig,
): ComposerSavePayloadWritable {
  return {
    variant: 'workflow',
    save_strategy: 'node_job_only',
    agent_soul: soul,
    ...(composer && {
      expected_config_revision: composer.config_revision,
      node_job: omit(composer.node_job, ['session_generation']),
      soul_lock: { locked: composer.soul_lock.locked },
      binding:
        composer.binding &&
        pick(composer.binding, ['binding_type', 'agent_id', 'current_snapshot_id']),
    }),
  }
}

function updateCalls(
  composer: WorkflowAgentComposerResponse,
  change: Exclude<CallChange, { type: 'add' }>,
) {
  const soul = omit(composer.agent_soul, ['config_files'])
  if (change.type === 'temporary')
    return nodeSaveBody(composer, { ...soul, allow_temporary_agents: change.enabled })

  const candidates = [...(soul.call_agents ?? [])]
  const index = candidates.findIndex(
    ({ kind, agent_id }) => kind === change.previous.kind && agent_id === change.previous.agent_id,
  )
  if (index < 0) return
  if (change.type === 'replace') {
    if (candidates.some(({ agent_id }) => agent_id === change.target.id)) return
    candidates[index] = { kind: change.target.kind, agent_id: change.target.id }
  } else {
    candidates.splice(index, 1)
  }
  return nodeSaveBody(composer, { ...soul, call_agents: candidates })
}

export function useWorkflowInlineAgentConfigureSync({
  resource,
  composer,
  nodeId,
  baseConfig,
  currentModel,
  readOnly = false,
  autoSaveEnabled = true,
  onDraftSaved,
  syncWorkflowDraft,
  enabled,
}: {
  resource?: EditorResource
  composer?: WorkflowAgentComposerResponse
  nodeId: string
  baseConfig?: AgentSoulConfig
  currentModel?: {
    provider: string
    model: string
    plugin_id?: string
  }
  readOnly?: boolean
  autoSaveEnabled?: boolean
  onDraftSaved?: (composerState: WorkflowAgentComposerResponse) => void
  syncWorkflowDraft?: () => Promise<boolean>
  enabled: boolean
}) {
  const store = useJotaiStore()
  const queryClient = useQueryClient()
  const draftBaselineRef = useRef(composer)
  const pendingAddsRef = useRefWithInit(() => new Map<string, ComposerSavePayloadWritable>())
  const setSavedDraft = useSetAtom(agentComposerSavedDraftAtom)
  const baseConfigRef = useRef(baseConfig)
  const currentModelRef = useRef(currentModel)
  const enabledRef = useRef(enabled)
  const readOnlyRef = useRef(readOnly)
  const onDraftSavedRef = useRef(onDraftSaved)
  const lastAutosavedDraftKeyRef = useRef<string | undefined>(undefined)
  const { mutateAsync: saveAppComposer } = useMutation(
    consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.put.mutationOptions(),
  )
  const { mutateAsync: saveSnippetComposer } = useMutation(
    consoleQuery.snippets.bySnippetId.workflows.draft.nodes.byNodeId.agentComposer.put.mutationOptions(),
  )

  const { mutateAsync: saveAppComposerSilently } = useMutation(
    consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.put.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: replaceSnippetComposer } = useMutation(
    consoleQuery.snippets.bySnippetId.workflows.draft.nodes.byNodeId.agentComposer.put.mutationOptions(
      {
        meta: { errorToast: false },
      },
    ),
  )

  useEffect(() => {
    baseConfigRef.current = baseConfig
    currentModelRef.current = currentModel
    enabledRef.current = enabled
    readOnlyRef.current = readOnly
    onDraftSavedRef.current = onDraftSaved
  }, [baseConfig, currentModel, enabled, onDraftSaved, readOnly])

  const getAgentSoulDraft = useCallback(
    () =>
      formStateToAgentSoulConfig({
        baseConfig: baseConfigRef.current,
        formState: store.get(agentComposerDraftAtom),
        currentModel: currentModelRef.current,
      }),
    [store],
  )

  const canEditInlineAgent = (state: WorkflowAgentComposerResponse) =>
    !readOnlyRef.current &&
    !state.soul_lock.locked &&
    state.binding?.binding_type === 'inline_agent' &&
    state.binding.agent_id === composer?.binding?.agent_id &&
    state.binding.id === composer?.binding?.id

  const adoptServerDraft = (state: WorkflowAgentComposerResponse) => {
    if (!enabledRef.current || store.get(isAgentComposerDirtyAtom) || !canEditInlineAgent(state))
      return
    draftBaselineRef.current = state
    const draft = agentSoulConfigToFormState(state.agent_soul)
    if (!isEqual(store.get(agentComposerDraftAtom), draft))
      store.set(rebaseAgentComposerDraftAtom, { draft })
  }

  const readLatestComposer = async () => {
    if (resource?.kind === 'app')
      return queryClient.query(appComposerOptions(resource.appId, nodeId))
    if (resource?.kind === 'snippet')
      return queryClient.query(
        consoleQuery.snippets.bySnippetId.workflows.draft.nodes.byNodeId.agentComposer.get.queryOptions(
          {
            input: { params: { snippet_id: resource.snippetId, node_id: nodeId } },
            staleTime: 0,
            meta: { errorToast: false },
          },
        ),
      )
  }

  const writeComposer = async (command: ComposerWrite) => {
    if (!resource || (resource.kind !== 'app' && resource.kind !== 'snippet')) return
    if (readOnlyRef.current) return
    const isCurrent = command.type === 'draft' ? command.isCurrent : undefined
    if (isCurrent && !isCurrent()) return
    let saved: WorkflowAgentComposerResponse
    if (resource.kind === 'snippet') {
      if (command.type !== 'draft') return
      const save = command.replaceFiles ? replaceSnippetComposer : saveSnippetComposer
      saved = await save({
        params: { snippet_id: resource.snippetId, node_id: nodeId },
        body: nodeSaveBody(
          undefined,
          command.replaceFiles ? command.config : omit(command.config, ['config_files']),
        ),
      })
    } else {
      const params = { app_id: resource.appId, node_id: nodeId }
      const options = appComposerOptions(resource.appId, nodeId)
      const current = queryClient.getQueryData(options.queryKey) ?? composer
      if (current && !canEditInlineAgent(current)) return
      const previous = draftBaselineRef.current ?? current
      let body: ComposerSavePayloadWritable | undefined
      let addKey: string | undefined
      if (command.type === 'draft') {
        // Delegation is saved independently, never replay a stale list from a queued draft.
        const config = command.replaceFiles
          ? omit(command.config, ['call_agents', 'allow_temporary_agents'])
          : omit(command.config, SERVER_OWNED_DRAFT_FIELDS)
        body = nodeSaveBody(current, config)
        // Do not authorize an old local prompt with another editor's new revision.
        if (
          previous &&
          current &&
          previous.config_revision !== current.config_revision &&
          !canAdvanceComposerBaseline(previous.agent_soul, current.agent_soul, command.config)
        ) {
          body.expected_config_revision = previous.config_revision
        }
      } else {
        if (!current || !enabledRef.current) return
        if (command.type === 'add') {
          const { kind, id } = command.target
          addKey = `${kind}:${id}`
          body = pendingAddsRef.current.get(addKey) ?? {
            variant: 'workflow',
            save_strategy: 'add_call_agent',
            candidate_kind: kind,
            candidate_agent_id: id,
            expected_config_revision: current.config_revision ?? '0',
            idempotency_key: uuid(),
          }
          pendingAddsRef.current.set(addKey, body)
        } else {
          body = updateCalls(current, command)
          if (!body) return
          if (command.type === 'replace') {
            await queryClient.query(
              callAgentCardOptions({ appId: resource.appId, nodeId }, command.target),
            )
          }
        }
      }

      if (readOnlyRef.current) return
      try {
        saved = await saveAppComposerSilently({ params, body })
        if (addKey) pendingAddsRef.current.delete(addKey)
      } catch (error) {
        const status = getHttpErrorStatus(error)
        if (addKey && status !== undefined && !isTransientHttpError(error))
          pendingAddsRef.current.delete(addKey)
        const latest =
          status === 409 ? await readLatestComposer().catch(() => undefined) : undefined
        const draft = command.type === 'draft' && !command.replaceFiles
        // A canvas save can advance the revision without changing the Agent.
        // Retry once, rebuilding the request with the latest Task and binding.
        if (
          draft &&
          previous &&
          latest?.config_revision &&
          body.expected_config_revision &&
          latest.config_revision !== body.expected_config_revision &&
          canEditInlineAgent(latest) &&
          canAdvanceComposerBaseline(previous.agent_soul, latest.agent_soul, command.config)
        ) {
          saved = await saveAppComposer({
            params,
            body: nodeSaveBody(latest, omit(command.config, SERVER_OWNED_DRAFT_FIELDS)),
          })
        } else {
          if (latest) adoptServerDraft(latest)
          if (draft) reportRequestError(error)
          throw error
        }
      }
    }

    if (
      isCurrent &&
      (!isCurrent() ||
        saved.binding?.binding_type !== 'inline_agent' ||
        saved.binding.agent_id !== composer?.binding?.agent_id ||
        saved.binding.id !== composer?.binding?.id)
    )
      return
    if (command.type === 'draft') {
      draftBaselineRef.current = saved
      setSavedDraft(agentSoulConfigToFormState(saved.agent_soul))
      lastAutosavedDraftKeyRef.current = JSON.stringify(command.config)
    } else {
      adoptServerDraft(saved)
    }
    onDraftSavedRef.current?.(saved)
    return saved
  }

  // Keep the prompt flush and candidate change in one queue slot. In particular,
  // Save to roster must never observe the intermediate prompt-only revision.
  const saveComposer = useSerialAsyncCallback(async (command: SaveCommand) => {
    if (command.type === 'prepare-roster') {
      if (!enabledRef.current || readOnlyRef.current) return
      if (syncWorkflowDraft && !(await syncWorkflowDraft())) return
      // The canvas persists the Task separately and can advance the composer revision.
      const latest = await readLatestComposer().catch((error: unknown) => {
        reportRequestError(error)
        return undefined
      })
      if (!latest || !enabledRef.current || !canEditInlineAgent(latest)) return
      if (store.get(isAgentComposerDirtyAtom))
        return writeComposer({ type: 'draft', config: getAgentSoulDraft() })
      adoptServerDraft(latest)
      return latest
    }
    if (
      (command.type === 'remove' || command.type === 'replace') &&
      store.get(isAgentComposerDirtyAtom)
    ) {
      // Saving new @ mentions can add candidates, so persist them before removal.
      if (!enabledRef.current) return
      const saved = await writeComposer({ type: 'draft', config: getAgentSoulDraft() })
      if (!saved) return
    }
    return writeComposer(command)
  })

  const latestDraftSaveRef = useRef<() => void>(() => undefined)
  useEffect(() => {
    latestDraftSaveRef.current = () => {
      void saveComposer({ type: 'draft', config: getAgentSoulDraft() }).catch(() => undefined)
    }
  }, [getAgentSoulDraft, saveComposer])

  const debouncedSaveDraft = useMemo(
    () => debounce((save: RefObject<() => void>) => save.current(), DRAFT_AUTOSAVE_WAIT),
    [],
  )

  const saveDraft = useCallback(async () => {
    if (!enabledRef.current) return

    const configSnapshot = getAgentSoulDraft()
    const hasEffectiveModelChange = !isEqual(configSnapshot.model, baseConfigRef.current?.model)
    debouncedSaveDraft.cancel?.()
    if (!store.get(isAgentComposerDirtyAtom) && !hasEffectiveModelChange) return

    return saveComposer({ type: 'draft', config: configSnapshot })
  }, [debouncedSaveDraft, getAgentSoulDraft, saveComposer, store])
  const persistCallChange = async (command: CallChange) => {
    if (command.type === 'remove' || command.type === 'replace') debouncedSaveDraft.cancel()
    const saved = await saveComposer(command)
    if (!saved) return false
    // A replay can return an old receipt alongside a newer removal.
    return (
      command.type !== 'add' ||
      !!saved.agent_soul.call_agents?.some(
        ({ kind, agent_id }) => kind === command.target.kind && agent_id === command.target.id,
      )
    )
  }

  const pendingCallRef = useRef<Promise<boolean> | null>(null)
  const changeCalls = async (command: CallChange) => {
    const pending = persistCallChange(command)
    pendingCallRef.current = pending
    try {
      return await pending
    } finally {
      if (pendingCallRef.current === pending) pendingCallRef.current = null
    }
  }

  const saveAgentSoulConfig = useCallback(
    async (agentSoulConfig: AgentSoulConfig, isCurrent?: () => boolean) => {
      debouncedSaveDraft.cancel?.()
      return saveComposer({ type: 'draft', config: agentSoulConfig, replaceFiles: true, isCurrent })
    },
    [debouncedSaveDraft, saveComposer],
  )

  useEffect(() => {
    return store.sub(agentComposerDraftAtom, () => {
      const agentSoulDraft = getAgentSoulDraft()
      const agentSoulDraftKey = JSON.stringify(agentSoulDraft)

      if (
        !enabledRef.current ||
        !autoSaveEnabled ||
        !store.get(isAgentComposerDirtyAtom) ||
        lastAutosavedDraftKeyRef.current === agentSoulDraftKey
      ) {
        return
      }

      debouncedSaveDraft(latestDraftSaveRef)
    })
  }, [autoSaveEnabled, debouncedSaveDraft, getAgentSoulDraft, store])

  useEffect(() => {
    return () => {
      if (autoSaveEnabled) debouncedSaveDraft.flush?.()
    }
  }, [autoSaveEnabled, debouncedSaveDraft])

  return {
    saveAgentSoulConfig,
    saveDraft,
    prepareRosterSave: async () => {
      // A failed change must not open a roster form on the conflict refresh.
      if (pendingCallRef.current && !(await pendingCallRef.current)) return
      debouncedSaveDraft.cancel()
      return saveComposer({ type: 'prepare-roster' })
    },
    callAgentActions: {
      onAdd: (target: CallTargetIdentity) => changeCalls({ type: 'add', target }),
      onRemove: (previous: AgentCallCandidateRef) => changeCalls({ type: 'remove', previous }),
      onReplace: (previous: AgentCallCandidateRef, target: CallTargetIdentity) =>
        changeCalls({ type: 'replace', previous, target }),
      onSetAllowTemporaryAgents: (enabled: boolean) => changeCalls({ type: 'temporary', enabled }),
    },
  }
}
