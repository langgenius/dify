import type { AgentNodeType } from '../types'
import { QueryClient } from '@tanstack/react-query'
import { act, waitFor } from '@testing-library/react'
import { renderEditorHook as renderHook } from '@/app/components/workflow/editor-resource/__tests__/render'
import { VarKindType } from '@/app/components/workflow/nodes/_base/types'
import { BlockEnum } from '@/app/components/workflow/types'
import { renderNodeConfig } from '../../__tests__/render-node-config'
import useConfig, { useStrategyInfo } from '../use-config'
import { createProvider, createStrategy } from './strategy-fixture'

const { request, marketplaceRequest } = vi.hoisted(() => ({
  request: vi.fn(),
  marketplaceRequest: vi.fn(),
}))
vi.mock('@/service/base', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/base')>()),
  request,
}))
vi.mock('@/service/marketplace', async (importOriginal) => {
  const { withMarketplaceResponses } = await import('@/test/marketplace-service')
  return withMarketplaceResponses(await importOriginal(), {
    pluginsByIdentifiers: marketplaceRequest,
  })
})
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.plugin.list.installations.ids.post': async () => ({ plugins: [] }),
    }),
  }
})

const createData = (overrides: Partial<AgentNodeType> = {}): AgentNodeType => ({
  title: 'Agent',
  desc: '',
  type: BlockEnum.Agent,
  output_schema: null,
  agent_strategy_provider_name: 'langgenius/agent/provider',
  agent_strategy_name: 'react',
  agent_parameters: { instruction: { type: VarKindType.constant, value: '' } },
  tool_node_version: '2',
  ...overrides,
})

beforeEach(() => {
  vi.clearAllMocks()
  request.mockImplementation(() => Promise.resolve(Response.json(createProvider())))
  marketplaceRequest.mockResolvedValue({ data: { plugins: [], total: 0 } })
})

