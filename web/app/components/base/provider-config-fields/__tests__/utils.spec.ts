import type { ProviderConfigResponse as ConsoleAuthProviderConfig } from '@dify/contracts/api/console/auth/types.gen'
import type { ProviderConfigResponse as ConsoleProviderConfig } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ProviderConfigResponse as WebProviderConfig } from '@dify/contracts/api/web/types.gen'
import type { ContractProviderConfig, RenderableProviderConfig } from '../types'
import {
  buildCredentialSecretPayload,
  coerceProviderConfigValue,
  extractProviderConfigValues,
  getInitialProviderConfigValues,
  hasProviderConfigValue,
  isRenderableProviderConfig,
  isSafeHelpUrl,
  partitionProviderConfigs,
} from '../utils'

describe('provider-config-fields utils', () => {
  describe('isRenderableProviderConfig and partitionProviderConfigs', () => {
    it.each<{ config: ConsoleProviderConfig; expected: boolean }>([
      { config: { name: 'host', type: 'text-input' }, expected: true },
      { config: { name: 'token', type: 'secret-input' }, expected: true },
      { config: { name: 'verify_ssl', type: 'boolean' }, expected: true },
      { config: { name: 'region', type: 'select', options: [] }, expected: true },
      { config: { name: 'app', type: 'app-selector', scope: 'all' }, expected: false },
      { config: { name: 'model', type: 'model-selector', scope: 'llm' }, expected: false },
      { config: { name: 'tools', type: 'array[tools]', scope: 'all' }, expected: false },
    ])('returns $expected for type "$config.type"', ({ config, expected }) => {
      expect(isRenderableProviderConfig(config)).toBe(expected)
    })

    it('partitions renderable and unsupported configs explicitly using the union discriminator', () => {
      const rawConfigs: ContractProviderConfig[] = [
        { name: 'api_key', type: 'secret-input', required: true },
        { name: 'app_id', type: 'app-selector', required: true, scope: 'workflow' },
        { name: 'region', type: 'select', options: [] },
        { name: 'model', type: 'model-selector', scope: 'llm' },
      ]

      const { renderable, unsupported } = partitionProviderConfigs(rawConfigs)
      expect(renderable.map((c) => c.name)).toEqual(['api_key', 'region'])
      expect(unsupported.map((c) => c.name)).toEqual(['app_id', 'model'])
      expect(unsupported.map((c) => c.scope)).toEqual(['workflow', 'llm'])
    })

    it('accepts Web App and Console Auth ProviderConfigResponse unions identically', () => {
      const webConfig: WebProviderConfig = {
        name: 'api_key',
        type: 'secret-input',
        required: true,
        label: { en_US: 'API Key' },
      }
      const authConfig: ConsoleAuthProviderConfig = {
        name: 'client_secret',
        type: 'secret-input',
        required: true,
        label: { en_US: 'Client Secret' },
      }
      expect(isRenderableProviderConfig(webConfig)).toBe(true)
      expect(isRenderableProviderConfig(authConfig)).toBe(true)
    })

    it('degrades safely without throwing on a forward-compatible unknown runtime type', () => {
      const futureConfig = {
        name: 'future_field',
        type: 'future-widget',
      } as unknown as ContractProviderConfig

      expect(isRenderableProviderConfig(futureConfig)).toBe(false)
      expect(coerceProviderConfigValue(futureConfig, 'abc')).toBeUndefined()
      expect(partitionProviderConfigs([futureConfig])).toEqual({
        renderable: [],
        unsupported: [futureConfig],
      })
    })
  })

  describe('coerceProviderConfigValue', () => {
    it('coerces text-input and secret-input values safely', () => {
      const textConfig: RenderableProviderConfig = { name: 'host', type: 'text-input' }
      const secretConfig: RenderableProviderConfig = { name: 'token', type: 'secret-input' }

      expect(coerceProviderConfigValue(textConfig, 'https://api.example.com')).toBe(
        'https://api.example.com',
      )
      expect(coerceProviderConfigValue(textConfig, '')).toBe('')
      expect(coerceProviderConfigValue(textConfig, 8080)).toBe('8080')
      expect(coerceProviderConfigValue(textConfig, Number.NaN)).toBeUndefined()
      expect(coerceProviderConfigValue(textConfig, Number.POSITIVE_INFINITY)).toBeUndefined()
      expect(coerceProviderConfigValue(textConfig, true)).toBeUndefined()
      expect(coerceProviderConfigValue(secretConfig, 'sk-123')).toBe('sk-123')
      expect(coerceProviderConfigValue(secretConfig, null)).toBeUndefined()
    })

    it('coerces boolean values and preserves false', () => {
      const boolConfig: RenderableProviderConfig = { name: 'verify_ssl', type: 'boolean' }

      expect(coerceProviderConfigValue(boolConfig, false)).toBe(false)
      expect(coerceProviderConfigValue(boolConfig, true)).toBe(true)
      expect(coerceProviderConfigValue(boolConfig, 'false')).toBeUndefined()
      expect(coerceProviderConfigValue(boolConfig, 0)).toBeUndefined()
    })

    it('coerces single and multiple select values, rejecting empty strings and deduplicating', () => {
      const singleSelect: RenderableProviderConfig = {
        name: 'region',
        type: 'select',
        multiple: false,
        options: [],
      }
      const multiSelect: RenderableProviderConfig = {
        name: 'scopes',
        type: 'select',
        multiple: true,
        options: [],
      }

      expect(coerceProviderConfigValue(singleSelect, 'us-east-1')).toBe('us-east-1')
      expect(coerceProviderConfigValue(singleSelect, 1)).toBe('1')
      expect(coerceProviderConfigValue(singleSelect, '')).toBeUndefined()
      expect(coerceProviderConfigValue(singleSelect, ['us-east-1'])).toBeUndefined()

      expect(coerceProviderConfigValue(multiSelect, ['read', '', 42, 'write', 'read'])).toEqual([
        'read',
        'write',
      ])
      expect(coerceProviderConfigValue(multiSelect, [''])).toEqual([])
      expect(coerceProviderConfigValue(multiSelect, 'read')).toEqual(['read'])
      expect(coerceProviderConfigValue(multiSelect, 2)).toEqual(['2'])
      expect(coerceProviderConfigValue(multiSelect, '')).toBeUndefined()
      expect(coerceProviderConfigValue(multiSelect, [])).toEqual([])
    })
  })

  describe('getInitialProviderConfigValues', () => {
    const configs: RenderableProviderConfig[] = [
      { name: 'base_url', type: 'text-input', default: 'https://api.example.com' },
      { name: 'port', type: 'text-input', default: 443 },
      { name: 'api_key', type: 'secret-input', default: 'should-never-prefill' },
      { name: 'verify_ssl', type: 'boolean', default: false },
      { name: 'region', type: 'select', default: 'us', options: [] },
      { name: 'scopes', type: 'select', multiple: true, default: 'read', options: [] },
    ]

    it('extracts typed defaults for non-secret fields, preserves false, and never prefills secrets', () => {
      expect(getInitialProviderConfigValues(configs)).toEqual({
        base_url: 'https://api.example.com',
        port: '443',
        verify_ssl: false,
        region: 'us',
        scopes: ['read'],
      })
    })

    it('merges valid overrides, preserves intentional empty overrides, falls back on invalid overrides, and ignores masked secrets', () => {
      const values = getInitialProviderConfigValues(configs, {
        base_url: '',
        port: Number.NaN,
        api_key: 'sk******6789',
        verify_ssl: 'not-a-bool',
        region: null,
        scopes: [],
        unknown_key: 'ignored',
      })

      expect(values).toEqual({
        base_url: '',
        port: '443',
        verify_ssl: false,
        region: 'us',
        scopes: [],
      })
      expect('api_key' in values).toBe(false)
    })
  })

  describe('extractProviderConfigValues and buildCredentialSecretPayload', () => {
    const configs: RenderableProviderConfig[] = [
      { name: 'endpoint', type: 'text-input' },
      { name: 'api_key', type: 'secret-input', required: true },
      { name: 'optional_secret', type: 'secret-input', required: false },
      { name: 'verify_ssl', type: 'boolean' },
      { name: 'region', type: 'select', options: [] },
      { name: 'scopes', type: 'select', multiple: true, options: [] },
    ]

    it('extracts flat typed values for create-only endpoints', () => {
      expect(
        extractProviderConfigValues(configs, {
          endpoint: 'https://api.dify.ai',
          api_key: 'sk-123',
          verify_ssl: 'false',
          region: 'eu',
          scopes: ['read', 'write'],
          extra_sibling_field: 'ignored',
        }),
      ).toEqual({
        endpoint: 'https://api.dify.ai',
        api_key: 'sk-123',
        verify_ssl: false,
        region: 'eu',
        scopes: ['read', 'write'],
      })
    })

    it('omits unchanged, empty, and whitespace-only secret fields from secret_updates and omits empty optional text-input from credentials', () => {
      expect(
        buildCredentialSecretPayload(configs, {
          endpoint: '',
          api_key: '',
          optional_secret: '   ',
          verify_ssl: false,
          region: 'eu',
          scopes: ['read'],
          extra_sibling_field: 'ignored',
        }),
      ).toEqual({
        credentials: {
          verify_ssl: false,
          region: 'eu',
          scopes: ['read'],
        },
        secret_updates: {},
      })
    })

    it('emits empty secret_updates object even when schema has no secret-input fields', () => {
      const nonSecretConfigs: RenderableProviderConfig[] = [
        { name: 'endpoint', type: 'text-input', required: true },
      ]
      expect(
        buildCredentialSecretPayload(nonSecretConfigs, { endpoint: 'https://api.dify.ai' }),
      ).toEqual({
        credentials: { endpoint: 'https://api.dify.ai' },
        secret_updates: {},
      })
    })

    it('routes non-empty secret values into secret_updates for both edit and create submissions', () => {
      expect(
        buildCredentialSecretPayload(configs, {
          endpoint: 'https://api.dify.ai',
          api_key: 'sk-new-secret',
          optional_secret: '',
          verify_ssl: true,
          region: '',
          scopes: [],
        }),
      ).toEqual({
        credentials: {
          endpoint: 'https://api.dify.ai',
          verify_ssl: true,
          scopes: [],
        },
        secret_updates: {
          api_key: 'sk-new-secret',
        },
      })
    })
  })

  describe('hasProviderConfigValue', () => {
    it('rejects empty and whitespace-only text/secret values, accepts boolean false, and rejects empty selects', () => {
      const textConfig: RenderableProviderConfig = { name: 'host', type: 'text-input' }
      const secretConfig: RenderableProviderConfig = { name: 'token', type: 'secret-input' }
      const boolConfig: RenderableProviderConfig = { name: 'verify_ssl', type: 'boolean' }
      const singleSelect: RenderableProviderConfig = { name: 'region', type: 'select', options: [] }
      const multiSelect: RenderableProviderConfig = {
        name: 'scopes',
        type: 'select',
        multiple: true,
        options: [],
      }

      expect(hasProviderConfigValue(textConfig, '   ')).toBe(false)
      expect(hasProviderConfigValue(textConfig, ' https://api.dify.ai ')).toBe(true)
      expect(hasProviderConfigValue(secretConfig, '')).toBe(false)
      expect(hasProviderConfigValue(secretConfig, 'sk-1')).toBe(true)
      expect(hasProviderConfigValue(boolConfig, false)).toBe(true)
      expect(hasProviderConfigValue(boolConfig, undefined)).toBe(false)
      expect(hasProviderConfigValue(singleSelect, '')).toBe(false)
      expect(hasProviderConfigValue(singleSelect, 'us')).toBe(true)
      expect(hasProviderConfigValue(multiSelect, [])).toBe(false)
      expect(hasProviderConfigValue(multiSelect, ['read'])).toBe(true)
    })
  })

  describe('isSafeHelpUrl', () => {
    it.each<{ url: string | null | undefined; expected: boolean }>([
      { url: 'https://docs.example.com/keys', expected: true },
      { url: 'http://localhost:8080/docs', expected: true },
      { url: 'javascript:alert(1)', expected: false },
      { url: 'data:text/html,<script>alert(1)</script>', expected: false },
      { url: 'ftp://files.example.com', expected: false },
      { url: '/relative/path', expected: false },
      { url: '', expected: false },
      { url: null, expected: false },
      { url: undefined, expected: false },
    ])('returns $expected for "$url"', ({ url, expected }) => {
      expect(isSafeHelpUrl(url)).toBe(expected)
    })
  })
})
