import { systemFeaturesQueryOptions } from '@dify/web-sdk/state'
import { getRuntimeCspNonce, IS_PROD } from '@dify/web-sdk/utils'
import { useQuery } from '@tanstack/react-query'
import { ZENDESK_WIDGET_KEY } from '../config'
import { ZendeskScript } from './script'

export function Zendesk() {
  const { data: systemFeatures } = useQuery({
    ...systemFeaturesQueryOptions(),
    enabled: Boolean(ZENDESK_WIDGET_KEY),
  })

  if (!ZENDESK_WIDGET_KEY) return null
  if (!systemFeatures || systemFeatures.deployment_edition !== 'CLOUD') return null

  const nonce = IS_PROD ? (getRuntimeCspNonce() ?? '') : ''
  return <ZendeskScript nonce={nonce} widgetKey={ZENDESK_WIDGET_KEY} />
}
