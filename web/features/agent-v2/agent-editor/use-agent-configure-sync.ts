'use client'

import type {
  AgentPublishResponse,
  AgentSoulConfig,
} from '@dify/contracts/api/console/agent/types.gen'
import type { useAgentCollaboration } from './collaboration/use-agent-collaboration'
import type { AgentSoulConfigFormState } from '@/features/agent-v2/agent-composer/form-state'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useAtomValue, useStore } from 'jotai'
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
import { agentComposerToolPresentationIdentitiesAtom } from '@/features/agent-v2/agent-composer/store-modules/tools'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import {
  getAgentToolPublishIssue,
  useAgentToolPresentation,
  useAgentToolProviderCatalog,
} from './tool-provider-catalog'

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
  const { t: tWorkflow } = useTranslation(['workflow'])
  const describeRequestError = useRequestErrorDescriber()
  const getKnowledgeValidationMessage = useKnowledgeValidationMessage()
  const toolPresentationIdentities = useAtomValue(agentComposerToolPresentationIdentitiesAtom)
  const toolProviderCatalog = useAgentToolProviderCatalog()
  const toolPresentation = useAgentToolPresentation(toolPresentationIdentities, toolProviderCatalog)
  const queryClient = useQueryClient()
  const store = useStore()
  const publishInFlightRef = useRef(false)
  const getCurrentPermissions = useCallback(
    () =>
      getAgentACLCapabilities(
        queryClient.getQueryData(
          consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: agentId } } }),
        )?.permission_keys,
      ),
    [agentId, queryClient],
  )
  const { mutateAsync: publishAgent, isPending: isPublishing } = useMutation(
    consoleQuery.agent.byAgentId.publish.post.mutationOptions({ meta: { errorToast: false } }),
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
    const configSnapshot = formStateToAgentSoulConfig({
      baseConfig: sharedConfig ?? baseConfig,
      formState: draft,
      currentModel: draft.model,
    })
    if (!configSnapshot.model?.model_provider || !configSnapshot.model.model) {
      toast.error(tCommon(($) => $['modelProvider.selectModel'], { ns: 'modelProvider' }))
      return false
    }
    const toolPublishIssue = getAgentToolPublishIssue(draft.tools, toolProviderCatalog)
    if (toolPublishIssue) {
      const toolName =
        toolPresentation.toolDisplayNameById.get(toolPublishIssue.tool.id) ??
        toolPublishIssue.tool.name
      toast.error(
        toolPublishIssue.type === 'uninstalled'
          ? tWorkflow(($) => $['nodes.agent.toolNotInstallTooltip'], {
              ns: 'workflow',
              tool: toolName,
            })
          : tWorkflow(($) => $['nodes.agent.toolNotAuthorizedTooltip'], {
              ns: 'workflow',
              tool: toolName,
            }),
      )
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
      toast.error(error instanceof Error ? error.message : tCommon(($) => $['api.actionFailed']))
      throw error
    } finally {
      publishInFlightRef.current = false
    }
  }, [
    agentId,
    agentName,
    baseConfig,
    sharedConfig,
    flush,
    getCurrentPermissions,
    getKnowledgeValidationMessage,
    publishAgent,
    publishEnabled,
    store,
    tCommon,
    toolProviderCatalog,
    toolPresentation.toolDisplayNameById,
    tWorkflow,
  ])

  return { isPublishing, publishDraft, saveDraft }
}
