import { createDatasourceProvider } from '@/app/components/rag-pipeline/__tests__/datasource-fixtures'
import { CollectionType } from '@/app/components/tools/types'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createToolProviderFixture } from '@/test/console/tool-provider-fixture'
import {
  createTriggerProviderResponseFixture,
  seedTriggerPlugins,
} from '@/test/console/trigger-plugins'
import { renderWorkflowHook as renderWorkflowHookBase } from '../../__tests__/workflow-test-env'
import { BlockEnum } from '../../types'
import { useGetToolIconSources, useToolIcon, useToolIconSources } from '../use-tool-icon'

const renderWorkflowHook = <T>(
  hook: () => T,
  options?: Parameters<typeof renderWorkflowHookBase>[1],
) => {
  const { queryClient } = createConsoleQueryWrapper()
  const tools = consoleQuery.workspaces.current.tools
  const fixtures = [
    [
      tools.builtin.get,
      {
        id: 'builtin-1',
        name: 'builtin',
        icon: '/builtin.svg',
        icon_dark: '/builtin-dark.svg',
        plugin_id: 'p1',
      },
    ],
    [tools.api.get, { id: 'custom-1', name: 'custom', icon: '/custom.svg', plugin_id: 'p2' }],
    [
      tools.workflow.get,
      { id: 'workflow-1', name: 'workflow-tool', icon: '/workflow.svg', plugin_id: 'p3' },
    ],
    [tools.mcp.get, { id: 'mcp-1', name: 'mcp-tool', icon: '/mcp.svg', plugin_id: 'p4' }],
  ] as const
  for (const [operation, provider] of fixtures)
    queryClient.setQueryData(operation.queryKey(), [createToolProviderFixture(provider)])
  seedTriggerPlugins(queryClient, [
    createTriggerProviderResponseFixture({
      name: 'trigger-1',
      plugin_id: 'trigger-1',
      icon: '/trigger.svg',
      icon_dark: '/trigger-dark.svg',
    }),
  ])
  return renderWorkflowHookBase(hook, { ...options, queryClient })
}

let mockTheme = 'light'
vi.mock('@/features/theme/hooks', () => ({
  useResolvedTheme: () => mockTheme,
}))

vi.mock('@/utils/var', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/utils/var')>()),
  basePath: '/dify',
}))

const baseNodeData = { title: '', desc: '' }

