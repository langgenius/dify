import { consoleQuery } from '@dify/web-sdk/console'
import { deploymentEditionAtom } from '@dify/web-sdk/state'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'

export function useKnowledgeBatchUpload() {
  const deploymentEdition = useAtomValue(deploymentEditionAtom)
  const { data: plan } = useQuery(
    consoleQuery.features.get.queryOptions({
      enabled: deploymentEdition === 'CLOUD',
      select: (data) => data.billing.subscription.plan,
    }),
  )

  // Match the legacy RAG uploader, including the conservative loading/error fallback.
  return deploymentEdition !== 'CLOUD' || plan === 'professional' || plan === 'team'
}
