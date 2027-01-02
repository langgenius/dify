import type { ModelItem } from '../../declarations'
import { Dialog, DialogContent, DialogTitle } from '@langgenius/dify-ui/dialog'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { consoleClient, consoleQuery } from '@/service/console'
import { createMutationInvalidation } from '@/service/console/mutation-invalidation'
import { createProviderResponseFixture } from '@/test/console/model-provider'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery as renderWithQuery } from '@/test/console/render'
import { ConfigurationMethodEnum, ModelStatusEnum, ModelTypeEnum } from '../../declarations'
import { modelProviderDetailsQueryOptions } from '../../query-options'
import ModelListItem from '../model-list-item'

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  const responses = {
    'workspaces.current.modelProviders.byProvider.models.enable.patch': vi
      .fn()
      .mockResolvedValue({ result: 'success' }),
    'workspaces.current.modelProviders.byProvider.models.disable.patch': vi
      .fn()
      .mockResolvedValue({ result: 'success' }),
  }
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, responses),
    consoleQuery: withConsoleResponses(actual.consoleQuery, responses),
  }
})

const renderWithConsoleQuery: typeof renderWithQuery = (ui, options) =>
  renderWithQuery(<Dialog>{ui}</Dialog>, {
    workspacePermissionKeys: ['plugin.model_config'],
    features: {},
    ...options,
  })

const provider = modelProviderDetailsQueryOptions().select({
  data: [createProviderResponseFixture({ provider: 'test-provider' })],
}).data[0]!
const model: ModelItem = {
  model: 'gpt-4',
  label: { en_US: 'GPT-4', zh_Hans: 'GPT-4' },
  model_type: ModelTypeEnum.textGeneration,
  fetch_from: ConfigurationMethodEnum.predefinedModel,
  status: ModelStatusEnum.active,
  model_properties: {},
  deprecated: false,
  load_balancing_enabled: false,
  has_invalid_load_balancing_configs: false,
}
const mutations = consoleClient.workspaces.current.modelProviders.byProvider.models
const configName = 'common.operation.config'

it.each([
  { status: ModelStatusEnum.active, action: 'disable' as const },
  { status: ModelStatusEnum.disabled, action: 'enable' as const },
])(
  '$action submits the selected model and refreshes the owning model list',
  async ({ status, action }) => {
    const user = userEvent.setup()
    const onChange = vi.fn()
    const { queryClient } = renderWithConsoleQuery(
      <ModelListItem
        model={{ ...model, status }}
        provider={provider}
        isConfigurable={false}
        onChange={onChange}
      />,
      // Both lists refresh through the invalidation fallback, as in the app.
      { queryClient: createConsoleQueryClient({ invalidation: createMutationInvalidation() }) },
    )

    const catalogKey = consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryKey({
      input: { params: { model_type: ModelTypeEnum.textGeneration } },
    })
    const providerKey =
      consoleQuery.workspaces.current.modelProviders.byProvider.models.get.queryKey({
        input: { params: { provider: provider.provider } },
      })
    queryClient.setQueryData(catalogKey, { data: [] })
    queryClient.setQueryData(providerKey, { data: [] })
    await user.click(screen.getByRole('switch', { name: 'GPT-4' }))
    expect(mutations[action].patch).not.toHaveBeenCalled()

    await waitFor(() =>
      expect(mutations[action].patch).toHaveBeenCalledExactlyOnceWith({
        params: { provider: 'test-provider' },
        body: { model: 'gpt-4', model_type: 'llm' },
      }),
    )
    await waitFor(() => expect(onChange).toHaveBeenCalledWith('test-provider'))
    expect(queryClient.getQueryState(catalogKey)?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(providerKey)?.isInvalidated).toBe(true)
  },
)

function renderConfigurableItem({
  edition,
  plan,
  balancing,
}: {
  edition: 'COMMUNITY' | 'CLOUD'
  plan: 'sandbox' | 'professional'
  balancing: boolean
}) {
  const user = userEvent.setup()
  renderWithConsoleQuery(
    <Dialog<ModelItem>>
      {({ payload }) => (
        <>
          <ModelListItem model={model} provider={provider} isConfigurable />
          <DialogContent>
            <DialogTitle>Settings of {payload?.model}</DialogTitle>
          </DialogContent>
        </>
      )}
    </Dialog>,
    {
      systemFeatures: { deployment_edition: edition },
      features: { billing: { subscription: { plan } }, model_load_balancing_enabled: balancing },
    },
  )
  return { user }
}

it.each([
  { edition: 'COMMUNITY' as const, plan: 'professional' as const, balancing: false },
  { edition: 'CLOUD' as const, plan: 'sandbox' as const, balancing: false },
  { edition: 'CLOUD' as const, plan: 'professional' as const, balancing: true },
])('allows configuration for $edition/$plan with load balancing $balancing', async (options) => {
  const { user } = renderConfigurableItem(options)
  await user.click(screen.getByRole('button', { name: configName }))
  expect(await screen.findByRole('dialog', { name: 'Settings of gpt-4' })).toBeInTheDocument()
})

it('hides configuration for CLOUD/professional when load balancing is disabled', () => {
  renderConfigurableItem({ edition: 'CLOUD', plan: 'professional', balancing: false })
  expect(screen.queryByRole('button', { name: configName })).not.toBeInTheDocument()
})

it('hides model controls without model configuration permission', () => {
  renderWithConsoleQuery(<ModelListItem model={model} provider={provider} isConfigurable />, {
    features: { model_load_balancing_enabled: true },
    workspacePermissionKeys: [],
  })
  expect(screen.getByText('GPT-4')).toBeInTheDocument()
  expect(screen.queryByRole('switch')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: configName })).not.toBeInTheDocument()
})

it.each([
  { deprecated: true, status: ModelStatusEnum.active },
  { deprecated: false, status: ModelStatusEnum.credentialRemoved },
])(
  'prevents configuration and toggling for unavailable models ($deprecated/$status)',
  async (state) => {
    const user = userEvent.setup()
    renderWithConsoleQuery(
      <ModelListItem model={{ ...model, ...state }} provider={provider} isConfigurable />,
      {
        features: { model_load_balancing_enabled: true },
      },
    )
    const toggle = screen.getByRole('switch', { name: 'GPT-4' })
    expect(toggle).toHaveAttribute('aria-disabled', 'true')
    expect(toggle).not.toBeChecked()
    await user.click(toggle)
    expect(mutations.enable.patch).not.toHaveBeenCalled()
    expect(mutations.disable.patch).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: configName })).not.toBeInTheDocument()
  },
)
