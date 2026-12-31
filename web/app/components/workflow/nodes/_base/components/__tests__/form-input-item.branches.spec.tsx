import type { ComponentProps } from 'react'
import type { FormOption } from '@/app/components/header/account-setting/model-provider-page/declarations'
import type { Tool } from '@/app/components/tools/types'
import type { ToolWithProvider } from '@/app/components/workflow/types'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { FormTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { CollectionType } from '@/app/components/tools/types'
import { renderWorkflowFlowComponent } from '@/app/components/workflow/__tests__/workflow-test-env'
import { ToolFormItem } from '@/app/components/workflow/nodes/tool/components/tool-form/item'
import { toast } from '@/app/notifications'
import { createErrorToastCaches } from '@/app/query-error-toast'
import { consoleQuery } from '@/service/console'
import { createHttpError } from '@/service/http-error'
import { createConsoleQueryClient, createConsoleQueryWrapper } from '@/test/console/query-data'
import { seedToolProviders } from '@/test/console/tool-providers'
import { createDeferred } from '@/test/deferred'
import { VarKindType } from '../../types'
import FormInputItem from '../form-input-item'

const { mockDynamicOptions, mockDynamicTreeOptions } = vi.hoisted(() => ({
  mockDynamicOptions: vi.fn(),
  mockDynamicTreeOptions: vi.fn(),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.plugin.parameters.dynamicOptions.post': (input) =>
        mockDynamicOptions(input),
      'workspaces.current.plugin.parameters.dynamicOptions.get': (input) =>
        mockDynamicOptions(input),
      'workspaces.current.plugin.parameters.dynamicTreeOptions.post': (input) =>
        mockDynamicTreeOptions(input),
    }),
  }
})

type Props = ComponentProps<typeof ToolFormItem>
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
  const Field = props.schema?.type === FormTypeEnum.dynamicTreeSelect ? ToolFormItem : FormInputItem
  const Form = ({ region }: { region?: string }) => {
    const [value, setValue] = useState<Props['value']>(
      props.value ?? {
        field: { type: VarKindType.constant, value: '' },
      },
    )
    return (
      <Field
        readOnly={false}
        nodeId="node-1"
        schema={createSchema()}
        {...props}
        value={region ? { ...value, region: { type: VarKindType.constant, value: region } } : value}
        onChange={(next) => {
          setValue(next)
          onChange(next)
        }}
      />
    )
  }
  const view = renderWorkflowFlowComponent(<Form />, { queryClient, nodes: [], edges: [] })
  return {
    ...view,
    changeRegion: (region: string) => view.rerender(<Form region={region} />),
    onChange,
  }
}

