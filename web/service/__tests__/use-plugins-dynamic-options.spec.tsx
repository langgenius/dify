import { toolDynamicOptionsQueryOptions } from '@/service/plugin-list-queries'
import { createConsoleQueryClient } from '@/test/console/query-data'

const { mockDynamicOptionsGet, mockDynamicTreeGet } = vi.hoisted(() => ({
  mockDynamicOptionsGet: vi.fn(),
  mockDynamicTreeGet: vi.fn(),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.plugin.parameters.dynamicOptions.get': (input) =>
        mockDynamicOptionsGet(input),
      'workspaces.current.plugin.parameters.dynamicTreeOptions.get': (input) =>
        mockDynamicTreeGet(input),
    }),
  }
})

describe('dynamic plugin option hooks', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('should request dynamic options with credential and sibling parameter values', async () => {
    mockDynamicOptionsGet.mockResolvedValue({ options: [] })
    const data = await createConsoleQueryClient().query(
      toolDynamicOptionsQueryOptions(
        {
          plugin_id: 'plugin-1',
          provider: 'provider-1',
          action: 'search',
          parameter: 'region',
          credential_id: 'credential-1',
          parameter_values: { region: 'us' },
        },
        false,
        true,
      ),
    )

    expect(data).toEqual([])
    expect(mockDynamicOptionsGet).toHaveBeenCalledWith({
      query: {
        plugin_id: 'plugin-1',
        provider: 'provider-1',
        action: 'search',
        parameter: 'region',
        provider_type: 'tool',
        credential_id: 'credential-1',
        parameter_values: JSON.stringify({ region: 'us' }),
      },
    })
  })

  it('should omit empty credential and parameter values from dynamic option requests', async () => {
    mockDynamicOptionsGet.mockResolvedValue({ options: [] })
    const data = await createConsoleQueryClient().query(
      toolDynamicOptionsQueryOptions(
        {
          plugin_id: 'plugin-1',
          provider: 'provider-1',
          action: 'search',
          parameter: 'region',
          parameter_values: {},
        },
        false,
        true,
      ),
    )

    expect(data).toEqual([])
    expect(mockDynamicOptionsGet).toHaveBeenCalledWith({
      query: {
        plugin_id: 'plugin-1',
        provider: 'provider-1',
        action: 'search',
        parameter: 'region',
        provider_type: 'tool',
      },
    })
  })

  it('should map tree option labels, icons, and nested children', async () => {
    mockDynamicTreeGet.mockResolvedValue({
      options: [
        {
          value: 'parent',
          icon: null,
          label: { en_US: 'Parent' },
          children: [
            {
              value: 'child',
              icon: '/child.svg',
              label: {
                en_US: 'Child',
                zh_Hans: '子节点',
                ja_JP: '子',
                pt_BR: 'Filho',
              },
            },
          ],
        },
      ],
    })
    const data = await createConsoleQueryClient().query(
      toolDynamicOptionsQueryOptions(
        {
          plugin_id: 'plugin-1',
          provider: 'provider-1',
          action: 'search',
          parameter: 'category',
          credential_id: 'credential-1',
          parameter_values: { region: 'us' },
        },
        true,
        true,
      ),
    )

    expect(mockDynamicTreeGet).toHaveBeenCalledWith({
      query: {
        plugin_id: 'plugin-1',
        provider: 'provider-1',
        action: 'search',
        parameter: 'category',
        credential_id: 'credential-1',
        parameter_values: JSON.stringify({ region: 'us' }),
      },
    })
    expect(data).toEqual([
      {
        value: 'parent',
        label: { en_US: 'Parent', zh_Hans: 'Parent' },
        show_on: [],
        icon: undefined,
        children: [
          {
            value: 'child',
            label: { en_US: 'Child', zh_Hans: '子节点', ja_JP: '子', pt_BR: 'Filho' },
            show_on: [],
            icon: '/child.svg',
            children: undefined,
          },
        ],
      },
    ])
  })
})
