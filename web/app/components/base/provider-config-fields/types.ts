import type { ProviderConfigResponse as ConsoleAuthProviderConfig } from '@dify/contracts/api/console/auth/types.gen'
import type {
  ProviderConfigResponse as ConsoleWorkspacesProviderConfig,
  CredentialValue,
  SecretState,
  SecretUpdatesPayload,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { ProviderConfigResponse as WebProviderConfig } from '@dify/contracts/api/web/types.gen'

/**
 * Generated OpenAPI `ProviderConfigResponse` discriminated union shared across Console
 * (`workspaces`, `auth`) and Web App (`web`) endpoints. Including all three generated unions
 * ensures any OpenAPI drift surfaces at type-check time.
 */
export type ContractProviderConfig =
  | ConsoleWorkspacesProviderConfig
  | ConsoleAuthProviderConfig
  | WebProviderConfig

/**
 * Subset of `ContractProviderConfig` rendered as form controls in credential/config forms.
 * Selector types (`app-selector`, `model-selector`, `array[tools]`) must be partitioned out
 * explicitly at the caller's contract boundary via `partitionProviderConfigs`.
 */
export type RenderableProviderConfig = Extract<
  ContractProviderConfig,
  { type: 'text-input' | 'secret-input' | 'boolean' | 'select' }
>

export type UnsupportedProviderConfig = Exclude<ContractProviderConfig, RenderableProviderConfig>

export type SelectProviderConfig = Extract<ContractProviderConfig, { type: 'select' }>

/**
 * Write-only secret state map keyed by `secret-input` field name, directly matching the Console
 * `secrets: Record<string, SecretState>` contract.
 */
export type ProviderSecretStates = Readonly<Record<string, SecretState>>

/**
 * Typed value extracted from `ProviderConfigFields`:
 * - `text-input` / `secret-input`: `string`
 * - `boolean`: `boolean`
 * - `select` (`multiple !== true`): `string`
 * - `select` (`multiple === true`): `string[]`
 */
export type ProviderConfigValue = string | boolean | string[]

export type ProviderConfigValues = Record<string, ProviderConfigValue>

/**
 * Write-only credential submission payload matching Console's `{ credentials, secret_updates }`
 * contract. `credentials` holds only non-secret fields; `secret_updates` holds only changed
 * `secret-input` fields (omitted keys keep stored secrets on the server).
 */
export type CredentialSecretPayload = {
  credentials: Record<string, CredentialValue>
  secret_updates: NonNullable<SecretUpdatesPayload>
}
