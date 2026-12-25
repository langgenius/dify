import type { AgentSoulConfig } from '@dify/contracts/api/console/agent/types.gen'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useCallback, useEffect, useRef } from 'react'
import { runWithCleanup } from '@/utils/run-with-cleanup'

export function useAgentBuildDraftRefresh({
  refetchBuildDraft,
  rebaseComposerDraft,
}: {
  refetchBuildDraft: () => Promise<{ data?: { agent_soul?: AgentSoulConfig } }>
  rebaseComposerDraft: (agentSoulConfig: AgentSoulConfig) => void
}) {
  const refreshTimeout = useTimeout()
  const generationRef = useRef(0)

  const cancelBuildDraftRefresh = useCallback(() => {
    generationRef.current += 1
    refreshTimeout.clear()
  }, [refreshTimeout])

  const refreshBuildDraftAfterBuildChat = useCallback(
    (onRefreshed?: () => void) => {
      cancelBuildDraftRefresh()
      const generation = generationRef.current
      refreshTimeout.start(1000, () => {
        void (async () => {
          return await runWithCleanup(
            async () => {
              try {
                const result = await refetchBuildDraft()
                if (generation !== generationRef.current) return
                const config = result.data?.agent_soul
                if (config) rebaseComposerDraft(config)
              } catch {}
            },
            () => {
              if (generation === generationRef.current) onRefreshed?.()
            },
          )
        })()
      })
    },
    [cancelBuildDraftRefresh, rebaseComposerDraft, refetchBuildDraft, refreshTimeout],
  )

  useEffect(() => cancelBuildDraftRefresh, [cancelBuildDraftRefresh])

  return { cancelBuildDraftRefresh, refreshBuildDraftAfterBuildChat }
}
