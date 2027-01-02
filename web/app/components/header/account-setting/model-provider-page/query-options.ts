import { skipToken } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'
import { normalizeModelParameterRule, normalizeModelProvider } from './utils'

export const modelParameterRulesQueryOptions = ({
  provider,
  model,
  enabled = true,
}: {
  provider?: string
  model?: string
  enabled?: boolean
}) =>
  consoleQuery.workspaces.current.modelProviders.byProvider.models.parameterRules.get.queryOptions({
    input: provider && model && enabled ? { params: { provider }, query: { model } } : skipToken,
    select: (response) => ({ data: response.data.map(normalizeModelParameterRule) }),
  })

// ModelProvider is the UI's view of the provider list, with credential schemas as form schemas.
export const modelProviderDetailsQueryOptions = () =>
  consoleQuery.workspaces.current.modelProviders.get.queryOptions({
    input: {},
    select: (response) => ({ data: response.data.map(normalizeModelProvider) }),
  })
