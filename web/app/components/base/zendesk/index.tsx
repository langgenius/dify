import { useQuery } from '@tanstack/react-query'
import { IS_PROD, ZENDESK_WIDGET_KEY } from '@/config'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { isClient } from '@/utils/client'
import { getRuntimeCspNonce } from '@/utils/csp-nonce'
import { ZendeskScript } from './script'

export function Zendesk() {
  const { data: systemFeatures } = useQuery({
    ...systemFeaturesQueryOptions(),
    enabled: isClient && Boolean(ZENDESK_WIDGET_KEY),
  })

  if (!ZENDESK_WIDGET_KEY) return null
  if (!systemFeatures || systemFeatures.deployment_edition !== 'CLOUD') return null

  const nonce = IS_PROD ? (getRuntimeCspNonce() ?? '') : ''
  return <ZendeskScript nonce={nonce} widgetKey={ZENDESK_WIDGET_KEY} />
}