describe('useToolIcon', () => {
  beforeEach(() => {
    mockTheme = 'light'
  })

  it('should return empty string when no data', () => {
    const { result } = renderWorkflowHook(() => useToolIcon(undefined))
    expect(result.current).toBe('')
  })

  it('should find icon for TriggerPlugin node', () => {
    const data = {
      ...baseNodeData,
      type: BlockEnum.TriggerPlugin,
      plugin_id: 'trigger-1',
      provider_id: 'trigger-1',
      provider_name: 'trigger-1',
    }

    const { result } = renderWorkflowHook(() => useToolIcon(data))
    expect(result.current).toBe('/trigger.svg')
  })

  it('should find icon for Tool node (builtIn)', () => {
    const data = {
      ...baseNodeData,
      type: BlockEnum.Tool,
      provider_type: CollectionType.builtIn,
      provider_id: 'builtin-1',
      plugin_id: 'p1',
      provider_name: 'builtin',
    }

    const { result } = renderWorkflowHook(() => useToolIcon(data))
    expect(result.current).toBe('/builtin.svg')
  })

  it('keeps the saved MCP identity when the installed provider is unavailable', () => {
    const icon = { content: '🔗', background: '#ffead5' }
    const data = {
      ...baseNodeData,
      type: BlockEnum.Tool,
      provider_type: CollectionType.mcp,
      provider_id: 'removed-mcp',
      provider_name: 'removed-mcp',
      provider_icon: icon,
    }
    const { result } = renderWorkflowHook(() => useToolIconSources(data))
    expect(result.current.toolIcon).toEqual(icon)
    expect(result.current.toolProviderType).toBe('mcp')
  })

  it('should find icon for Tool node (custom)', () => {
    const data = {
      ...baseNodeData,
      type: BlockEnum.Tool,
      provider_type: CollectionType.custom,
      provider_id: 'custom-1',
      plugin_id: 'p2',
      provider_name: 'custom',
    }

    const { result } = renderWorkflowHook(() => useToolIcon(data))
    expect(result.current).toBe('/custom.svg')
  })

  it('keeps the saved API icon when only a different type matches the provider name', () => {
    const data = {
      ...baseNodeData,
      type: BlockEnum.Tool,
      provider_type: CollectionType.custom,
      provider_id: 'private-report',
      provider_name: 'mcp-tool',
      provider_icon: '/saved.svg',
    }
    const { result } = renderWorkflowHook(() => useToolIconSources(data))
    expect(result.current).toMatchObject({ toolIcon: '/saved.svg', toolProviderType: 'api' })
  })

  it('should use dark trigger and provider icons when available', () => {
    mockTheme = 'dark'

    const triggerData = {
      ...baseNodeData,
      type: BlockEnum.TriggerPlugin,
      plugin_id: 'trigger-1',
      provider_id: 'trigger-1',
      provider_name: 'trigger-1',
    }
    const providerFallbackData = {
      ...baseNodeData,
      type: BlockEnum.Tool,
      provider_type: CollectionType.builtIn,
      provider_id: 'missing-provider',
      provider_name: 'missing',
      provider_icon: '/fallback.svg',
      provider_icon_dark: '/fallback-dark.svg',
    }

    expect(renderWorkflowHook(() => useToolIcon(triggerData)).result.current).toBe(
      '/trigger-dark.svg',
    )
    expect(renderWorkflowHook(() => useToolIcon(providerFallbackData)).result.current).toBe(
      '/fallback-dark.svg',
    )
  })

  it('should resolve workflow, mcp and datasource icons', () => {
    const workflowData = {
      ...baseNodeData,
      type: BlockEnum.Tool,
      provider_type: CollectionType.workflow,
      provider_id: 'workflow-1',
      provider_name: 'workflow-tool',
    }
    const mcpData = {
      ...baseNodeData,
      type: BlockEnum.Tool,
      provider_type: CollectionType.mcp,
      provider_id: 'mcp-1',
      provider_name: 'mcp-tool',
    }
    const dataSourceData = {
      ...baseNodeData,
      type: BlockEnum.DataSource,
      plugin_id: 'datasource-1',
    }

    expect(renderWorkflowHook(() => useToolIcon(workflowData)).result.current).toBe('/workflow.svg')
    expect(renderWorkflowHook(() => useToolIcon(mcpData)).result.current).toBe('/mcp.svg')
    expect(
      renderWorkflowHook(() => useToolIcon(dataSourceData), {
        initialStoreState: {
          dataSourceList: [createDatasourceProvider({ plugin_id: 'datasource-1' })],
        },
      }).result.current,
    ).toBe('/dify/datasource.svg')
  })

  it('should fallback to provider_icon when no collection match', () => {
    const data = {
      ...baseNodeData,
      type: BlockEnum.Tool,
      provider_type: CollectionType.builtIn,
      provider_id: 'unknown-provider',
      plugin_id: 'unknown-plugin',
      provider_name: 'unknown',
      provider_icon: '/fallback.svg',
    }

    const { result } = renderWorkflowHook(() => useToolIcon(data))
    expect(result.current).toBe('/fallback.svg')
  })

  it('should return empty string for unmatched DataSource node', () => {
    const data = {
      ...baseNodeData,
      type: BlockEnum.DataSource,
      plugin_id: 'unknown-ds',
    }

    const { result } = renderWorkflowHook(() => useToolIcon(data))
    expect(result.current).toBe('')
  })

  it('should return empty string for unrecognized node type', () => {
    const data = {
      ...baseNodeData,
      type: BlockEnum.LLM,
    }

    const { result } = renderWorkflowHook(() => useToolIcon(data))
    expect(result.current).toBe('')
  })
})

