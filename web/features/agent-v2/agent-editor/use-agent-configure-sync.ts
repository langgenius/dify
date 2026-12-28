import type {
  AgentAppComposerResponse,
  AgentCallCandidateRef,
  AgentPublishResponse,
  AgentSoulConfig,
  CallTargetIdentity,
  ComposerSavePayloadWritable,
} from '@dify/contracts/api/console/agent/types.gen'
import type { AgentSoulConfigFormState } from '@/features/agent-v2/agent-composer/form-state'
import { useRefWithInit } from '@langgenius/dify-ui/use-ref-with-init'
import { mutationOptions, useMutation, useQueryClient } from '@tanstack/react-query'
import debounce from 'es-toolkit/compat/debounce'
import { omit } from 'es-toolkit/object'
import isEqual from 'fast-deep-equal'
import { atom, useAtomValue, useSetAtom, useStore } from 'jotai'
import { useCallback, useEffect, useEffectEvent, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { v4 as uuid } from 'uuid'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import { toast } from '@/app/notifications'
import { getAgentACLCapabilities } from '@/features/agent-v2/acl'
import {
  agentSoulConfigToFormState,
  formStateToAgentSoulConfig,
} from '@/features/agent-v2/agent-composer/conversions'
import {
  useKnowledgeValidationMessage,
  validateKnowledgeRetrievals,
} from '@/features/agent-v2/agent-composer/knowledge-validation'
import {
  agentComposerDraftAtom,
  agentComposerSavedDraftAtom,
  isAgentComposerDirtyAtom,
  rebaseAgentComposerDraftAtom,
} from '@/features/agent-v2/agent-composer/store'
import { resourceAccessConfigAvailableAtom } from '@/features/system-features/state'
import { useSerialAsyncCallback } from '@/hooks/use-serial-async-callback'
import { useStableCallback } from '@/hooks/use-stable-callback'
import { consoleClient, consoleQuery } from '@/service/console'
import { getHttpErrorStatus } from '@/service/http-error'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { getErrorMessage } from '@/utils/error-message'
import { canAdvanceComposerBaseline, SERVER_OWNED_DRAFT_FIELDS } from './composer-baseline'
import {
  checkPromptAgentReferences,
  getCallAgentPublishIssues,
  showCallAgentPublishError,
} from './configuration/call-agents/publish-validation'
import { getPromptAgentReferences } from './configuration/prompt-editor/agent-references'
import { useToolPreflight } from './use-tool-preflight'

const DRAFT_AUTOSAVE_WAIT = 5000

type AgentCallCommand =
  | { type: 'add'; target: CallTargetIdentity }
  | { type: 'remove'; target: AgentCallCandidateRef }
  | { type: 'replace'; previous: AgentCallCandidateRef; target: CallTargetIdentity }

type SetAllowTemporaryAgents = { type: 'set-allow-temporary-agents'; enabled: boolean }

type ComposerDraftBaseline = Pick<AgentAppComposerResponse, 'agent_soul' | 'config_revision'>

type DraftSave = {
  configSnapshot: AgentSoulConfig
  draftBaseline: AgentSoulConfigFormState
  keepalive?: boolean
  publish?: boolean
  silent?: boolean
}

type ComposerSaveCommand = DraftSave | AgentCallCommand | SetAllowTemporaryAgents

function useComposerSaveQueue<Result>(write: (command: ComposerSaveCommand) => Promise<Result>) {
  const pendingWritesRef = useRef(0)
  const enqueue = useSerialAsyncCallback(write)
  const saveComposer = useCallback(
    (command: ComposerSaveCommand) => {
      pendingWritesRef.current++
      return enqueue(command).finally(() => {
        pendingWritesRef.current--
      })
    },
    [enqueue],
  )
  return { saveComposer, pendingWritesRef }
}

function isUncertainComposerSave(status: number | undefined) {
  // A missing response or a server failure can follow a committed mutation.
  return status === undefined || status >= 500 || status === 408
}

export type AgentConfigurePublishResult = {
  kind: AgentPublishResponse['publication_kind']
  // Keep the submitted draft's identity so the bar can detect edits made during publication.
  draft: AgentSoulConfigFormState
}

export function useAgentConfigureSync({
  agentId,
  agentName,
  baseConfig,
  enabled,
  publishEnabled,
}: {
  agentId: string
  agentName?: string | null
  baseConfig?: AgentSoulConfig
  enabled: boolean
  publishEnabled: boolean
}) {
  const { t: tCommon } = useTranslation(['common', 'modelProvider'])
  const { t: tAgent } = useTranslation(['agentV2', 'agentRoster'])
  const describeRequestError = useRequestErrorDescriber()
  const getKnowledgeValidationMessage = useKnowledgeValidationMessage()
  const preflight = useToolPreflight()
  const checkTools = useCallback(
    (draft: AgentSoulConfigFormState, snapshot: AgentSoulConfig) =>
      preflight(draft, () =>
        consoleClient.agent.byAgentId.composer.validate.post({
          params: { agent_id: agentId },
          body: {
            variant: 'agent_app',
            save_strategy: 'save_to_current_version',
            agent_soul: snapshot,
          },
        }),
      ),
    [agentId, preflight],
  )
  const queryClient = useQueryClient()
  const store = useStore()
  const setSavedDraft = useSetAtom(agentComposerSavedDraftAtom)
  // Queued writes and unload handlers must see a conflict even before React renders the warning.
  const [draftConflictAtom] = useState(() => atom<Error | null>(null))
  const hasDraftConflict = useAtomValue(draftConflictAtom) !== null
  const composerOptions = useMemo(
    () =>
      consoleQuery.agent.byAgentId.composer.get.queryOptions({
        input: { params: { agent_id: agentId } },
        meta: { errorToast: false },
      }),
    [agentId],
  )
  const observedComposerRef = useRefWithInit<ComposerDraftBaseline | undefined>(() =>
    queryClient.getQueryData(composerOptions.queryKey),
  )
  const pendingCallAdditionsRef = useRefWithInit(
    () => new Map<string, ComposerSavePayloadWritable>(),
  )
  const baseConfigRef = useRef(baseConfig)
  const enabledRef = useRef(enabled)
  const publishEnabledRef = useRef(publishEnabled)
  const lastAutosavedDraftKeyRef = useRef<string | undefined>(undefined)
  const latestAppliedSaveSequenceRef = useRef(0)
  const nextSaveSequenceRef = useRef(0)
  const pageCloseSavingDraftKeyRef = useRef<string | undefined>(undefined)
  const publishInFlightRef = useRef(false)
  const draftChannelRef = useRef<BroadcastChannel | null>(null)

  // The layout can unmount this hook before a revoked permission reaches its props.
  const getCurrentPermissions = useCallback(
    () =>
      getAgentACLCapabilities(
        queryClient.getQueryData(
          consoleQuery.agent.byAgentId.get.queryKey({
            input: { params: { agent_id: agentId } },
          }),
        )?.permission_keys,
        { resourceAccessConfigAvailable: store.get(resourceAccessConfigAvailableAtom) },
      ),
    [agentId, queryClient, store],
  )

  useEffect(() => {
    baseConfigRef.current = baseConfig
    enabledRef.current = enabled
    publishEnabledRef.current = publishEnabled
  }, [baseConfig, enabled, publishEnabled])

  const getAgentSoulDraft = useCallback(() => {
    const draft = store.get(agentComposerDraftAtom)
    return formStateToAgentSoulConfig({
      baseConfig: baseConfigRef.current,
      formState: draft,
      currentModel: draft.model,
    })
  }, [store])

  const readLatestComposer = useCallback(
    () => queryClient.query({ ...composerOptions, staleTime: 0 }),
    [composerOptions, queryClient],
  )

  useEffect(() => {
    if (!enabled || typeof window.BroadcastChannel !== 'function') return
    let channel: BroadcastChannel
    try {
      channel = new BroadcastChannel(`agent-composer:${agentId}`)
    } catch {
      // Storage restrictions can disable cross-tab messaging. Revision checks still apply.
      return
    }
    draftChannelRef.current = channel
    const refreshDraft = async (revision: string) => {
      const observed = observedComposerRef.current
      if (
        revision === observed?.config_revision ||
        publishInFlightRef.current ||
        store.get(isAgentComposerDirtyAtom)
      )
        return

      const initial = store.get(agentComposerDraftAtom)
      const latest = await readLatestComposer().catch(() => undefined)
      if (
        !latest ||
        latest.config_revision !== revision ||
        channel !== draftChannelRef.current ||
        observed !== observedComposerRef.current ||
        publishInFlightRef.current ||
        !getCurrentPermissions().canEdit
      )
        return

      const saved = agentSoulConfigToFormState(latest.agent_soul)
      const current = store.get(agentComposerDraftAtom)
      if (store.get(isAgentComposerDirtyAtom)) {
        // Typing can start after the notification but before the fresh prompt arrives.
        // Advance only if neither editor changed anything else.
        if (
          current.prompt === initial.prompt ||
          !isEqual({ ...current, prompt: initial.prompt }, initial) ||
          !isEqual({ ...saved, prompt: initial.prompt }, initial)
        )
          return
        setSavedDraft(saved)
      } else {
        store.set(rebaseAgentComposerDraftAtom, { draft: saved })
      }
      observedComposerRef.current = latest
      baseConfigRef.current = latest.agent_soul
      lastAutosavedDraftKeyRef.current = undefined
    }
    channel.onmessage = ({ data }: MessageEvent<unknown>) => {
      if (typeof data === 'string' && data) void refreshDraft(data)
    }
    return () => {
      draftChannelRef.current = null
      channel.close()
    }
  }, [
    agentId,
    enabled,
    getCurrentPermissions,
    observedComposerRef,
    readLatestComposer,
    setSavedDraft,
    store,
  ])

  const advanceComposerBaseline = useCallback(
    (latest: ComposerDraftBaseline | undefined, intended: AgentSoulConfig) => {
      if (!latest?.config_revision) return

      const observed = observedComposerRef.current
      if (latest.config_revision === observed?.config_revision) return

      if (!observed || canAdvanceComposerBaseline(observed.agent_soul, latest.agent_soul, intended))
        observedComposerRef.current = latest
    },
    [observedComposerRef],
  )

  const { mutateAsync: saveComposerDraft } = useMutation(
    consoleQuery.agent.byAgentId.composer.put.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: saveComposerDraftOnPageClose } = useMutation(
    consoleQuery.agent.byAgentId.composer.put.mutationOptions({
      context: {
        keepalive: true,
      },
      // Best-effort save while the page closes; nothing is left on screen to report to.
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: publishAgent } = useMutation(
    consoleQuery.agent.byAgentId.publish.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  const applySavedDraft = useCallback(
    ({
      draftBaseline,
      draftKey,
      saveSequence,
      composerState,
    }: {
      draftBaseline: AgentSoulConfigFormState
      draftKey: string
      saveSequence: number
      composerState: ComposerDraftBaseline
    }) => {
      if (saveSequence < latestAppliedSaveSequenceRef.current) return

      latestAppliedSaveSequenceRef.current = saveSequence
      observedComposerRef.current = composerState
      setSavedDraft(draftBaseline)
      lastAutosavedDraftKeyRef.current = draftKey
      if (composerState.config_revision)
        draftChannelRef.current?.postMessage(composerState.config_revision)
    },
    [observedComposerRef, setSavedDraft],
  )

  const saveAgentCall = async (
    command: AgentCallCommand,
    baseline?: ComposerDraftBaseline,
    canRetry = true,
  ): Promise<boolean> => {
    if (!enabledRef.current || !getCurrentPermissions().canEdit) return false

    const composer =
      baseline ??
      (command.type === 'replace'
        ? undefined
        : queryClient.getQueryData(composerOptions.queryKey)) ??
      (await readLatestComposer())
    const { target } = command
    const candidateId = command.type === 'remove' ? command.target.agent_id : command.target.id
    const candidateKey = `${target.kind}:${candidateId}`
    const candidates = composer.agent_soul.call_agents ?? []
    const previous =
      command.type === 'replace' ? command.previous : { kind: target.kind, agent_id: candidateId }
    const previousIndex = candidates.findIndex(
      (candidate) => candidate.kind === previous.kind && candidate.agent_id === previous.agent_id,
    )
    const pendingAddition = pendingCallAdditionsRef.current.get(candidateKey)
    const revision = composer.config_revision ?? '0'
    let body: ComposerSavePayloadWritable
    let replacedCandidates: AgentCallCandidateRef[] | undefined
    if (command.type === 'add') {
      if (previousIndex >= 0 && !pendingAddition) return false

      body = pendingAddition ?? {
        variant: 'agent_app',
        save_strategy: 'add_call_agent',
        candidate_agent_id: candidateId,
        candidate_kind: target.kind,
        expected_config_revision: revision,
        idempotency_key: uuid(),
      }
      pendingCallAdditionsRef.current.set(candidateKey, body)
    } else {
      if (previousIndex < 0) return false

      if (command.type === 'replace') {
        if (candidates.some((candidate) => candidate.agent_id === candidateId)) return false

        // Check current catalog visibility before adding a new target via the full-save entry point.
        await queryClient.query(
          consoleQuery.agent.byAgentId.composer.callAgents.byKind.byTargetId.card.get.queryOptions({
            input: { params: { agent_id: agentId, kind: target.kind, target_id: candidateId } },
            meta: { errorToast: false },
            staleTime: 0,
          }),
        )
        if (!enabledRef.current || !getCurrentPermissions().canEdit) return false

        replacedCandidates = candidates.map((candidate, index) =>
          index === previousIndex ? { kind: target.kind, agent_id: candidateId } : candidate,
        )
      }

      body = {
        variant: 'agent_app',
        save_strategy: 'save_to_current_version',
        expected_config_revision: revision,
        agent_soul: {
          ...omit(composer.agent_soul, ['config_files', 'allow_temporary_agents']),
          call_agents:
            replacedCandidates ?? candidates.filter((_, index) => index !== previousIndex),
        },
      }
    }

    try {
      const updated = await saveComposerDraft({
        params: { agent_id: agentId },
        body,
      })
      pendingCallAdditionsRef.current.delete(candidateKey)
      advanceComposerBaseline(updated, getAgentSoulDraft())
      // A replay returns the current draft, even if another editor removed the original addition.
      return (
        command.type !== 'add' ||
        !!updated.agent_soul.call_agents?.some(
          (candidate) => candidate.kind === target.kind && candidate.agent_id === candidateId,
        )
      )
    } catch (error) {
      const status = getHttpErrorStatus(error)
      const uncertain = isUncertainComposerSave(status)
      if (command.type === 'add' && !uncertain) pendingCallAdditionsRef.current.delete(candidateKey)
      if (status === 409 || (uncertain && replacedCandidates)) {
        const latest = await readLatestComposer().catch(() => undefined)
        // Uploads can advance the revision before the editor refreshes. A rejected
        // Add needs a new key for the new revision, unlike an ambiguous replay.
        if (
          status === 409 &&
          canRetry &&
          !pendingAddition &&
          latest?.config_revision &&
          latest.config_revision !== revision &&
          isEqual(
            omit(composer.agent_soul, ['config_files', 'config_skills']),
            omit(latest.agent_soul, ['config_files', 'config_skills']),
          )
        )
          return saveAgentCall(command, latest, false)

        if (uncertain && latest && isEqual(latest.agent_soul.call_agents, replacedCandidates)) {
          pendingCallAdditionsRef.current.delete(candidateKey)
          advanceComposerBaseline(latest, getAgentSoulDraft())
          return true
        }
      }
      throw error
    }
  }

  const saveAllowTemporaryAgents = async (allowTemporaryAgents: boolean) => {
    if (!enabledRef.current || !getCurrentPermissions().canEdit) return false

    const composer = await readLatestComposer()
    if (!enabledRef.current || !getCurrentPermissions().canEdit) return false
    if ((composer.agent_soul.allow_temporary_agents ?? false) === allowTemporaryAgents) return true

    try {
      const updated = await saveComposerDraft({
        params: { agent_id: agentId },
        body: {
          variant: 'agent_app',
          save_strategy: 'save_to_current_version',
          expected_config_revision: composer.config_revision ?? '0',
          agent_soul: {
            ...omit(composer.agent_soul, SERVER_OWNED_DRAFT_FIELDS),
            allow_temporary_agents: allowTemporaryAgents,
          },
        },
      })
      advanceComposerBaseline(updated, getAgentSoulDraft())
      return true
    } catch (error) {
      const status = getHttpErrorStatus(error)
      const uncertain = isUncertainComposerSave(status)
      if (status === 409 || uncertain) {
        const latest = await readLatestComposer().catch(() => undefined)
        if (
          uncertain &&
          latest &&
          (latest.agent_soul.allow_temporary_agents ?? false) === allowTemporaryAgents
        ) {
          advanceComposerBaseline(latest, getAgentSoulDraft())
          return true
        }
      }
      throw error
    }
  }

  const writeDraft = async (command: DraftSave) => {
    const { configSnapshot, draftBaseline, keepalive, publish = false, silent = true } = command
    let permissions = getCurrentPermissions()
    if (publish) {
      if (!publishEnabledRef.current || !permissions.canReleaseAndVersion) return false

      // Read after queued Call agents edits, which save separately from the prompt.
      const soul =
        queryClient.getQueryData(composerOptions.queryKey)?.agent_soul ?? baseConfigRef.current
      if (soul) {
        const issues = await checkPromptAgentReferences({
          agentId,
          prompt: draftBaseline.prompt,
          candidates: soul.call_agents ?? [],
          canReadReferences: permissions.canEdit,
          queryClient,
        })
        permissions = getCurrentPermissions()
        if (!publishEnabledRef.current || !permissions.canReleaseAndVersion) return false
        if (issues.length) {
          showCallAgentPublishError(issues, tAgent)
          return false
        }
      }
    } else if (!enabledRef.current || !permissions.canEdit) return false

    const savedDraftKey = JSON.stringify(configSnapshot)
    // A queued departure may already have been saved by the preceding write.
    if (keepalive && lastAutosavedDraftKeyRef.current === savedDraftKey) return true

    const saveSequence = ++nextSaveSequenceRef.current
    if (enabledRef.current && permissions.canEdit) {
      advanceComposerBaseline(queryClient.getQueryData(composerOptions.queryKey), configSnapshot)
      const submittedRevision = observedComposerRef.current?.config_revision
      const save = keepalive ? saveComposerDraftOnPageClose : saveComposerDraft
      const writeDraft = (revision: string | undefined) =>
        save({
          params: { agent_id: agentId },
          body: {
            variant: 'agent_app',
            save_strategy: 'save_to_current_version',
            expected_config_revision: revision,
            agent_soul: omit(configSnapshot, SERVER_OWNED_DRAFT_FIELDS),
          },
        })
      let composerState: ComposerDraftBaseline
      try {
        composerState = await writeDraft(submittedRevision).catch(async (error: unknown) => {
          if (getHttpErrorStatus(error) !== 409 || submittedRevision === undefined) throw error

          const latest = await readLatestComposer().catch(() => undefined)
          advanceComposerBaseline(latest, configSnapshot)
          const retryRevision = observedComposerRef.current?.config_revision
          if (!retryRevision || retryRevision === submittedRevision) throw error
          if (!enabledRef.current || !getCurrentPermissions().canEdit) throw error

          return writeDraft(retryRevision)
        })
      } catch (error) {
        if (error instanceof Error && getHttpErrorStatus(error) === 409)
          store.set(draftConflictAtom, error)
        if (!silent) throw error

        return false
      }

      applySavedDraft({
        draftBaseline,
        draftKey: savedDraftKey,
        saveSequence,
        composerState,
      })
    }

    if (publish) {
      if (!publishEnabledRef.current || !getCurrentPermissions().canReleaseAndVersion) return false
      return publishAgent({
        params: {
          agent_id: agentId,
        },
        body: {},
      })
    }

    return true
  }

  const writeComposer = async (command: ComposerSaveCommand) => {
    const conflict = store.get(draftConflictAtom)
    if (conflict) {
      if ('type' in command || command.silent === false) throw conflict
      return false
    }
    if (!('type' in command)) return writeDraft(command)
    if (command.type === 'set-allow-temporary-agents')
      return saveAllowTemporaryAgents(command.enabled)

    if (command.type !== 'add') {
      const draft = store.get(agentComposerDraftAtom)
      const previous = command.type === 'remove' ? command.target : command.previous
      if (
        draft.prompt !== store.get(agentComposerSavedDraftAtom)?.prompt &&
        getPromptAgentReferences(draft.prompt).has(previous.agent_id.toLowerCase())
      ) {
        // Saving a new mention can add its target. Persist it before removing the
        // target, without releasing the queue slot or replaying unrelated drafts.
        const saved = await writeDraft({
          configSnapshot: getAgentSoulDraft(),
          draftBaseline: draft,
          silent: false,
        })
        if (!saved) return false
        return saveAgentCall(command, observedComposerRef.current)
      }
    }
    return saveAgentCall(command)
  }

  const { saveComposer, pendingWritesRef } = useComposerSaveQueue(writeComposer)

  const { isPending: isPublishing, mutateAsync: runPublishTransaction } = useMutation(
    mutationOptions({
      mutationKey: ['agent-configure', agentId, 'publish'],
      meta: { errorToast: false },
      mutationFn: async ({
        configSnapshot,
        draftBaseline,
      }: {
        configSnapshot: AgentSoulConfig
        draftBaseline: AgentSoulConfigFormState
      }) => {
        return saveComposer({
          configSnapshot,
          draftBaseline,
          publish: true,
          silent: false,
        })
      },
    }),
  )

  const autosaveDraft = useStableCallback(() => {
    if (!enabledRef.current || !store.get(isAgentComposerDirtyAtom)) return
    void saveComposer({
      configSnapshot: getAgentSoulDraft(),
      draftBaseline: store.get(agentComposerDraftAtom),
    })
  })
  const debouncedSaveDraft = useMemo(
    () => debounce(autosaveDraft, DRAFT_AUTOSAVE_WAIT),
    [autosaveDraft],
  )

  const saveDraft = useCallback(async () => {
    if (!enabledRef.current) return

    const draft = store.get(agentComposerDraftAtom)
    const configSnapshot = getAgentSoulDraft()
    const hasEffectiveModelChange = !isEqual(configSnapshot.model, baseConfigRef.current?.model)
    debouncedSaveDraft.cancel?.()
    if (!store.get(isAgentComposerDirtyAtom) && !hasEffectiveModelChange) return

    try {
      await saveComposer({
        configSnapshot,
        draftBaseline: draft,
        silent: false,
      })
    } catch (error) {
      toast.error(
        describeRequestError(
          error,
          tCommon(($) => $['api.actionFailed']),
        ),
      )
      throw error
    }
  }, [debouncedSaveDraft, getAgentSoulDraft, saveComposer, store, tCommon, describeRequestError])

  const flushDraft = useEffectEvent((event?: BeforeUnloadEvent) => {
    if (store.get(draftConflictAtom)) {
      if (store.get(isAgentComposerDirtyAtom)) event?.preventDefault()
      return
    }
    if (
      !enabledRef.current ||
      !store.get(isAgentComposerDirtyAtom) ||
      !getCurrentPermissions().canEdit
    )
      return

    const configSnapshot = getAgentSoulDraft()
    const draftKey = JSON.stringify(configSnapshot)
    const alreadyQueued = pageCloseSavingDraftKeyRef.current === draftKey
    const versioned = observedComposerRef.current?.config_revision !== undefined
    // A keepalive that was already dispatched on tab hide can finish without this page.
    // A queued write still needs the page to receive the preceding revision.
    const waitingForRevision = pendingWritesRef.current > (alreadyQueued ? 1 : 0)
    if (event && versioned && waitingForRevision) event.preventDefault()
    if (alreadyQueued || lastAutosavedDraftKeyRef.current === draftKey) return

    debouncedSaveDraft.cancel()
    pageCloseSavingDraftKeyRef.current = draftKey
    // Legacy drafts without revision checks can still dispatch immediately on unload.
    const save = event && !versioned ? writeComposer : saveComposer
    void save({
      configSnapshot,
      draftBaseline: store.get(agentComposerDraftAtom),
      keepalive: true,
    }).finally(() => {
      if (pageCloseSavingDraftKeyRef.current === draftKey)
        pageCloseSavingDraftKeyRef.current = undefined
    })
  })

  useEffect(() => {
    return store.sub(agentComposerDraftAtom, () => {
      const agentSoulDraft = getAgentSoulDraft()
      const agentSoulDraftKey = JSON.stringify(agentSoulDraft)
      const isDirty = store.get(isAgentComposerDirtyAtom)

      if (
        !enabledRef.current ||
        publishInFlightRef.current ||
        !isDirty ||
        store.get(draftConflictAtom)
      ) {
        if (!isDirty) debouncedSaveDraft.cancel?.()
        return
      }

      if (lastAutosavedDraftKeyRef.current === agentSoulDraftKey) {
        return
      }

      debouncedSaveDraft()
    })
  }, [debouncedSaveDraft, draftConflictAtom, getAgentSoulDraft, store])

  useEffect(() => {
    const saveDraftWhenPageHidden = () => {
      if (document.visibilityState === 'hidden') flushDraft()
    }
    const saveDraftBeforeUnload = (event: BeforeUnloadEvent) => flushDraft(event)

    document.addEventListener('visibilitychange', saveDraftWhenPageHidden)
    window.addEventListener('beforeunload', saveDraftBeforeUnload)

    return () => {
      document.removeEventListener('visibilitychange', saveDraftWhenPageHidden)
      window.removeEventListener('beforeunload', saveDraftBeforeUnload)
      flushDraft()
    }
  }, [])

  const publishDraft = useCallback(async (): Promise<AgentConfigurePublishResult | false> => {
    if (
      !publishEnabledRef.current ||
      !getCurrentPermissions().canReleaseAndVersion ||
      publishInFlightRef.current
    )
      return false

    const draft = store.get(agentComposerDraftAtom)
    const configSnapshot = formStateToAgentSoulConfig({
      baseConfig: baseConfigRef.current,
      formState: draft,
      currentModel: draft.model,
    })
    if (!configSnapshot.model?.model_provider || !configSnapshot.model.model) {
      toast.error(tCommon(($) => $['modelProvider.selectModel'], { ns: 'modelProvider' }))
      return false
    }

    const knowledgeValidation = validateKnowledgeRetrievals(draft.knowledgeRetrievals)
    if (!knowledgeValidation.isValid) {
      toast.error(
        getKnowledgeValidationMessage(knowledgeValidation.firstIssue?.code) ??
          tCommon(($) => $['api.actionFailed']),
      )
      return false
    }

    publishInFlightRef.current = true
    try {
      if (draft.tools.length && !(await checkTools(draft, configSnapshot))) return false
      if (store.get(agentComposerDraftAtom) !== draft) return false
      debouncedSaveDraft.cancel?.()
      const published = await runPublishTransaction({
        configSnapshot,
        draftBaseline: draft,
      })
      if (!published || published === true) return false
      trackEvent('app_published_time', {
        action_mode: 'app',
        app_id: agentId,
        app_name: agentName,
        app_mode: 'agent-v2',
      })
      return { kind: published.publication_kind, draft }
    } catch (error) {
      const issues = getCallAgentPublishIssues(error, draft.prompt)
      if (issues.length) showCallAgentPublishError(issues, tAgent)
      else toast.error(getErrorMessage(error) ?? tCommon(($) => $['api.actionFailed']))
      throw error
    } finally {
      publishInFlightRef.current = false
      if (enabledRef.current && store.get(isAgentComposerDirtyAtom)) debouncedSaveDraft()
    }
  }, [
    agentId,
    agentName,
    debouncedSaveDraft,
    getKnowledgeValidationMessage,
    getCurrentPermissions,
    runPublishTransaction,
    store,
    tAgent,
    tCommon,
    checkTools,
  ])

  const preparePreview = async () => {
    const draft = store.get(agentComposerDraftAtom)
    const snapshot = getAgentSoulDraft()
    await saveDraft()
    if (!(await checkTools(draft, snapshot)) || store.get(agentComposerDraftAtom) !== draft)
      throw new Error('Agent tool validation failed or the draft changed.')
  }

  return {
    addCallAgent: (target: CallTargetIdentity) => saveComposer({ type: 'add', target }),
    removeCallAgent: (target: AgentCallCandidateRef) => saveComposer({ type: 'remove', target }),
    replaceCallAgent: (previous: AgentCallCandidateRef, target: CallTargetIdentity) =>
      saveComposer({ type: 'replace', previous, target }),
    setAllowTemporaryAgents: async (enabled: boolean) =>
      (await saveComposer({ type: 'set-allow-temporary-agents', enabled })) === true,
    preparePreview,
    hasDraftConflict,
    isPublishing,
    publishDraft,
    saveDraft,
  }
}
