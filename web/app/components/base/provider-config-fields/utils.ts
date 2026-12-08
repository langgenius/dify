import type {
  CredentialValue,
  SecretUpdatesPayload,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type {
  ContractProviderConfig,
  CredentialSecretPayload,
  ProviderConfigValue,
  ProviderConfigValues,
  RenderableProviderConfig,
  UnsupportedProviderConfig,
} from './types'

/**
 * Enforces compile-time exhaustiveness on `ContractProviderConfig['type']` without throwing at
 * runtime if a newer backend sends a forward-compatible type to an older cached client.
 */
function assertExhaustiveType(_value: never): void {}

export function isRenderableProviderConfig(
  config: ContractProviderConfig,
): config is RenderableProviderConfig {
  switch (config.type) {
    case 'text-input':
    case 'secret-input':
    case 'boolean':
    case 'select':
      return true
    case 'app-selector':
    case 'model-selector':
    case 'array[tools]':
      return false
    default:
      assertExhaustiveType(config)
      return false
  }
}

/**
 * Splits raw backend `ProviderConfigResponse[]` into renderable configs and unsupported selector
 * configs so callers handle unsupported fields explicitly instead of silently hiding them.
 */
export function partitionProviderConfigs(configs: readonly ContractProviderConfig[]): {
  renderable: RenderableProviderConfig[]
  unsupported: UnsupportedProviderConfig[]
} {
  const renderable: RenderableProviderConfig[] = []
  const unsupported: UnsupportedProviderConfig[] = []

  for (const config of configs) {
    if (isRenderableProviderConfig(config)) renderable.push(config)
    else unsupported.push(config)
  }

  return { renderable, unsupported }
}

export function coerceProviderConfigValue(
  config: ContractProviderConfig,
  rawValue: unknown,
): ProviderConfigValue | undefined {
  if (rawValue === null || rawValue === undefined) return undefined

  switch (config.type) {
    case 'text-input':
    case 'secret-input':
      if (typeof rawValue === 'string') return rawValue
      if (typeof rawValue === 'number' && Number.isFinite(rawValue)) return String(rawValue)
      return undefined
    case 'boolean':
      return typeof rawValue === 'boolean' ? rawValue : undefined
    case 'select':
      if (config.multiple) {
        if (Array.isArray(rawValue)) {
          const validItems = rawValue.filter(
            (item): item is string => typeof item === 'string' && item.length > 0,
          )
          return Array.from(new Set(validItems))
        }
        if (typeof rawValue === 'string' && rawValue.length > 0) return [rawValue]
        if (typeof rawValue === 'number' && Number.isFinite(rawValue)) return [String(rawValue)]
        return undefined
      }
      if (typeof rawValue === 'string' && rawValue.length > 0) return rawValue
      if (typeof rawValue === 'number' && Number.isFinite(rawValue)) return String(rawValue)
      return undefined
    case 'app-selector':
    case 'model-selector':
    case 'array[tools]':
      return undefined
    default:
      assertExhaustiveType(config)
      return undefined
  }
}

function coerceSubmittedValue(
  config: RenderableProviderConfig,
  rawValue: unknown,
): ProviderConfigValue | undefined {
  const normalizedRaw =
    config.type === 'boolean' && typeof rawValue === 'string'
      ? rawValue === 'true'
        ? true
        : rawValue === 'false'
          ? false
          : undefined
      : rawValue

  return coerceProviderConfigValue(config, normalizedRaw)
}

/**
 * Resolves initial values for non-secret fields on mount.
 * `secret-input` fields are write-only and intentionally skipped so legacy masked values returned
 * by backend endpoints are never read or prefilled into inputs.
 */
export function getInitialProviderConfigValues(
  configs: readonly RenderableProviderConfig[],
  overrides?: Readonly<Record<string, unknown>>,
): ProviderConfigValues {
  const initialValues: ProviderConfigValues = {}

  for (const config of configs) {
    if (config.type === 'secret-input') continue

    const coercedOverride =
      overrides !== undefined && Object.hasOwn(overrides, config.name)
        ? coerceProviderConfigValue(config, overrides[config.name])
        : undefined

    const resolved =
      coercedOverride !== undefined
        ? coercedOverride
        : coerceProviderConfigValue(config, config.default)

    if (resolved !== undefined) initialValues[config.name] = resolved
  }

  return initialValues
}

/**
 * Extracts flat typed `ProviderConfigValues` from Base UI `<Form onFormSubmit>` values.
 * Used by create-only endpoints without `secret_updates` (such as Web App connections).
 */
export function extractProviderConfigValues(
  configs: readonly RenderableProviderConfig[],
  formValues: Readonly<Record<string, unknown>>,
): ProviderConfigValues {
  const extracted: ProviderConfigValues = {}

  for (const config of configs) {
    if (!Object.hasOwn(formValues, config.name)) continue
    const coerced = coerceSubmittedValue(config, formValues[config.name])
    if (coerced !== undefined) extracted[config.name] = coerced
  }

  return extracted
}

/**
 * Converts Base UI `<Form onFormSubmit>` values into the Console write-only secret contract
 * (`{ credentials, secret_updates }`):
 * - Non-secret fields go into `credentials`.
 * - Non-empty `secret-input` values go into `secret_updates`; empty inputs are omitted so stored
 *   secrets remain unchanged on edit (and unset optional secrets are not sent on create).
 */
export function buildCredentialSecretPayload(
  configs: readonly RenderableProviderConfig[],
  formValues: Readonly<Record<string, unknown>>,
): CredentialSecretPayload {
  const credentials: Record<string, CredentialValue> = {}
  const secretUpdates: NonNullable<SecretUpdatesPayload> = {}

  for (const config of configs) {
    if (!Object.hasOwn(formValues, config.name)) continue

    if (config.type === 'secret-input') {
      const coerced = coerceProviderConfigValue(config, formValues[config.name])
      if (typeof coerced === 'string' && coerced.trim().length > 0) {
        secretUpdates[config.name] = coerced
      }
      continue
    }

    const coerced = coerceSubmittedValue(config, formValues[config.name])
    if (coerced !== undefined && !(config.type === 'text-input' && coerced === '')) {
      credentials[config.name] = coerced
    }
  }

  return {
    credentials,
    secret_updates: secretUpdates,
  }
}

export function hasProviderConfigValue(
  config: RenderableProviderConfig,
  value: ProviderConfigValue | undefined,
): boolean {
  switch (config.type) {
    case 'text-input':
    case 'secret-input':
      return typeof value === 'string' && value.trim().length > 0
    case 'boolean':
      return typeof value === 'boolean'
    case 'select':
      if (config.multiple) return Array.isArray(value) && value.length > 0
      return typeof value === 'string' && value.length > 0
    default:
      assertExhaustiveType(config)
      return true
  }
}

export function isSafeHelpUrl(url: string | null | undefined): url is string {
  if (!url) return false
  try {
    const parsed = new URL(url)
    return parsed.protocol === 'https:' || parsed.protocol === 'http:'
  } catch {
    return false
  }
}
