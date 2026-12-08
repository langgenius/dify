import type { RenderableProviderConfig } from '../types'

export const fullConfigs: RenderableProviderConfig[] = [
  {
    name: 'endpoint',
    type: 'text-input',
    required: true,
    label: { en_US: 'Endpoint URL' },
    placeholder: { en_US: 'https://api.example.com' },
    help: { en_US: 'Base URL for API requests' },
  },
  {
    name: 'api_key',
    type: 'secret-input',
    required: true,
    label: { en_US: 'API Key' },
    placeholder: { en_US: 'sk-...' },
    help: { en_US: 'Get your API key' },
    url: 'https://docs.example.com/api-key',
  },
  {
    name: 'verify_ssl',
    type: 'boolean',
    required: true,
    label: { en_US: 'Verify SSL' },
    help: { en_US: 'Validate TLS certificates' },
  },
  {
    name: 'region',
    type: 'select',
    required: true,
    label: { en_US: 'Region' },
    help: { en_US: 'API deployment region' },
    options: [
      { value: 'us', label: { en_US: 'United States' } },
      { value: 'eu', label: { en_US: 'Europe' } },
    ],
  },
  {
    name: 'scopes',
    type: 'select',
    multiple: true,
    required: true,
    label: { en_US: 'Scopes' },
    options: [
      { value: 'read', label: { en_US: 'Read' } },
      { value: 'write', label: { en_US: 'Write' } },
    ],
  },
]
