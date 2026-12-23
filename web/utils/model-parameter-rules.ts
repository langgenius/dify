import { consoleClient } from '@/service/console'

// Loaded on demand so that model parameter helpers do not pull in the Console client.
export const fetchParameterRules = (provider: string, model: string) =>
  consoleClient.workspaces.current.modelProviders.byProvider.models.parameterRules.get({
    params: { provider },
    query: { model },
  })
