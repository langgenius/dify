import type { PluginPayload } from '../types'
import { useIsMutating } from '@tanstack/react-query'

export const saveApiKeyMutationKey = ({ category, provider }: PluginPayload) => [
  'plugin-auth',
  'api-key',
  category,
  provider,
]

export const oauthClientMutationKey = ({ category, provider }: PluginPayload) => [
  'plugin-auth',
  'oauth-client',
  category,
  provider,
]

/** Lets the owner of an API key dialog keep it open while its content saves. */
export const useIsSavingApiKey = (pluginPayload: PluginPayload) =>
  useIsMutating({ mutationKey: saveApiKeyMutationKey(pluginPayload) }) > 0

/** Lets the owner of an OAuth client dialog keep it open while its content saves or removes. */
export const useIsSavingOAuthClient = (pluginPayload: PluginPayload) =>
  useIsMutating({ mutationKey: oauthClientMutationKey(pluginPayload) }) > 0
