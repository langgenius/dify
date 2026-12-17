import type { Credential } from '../types'
import { CredentialTypeEnum } from '../types'

export type AuthorizationTab = 'workspace-auth' | 'app-user-auth' | 'reuse-from-node'

type OAuthClientDraft = { type: 'default' | 'custom' }

export type AppUserAuthDraft = {
  oauthEnabled: boolean
  apiKeyEnabled: boolean
  description: string
  client?: OAuthClientDraft
  testCredentialId?: string | null
}

export type AppUserAuthErrors = {
  methods: boolean
  oauthClient: boolean
  description: boolean
}

export const isTestCredentialMethodEnabled = (
  credential: Credential,
  { oauthEnabled, apiKeyEnabled }: Pick<AppUserAuthDraft, 'oauthEnabled' | 'apiKeyEnabled'>,
) => (credential.credential_type === CredentialTypeEnum.OAUTH2 ? oauthEnabled : apiKeyEnabled)

export const createAppUserAuthDraft = ({
  canOAuth = true,
  canApiKey = true,
  defaultClientAvailable = false,
}: {
  canOAuth?: boolean
  canApiKey?: boolean
  defaultClientAvailable?: boolean
} = {}): AppUserAuthDraft => ({
  oauthEnabled: canOAuth,
  apiKeyEnabled: canApiKey,
  description: '',
  client: defaultClientAvailable ? { type: 'default' } : undefined,
})

export const validateAppUserAuth = (draft: AppUserAuthDraft): AppUserAuthErrors => ({
  methods: !draft.oauthEnabled && !draft.apiKeyEnabled,
  oauthClient: draft.oauthEnabled && !draft.client,
  description: !draft.description.trim() || draft.description.length > 50,
})