describe('agent strategy query and configuration', () => {
  it('does not request or refetch a missing provider', () => {
    const { result } = renderHook(() => useStrategyInfo(), {
      resource: { kind: 'app', appId: 'app-1', mode: 'advanced-chat' },
    })
    expect(result.current.strategyStatus).toBeUndefined()
    act(() => result.current.refetch())
    expect(request).not.toHaveBeenCalled()
    expect(marketplaceRequest).not.toHaveBeenCalled()
  })

  it('skips marketplace lookup when marketplace is disabled', async () => {
    const { result } = renderHook(() => useStrategyInfo('langgenius/agent/provider', 'react'), {
      resource: { kind: 'app', appId: 'app-1', mode: 'advanced-chat' },
      systemFeatures: { enable_marketplace: false },
    })
    await waitFor(() => expect(result.current.strategyProvider.isSuccess).toBe(true))
    expect(result.current.strategyStatus).toEqual({
      plugin: { source: 'external', installed: true },
      isExistInPlugin: true,
    })
    expect(marketplaceRequest).not.toHaveBeenCalled()
    await act(async () => {
      await result.current.refetch()
    })
    expect(marketplaceRequest).not.toHaveBeenCalled()
  })

  it('queries marketplace when marketplace is enabled', async () => {
    const { result } = renderHook(() => useStrategyInfo('langgenius/agent/provider', 'react'), {
      resource: { kind: 'app', appId: 'app-1', mode: 'advanced-chat' },
      systemFeatures: { enable_marketplace: true },
    })
    await waitFor(() => expect(result.current.strategyProvider.isSuccess).toBe(true))
    await waitFor(() => expect(marketplaceRequest).toHaveBeenCalled())
    expect(marketplaceRequest).toHaveBeenCalledWith(
      expect.objectContaining({
        body: { unique_identifiers: ['langgenius/agent/provider'] },
      }),
      expect.anything(),
    )
  })

  it('treats a failed provider lookup as missing without retrying', async () => {
    request.mockImplementation(() =>
      Promise.resolve(Response.json({ message: 'Missing provider' }, { status: 404 })),
    )
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: 2, retryDelay: 0 } },
    })
    const { result } = renderHook(() => useStrategyInfo('langgenius/agent/missing', 'react'), {
      resource: { kind: 'app', appId: 'app-1', mode: 'advanced-chat' },
      queryClient,
    })
    await waitFor(() => expect(result.current.strategyProvider.isError).toBe(true))
    expect(result.current.strategyStatus).toEqual({
      plugin: { source: 'external', installed: false },
      isExistInPlugin: false,
    })
    expect(request).toHaveBeenCalledTimes(1)
  })

  it('keeps cleared form values and unknown persisted parameters when editing', async () => {
    const inputs = createData({
      agent_parameters: {
        instruction: { type: VarKindType.constant, value: '' },
        unknown_parameter: { type: VarKindType.constant, value: { count: 0, enabled: false } },
      },
    })
    const { result } = renderNodeConfig(useConfig, inputs, {
      nodeId: 'agent',
      resource: { kind: 'app', appId: 'app-1', mode: 'advanced-chat' },
    })
    await waitFor(() => expect(result.current.config.currentStrategy?.identity.name).toBe('react'))
    expect(result.current.config.formData).toEqual({ instruction: '' })
    expect(result.current.config.outputSchema).toEqual([])
    expect(result.current.config.currentStrategyStatus?.plugin.installed).toBe(true)
    act(() => result.current.config.onFormChange({ instruction: 'Changed' }))
    expect(result.current.flow.getNode('agent')?.data).toEqual(
      expect.objectContaining({
        agent_parameters: {
          instruction: { type: VarKindType.constant, value: 'Changed' },
          unknown_parameter: { type: VarKindType.constant, value: { count: 0, enabled: false } },
        },
      }),
    )
  })

  it('converts legacy arrays of tools once and preserves unknown persisted values', async () => {
    const provider = createProvider([
      createStrategy({
        parameters: [{ name: 'tools', type: 'array[tools]', label: { en_US: 'Tools' } }],
      }),
    ])
    request.mockImplementation(() => Promise.resolve(Response.json(provider)))
    const legacyTool = {
      provider_name: 'langgenius/weather/provider',
      tool_name: 'weather',
      tool_label: 'Weather',
      enabled: true,
      settings: { api_key: { value: 'secret' } },
      parameters: { query: { value: 'weather', auto: 0 } },
      schemas: [
        {
          name: 'api_key',
          type: 'secret-input',
          form: 'form',
          label: { en_US: 'API key', zh_Hans: 'API key' },
        },
        { name: 'query', type: 'string', form: 'llm', label: { en_US: 'Query', zh_Hans: 'Query' } },
      ],
    }
    const inputs = createData({
      tool_node_version: undefined,
      agent_parameters: {
        tools: { type: VarKindType.constant, value: [legacyTool] },
        unrecognized: { type: VarKindType.constant, value: { untouched: true } },
      },
    })
    const { result } = renderNodeConfig(useConfig, inputs, {
      nodeId: 'agent',
      resource: { kind: 'app', appId: 'app-1', mode: 'advanced-chat' },
    })
    await waitFor(() =>
      expect(result.current.flow.getNode('agent')?.data).toEqual(
        expect.objectContaining({
          tool_node_version: '2',
          agent_parameters: {
            tools: {
              type: VarKindType.constant,
              value: [
                expect.objectContaining({
                  settings: { api_key: { value: { type: 'mixed', value: 'secret' } } },
                  parameters: { query: { auto: 0, value: 'weather' } },
                }),
              ],
            },
            unrecognized: { type: VarKindType.constant, value: { untouched: true } },
          },
        }),
      ),
    )
    expect(inputs.agent_parameters?.tools?.value).toEqual([legacyTool])
  })

  it('keeps JSON Schema boolean outputs and displays unknown or empty types', () => {
    const { result } = renderNodeConfig(
      useConfig,
      createData({
        output_schema: {
          properties: {
            allowed: true,
            forbidden: false,
            empty: { type: '' },
            array: { type: 'array', items: { type: '' } },
          },
        },
      }),
      { nodeId: 'agent', resource: { kind: 'app', appId: 'app-1', mode: 'advanced-chat' } },
    )
    expect(result.current.config.outputSchema).toEqual([
      { name: 'allowed', type: 'Unknown', description: '' },
      { name: 'forbidden', type: 'Unknown', description: '' },
      { name: 'empty', type: 'Unknown', description: '' },
      { name: 'array', type: 'Array[Unknown]', description: '' },
    ])
  })

  it('does not convert tools with an existing tool node version', async () => {
    const inputs = createData({
      agent_parameters: {
        tools: {
          type: VarKindType.constant,
          value: [{ settings: { secret: { value: 'existing' } } }],
        },
      },
    })
    const { result } = renderNodeConfig(useConfig, inputs, {
      nodeId: 'agent',
      resource: { kind: 'app', appId: 'app-1', mode: 'advanced-chat' },
    })
    await waitFor(() => expect(result.current.config.currentStrategy?.identity.name).toBe('react'))
    expect(result.current.flow.getNode('agent')?.data).toMatchObject(inputs)
  })
})
