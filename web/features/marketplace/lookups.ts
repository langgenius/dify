import { marketplaceClient } from '@/service/marketplace'

// One-off Marketplace lookups for Console flows that resolve a package before installing it or
// redirecting to it, on the server or in an event handler. Rendered data uses `marketplaceQuery`.

type MarketplacePluginId = {
  org: string
  name: string
}

export const fetchMarketplacePluginDetail = ({ org, name }: MarketplacePluginId) =>
  marketplaceClient.pluginDetail({ params: { organization: org, pluginName: name } })

export const fetchMarketplacePluginByIdentifier = (uniqueIdentifier: string) =>
  marketplaceClient.pluginByIdentifier({ query: { unique_identifier: uniqueIdentifier } })

export const fetchMarketplaceBundleDetail = ({
  org,
  name,
  version,
}: MarketplacePluginId & { version: string }) =>
  marketplaceClient.bundleDetail({ params: { organization: org, bundleName: name, version } })
