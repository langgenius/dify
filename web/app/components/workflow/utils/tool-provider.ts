import type { ToolWithProvider } from '../types'
import type { CollectionProviderType } from '@/app/components/tools/types'
import { matchesProviderReference } from '@/utils/provider-reference'

export type ToolProviderCollections = {
  buildInTools?: ToolWithProvider[]
  customTools?: ToolWithProvider[]
  workflowTools?: ToolWithProvider[]
  mcpTools?: ToolWithProvider[]
}

export function getToolProviders(
  type: CollectionProviderType | undefined,
  lists: ToolProviderCollections,
) {
  switch (type) {
    case 'api':
      return lists.customTools
    case 'mcp':
      return lists.mcpTools
    case 'workflow':
      return lists.workflowTools
    case 'plugin':
    case 'builtin':
      return lists.buildInTools
    case undefined:
      // Old DSLs omit the type. A name is only unambiguous after all four lists have loaded.
      if (!lists.buildInTools || !lists.customTools || !lists.workflowTools || !lists.mcpTools)
        return undefined
      return [
        ...lists.buildInTools,
        ...lists.customTools,
        ...lists.workflowTools,
        ...lists.mcpTools,
      ]
    default:
      return []
  }
}

export function findToolProvider(
  providers: ToolWithProvider[] | undefined,
  reference: {
    provider_id?: string
    provider_name?: string
    provider_type?: CollectionProviderType
    plugin_id?: string
  },
) {
  if (!providers) return undefined
  const matches = providers.filter((provider) =>
    matchesProviderReference(provider, reference.provider_id || reference.provider_name),
  )
  if (matches.length) return matches.length === 1 ? matches[0] : undefined
  if (
    reference.provider_id &&
    (!reference.plugin_id ||
      reference.provider_type === 'mcp' ||
      reference.provider_type === 'api' ||
      reference.provider_type === 'workflow')
  )
    return undefined
  const candidates = reference.plugin_id
    ? providers.filter((provider) => provider.plugin_id === reference.plugin_id)
    : providers
  const named = candidates.filter((provider) => provider.name === reference.provider_name)
  if (named.length) return named.length === 1 ? named[0] : undefined
  return reference.plugin_id && candidates.length === 1 ? candidates[0] : undefined
}
