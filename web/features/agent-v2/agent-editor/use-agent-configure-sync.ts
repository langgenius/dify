import type {
  AgentAppComposerResponse,
  AgentCallCandidateRef,
  AgentPublishResponse,
  AgentSoulConfig,
  CallTargetIdentity,
  ComposerSavePayloadWritable,
} from '@dify/contracts/api/console/agent/types.gen'
import type { useAgentCollaboration } from './collaboration/use-agent-collaboration'
import type { AgentSoulConfigFormState } from '@/features/agent-v2/agent-composer/form-state'
import { useRefWithInit } from '@langgenius/dify-ui/use-ref-with-init'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { omit } from 'es-toolkit/object'
import isEqual from 'fast-deep-equal'
import { useStore } from 'jotai'
import { useCallback, useEffect, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { v4 as uuid } from 'uuid'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import { toast } from '@/app/notifications'
import { getAgentACLCapabilities } from '@/features/agent-v2/acl'
import { formStateToAgentSoulConfig } from '@/features/agent-v2/agent-composer/conversions'
import {
  useKnowledgeValidationMessage,
  validateKnowledgeRetrievals,
} from '@/features/agent-v2/agent-composer/knowledge-validation'
import { agentComposerDraftAtom } from '@/features/agent-v2/agent-composer/store'
import { resourceAccessConfigAvailableAtom } from '@/features/system-features/state'
import { useSerialAsyncCallback } from '@/hooks/use-serial-async-callback'
import { consoleClient, consoleQuery } from '@/service/console'
import { getHttpErrorStatus } from '@/service/http-error'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { getErrorMessage } from '@/utils/error-message'
import { SERVER_OWNED_DRAFT_FIELDS } from './composer-baseline'
import {
  checkPromptAgentReferences,
  getCallAgentPublishIssues,
  showCallAgentPublishError,
} from './configuration/call-agents/publish-validation'
import { useToolPreflight } from './use-tool-preflight'

type AgentCallCommand =
  | { type: 'add'; target: CallTargetIdentity }
  | { type: 'remove'; target: AgentCallCandidateRef }
  | { type: 'replace'; previous: AgentCallCandidateRef; target: CallTargetIdentity }

type SetAllowTemporaryAgents = { type: 'set-allow-temporary-agents'; enabled: boolean }

type ComposerSaveCommand = AgentCallCommand | SetAllowTemporaryAgents

function isUncertainComposerSave(status: number | undefined) {
  // A missing response or a server failure can follow a committed mutation.
  return status === undefined || status >= 500 || status === 408
}

export type AgentConfigurePublishResult = {
  kind: AgentPublishResponse['publication_kind']
  draft: AgentSoulConfigFormState
}

export function useAgentConfigureSync({
  agentId,
  agentName,
  baseConfig,
  enabled,
  publishEnabled,
  collaboration,
}: {
  agentId: string
  agentName?: string | null
  baseConfig?: AgentSoulConfig
  enabled: boolean
  publishEnabled: boolean
  collaboration: ReturnType<typeof useAgentCollaboration>
}) {
  const { config: sharedConfig, flush } = collaboration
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
  const composerOptions = useMemo(
    () =>
      consoleQuery.agent.byAgentId.composer.get.queryOptions({
        input: { params: { agent_id: agentId } },
        meta: { errorToast: false },
      }),
    [agentId],
  )
  const pendingCallAdditionsRef = useRefWithInit(
    () => new Map<string, ComposerSavePayloadWritable>(),
  )
  const enabledRef = useRef(enabled)
  const publishInFlightRef = useRef(false)
  useEffect(() => {
    enabledRef.current = enabled
  }, [enabled])

  const getCurrentPermissions = useCallback(
    () =>
      getAgentACLCapabilities(
        queryClient.getQueryData(
          consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: agentId } } }),
        )?.permission_keys,
        { resourceAccessConfigAvailable: store.get(resourceAccessConfigAvailableAtom) },
      ),
    [agentId, queryClient, store],
  )
  const readLatestComposer = useCallback(
    (): Promise<AgentAppComposerResponse> => queryClient.query({ ...composerOptions, staleTime: 0 }),
    [composerOptions, queryClient],
  )
  const { mutateAsync: saveComposerDraft } = useMutation(
    consoleQuery.agent.byAgentId.composer.put.mutationOptions({ meta: { errorToast: false } }),
  )
  const { mutateAsync: publishAgent, isPending: isPublishing } = useMutation(
    consoleQuery.agent.byAgentId.publish.post.mutationOptions({ meta: { errorToast: false } }),
  )
  // Every collaboration message replaces the draft object, so drafts are compared by their config.
  const getDraftConfig = useCallback(() => {
    const draft = store.get(agentComposerDraftAtom)
    return formStateToAgentSoulConfig({
      baseConfig: sharedConfig ?? baseConfig,
      formState: draft,
      currentModel: draft.model,
    })
  }, [baseConfig, sharedConfig, store])

  const saveAgentCall = async (command: AgentCallCommand) => {
    if (!enabledRef.current || !getCurrentPermissions().canEdit) return false

    const composer =
      (command.type === 'replace'
        ? undefined
        : queryClient.getQueryData(composerOptions.queryKey)) ?? (await readLatestComposer())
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
        if (uncertain && latest && isEqual(latest.agent_soul.call_agents, replacedCandidates)) {
          pendingCallAdditionsRef.current.delete(candidateKey)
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
      await saveComposerDraft({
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
        )
          return true
      }
      throw error
    }
  }

  const saveComposer = useSerialAsyncCallback((command: ComposerSaveCommand) =>
    command.type === 'set-allow-temporary-agents'
      ? saveAllowTemporaryAgents(command.enabled)
      : saveAgentCall(command),
  )

  const saveDraft = useCallback(async () => {
    try {
      await flush()
    } catch (error) {
      toast.error(
        describeRequestError(
          error,
          tCommon(($) => $['api.actionFailed']),
        ),
      )
      throw error
    }
  }, [describeRequestError, flush, tCommon])

  const publishDraft = useCallback(async (): Promise<AgentConfigurePublishResult | false> => {
    if (
      !publishEnabled ||
      !getCurrentPermissions().canReleaseAndVersion ||
      publishInFlightRef.current
    )
      return false
    const draft = store.get(agentComposerDraftAtom)
    const configSnapshot = getDraftConfig()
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
      const soul =
        queryClient.getQueryData(composerOptions.queryKey)?.agent_soul ?? sharedConfig ?? baseConfig
      if (soul) {
        const permissions = getCurrentPermissions()
        const issues = await checkPromptAgentReferences({
          agentId,
          prompt: draft.prompt,
          candidates: soul.call_agents ?? [],
          canReadReferences: permissions.canEdit,
          queryClient,
        })
        if (!publishEnabled || !getCurrentPermissions().canReleaseAndVersion) return false
        if (issues.length) {
          showCallAgentPublishError(issues, tAgent)
          return false
        }
      }
      if (draft.tools.length && !(await checkTools(draft, configSnapshot))) return false
      if (!isEqual(getDraftConfig(), configSnapshot)) return false
      // The server serializes publication with edits; only acknowledged updates are guaranteed to be included.
      await flush()
      if (!getCurrentPermissions().canReleaseAndVersion) return false
      const published = await publishAgent({ params: { agent_id: agentId }, body: {} })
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
    }
  }, [
    agentId,
    agentName,
    baseConfig,
    checkTools,
    composerOptions.queryKey,
    flush,
    getCurrentPermissions,
    getDraftConfig,
    getKnowledgeValidationMessage,
    publishAgent,
    publishEnabled,
    queryClient,
    sharedConfig,
    store,
    tAgent,
    tCommon,
  ])

  const preparePreview = async () => {
    await saveDraft()
    const snapshot = getDraftConfig()
    if (
      !(await checkTools(store.get(agentComposerDraftAtom), snapshot)) ||
      !isEqual(getDraftConfig(), snapshot)
    )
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
    hasDraftConflict: false,
    isPublishing,
    publishDraft,
    saveDraft,
  }
}
