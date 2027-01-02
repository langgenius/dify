import type { AgentSoulConfig } from '@dify/contracts/api/console/agent/types.gen'
import type { AgentConfigureSoulSource } from './state'
import { useMutation } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'

export function usePrepareAgentBuildDraftBeforeRun({
  agentId,
  buildDraftAgentSoulConfig,
  isBuildDraftActive,
  rebaseComposerDraft,
  saveDraft,
  setSoulSourceOverride,
}: {
  agentId?: string
  buildDraftAgentSoulConfig?: AgentSoulConfig
  isBuildDraftActive: boolean
  rebaseComposerDraft?: (agentSoulConfig?: AgentSoulConfig) => void
  saveDraft: () => Promise<unknown>
  setSoulSourceOverride?: (source: AgentConfigureSoulSource) => void
}) {
  const { t } = useTranslation(['common'])
  const checkoutBuildDraftMutation = useMutation(
    consoleQuery.agent.byAgentId.buildDraft.checkout.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: checkoutBuildDraft, isPending: isCheckingOutBuildDraft } =
    checkoutBuildDraftMutation

  const checkoutBuildDraftFromNormalDraft = async (force: boolean) => {
    if (!agentId) return

    const buildDraft = await checkoutBuildDraft({
      params: {
        agent_id: agentId,
      },
      body: {
        force,
      },
    }).catch((error: unknown) => {
      toast.error(getErrorMessage(error) ?? t(($) => $['api.actionFailed']))
      throw error
    })
    rebaseComposerDraft?.(buildDraft.agent_soul)
    setSoulSourceOverride?.('build-draft')
    return buildDraft.agent_soul
  }

  const prepareBuildDraftBeforeRun = async () => {
    if (!agentId) return

    await saveDraft()

    if (isBuildDraftActive) return buildDraftAgentSoulConfig

    return checkoutBuildDraftFromNormalDraft(false)
  }
  const forceCheckoutBuildDraft = () => checkoutBuildDraftFromNormalDraft(true)

  return {
    forceCheckoutBuildDraft,
    isCheckingOutBuildDraft,
    prepareBuildDraftBeforeRun,
  }
}
