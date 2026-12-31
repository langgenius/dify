import type { ComponentProps } from 'react'
import type { FormOption } from '@/app/components/header/account-setting/model-provider-page/declarations'
import type { Tool } from '@/app/components/tools/types'
import type { ToolWithProvider } from '@/app/components/workflow/types'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { FormTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { CollectionType } from '@/app/components/tools/types'
import { renderWorkflowFlowComponent } from '@/app/components/workflow/__tests__/workflow-test-env'
import { toast } from '@/app/notifications'
import { createErrorToastCaches } from '@/app/query-error-toast'
import { consoleQuery } from '@/service/console'
import { createHttpError } from '@/service/http-error'
import { createConsoleQueryClient, createConsoleQueryWrapper } from '@/test/console/query-data'
import { seedToolProviders } from '@/test/console/tool-providers'
import { createDeferred } from '@/test/deferred'
import { VarKindType } from '../../types'
import FormInputItem from '../form-input-item'

const { mockDynamicOptions } = vi.hoisted(() => ({ mockDynamicOptions: vi.fn() }))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.plugin.parameters.dynamicOptions.get': (input) =>
        mockDynamicOptions(input),
    }),
  }
})

type Props = ComponentProps<typeof FormInputItem>
const createSchema = (overrides: Partial<Props['schema']> = {}): Props['schema'] => ({
  label: { en_US: 'Field', zh_Hans: '字段' },
  required: false,
  show_on: [],
  type: FormTypeEnum.select,
  variable: 'field',
  name: 'field',
  ...overrides,
})
const createOption = (value: string): FormOption => ({
  label: { en_US: value, zh_Hans: value },
  show_on: [],
  value,
})
const tool: Tool = {
  name: 'tool-1',
  author: 'Dify',
  label: { en_US: 'Tool', zh_Hans: 'Tool' },
  description: { en_US: 'Tool' },
  parameters: [],
  labels: [],
  output_schema: {},
}
const provider: ToolWithProvider = {
  id: 'provider-1',
  name: 'provider-1',
  plugin_id: 'plugin-1',
  author: 'Dify',
  label: { en_US: 'Provider', zh_Hans: 'Provider' },
  description: { en_US: 'Provider', zh_Hans: 'Provider' },
  icon: '/provider.svg',
  type: CollectionType.builtIn,
  team_credentials: {},
  is_team_authorization: true,
  allow_delete: false,
  labels: [],
  tools: [tool],
}

const renderForm = (props: Partial<Props> = {}, { reportErrors = false } = {}) => {
  const { queryClient } = createConsoleQueryWrapper(
    reportErrors
      ? { queryClient: createConsoleQueryClient({ caches: createErrorToastCaches() }) }
      : undefined,
  )
  seedToolProviders(queryClient, {
    builtInTools: [],
    customTools: [],
    workflowTools: [],
    mcpTools: [],
  })
  queryClient.setQueryData(consoleQuery.spec.schemaDefinitions.get.queryKey(), [])
  const onChange = vi.fn()
  const Form = () => {
    const [value, setValue] = useState<Props['value']>(
      props.value ?? {
        field: { type: VarKindType.constant, value: '' },
      },
    )
    return (
      <FormInputItem
        readOnly={false}
        nodeId="node-1"
        schema={createSchema()}
        {...props}
        value={value}
        onChange={(next) => {
          setValue(next)
          onChange(next)
        }}
      />
    )
  }
  return {
    ...renderWorkflowFlowComponent(<Form />, { queryClient, nodes: [], edges: [] }),
    onChange,
    queryClient,
  }
}

