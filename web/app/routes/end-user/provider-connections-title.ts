import type { RouteTitleResolver } from '../title'
import { decodeConnectionProviderRouteParam } from '@/app/components/end-user/connections/provider-route'
import { getTranslation } from '@/i18n/translation'

export const resolveProviderConnectionsTitle: RouteTitleResolver = async ({ params }) => {
  const { provider = '' } = params
  const providerId = decodeConnectionProviderRouteParam(provider)
  const { t } = await getTranslation('app')
  const connectionsTitle = t(($) => $['endUser.connections'], { ns: 'app' })
  return connectionsTitle ? `${providerId} · ${connectionsTitle}` : providerId
}