describe('FormInputItem selections', () => {
  beforeEach(() => {
    mockDynamicOptions.mockReset()
    mockDynamicOptions.mockResolvedValue({ options: [] })
    mockDynamicTreeOptions.mockReset()
    mockDynamicTreeOptions.mockResolvedValue({ options: [] })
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
      body: {
        plugin_id: 'plugin-1',
        provider: 'provider-1',
        action: 'tool-1',
        parameter: 'field',
        parameter_values: { dependent_field: 'parent' },
      },
    })
    expect(onChange).toHaveBeenLastCalledWith({
      field: { type: VarKindType.constant, value: 'remote' },
    })
    expect(screen.getByRole('combobox')).toHaveTextContent('remote')
  })

  it('shows the server error inline and retries an eager lookup without changing the saved value', async () => {
    const user = userEvent.setup()
    const errorToast = vi.spyOn(toast, 'error')
    mockDynamicOptions
      .mockRejectedValueOnce(
        createHttpError(
          { status: 400, statusText: '', headers: new Headers() },
          { message: 'Credential expired' },
        ),
      )
      .mockResolvedValueOnce({ options: [createOption('saved')] })
    const { onChange } = renderForm(
      {
        schema: createSchema({ type: FormTypeEnum.dynamicSelect }),
        currentProvider: provider,
        currentTool: tool,
        providerType: PluginCategoryEnum.tool,
        value: { field: { type: VarKindType.constant, value: 'saved' } },
      },
      { reportErrors: true },
    )

    expect(await screen.findByRole('alert')).toHaveTextContent('Credential expired')
    expect(errorToast).not.toHaveBeenCalled()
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

  it.each([false, true])(
    'saves a tree choice using the declared multiple=%s through ToolFormItem',
    async (multiple) => {
      const user = userEvent.setup()
      mockDynamicTreeOptions.mockResolvedValue({
        options: [
          {
            value: 'engineering',
            label: { en_US: 'Engineering' },
            children: [{ value: 'platform', label: { en_US: 'Platform' } }],
          },
        ],
      })
      const { onChange } = renderForm({
        schema: createSchema({
          type: FormTypeEnum.dynamicTreeSelect,
          label: { en_US: 'Categories', zh_Hans: '类别' },
          placeholder: { en_US: 'Choose categories', zh_Hans: '选择类别' },
          multiple,
        }),
        currentProvider: provider,
        currentTool: tool,
      })
      const trigger = await screen.findByRole('button', { name: 'Categories Choose categories' })
      await user.click(trigger)
      const group = await screen.findByRole('group', { name: 'Engineering' })
      await user.click(within(group).getByRole('button', { name: 'Platform' }))
      expect(onChange).toHaveBeenLastCalledWith({
        field: { type: VarKindType.constant, value: multiple ? ['platform'] : 'platform' },
      })
      expect(trigger).toHaveAccessibleName('Categories Platform')
      expect(trigger).toHaveAttribute('aria-expanded', String(multiple))
      expect(mockDynamicTreeOptions).toHaveBeenCalledTimes(1)
    },
  )

  it.each([false, true])(
    'uses the latest sibling when region changes with lazy=%s',
    async (lazy) => {
      const user = userEvent.setup()
      const { changeRegion } = renderForm({
        schema: createSchema({ type: FormTypeEnum.dynamicSelect, dynamic_select_lazy_load: lazy }),
        currentProvider: provider,
        currentTool: tool,
        providerType: PluginCategoryEnum.tool,
        value: {
          field: { type: VarKindType.constant, value: '' },
          region: { type: VarKindType.constant, value: 'us' },
        },
      })
      await waitFor(() => expect(mockDynamicOptions).toHaveBeenCalledTimes(lazy ? 0 : 1))
      if (lazy) await user.click(screen.getByRole('combobox'))
      await waitFor(() => expect(mockDynamicOptions).toHaveBeenCalledTimes(1))
      expect(mockDynamicOptions).toHaveBeenLastCalledWith({
        body: expect.objectContaining({ parameter_values: { region: 'us' } }),
      })
      if (lazy) await user.keyboard('{Escape}')
      changeRegion('eu')
      await waitFor(() => expect(mockDynamicOptions).toHaveBeenCalledTimes(lazy ? 1 : 2))
      if (lazy) await user.click(screen.getByRole('combobox'))
      await waitFor(() => expect(mockDynamicOptions).toHaveBeenCalledTimes(2))
      expect(mockDynamicOptions).toHaveBeenLastCalledWith({
        body: expect.objectContaining({ parameter_values: { region: 'eu' } }),
      })
    },
  )

  it('retries a failed eager tree query on reopen and keeps the recovered choices', async () => {
    const user = userEvent.setup()
    const response = createDeferred<{ options: FormOption[] }>()
    mockDynamicTreeOptions
      .mockReturnValueOnce(response.promise)
      .mockResolvedValue({ options: [createOption('Platform')] })
    renderForm({
      schema: createSchema({ type: FormTypeEnum.dynamicTreeSelect }),
      currentProvider: provider,
      currentTool: tool,
    })
    const trigger = await screen.findByRole('button', { name: /^Field / })
    await user.click(trigger)
    response.reject(new Error('offline'))
    expect(await screen.findByText('common.dynamicSelect.error')).toBeVisible()
    await user.keyboard('{Escape}')
    await user.click(trigger)
    expect(await screen.findByRole('button', { name: 'Platform' })).toBeVisible()
    await user.keyboard('{Escape}')
    await user.click(trigger)
    expect(mockDynamicTreeOptions).toHaveBeenCalledTimes(2)
  })

  it('loads nested tool choices with sibling values and preserves a multi-selection when reopened', async () => {
    const user = userEvent.setup()
    mockDynamicTreeOptions.mockResolvedValue({
      options: [
        {
          value: 'parent',
          label: { en_US: 'Parent' },
          children: [
            { value: 'first', label: { en_US: 'First' } },
            { value: 'second', label: { en_US: 'Second' } },
            {
              value: 'restricted',
              label: { en_US: 'Restricted' },
              show_on: [{ variable: 'region', value: 'eu' }],
            },
          ],
        },
      ],
    })
    const { onChange } = renderForm({
      schema: createSchema({
        type: FormTypeEnum.dynamicTreeSelect,
        multiple: true,
        dynamic_select_lazy_load: true,
        placeholder: { en_US: 'Choose a tree', zh_Hans: '选择树' },
      }),
      currentProvider: { ...provider, credential_id: 'credential-1' },
      currentTool: tool,
      providerType: PluginCategoryEnum.tool,
      value: {
        region: { type: VarKindType.constant, value: 'us' },
        field: { type: VarKindType.constant, value: ['first'] },
      },
    })
    expect(mockDynamicTreeOptions).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Field first' }))
    const second = await screen.findByRole('button', { name: 'Second' })
    expect(mockDynamicTreeOptions).toHaveBeenCalledWith({
      body: {
        plugin_id: 'plugin-1',
        provider: 'provider-1',
        action: 'tool-1',
        parameter: 'field',
        credential_id: 'credential-1',
        parameter_values: { region: 'us' },
      },
    })
    expect(screen.queryByRole('button', { name: 'Restricted' })).not.toBeInTheDocument()
    await user.click(second)
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({
        field: { type: VarKindType.constant, value: ['first', 'second'] },
      }),
    )
    expect(mockDynamicTreeOptions).toHaveBeenCalledTimes(1)
    await user.keyboard('{Escape}')
    await user.click(screen.getByRole('button', { name: 'Field First, Second' }))
    expect(await screen.findByRole('button', { name: 'Second' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(mockDynamicTreeOptions).toHaveBeenCalledTimes(2)
  })
})
