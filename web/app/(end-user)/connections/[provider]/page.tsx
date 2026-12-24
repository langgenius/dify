import type { RouteMetadataArgs } from '@/app/route-handle'
import { useParams } from 'react-router'
import ProviderConnectionsPage from '@/app/components/end-user/connections/provider-connections-page'
import { decodeConnectionProviderRouteParam } from '@/app/components/end-user/connections/provider-route'
import { getRouteMetadata } from '@/app/route-metadata'

export async function generateMetadata({ params }: Pick<RouteMetadataArgs, 'params'>) {
  const { provider = '' } = params
  const providerId = decodeConnectionProviderRouteParam(provider)
  const metadata = await getRouteMetadata('app', ($) => $['endUser.connections'])
  const title =
    typeof metadata.title === 'string' ? `${providerId} · ${metadata.title}` : providerId
  return { ...metadata, title }
}

export default function Page() {
  const { provider = '' } = useParams<{ provider: string }>()
  const providerId = decodeConnectionProviderRouteParam(provider)
  return <ProviderConnectionsPage key={providerId} providerId={providerId} />
}
