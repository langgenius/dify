import { resolveIntegrationsTitle } from '../integrations-title'

vi.mock('@/i18n/locale-files', () => import('@/test/locale-files'))

describe('integrations route metadata', () => {
  it.each([
    [['model-provider'], 'Model Provider · Integrations'],
    [['tools', 'built-in'], 'Tool Plugin · Integrations'],
    [['tools', 'api'], 'Swagger API as Tool · Integrations'],
    [['tools', 'workflow'], 'Workflow as Tool · Integrations'],
    [['tools', 'mcp'], 'MCP · Integrations'],
    [['data-source'], 'Data Source · Integrations'],
    [['custom-endpoint'], 'Custom Endpoint · Integrations'],
    [['file-scan'], 'File Security Scan · Integrations'],
    [['trigger'], 'Trigger · Integrations'],
    [['agent-strategy'], 'Agent Strategy · Integrations'],
    [['extension'], 'Extension · Integrations'],
  ])('provides metadata for /integrations/%s', async (slug, expectedTitle) => {
    await expect(
      resolveIntegrationsTitle({
        params: { '*': slug.join('/') },
        searchParams: new URLSearchParams(),
      }),
    ).resolves.toBe(expectedTitle)
  })
})
