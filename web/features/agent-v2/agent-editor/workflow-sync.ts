import type {
  AgentCallCandidateRef,
  AgentSoulConfig,
  CallTargetIdentity,
  ComposerSavePayloadWritable,
  WorkflowAgentComposerResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { CallChange } from './use-call-agent-change'
import type { EditorResource } from '@/app/components/workflow/editor-resource/resource'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import debounce from 'es-toolkit/compat/debounce'
import { omit, pick } from 'es-toolkit/object'
import isEqual from 'fast-deep-equal'
import { atom, useAtomValue, useStore as useJotaiStore, useSetAtom } from 'jotai'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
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
import { useStableCallback } from '@/hooks/use-stable-callback'
import { consoleQuery } from '@/service/console'
import { getHttpErrorStatus } from '@/service/http-error'
import { canAdvanceComposerBaseline, SERVER_OWNED_DRAFT_FIELDS } from './composer-baseline'
import { useCallAgentChange } from './use-call-agent-change'

const DRAFT_AUTOSAVE_WAIT = 5000

type ComposerWrite =
  | CallChange
  | { type: 'draft'; config: AgentSoulConfig; replaceFiles?: boolean; isCurrent?: () => boolean }

type SaveCommand = ComposerWrite | { type: 'prepare-roster' } | { type: 'close' }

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
  const [draftConflictAtom] = useState(() => atom<Error | null>(null))
  const hasDraftConflict = useAtomValue(draftConflictAtom) !== null
  const saveCallChange = useCallAgentChange()
  const setSavedDraft = useSetAtom(agentComposerSavedDraftAtom)
  const baseConfigRef = useRef(baseConfig)
  const currentModelRef = useRef(currentModel)
  const enabledRef = useRef(enabled)
  const readOnlyRef = useRef(readOnly)
  const onDraftSavedRef = useRef(onDraftSaved)
  const lastAutosavedDraftKeyRef = useRef<string | undefined>(undefined)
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

  const persist = async (command: ComposerWrite) => {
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
      if (command.type !== 'draft') {
        if (!current) return
        const updated = await saveCallChange(command, current, {
          parent: { appId: resource.appId, nodeId },
          canEdit: (state) => enabledRef.current && canEditInlineAgent(state),
          update: nodeSaveBody,
          save: (body) => saveAppComposerSilently({ params, body }),
          refresh: readLatestComposer,
          onConflict: adoptServerDraft,
        })
        if (!updated) return
        saved = updated
      } else {
        const previous = draftBaselineRef.current ?? current
        // Delegation is saved independently, never replay a stale list from a queued draft.
        const config = command.replaceFiles
          ? omit(command.config, ['call_agents', 'allow_temporary_agents'])
          : omit(command.config, SERVER_OWNED_DRAFT_FIELDS)
        const body = nodeSaveBody(current, config)
        // Do not authorize an old local prompt with another editor's new revision.
        if (
          previous &&
          current &&
          previous.config_revision !== current.config_revision &&
          !canAdvanceComposerBaseline(previous.agent_soul, current.agent_soul, command.config)
        ) {
          body.expected_config_revision = previous.config_revision
        }
        try {
          saved = await saveAppComposerSilently({ params, body })
        } catch (error) {
          const status = getHttpErrorStatus(error)
          const latest =
            status === 409 ? await readLatestComposer().catch(() => undefined) : undefined
          const draft = !command.replaceFiles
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
            saved = await saveAppComposerSilently({
              params,
              body: nodeSaveBody(latest, omit(command.config, SERVER_OWNED_DRAFT_FIELDS)),
            })
          } else {
            if (latest) adoptServerDraft(latest)
            throw error
          }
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

  const writeComposer = async (command: ComposerWrite) => {
    try {
      return await persist(command)
    } catch (error) {
      if (command.type === 'draft' && !command.replaceFiles) {
        if (error instanceof Error && getHttpErrorStatus(error) === 409)
          store.set(draftConflictAtom, error)
        else if (resource?.kind === 'app') reportRequestError(error)
      }
      throw error
    }
  }

  // Keep the prompt flush and candidate change in one queue slot. In particular,
  // Save to roster must never observe the intermediate prompt-only revision.
  const saveComposer = useSerialAsyncCallback(async (command: SaveCommand) => {
    const conflict = store.get(draftConflictAtom)
    if (conflict) throw conflict
    if (command.type === 'close') {
      // An autosave ahead of the close request may already have persisted these edits.
      if (!store.get(isAgentComposerDirtyAtom)) return draftBaselineRef.current
      return writeComposer({ type: 'draft', config: getAgentSoulDraft() })
    }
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

  const autosaveDraft = useStableCallback(() => {
    void saveComposer({ type: 'draft', config: getAgentSoulDraft() }).catch(() => undefined)
  })
  const debouncedSaveDraft = useMemo(
    () => debounce(autosaveDraft, DRAFT_AUTOSAVE_WAIT),
    [autosaveDraft],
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
    return !!(await saveComposer(command))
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
        store.get(draftConflictAtom) ||
        !store.get(isAgentComposerDirtyAtom) ||
        lastAutosavedDraftKeyRef.current === agentSoulDraftKey
      ) {
        return
      }

      debouncedSaveDraft()
    })
  }, [autoSaveEnabled, debouncedSaveDraft, draftConflictAtom, getAgentSoulDraft, store])

  useEffect(() => {
    if (!hasDraftConflict) return
    debouncedSaveDraft.cancel()
    const warnOnUnload = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warnOnUnload)
    return () => window.removeEventListener('beforeunload', warnOnUnload)
  }, [debouncedSaveDraft, hasDraftConflict])

  useEffect(() => {
    return () => {
      if (autoSaveEnabled) debouncedSaveDraft.flush?.()
    }
  }, [autoSaveEnabled, debouncedSaveDraft])

  return {
    hasDraftConflict,
    reloadDraft: async () => {
      const latest = await readLatestComposer().catch(() => undefined)
      if (!latest || !enabledRef.current || !canEditInlineAgent(latest)) return false
      draftBaselineRef.current = latest
      baseConfigRef.current = latest.agent_soul
      lastAutosavedDraftKeyRef.current = undefined
      store.set(rebaseAgentComposerDraftAtom, {
        draft: agentSoulConfigToFormState(latest.agent_soul),
      })
      store.set(draftConflictAtom, null)
      return true
    },
    saveBeforeClose: async () => {
      debouncedSaveDraft.cancel()
      const draft = store.get(agentComposerDraftAtom)
      const saved = await saveComposer({ type: 'close' }).catch(() => undefined)
      if (store.get(draftConflictAtom) || store.get(agentComposerDraftAtom) !== draft) return 'stay'
      // A failed save (for example, when offline) must still allow explicit discard.
      return saved ? 'close' : 'confirm-discard'
    },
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
