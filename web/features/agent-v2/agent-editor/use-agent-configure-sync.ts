import type {
  AgentPublishResponse,
  AgentSoulConfig,
} from '@dify/contracts/api/console/agent/types.gen'
import type { useAgentCollaboration } from './collaboration/use-agent-collaboration'
import type { AgentSoulConfigFormState } from '@/features/agent-v2/agent-composer/form-state'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import isEqual from 'fast-deep-equal'
import { useStore } from 'jotai'
import { useCallback, useRef } from 'react'
import { useTranslation } from 'react-i18next'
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
import { consoleClient, consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { getErrorMessage } from '@/utils/error-message'
import { useToolPreflight } from './use-tool-preflight'

export type AgentConfigurePublishResult = {
  kind: AgentPublishResponse['publication_kind']
  draft: AgentSoulConfigFormState
}

export function useAgentConfigureSync({
  agentId,
  agentName,
  baseConfig,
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
  const publishInFlightRef = useRef(false)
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
      toast.error(getErrorMessage(error) ?? tCommon(($) => $['api.actionFailed']))
      throw error
    } finally {
      publishInFlightRef.current = false
    }
  }, [
    agentId,
    agentName,
    flush,
    getCurrentPermissions,
    getDraftConfig,
    getKnowledgeValidationMessage,
    publishAgent,
    publishEnabled,
    store,
    tCommon,
    checkTools,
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

  return { preparePreview, isPublishing, publishDraft, saveDraft }
}
