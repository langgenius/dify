import type { IntegrationSection } from '@/app/components/integrations/routes'
import { useSyncExternalStore } from 'react'
import { buildMarketplaceUrlPathByIntegrationSection } from '@/app/components/integrations/routes'
import { useMarketplace } from '@/features/marketplace/client'

const subscribe = () => () => {}
const getOrigin = () => window.location.origin
const getServerOrigin = () => ''

export function useIntegrationMarketplaceHref(section: IntegrationSection) {
  const marketplace = useMarketplace()
  const source = useSyncExternalStore(subscribe, getOrigin, getServerOrigin)

  return marketplace?.page(buildMarketplaceUrlPathByIntegrationSection(section), undefined, source)
}
