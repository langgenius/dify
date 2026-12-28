import { useParams } from 'react-router'
import ProviderConnectionsPage from '@/app/components/end-user/connections/provider-connections-page'
import { decodeConnectionProviderRouteParam } from '@/app/components/end-user/connections/provider-route'

export function Component() {
  const { provider = '' } = useParams<{ provider: string }>()
  const providerId = decodeConnectionProviderRouteParam(provider)
  return <ProviderConnectionsPage key={providerId} providerId={providerId} />
}