describe('FormInputItem selections', () => {
  beforeEach(() => {
    mockDynamicOptions.mockReset()
    mockDynamicOptions.mockResolvedValue({ options: [] })
  })
  afterEach(() => vi.restoreAllMocks())

  it('keeps static selection and the persisted value in sync', async () => {
    const user = userEvent.setup()
    const { onChange } = renderForm({
      schema: createSchema({ options: [createOption('basic'), createOption('pro')] }),
    })

    await user.click(screen.getByRole('combobox'))
    await user.click(await screen.findByRole('option', { name: 'basic' }))

    expect(screen.getByRole('combobox')).toHaveTextContent('basic')
    expect(onChange).toHaveBeenLastCalledWith({
      field: { type: VarKindType.constant, value: 'basic' },
    })
    expect(mockDynamicOptions).not.toHaveBeenCalled()
  })

  it('adds and removes values without discarding other multi-select choices', async () => {
    const user = userEvent.setup()
    const { onChange } = renderForm({
      schema: createSchema({
        multiple: true,
        options: [createOption('alpha'), createOption('beta')],
      }),
      value: { field: { type: VarKindType.constant, value: ['alpha'] } },
    })

    await user.click(screen.getByRole('combobox', { name: 'alpha' }))
    await user.click(await screen.findByRole('option', { name: 'beta' }))
    expect(onChange).toHaveBeenLastCalledWith({
      field: { type: VarKindType.constant, value: ['alpha', 'beta'] },
    })
    await user.click(screen.getByRole('option', { name: 'alpha' }))
    expect(onChange).toHaveBeenLastCalledWith({
      field: { type: VarKindType.constant, value: ['beta'] },
    })
    await user.keyboard('{Escape}')
    expect(screen.getByRole('combobox')).toHaveTextContent('beta')
  })

  it('loads tool options with provider context and saves the chosen value', async () => {
    const user = userEvent.setup()
    mockDynamicOptions.mockResolvedValue({ options: [createOption('remote')] })
    const { onChange } = renderForm({
      schema: createSchema({ type: FormTypeEnum.dynamicSelect }),
      currentProvider: provider,
      currentTool: tool,
      providerType: PluginCategoryEnum.tool,
      extraParams: { dependent_field: 'parent' },
    })

    expect(screen.getByRole('combobox')).toBeDisabled()
    await waitFor(() => expect(screen.getByRole('combobox')).toBeEnabled())
    await user.click(screen.getByRole('combobox'))
    await user.click(await screen.findByRole('option', { name: 'remote' }))

    expect(mockDynamicOptions).toHaveBeenCalledExactlyOnceWith({
      query: {
        plugin_id: 'plugin-1',
        provider: 'provider-1',
        action: 'tool-1',
        parameter: 'field',
        provider_type: 'tool',
        dependent_field: 'parent',
      },
    })
    expect(onChange).toHaveBeenLastCalledWith({
      field: { type: VarKindType.constant, value: 'remote' },
    })
    expect(screen.getByRole('combobox')).toHaveTextContent('remote')
  })

  it('keeps the loaded select focused while its options refresh', async () => {
    const refresh = createDeferred<{ options: FormOption[] }>()
    mockDynamicOptions
      .mockResolvedValueOnce({ options: [createOption('saved')] })
      .mockReturnValueOnce(refresh.promise)
    const { queryClient } = renderForm({
      schema: createSchema({ type: FormTypeEnum.dynamicSelect }),
      currentProvider: provider,
      currentTool: tool,
      providerType: PluginCategoryEnum.tool,
      value: { field: { type: VarKindType.constant, value: 'saved' } },
    })
    const select = screen.getByRole('combobox')
    await waitFor(() => expect(select).toHaveTextContent('saved'))
    select.focus()
    act(() => {
      void queryClient.invalidateQueries({
        queryKey: consoleQuery.workspaces.current.plugin.parameters.dynamicOptions.get.key(),
      })
    })
    await waitFor(() => expect(mockDynamicOptions).toHaveBeenCalledTimes(2))
    expect(select).toBeEnabled()
    expect(select).toHaveFocus()
    await act(async () =>
      refresh.resolve({
        options: [{ ...createOption('saved'), label: { en_US: 'Refreshed', zh_Hans: '已刷新' } }],
      }),
    )
    await waitFor(() => expect(select).toHaveTextContent('Refreshed'))
    expect(select).toHaveFocus()
  })

  it('shows a failed tool options load and retries without editing the saved value', async () => {
    const user = userEvent.setup()
    mockDynamicOptions
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce({ options: [createOption('saved')] })
    const { onChange } = renderForm({
      schema: createSchema({ type: FormTypeEnum.dynamicSelect }),
      currentProvider: provider,
      currentTool: tool,
      providerType: PluginCategoryEnum.tool,
      value: { field: { type: VarKindType.constant, value: 'saved' } },
    })

    expect(await screen.findByRole('alert')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
    await waitFor(() => expect(screen.getByRole('combobox')).toHaveTextContent('saved'))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(mockDynamicOptions).toHaveBeenCalledTimes(2)
    expect(onChange).not.toHaveBeenCalled()
  })

  it('loads trigger options once using the selected credential', async () => {
    const user = userEvent.setup()
    mockDynamicOptions.mockResolvedValue({ options: [createOption('trigger-option')] })
    const { onChange } = renderForm({
      schema: createSchema({ type: FormTypeEnum.dynamicSelect, multiple: true }),
      currentProvider: { ...provider, credential_id: 'credential-1' },
      currentTool: tool,
      providerType: PluginCategoryEnum.trigger,
      value: { field: { type: VarKindType.constant, value: [] } },
    })

    await waitFor(() => expect(screen.getByRole('combobox')).toBeEnabled())
    await user.click(screen.getByRole('combobox'))
    await user.click(await screen.findByRole('option', { name: 'trigger-option' }))

    expect(mockDynamicOptions).toHaveBeenCalledExactlyOnceWith({
      query: {
        plugin_id: 'plugin-1',
        provider: 'provider-1',
        action: 'tool-1',
        parameter: 'field',
        provider_type: 'trigger',
        credential_id: 'credential-1',
      },
    })
    expect(onChange).toHaveBeenLastCalledWith({
      field: { type: VarKindType.constant, value: ['trigger-option'] },
    })
  })

  it('reports trigger options that fail to load', async () => {
    const errorToast = vi.spyOn(toast, 'error')
    mockDynamicOptions.mockRejectedValue(
      createHttpError(
        { status: 400, statusText: '', headers: new Headers() },
        { message: 'Credential expired' },
      ),
    )
    renderForm(
      {
        schema: createSchema({ type: FormTypeEnum.dynamicSelect }),
        currentProvider: { ...provider, credential_id: 'credential-1' },
        currentTool: tool,
        providerType: PluginCategoryEnum.trigger,
      },
      { reportErrors: true },
    )

    await waitFor(() => expect(errorToast).toHaveBeenCalledExactlyOnceWith('Credential expired'))
  })

  it('saves JSON edits as constant strings', async () => {
    const user = userEvent.setup()
    const { onChange } = renderForm({
      schema: createSchema({ type: FormTypeEnum.object }),
      value: { field: { type: VarKindType.constant, value: '{"enabled":false}' } },
    })
    await user.clear(await screen.findByTestId('monaco-editor'))
    await user.paste('{"enabled":true}')

    expect(screen.getByTestId('monaco-editor')).toHaveValue('{"enabled":true}')
    expect(onChange).toHaveBeenLastCalledWith({
      field: { type: VarKindType.constant, value: '{"enabled":true}' },
    })
  })
})

it.each(['same', 'other'])(
  'refreshes options only for watched changes in the %s section and ignores older responses',
  async (section) => {
    const first = createDeferred<{ options: FormOption[] }>()
    const second = createDeferred<{ options: FormOption[] }>()
    mockDynamicOptions.mockReturnValueOnce(first.promise).mockReturnValue(second.promise)
    const { queryClient } = createConsoleQueryWrapper()
    seedToolProviders(queryClient, {
      builtInTools: [],
      customTools: [],
      workflowTools: [],
      mcpTools: [],
    })
    queryClient.setQueryData(consoleQuery.spec.schemaDefinitions.get.queryKey(), [])
    const common: Omit<Props, 'value'> = {
      readOnly: false,
      nodeId: 'node-1',
      schema: createSchema({ type: FormTypeEnum.dynamicSelect, reset_on_change: ['source'] }),
      currentTool: tool,
      currentProvider: provider,
      providerType: PluginCategoryEnum.tool,
      onChange: vi.fn(),
    }
    const field = { type: VarKindType.constant, value: '' }
    const renderField = (source: Props['value'][string], ignored: string) => {
      const siblings = { source, ignored: { type: VarKindType.constant, value: ignored } }
      return (
        <FormInputItem
          {...common}
          value={section === 'same' ? { field, ...siblings } : { field }}
          siblingValues={section === 'other' ? siblings : undefined}
        />
      )
    }
    const { rerender } = renderWorkflowFlowComponent(
      renderField({ type: VarKindType.constant, value: 'first' }, 'a'),
      { queryClient, nodes: [], edges: [] },
    )
    await waitFor(() => expect(mockDynamicOptions).toHaveBeenCalledTimes(1))
    rerender(renderField({ value: 'first', type: VarKindType.constant }, 'b'))
    expect(mockDynamicOptions).toHaveBeenCalledTimes(1)
    rerender(renderField({ type: VarKindType.constant, value: 'second' }, 'b'))
    await waitFor(() => expect(mockDynamicOptions).toHaveBeenCalledTimes(2))
    expect(mockDynamicOptions.mock.calls[1]).toEqual(mockDynamicOptions.mock.calls[0])
    await act(async () => second.resolve({ options: [createOption('new-option')] }))
    await waitFor(() => expect(screen.getByRole('combobox')).toBeEnabled())
    const user = userEvent.setup()
    await user.click(screen.getByRole('combobox'))
    expect(await screen.findByRole('option', { name: 'new-option' })).toBeInTheDocument()
    await act(async () => first.resolve({ options: [createOption('old-option')] }))
    expect(screen.queryByRole('option', { name: 'old-option' })).not.toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'new-option' })).toBeInTheDocument()
  },
)