describe('useGetToolIconSources', () => {
  it('should find icon for TriggerPlugin node via returned function', () => {
    const { result } = renderWorkflowHook(useGetToolIconSources)

    const data = {
      ...baseNodeData,
      type: BlockEnum.TriggerPlugin,
      plugin_id: 'trigger-1',
      provider_id: 'trigger-1',
      provider_name: 'trigger-1',
    }

    expect(result.current(data)).toMatchObject({
      toolIcon: '/trigger.svg',
      toolIconDark: '/trigger-dark.svg',
    })
  })

  it('should find icon for Tool node via returned function', () => {
    const { result } = renderWorkflowHook(useGetToolIconSources)

    const data = {
      ...baseNodeData,
      type: BlockEnum.Tool,
      provider_type: CollectionType.builtIn,
      provider_id: 'builtin-1',
      plugin_id: 'p1',
      provider_name: 'builtin',
    }

    expect(result.current(data)).toMatchObject({
      toolIcon: '/builtin.svg',
      toolIconDark: '/builtin-dark.svg',
    })
  })

  it('should prefer workflow store collections over query collections', () => {
    const { result, store } = renderWorkflowHook(useGetToolIconSources, {
      initialStoreState: {
        buildInTools: [
          { id: 'override-1', name: 'override', icon: '/override.svg', plugin_id: 'p1' },
        ] as never,
        dataSourceList: [createDatasourceProvider({ plugin_id: 'datasource-1' })],
      },
    })

    expect(
      result.current({
        ...baseNodeData,
        type: BlockEnum.Tool,
        provider_type: CollectionType.builtIn,
        provider_id: 'override-1',
        provider_name: 'override',
      }),
    ).toMatchObject({ toolIcon: '/override.svg' })
    expect(
      result.current({
        ...baseNodeData,
        type: BlockEnum.DataSource,
        plugin_id: 'datasource-1',
      }),
    ).toMatchObject({ toolIcon: '/dify/datasource.svg' })
    expect(store.getState().buildInTools).toHaveLength(1)
  })

  it('should leave the icon unset for an unmatched node type', () => {
    const { result } = renderWorkflowHook(useGetToolIconSources)

    const data = {
      ...baseNodeData,
      type: BlockEnum.LLM,
    }

    expect(result.current(data).toolIcon).toBeUndefined()
  })

  it('should not fetch tool or trigger collections for non-tool nodes', () => {
    const { queryClient } = createConsoleQueryWrapper()
    renderWorkflowHookBase(
      () =>
        useToolIconSources({
          ...baseNodeData,
          type: BlockEnum.Start,
        }),
      { queryClient },
    )

    const tools = consoleQuery.workspaces.current.tools
    const keys = [
      tools.builtin.get.queryKey(),
      tools.api.get.queryKey(),
      tools.workflow.get.queryKey(),
      tools.mcp.get.queryKey(),
      consoleQuery.workspaces.current.triggers.get.queryKey({ input: {} }),
    ]
    for (const key of keys) {
      const state = queryClient.getQueryState(key)
      expect(state?.fetchStatus).toBe('idle')
      expect(state?.dataUpdatedAt).toBe(0)
    }
  })

  it('should fetch only the matching tool collection for a Tool node', () => {
    const { queryClient } = createConsoleQueryWrapper()
    vi.spyOn(globalThis, 'fetch').mockReturnValue(new Promise(() => {}))
    renderWorkflowHookBase(
      () =>
        useToolIconSources({
          ...baseNodeData,
          type: BlockEnum.Tool,
          provider_type: CollectionType.builtIn,
          provider_id: 'builtin-1',
          provider_name: 'builtin',
        }),
      { queryClient },
    )

    const tools = consoleQuery.workspaces.current.tools
    expect(queryClient.getQueryState(tools.builtin.get.queryKey())?.fetchStatus).toBe('fetching')
    expect(queryClient.getQueryState(tools.api.get.queryKey())?.fetchStatus).toBe('idle')
    expect(queryClient.getQueryState(tools.workflow.get.queryKey())?.fetchStatus).toBe('idle')
    expect(queryClient.getQueryState(tools.mcp.get.queryKey())?.fetchStatus).toBe('idle')
    expect(
      queryClient.getQueryState(
        consoleQuery.workspaces.current.triggers.get.queryKey({ input: {} }),
      )?.fetchStatus,
    ).toBe('idle')
  })

  it('should fetch only trigger plugins for a TriggerPlugin node', () => {
    const { queryClient } = createConsoleQueryWrapper()
    vi.spyOn(globalThis, 'fetch').mockReturnValue(new Promise(() => {}))
    renderWorkflowHookBase(
      () =>
        useToolIconSources({
          ...baseNodeData,
          type: BlockEnum.TriggerPlugin,
          plugin_id: 'trigger-1',
          provider_id: 'trigger-1',
          provider_name: 'trigger-1',
        }),
      { queryClient },
    )

    const tools = consoleQuery.workspaces.current.tools
    expect(queryClient.getQueryState(tools.builtin.get.queryKey())?.fetchStatus).toBe('idle')
    expect(queryClient.getQueryState(tools.api.get.queryKey())?.fetchStatus).toBe('idle')
    expect(queryClient.getQueryState(tools.workflow.get.queryKey())?.fetchStatus).toBe('idle')
    expect(queryClient.getQueryState(tools.mcp.get.queryKey())?.fetchStatus).toBe('idle')
    expect(
      queryClient.getQueryState(
        consoleQuery.workspaces.current.triggers.get.queryKey({ input: {} }),
      )?.fetchStatus,
    ).toBe('fetching')
  })
})
