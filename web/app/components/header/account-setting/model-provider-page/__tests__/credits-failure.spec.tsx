import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { consoleQuery } from '@/service/console'
import {
  createConsoleQueryClient,
  renderWithConsoleQuery as renderOwner,
} from '@/test/console/query-data'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { createNuqsTestRenderer } from '@/test/nuqs-testing'
import { ModelProviderPageBody } from '../model-provider-page-body'

const renderWithConsoleQuery = createNuqsTestRenderer(renderOwner)

const fake = setupFakeApi(() => ({
  console: {
    workspaces: {
      current: {
        plugin: {
          permission: {
            fetch: {
              get: () => ({ install_permission: 'everyone', debug_permission: 'everyone' }),
            },
          },
        },
        modelProviders: {
          credits: {
            get: () => {
              throw apiError({ status: 503, message: 'Unavailable' })
            },
          },
        },
      },
    },
  },
}))

it('keeps the provider cards on screen while failed credits are requested again', async () => {
  const queryClient = createConsoleQueryClient()
  queryClient.setQueryData(consoleQuery.workspaces.current.modelProviders.summary.get.queryKey(), {
    data: [
      {
        provider: 'langgenius/openai/openai',
        plugin_id: 'langgenius/openai',
        label: { en_US: 'OpenAI' },
        configurate_methods: ['predefined-model'],
        supported_model_types: ['llm'],
        preferred_provider_type: 'system',
        is_configured: true,
        system_configuration: { enabled: true },
        custom_configuration: {
          status: 'no-configure',
          available_credentials: [],
          current_credential_usable: false,
          has_custom_models: false,
        },
      },
    ],
    plugins: {},
  })
  renderWithConsoleQuery(<ModelProviderPageBody searchText="" />, {
    queryClient,
    trialModels: ['langgenius/openai/openai'],
    workspacePermissionKeys: [
      'plugin.model_config',
      'credential.use',
      'credential.create',
      'credential.manage',
    ],
    systemFeatures: { deployment_edition: 'CLOUD', enable_marketplace: false },
  })
  const getCredits = fake.console.workspaces.current.modelProviders.credits.get

  const card = await screen.findByText('modelProvider.modelProvider.card.aiCreditsInUse')
  const retry = await screen.findByRole('button', { name: 'common.operation.retry' })
  await waitFor(() => expect(queryClient.isFetching()).toBe(0))
  expect(card).toBeInTheDocument()
  const settledCalls = getCredits.mock.calls.length

  await userEvent.click(retry)

  await waitFor(() => expect(getCredits.mock.calls.length).toBeGreaterThan(settledCalls))
  await waitFor(() => expect(queryClient.isFetching()).toBe(0))
  expect(card).toBeInTheDocument()
  expect(getCredits).toHaveBeenCalledTimes(settledCalls + 1)
})
